-- ===== PlayStation / Gamepad focus & navigation auditor (Phase 4) =====
-- Simulates a PlayStation controller in two modes:
--   gamepad_only  : GamepadEnabled = true,  KeyboardEnabled = false
--   gamepad_mixed : GamepadEnabled = true,  KeyboardEnabled = true (PC with a controller plugged in)
-- For each discovered modal (Shop, Menu, Leaderboard, Field Shop, AdminPanel, ...):
--   * open it (HUD button click, or the server remote that opens it, e.g. FieldShopState)
--   * GAMEPAD_NO_FOCUS      : GuiService.SelectedObject is nil / destroyed / invisible / not selectable / outside the modal
--   * cycle the modal's tabs and re-check focus after each tab
--   * press Circle (T.Enum.KeyCode.ButtonB) through ContextActionService + UserInputService.InputBegan
--   * GAMEPAD_CIRCLE_STUCK : the modal stays open, or SelectedObject keeps a stale focus inside the closed modal
--   * GAMEPAD_UNSELECTABLE_BUTTON : visible interactive buttons inside the modal with Selectable = false
local C = require("./common")
local R, P, S, W, T = C.R, C.P, C.S, C.W, C.T
local UI = require("./ui_audit")
local G = {}

local MODAL_KEYWORDS = {
	"shop", "menu", "leader", "board", "field", "admin", "owner", "inv", "bag",
	"setting", "gear", "crate", "pet", "class", "pass", "store", "index", "quest",
	"mission", "badge", "help", "map", "tactic", "pack", "skin",
	"hat", "trail", "upgrade", "craft", "build", "book", "blueprint", "catalog",
	"wardrobe", "locker", "profile", "stats",
}
-- Only action words in the button TEXT skip a tab candidate (matching names like "ClassButton"
-- or tab labels like "Hats" / "Trails & Crates" would wrongly drop real Shop tabs).
local SKIP_TAB_TEXT = {
	"buy", "purchase", "robux", "coins", "gems", "scrap", "equip", "unlock", "claim",
	"delete", "reset", "leave", "kick", "ban", "shutdown", "wipe", "confirm", "gift", "donate",
}
local CLOSE_KEYWORDS = { "close", "done", "exit", "back", "dismiss", "cancel" }

local function shortName(inst)
	return (tostring(inst:GetFullName()):gsub("^Players%.[^%.]+%.PlayerGui%.", ""))
end

local function matchesAny(str, keywords)
	local ls = tostring(str or ""):lower()
	for _, kw in ipairs(keywords) do
		if ls:find(kw, 1, true) then return true end
	end
	return false
end

local function sigHasConns(inst, names)
	local sigs = rawget(inst, "_sig")
	if not sigs then return false end
	for _, k in ipairs(names) do
		local s = sigs[k]
		if s and s.conns then
			for _, c in ipairs(s.conns) do if c.Connected then return true end end
		end
	end
	return false
end

local function hasClickListener(btn)
	return sigHasConns(btn, { "MouseButton1Click", "Activated", "MouseButton1Down" })
end

local function isCloseButton(btn)
	local n = tostring(btn.Name or ""):lower()
	local t = tostring(rawget(btn, "_p").Text or ""):lower():gsub("%s+", "")
	if t == "x" or t == "×" or t == "✕" or n == "x" or n == "close" or n == "closebtn" or n == "closebutton" then return true end
	return matchesAny(n, CLOSE_KEYWORDS) or matchesAny(t, CLOSE_KEYWORDS)
end

local function isSkipTab(btn)
	if isCloseButton(btn) then return true end
	local t = tostring(rawget(btn, "_p").Text or ""):lower()
	if t:find("r%$") then return true end
	if t:find("\n") then return true end -- multi-line card buttons (item + price) are not tabs
	for _, kw in ipairs(SKIP_TAB_TEXT) do
		if t:find("%f[%a]" .. kw .. "%f[%A]") then return true end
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
				local active = false
				for _, c in ipairs(s.conns) do if c.Connected then active = true; break end end
				if active then s:Fire(); clicked = true; break end
			end
		end
	end)
	return clicked
end

local function guiService(player)
	local ctx = P.clients[player]
	return ctx and ctx.services.GuiService or nil
end

local function selected(player)
	local gs = guiService(player)
	if not gs then return nil end
	return rawget(gs, "_p").SelectedObject
