-- ===== Automatic UI, Modal & Tab-Switching Walker (Phase 3) =====
-- Discovers clickable top-level HUD buttons (Shop, Menu, Leaderboard, Field Shop, Admin, etc.),
-- opens each modal, cycles through discovered tab buttons across 2 passes, runs layout/overlap/cutoff
-- audits while open, closes the modal, and tracks ViewportFrame / PlayerGui descendant / connection leaks.
local C = require("./common")
local R, P, S, W, T = C.R, C.P, C.S, C.W, C.T
local UI = require("./ui_audit")
local M = {}

local MODAL_KEYWORDS = {
	"shop", "menu", "leader", "board", "field", "admin", "owner", "inv", "bag",
	"setting", "gear", "crate", "pet", "class", "pass", "store", "index", "quest",
	"mission", "badge", "help", "guide", "map", "tactic", "crew", "pack", "skin",
	"hat", "trail", "upgrade", "craft", "build", "book", "blueprint", "catalog",
	"play", "mode", "wardrobe", "locker", "profile", "stats",
}

local SKIP_TAB_KEYWORDS = {
	"close", "back", "buy", "purchase", "robux", "equip", "unequip", "use",
	"delete", "reset", "leave", "kick", "ban", "shutdown", "spawn", "kill",
	"wipe", "clear", "confirm", "cancel", "gift", "donate", "unlock", "claim",
}

local CLOSE_KEYWORDS = { "close", "done", "exit", "back", "dismiss", "cancel" }

local function shortName(inst)
	return tostring(inst:GetFullName()):gsub("^Players%.[^%.]+%.PlayerGui%.", "")
end

local function hasClickListener(btn)
	local sigs = rawget(btn, "_sig")
	if not sigs then return false end
	for _, k in ipairs({ "MouseButton1Click", "Activated", "MouseButton1Down" }) do
		local s = sigs[k]
		if s and s.conns then
			for _, c in ipairs(s.conns) do
				if c.Connected then return true end
			end
		end
	end
	return false
end

local function clickButton(player, btn)
	if not btn or rawget(btn, "_destroyed") then return false end
	local sigs = rawget(btn, "_sig")
	if not sigs then return false end
	local clicked = false
	S.asClient(player, function()
		for _, k in ipairs({ "MouseButton1Click", "Activated", "MouseButton1Down" }) do
			local s = sigs[k]
			if s and s.conns then
				local hasActive = false
				for _, c in ipairs(s.conns) do
					if c.Connected then hasActive = true; break end
				end
				if hasActive then
					s:Fire()
					clicked = true
					break
				end
			end
		end
	end)
	return clicked
end

local function countPlayerGui(player)
	R.boundary.inspect = true
	local pg = player:FindFirstChild("PlayerGui")
	local desc, vpf = 0, 0
	if pg then
		local all = pg:GetDescendants()
		desc = #all
		for _, d in ipairs(all) do
			if d.ClassName == "ViewportFrame" then vpf += 1 end
		end
	end
	R.boundary.inspect = false
	return desc, vpf
end

local function matchesAny(str, keywords)
	local ls = tostring(str or ""):lower()
	for _, kw in ipairs(keywords) do
		if ls:find(kw, 1, true) then return true end
	end
	return false
end

local function isCloseButton(btn)
	local n = tostring(btn.Name or ""):lower()
	local t = tostring(rawget(btn, "_p").Text or ""):lower():gsub("%s+", "")
	if t == "x" or t == "×" or t == "✕" or n == "x" or n == "close" or n == "closebtn" or n == "closebutton" then
		return true
	end
	return matchesAny(n, CLOSE_KEYWORDS) or matchesAny(t, CLOSE_KEYWORDS)
end

local function isSkipTab(btn)
	local n = tostring(btn.Name or ""):lower()
	local t = tostring(rawget(btn, "_p").Text or ""):lower():gsub("%s+", "")
	if isCloseButton(btn) then return true end
	if t:find("r%$") or t:find("robux") or t:find("%d+%s*coins") or t:find("%d+%s*scrap") or t:find("%d+%s*gems") then
		return true
	end
	return matchesAny(n, SKIP_TAB_KEYWORDS) or matchesAny(t, SKIP_TAB_KEYWORDS)