end

local function setSelected(player, v)
	local gs = guiService(player)
	if gs then S.asClient(player, function() gs.SelectedObject = v end) end
end

-- Fire a controller button: CAS binds first (P.press), then UserInputService.InputBegan/InputEnded on the client
-- (P.press only dispatches CAS, and most modal Circle handlers listen to UserInputService.InputBegan).
local function pressGamepad(player, keyCode)
	local ctx = P.clients[player]
	if not ctx then return end
	local uis = ctx.services.UserInputService
	local casHandled = P.press(player, keyCode, T.Enum.UserInputState.Begin)
	local sunk = false
	for _, h in ipairs(casHandled or {}) do if h:find("Sink") then sunk = true end end
	local begin = { KeyCode = keyCode, UserInputType = T.Enum.UserInputType.Gamepad1, UserInputState = T.Enum.UserInputState.Begin, Position = T.Vector3.zero, Delta = T.Vector3.zero }
	local ended = { KeyCode = keyCode, UserInputType = T.Enum.UserInputType.Gamepad1, UserInputState = T.Enum.UserInputState.End, Position = T.Vector3.zero, Delta = T.Vector3.zero }
	S.asClient(player, function()
		uis.InputBegan:Fire(begin, sunk)
	end)
	P.run(0.1)
	P.press(player, keyCode, T.Enum.UserInputState.End)
	S.asClient(player, function()
		uis.InputEnded:Fire(ended, sunk)
	end)
	P.run(0.3)
end

local function isVisible(inst, pg)
	if not inst or rawget(inst, "_destroyed") then return false end
	local n = inst
	while n and n ~= pg do
		if n:IsA("GuiObject") and rawget(n, "_p").Visible == false then return false end
		if n.ClassName == "ScreenGui" and rawget(n, "_p").Enabled == false then return false end
		n = n.Parent
	end
	return n == pg or (n == nil and inst:IsDescendantOf(game))
end

local function screenGuiOf(inst)
	local n = inst
	while n do
		if n.ClassName == "ScreenGui" then return n end
		n = n.Parent
	end
	return nil
end

local function newlyVisible(before, after)
	local out = {}
	for inst in pairs(after) do if not before[inst] then table.insert(out, inst) end end
	return out
end

-- choose the modal root: the highest newly-visible ancestor that still contains all newly visible GuiObjects
local function modalRootOf(newly)
	if #newly == 0 then return nil end
	local set = {}
	for _, i in ipairs(newly) do set[i] = true end
	-- candidates: newly visible containers (Frame etc.) ; pick the one with most descendants in 'newly'
	local best, bestCount = nil, -1
	for _, i in ipairs(newly) do
		if not i:IsA("GuiButton") or true then
			local cnt = 0
			for _, j in ipairs(newly) do if j == i or j:IsDescendantOf(i) then cnt += 1 end end
			if cnt > bestCount or (cnt == bestCount and best and i:IsDescendantOf(best) == false and false) then best, bestCount = i, cnt end
		end
	end
	return best
end

local function isScreenWideContainer(n)
	local nm = tostring(n.Name or ""):lower()
	if nm == "safearea" or nm == "safeareainset" or nm == "safe" or nm == "root" or nm == "hud" or nm == "container" then return true end
	-- (no size test: a panel sized UDim2.fromScale(1, 1) fills its parent, not the screen)
	return false
end

-- lift a root to the top-level container directly under its ScreenGui (the whole window/panel),
-- but never up to SafeArea / full-screen layout containers that also hold the lobby HUD.
local function topContainer(inst)
	if not inst then return nil end
	local n = inst
	while n.Parent and n.Parent.ClassName ~= "ScreenGui" and n.Parent.ClassName ~= "PlayerGui" do
		if isScreenWideContainer(n.Parent) then break end
		n = n.Parent
		if n.ClassName == "ScreenGui" then break end
	end
	if isScreenWideContainer(n) then return inst end
	return n
end

local function describeSel(sel, pg)
	if sel == nil then return "nil" end
	if type(sel) ~= "table" and typeof(sel) ~= "Instance" then return tostring(sel) end
	local ok, nm = pcall(shortName, sel)
	return ok and nm or "?"
end

local function focusStatus(player, pg, root, newlySet)
	local sel = selected(player)
	if sel == nil then return false, "nil", nil end
	if rawget(sel, "_destroyed") then return false, "destroyed", sel end
	if not sel:IsDescendantOf(pg) then return false, "outside PlayerGui: " .. describeSel(sel, pg), sel end
	if not isVisible(sel, pg) then return false, "invisible: " .. describeSel(sel, pg), sel end
	if rawget(sel, "_p").Selectable == false then return false, "Selectable=false: " .. describeSel(sel, pg), sel end
	if not sel:IsA("GuiObject") then return false, "not a GuiObject", sel end
	if root then
		local inside = sel == root or sel:IsDescendantOf(root)
		if not inside and newlySet then inside = newlySet[sel] == true end
		-- also accept same ScreenGui as the modal root (selection on a sibling close button etc.)
		if not inside and screenGuiOf(sel) ~= nil and screenGuiOf(sel) == screenGuiOf(root) then
			local sg = screenGuiOf(root)
			inside = sg ~= nil and sg.Name ~= "GameUI" -- same window ScreenGui
		end
		if not inside then return false, "outside modal: " .. describeSel(sel, pg), sel end
	end
	return true, describeSel(sel, pg), sel
end

local function findTriggers(player)
	R.boundary.inspect = true
	local vis = UI.visibleScreens(player)
	local triggers, seen = {}, {}
	for inst in pairs(vis) do
		if inst:IsA("GuiButton") and hasClickListener(inst) then
			local n = tostring(inst.Name or "")
			local t = tostring(rawget(inst, "_p").Text or "")
			if not isCloseButton(inst) and (matchesAny(n, MODAL_KEYWORDS) or matchesAny(t, MODAL_KEYWORDS)) then
				local sn = shortName(inst)
				local key = sn .. "|" .. t; if not seen[key] then seen[key] = true; table.insert(triggers, { kind = "button", inst = inst, name = sn .. "[" .. t:sub(1, 18) .. "]", text = t:sub(1, 24) }) end
			end
		end
	end
	R.boundary.inspect = false
	table.sort(triggers, function(a, b) return a.name < b.name end)
	return triggers
end

-- panels opened by a server -> client remote ({ Open = true }), e.g. the Field Shop
local function findRemotePanels(player)
	R.boundary.inspect = true
	local pg = player:FindFirstChild("PlayerGui")
	local out = {}
	if pg then
		for _, d in ipairs(pg:GetDescendants()) do
			if d:IsA("GuiObject") and rawget(d, "_p").Visible == false and tostring(d.Name):match("Panel$") then
				local base = tostring(d.Name):gsub("Panel$", "")
				if #base >= 3 then
					for _, r in ipairs(C.allRemotes()) do
						if r.ClassName == "RemoteEvent" and tostring(r.Name):lower() == (base .. "state"):lower() then
							table.insert(out, { kind = "remote", inst = d, remote = r, name = shortName(d), text = base })
							break
						end
					end
				end
			end
		end
	end
	R.boundary.inspect = false
	return out
end