end

local function findModalTriggers(player)
	R.boundary.inspect = true
	local vis = UI.visibleScreens(player)
	local triggers = {}
	local seen = {}
	for inst in pairs(vis) do
		if inst:IsA("GuiButton") and hasClickListener(inst) then
			local n = tostring(inst.Name or "")
			local t = tostring(rawget(inst, "_p").Text or "")
			if not isCloseButton(inst) and (matchesAny(n, MODAL_KEYWORDS) or matchesAny(t, MODAL_KEYWORDS)) then
				local sn = shortName(inst)
				if not seen[sn] then
					seen[sn] = true
					table.insert(triggers, { inst = inst, name = sn, text = t:sub(1, 24) })
				end
			end
		end
	end
	R.boundary.inspect = false
	table.sort(triggers, function(a, b) return a.name < b.name end)
	return triggers
end

local function findNewlyVisible(beforeSet, afterSet)
	local newly = {}
	for inst in pairs(afterSet) do
		if not beforeSet[inst] then table.insert(newly, inst) end
	end
	return newly
end

function M.run(player, VW, VH, opts)
	opts = opts or {}
	local inset = opts.inset or UI.TOP_BAR_INSET
	local touch = opts.touch == true
	local maxModals = opts.maxModals or 14
	local maxTabsPerModal = opts.maxTabsPerModal or 12
	local tabPasses = opts.tabPasses or 2

	local startDesc, startVpf = countPlayerGui(player)
	local startConns = R.activeConnections()
	local startErrs = #R.errors

	local triggers = findModalTriggers(player)
	local res = {
		viewport = opts.viewport or (tostring(VW) .. "x" .. tostring(VH)),
		w = VW,
		h = VH,
		modals_discovered = #triggers,
		modals_opened = 0,
		tabs_cycled = 0,
		viewport_frames_before = startVpf,
		viewport_frames_peak = startVpf,
		viewport_frames_after = startVpf,
		viewport_frame_leak = 0,
		gui_descendants_before = startDesc,
		gui_descendants_after = startDesc,
		connections_before = startConns,
		connections_after = startConns,
		connection_delta = 0,
		modal_overlaps = {},
		modal_overflows = {},
		errors = {},
		details = {},
	}

	local walked = 0
	for _, trig in ipairs(triggers) do
		if walked >= maxModals then break end
		if not rawget(trig.inst, "_destroyed") then
			R.boundary.inspect = true
			local visBefore = UI.visibleScreens(player)
			local stillVisible = visBefore[trig.inst] == true
			R.boundary.inspect = false

			if stillVisible then
				walked += 1
				local dBefore, vpfBefore = countPlayerGui(player)
				local cBefore = R.activeConnections()
				local eBefore = #R.errors

				clickButton(player, trig.inst)
				P.run(0.35)

				R.boundary.inspect = true
				local visAfterOpen = UI.visibleScreens(player)
				local newly = findNewlyVisible(visBefore, visAfterOpen)
				local elsOpen = UI.dump(player, VW, VH, inset)
				local issuesOpen = UI.analyze(elsOpen, VW, VH, touch, inset)
				R.boundary.inspect = false

				local dOpen, vpfOpen = countPlayerGui(player)
				if vpfOpen > res.viewport_frames_peak then res.viewport_frames_peak = vpfOpen end

				local opened = #newly > 0
				local modalTabsCycled = 0
				local tabNames = {}

				if opened then
					res.modals_opened += 1
					-- Record any overlaps / overflows while modal is open
					for _, ov in ipairs(issuesOpen.overlap or {}) do
						local copy = table.clone(ov)
						copy.modal = trig.name
						table.insert(res.modal_overlaps, copy)
					end
					for _, of in ipairs(issuesOpen.overflow or {}) do
						local copy = table.clone(of)
						copy.modal = trig.name
						table.insert(res.modal_overflows, copy)
					end

					-- Discover tab buttons inside newly-visible UI
					local tabs = {}
					local closeBtns = {}
					R.boundary.inspect = true
					for _, inst in ipairs(newly) do
						if inst:IsA("GuiButton") and hasClickListener(inst) then
							if isCloseButton(inst) then
								table.insert(closeBtns, inst)
							elseif not isSkipTab(inst) then
								local n = tostring(inst.Name or ""):lower()
								local t = tostring(rawget(inst, "_p").Text or "")
								-- Prefer buttons named *Tab* or short text labels (tabs)
								local looksTab = n:find("tab") or n:find("cat") or n:find("page") or (#t > 0 and #t <= 22)
								if looksTab then
									table.insert(tabs, { inst = inst, name = shortName(inst), text = t:sub(1, 22) })
								end
							end
						end
					end
					R.boundary.inspect = false

					table.sort(tabs, function(a, b) return a.name < b.name end)
					if #tabs > maxTabsPerModal then
						local trimmed = {}
						for i = 1, maxTabsPerModal do trimmed[i] = tabs[i] end
						tabs = trimmed
					end

					-- Cycle tabs across tabPasses passes
					for pass = 1, tabPasses do
						for _, tb in ipairs(tabs) do
							if not rawget(tb.inst, "_destroyed") then
								clickButton(player, tb.inst)
								P.run(0.15)
								modalTabsCycled += 1
								res.tabs_cycled += 1
								if pass == 1 then table.insert(tabNames, tb.text ~= "" and tb.text or tb.inst.Name) end
								local _, vpfNow = countPlayerGui(player)
								if vpfNow > res.viewport_frames_peak then res.viewport_frames_peak = vpfNow end
							end
						end
					end

					-- Close any sub-modals opened during tab cycling + the modal itself
					R.boundary.inspect = true
					local visBeforeClose = UI.visibleScreens(player)
					local extraCloses = {}
					for inst in pairs(visBeforeClose) do
						if not visBefore[inst] and inst:IsA("GuiButton") and hasClickListener(inst) and isCloseButton(inst) then
							table.insert(extraCloses, inst)
						end
					end
					R.boundary.inspect = false
					local closed = false
					for _, cb in ipairs(extraCloses) do
						if not rawget(cb, "_destroyed") then
							clickButton(player, cb)
							P.run(0.25)
							closed = true
						end
					end
					if not closed then
						for _, cb in ipairs(closeBtns) do
							if not rawget(cb, "_destroyed") then
								clickButton(player, cb)
								P.run(0.35)
								closed = true
								break
							end
						end
					end
					if not closed and not rawget(trig.inst, "_destroyed") then
						clickButton(player, trig.inst)
						P.run(0.35)
					end
				end

				local dAfter, vpfAfter = countPlayerGui(player)
				local cAfter = R.activeConnections()
				local eAfter = #R.errors

				table.insert(res.details, {
					trigger = trig.name,
					text = trig.text,
					opened = opened,
					newly_visible = #newly,
					tabs_cycled = modalTabsCycled,
					tab_names = tabNames,
					vpf_before = vpfBefore,
					vpf_open = vpfOpen,
					vpf_after = vpfAfter,
					vpf_delta = vpfAfter - vpfBefore,
					desc_delta = dAfter - dBefore,
					conn_delta = cAfter - cBefore,
					errors = eAfter - eBefore,
					overlaps_while_open = #(issuesOpen.overlap or {}),
					overflows_while_open = #(issuesOpen.overflow or {}),
				})
			end
		end
	end

	local endDesc, endVpf = countPlayerGui(player)
	local endConns = R.activeConnections()
	res.viewport_frames_after = endVpf
	res.viewport_frame_leak = math.max(0, endVpf - startVpf)
	res.gui_descendants_after = endDesc
	res.connections_after = endConns
	res.connection_delta = endConns - startConns

	for i = startErrs + 1, #R.errors do
		local e = R.errors[i]
		local loc, line = C.errLoc(e)
		table.insert(res.errors, { ctx = e.ctx, msg = tostring(e.msg):sub(1, 240), file = loc, line = line })
	end

	return res
end

return M