local function runMode(modeName, mixed, ownerId, ownerName, vw, vh)
	local res = { mode = modeName, gamepad_enabled = true, keyboard_enabled = mixed, modals = {}, findings = {}, errors = {} }
	local startErrs = #R.errors
	local p = S.join(ownerName or "Owner", ownerId or 1, { input = "Gamepad", vw = vw, vh = vh })
	P.run(4)
	local ctx = P.clients[p]
	if ctx then
		local uis = ctx.services.UserInputService
		R.internalWrite = true
		rawget(uis, "_p").GamepadEnabled = true
		rawget(uis, "_p").KeyboardEnabled = mixed
		rawget(uis, "_p").MouseEnabled = mixed
		R.internalWrite = false
		P.setInputKind(p, "Gamepad")
		R.internalWrite = true
		rawget(uis, "_p").KeyboardEnabled = mixed
		R.internalWrite = false
	end
	P.run(1)
	R.boundary.inspect = true
	local pg = p:FindFirstChild("PlayerGui")
	R.boundary.inspect = false
	if not pg then
		table.insert(res.errors, { msg = "no PlayerGui" })
		P.removePlayer(p); P.run(0.3)
		return res
	end

	local triggers = findTriggers(p)
	for _, rp in ipairs(findRemotePanels(p)) do table.insert(triggers, rp) end
	res.modals_discovered = #triggers

	local function finding(id, modal, msg)
		table.insert(res.findings, { id = id, mode = modeName, modal = modal, message = msg })
	end

	local auditTrigger
	auditTrigger = function(trig, depth, drawerBaseline)
		R.boundary.inspect = true
		local visBefore = UI.visibleScreens(p)
		R.boundary.inspect = false
		local reachable = true
		if trig.kind == "button" then
			reachable = visBefore[trig.inst] == true and not rawget(trig.inst, "_destroyed")
		else
			reachable = rawget(trig.inst, "_p").Visible == false
		end
		if reachable then
			local m = { trigger = trig.name, text = trig.text, open_via = trig.kind, tabs = {}, unselectable_buttons = {} }
			setSelected(p, nil)
			if trig.kind == "button" then
				clickButton(p, trig.inst)
			else
				R.SERVER_FIRE(function() trig.remote:FireClient(p, { Open = true }) end)
			end
			P.run(0.6)
			R.boundary.inspect = true
			local visOpen = UI.visibleScreens(p)
			R.boundary.inspect = false
			local newly = newlyVisible(visBefore, visOpen)
			-- opened from a menu drawer: HUD elements that were visible before the drawer opened
			-- and were merely hidden by the drawer (then re-shown when a window opens) are not
			-- part of this modal, so drop them from the newly-visible set.
			if drawerBaseline then
				local kept = {}
				for _, n in ipairs(newly) do if not drawerBaseline[n] then table.insert(kept, n) end end
				m.drawer_restored_hud = #newly - #kept
				newly = kept
			end
			if trig.kind == "remote" and isVisible(trig.inst, pg) then
				local seen = {}
				for _, n in ipairs(newly) do seen[n] = true end
				if not seen[trig.inst] then table.insert(newly, trig.inst) end
				for _, d in ipairs(trig.inst:GetDescendants()) do if isVisible(d, pg) and not seen[d] then table.insert(newly, d) end end
			end
			m.newly_visible = #newly
			m.opened = #newly > 0
			if m.opened then
				local newlySet = {}
				for _, n in ipairs(newly) do newlySet[n] = true end
				local root = (trig.kind == "remote") and trig.inst or topContainer(modalRootOf(newly))
				m.modal_root = root and shortName(root) or nil
		-- launcher drawers (e.g. the MENU side panel holding Menu / Shop / Leaderboard buttons):
		-- audit each window it opens instead of treating the drawer itself as a modal
		if m ~= nil and m.opened and depth < 2 and trig.kind == "button" then
			local launchers = {}
			R.boundary.inspect = true
			local visNow = UI.visibleScreens(p)
			for inst in pairs(visNow) do
				if newlySet[inst] and inst:IsA("GuiButton") and hasClickListener(inst) and not isCloseButton(inst) then
					local t = tostring(rawget(inst, "_p").Text or ""):lower():gsub("^%s+", ""):gsub("%s+$", "")
					if t == "menu" or t == "shop" or t == "leaderboard" or t == "settings" or t == "inventory" then
						table.insert(launchers, { inst = inst, name = shortName(inst), text = t, order = rawget(inst, "_p").LayoutOrder or 0 })
					end
				end
			end
			R.boundary.inspect = false
			if #launchers >= 2 then
				m.launcher = true
				table.sort(launchers, function(a, b) return a.order < b.order end)
				for _, lb in ipairs(launchers) do
					-- make sure the drawer is open and the launcher button reachable
					R.boundary.inspect = true
					local lbVis = isVisible(lb.inst, pg)
					R.boundary.inspect = false
					if not lbVis and not rawget(trig.inst, "_destroyed") then clickButton(p, trig.inst); P.run(0.4) end
					if not rawget(lb.inst, "_destroyed") then
						auditTrigger({ kind = "button", inst = lb.inst, name = trig.name .. " > " .. lb.inst.Name .. "[" .. lb.text .. "]", text = lb.text }, depth + 1, visBefore)
					end
				end
				-- close the drawer again
				if not rawget(trig.inst, "_destroyed") then
					R.boundary.inspect = true
					local stillOpen = false
					for _, lb in ipairs(launchers) do if isVisible(lb.inst, pg) then stillOpen = true end end
					R.boundary.inspect = false
					if stillOpen then clickButton(p, trig.inst); P.run(0.3) end
				end
			end
		end
				if not m.launcher then
				-- focus on open
				local ok, why = focusStatus(p, pg, root, newlySet)
				m.focus_on_open = ok
				m.focus_on_open_detail = why
				if not ok then finding("GAMEPAD_NO_FOCUS", trig.name, ("[%s] %s opened but GuiService.SelectedObject is %s"):format(modeName, trig.name, why)) end

				-- unselectable interactive buttons inside the modal
				local unsel = {}
				R.boundary.inspect = true
				for _, n in ipairs(newly) do
					if n:IsA("GuiButton") and isVisible(n, pg) and rawget(n, "_p").Selectable == false and rawget(n, "_p").Active ~= false then
						table.insert(unsel, shortName(n))
					end
				end
				R.boundary.inspect = false
				m.unselectable_buttons = unsel
				if #unsel > 0 then
					finding("GAMEPAD_UNSELECTABLE_BUTTON", trig.name, ("[%s] %s: %d visible button(s) have Selectable=false (controller can't reach them): %s"):format(modeName, trig.name, #unsel, table.concat(unsel, ", "):sub(1, 200)))
				end

				-- tabs
				local tabs = {}
				for _, n in ipairs(newly) do
					if n:IsA("GuiButton") and hasClickListener(n) and not isSkipTab(n) then
						local nm = tostring(n.Name or ""):lower()
						local t = tostring(rawget(n, "_p").Text or "")
						if nm:find("tab") or nm:find("cat") or nm:find("page") or (#t > 0 and #t <= 22) then
							table.insert(tabs, { inst = n, name = shortName(n), text = t:sub(1, 22) })
						end
					end
				end
				table.sort(tabs, function(a, b) return a.name < b.name end)
				local tabFocusLost = 0
				-- tabs are often destroyed + rebuilt on every renderTab(); re-find by name + text when the instance is gone
				local function resolveTab(tb)
					if not rawget(tb.inst, "_destroyed") and isVisible(tb.inst, pg) then return tb.inst end
					R.boundary.inspect = true
					local found = nil
					for _, d in ipairs(pg:GetDescendants()) do
						if d:IsA("GuiButton") and shortName(d) == tb.name and tostring(rawget(d, "_p").Text or ""):sub(1, 22) == tb.text and isVisible(d, pg) then found = d; break end
					end
					R.boundary.inspect = false
					return found
				end
				for i, tb in ipairs(tabs) do
					if i > 12 then break end
					local live = resolveTab(tb)
					if live then
						tb.inst = live
						clickButton(p, tb.inst)
						P.run(0.25)
						P.run(0.2) -- let deferred focus / close handlers run
						R.boundary.inspect = true
						local rootStillOpen = root ~= nil and isVisible(root, pg)
						R.boundary.inspect = false
						local tok, twhy = focusStatus(p, pg, root, nil)
						if not rootStillOpen then tok, twhy = true, "modal closed by this button (action, not a tab)" end
						table.insert(m.tabs, { name = tb.text ~= "" and tb.text or tb.inst.Name, focus_ok = tok, selected = twhy, closed_modal = not rootStillOpen })
						if not tok then tabFocusLost += 1 end
						if not rootStillOpen then
							-- reopen the modal so the remaining tabs and Circle can be checked
							if trig.kind == "button" and not rawget(trig.inst, "_destroyed") then clickButton(p, trig.inst)
							elseif trig.kind == "remote" then R.SERVER_FIRE(function() trig.remote:FireClient(p, { Open = true }) end) end
							P.run(0.5)
						end
					end
				end
				m.tabs_cycled = #m.tabs
				m.tab_focus_lost = tabFocusLost
				if tabFocusLost > 0 and ok then
					local names = {}
					for _, t in ipairs(m.tabs) do if not t.focus_ok then table.insert(names, t.name .. " (" .. t.selected .. ")") end end
					finding("GAMEPAD_FOCUS_LOST_ON_TAB", trig.name, ("[%s] %s: controller focus lost/invalid after switching %d tab(s): %s"):format(modeName, trig.name, tabFocusLost, table.concat(names, ", "):sub(1, 220)))
				end

				-- Circle (ButtonB)
				local selBeforeCircle = selected(p)
				pressGamepad(p, T.Enum.KeyCode.ButtonB)
				P.run(0.3)
				R.boundary.inspect = true
				local visAfter = UI.visibleScreens(p)
				R.boundary.inspect = false
				local still = 0
				for _, n in ipairs(newly) do
					if not rawget(n, "_destroyed") and visAfter[n] then still += 1 end
				end
				if trig.kind == "remote" and isVisible(trig.inst, pg) then still = math.max(still, 1) end
				local closed = still == 0
				-- toggle fallback check: if still open, maybe the trigger toggles; record only
				m.circle_closed = closed
				m.still_visible_after_circle = still
				local selAfter = selected(p)
				m.selected_after_circle = describeSel(selAfter, pg)
				local stale = false
				if selAfter ~= nil and not rawget(selAfter, "_destroyed") then
					if newlySet[selAfter] or (root and (selAfter == root or selAfter:IsDescendantOf(root))) then stale = true end
					if not isVisible(selAfter, pg) then stale = true end
				elseif selAfter ~= nil and rawget(selAfter, "_destroyed") then
					stale = true
				end
				m.stale_focus_after_circle = stale
				if not closed then
					finding("GAMEPAD_CIRCLE_STUCK", trig.name, ("[%s] %s stayed open after Circle (ButtonB): %d of %d modal elements still visible"):format(modeName, trig.name, still, #newly))
				elseif stale then
					finding("GAMEPAD_CIRCLE_STUCK", trig.name, ("[%s] %s closed on Circle (ButtonB) but left stale GuiService.SelectedObject = %s"):format(modeName, trig.name, m.selected_after_circle))
				end

				-- clean up if still open: close button, trigger toggle, remote Closed
				if not closed then
					R.boundary.inspect = true
					local closes = {}
					for inst in pairs(visAfter) do
						if not visBefore[inst] and inst:IsA("GuiButton") and hasClickListener(inst) and isCloseButton(inst) then table.insert(closes, inst) end
					end
					R.boundary.inspect = false
					for _, cb in ipairs(closes) do clickButton(p, cb); P.run(0.25) end
					if trig.kind == "button" and not rawget(trig.inst, "_destroyed") then
						R.boundary.inspect = true
						local v2 = UI.visibleScreens(p)
						R.boundary.inspect = false
						local any = false
						for _, n in ipairs(newly) do if v2[n] then any = true end end
						if any then clickButton(p, trig.inst); P.run(0.3) end
					elseif trig.kind == "remote" then
						R.SERVER_FIRE(function() trig.remote:FireClient(p, { Closed = true }) end)
						P.run(0.3)
					end
				end
				setSelected(p, nil)
			end
				end -- not a launcher drawer
			if not m.launcher then table.insert(res.modals, m) end

		end

	end

	for _, trig in ipairs(triggers) do
		auditTrigger(trig, 0)
	end
	for i = startErrs + 1, #R.errors do
		local e = R.errors[i]
		local loc, line = C.errLoc(e)
		table.insert(res.errors, { ctx = e.ctx, msg = tostring(e.msg):sub(1, 240), file = loc, line = line })
	end
	P.removePlayer(p)
	P.run(0.4)
	return res
end

function G.run(ownerId, ownerName, opts)
	opts = opts or {}
	local vw, vh = opts.vw or 1920, opts.vh or 1080
	local out = { modes = {}, findings = {}, summary = {} }
	local a = runMode("gamepad_only", false, ownerId, ownerName, vw, vh)
	local b = runMode("gamepad_mixed", true, ownerId, ownerName, vw, vh)
	out.modes = { a, b }
	local opened, circleOk, focusOk, unsel, tabs = 0, 0, 0, 0, 0
	for _, md in ipairs(out.modes) do
		for _, f in ipairs(md.findings) do table.insert(out.findings, f) end
		for _, m in ipairs(md.modals) do
			if m.opened then
				opened += 1
				if m.circle_closed and not m.stale_focus_after_circle then circleOk += 1 end
				if m.focus_on_open then focusOk += 1 end
				unsel += #(m.unselectable_buttons or {})
				tabs += m.tabs_cycled or 0
			end
		end
	end
	out.summary = { modal_opens = opened, focus_ok = focusOk, circle_close_ok = circleOk, tabs_cycled = tabs, unselectable_buttons = unsel, findings = #out.findings,
		errors = #a.errors + #b.errors }
	return out
end

return G
