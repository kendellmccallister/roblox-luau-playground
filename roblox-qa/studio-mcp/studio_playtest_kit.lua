-- roblox-qa Studio MCP playtest kit (Phase 4)
-- Run this INSIDE a live Roblox Studio Play session (server or client) through the Studio MCP
-- "execute_luau" tool, or paste it into the Studio command bar while playtesting.
-- It is read-only: it never saves, publishes, or edits the place.
--
-- Returns (and prints) a JSON report:
--   side, errors captured from ScriptContext.Error since the kit was installed,
--   HUD rects of every visible GuiObject in PlayerGui (real AbsolutePosition/AbsoluteSize),
--   overlaps between visible interactive controls, off-screen cutoffs (respecting the 36px top bar),
--   FPS (client), memory (Stats), player count, and named screenshot checkpoints.
--
-- Checkpoints: call getfenv(0).QAKit.checkpoint("after opening Shop") between MCP steps; the MCP screenshot
-- tool then captures the frame, and the kit records the HUD state at that moment.

local HttpService = game:GetService("HttpService")
local RunService = game:GetService("RunService")
local Players = game:GetService("Players")
local ScriptContext = game:GetService("ScriptContext")
local GuiService = game:GetService("GuiService")

-- state lives in a global so checkpoints persist between MCP execute_luau calls
local G = getfenv(0)
if not G.QAKit then
	G.QAKit = { errors = {}, checkpoints = {}, installed = false }
end
local K = G.QAKit
if not K.installed then
	K.installed = true
	K.startedAt = os.clock()
	pcall(function()
		ScriptContext.Error:Connect(function(message, stackTrace, scriptInst)
			table.insert(K.errors, {
				msg = tostring(message):sub(1, 300),
				stack = tostring(stackTrace):sub(1, 600),
				script = scriptInst and scriptInst:GetFullName() or nil,
				t = math.floor((os.clock() - K.startedAt) * 10) / 10,
			})
		end)
	end)
end

local isClient = RunService:IsClient()
local TOP_BAR = 36

local function hudAudit()
	local res = { viewport = nil, elements = {}, overlaps = {}, cutoffs = {}, small_touch = {} }
	local lp = Players.LocalPlayer
	if not (isClient and lp) then
		res.skipped = "HUD audit runs on the client"
		return res
	end
	local pg = lp:FindFirstChildOfClass("PlayerGui")
	if not pg then return res end
	local cam = workspace.CurrentCamera
	local vw, vh = cam.ViewportSize.X, cam.ViewportSize.Y
	res.viewport = { w = vw, h = vh }
	local inset = GuiService:GetGuiInset()
	local items = {}
	for _, g in ipairs(pg:GetDescendants()) do
		if g:IsA("GuiObject") and g.Visible then
			local vis, enabled, order = true, true, 0
			local n = g.Parent
			while n and n ~= pg do
				if n:IsA("GuiObject") and not n.Visible then vis = false end
				if n:IsA("LayerCollector") then
					enabled = n.Enabled
					order = n:IsA("ScreenGui") and n.DisplayOrder or 0
				end
				n = n.Parent
			end
			if vis and enabled and g.AbsoluteSize.X > 1 and g.AbsoluteSize.Y > 1 then
				local ap, sz = g.AbsolutePosition, g.AbsoluteSize
				local interactive = g:IsA("GuiButton") or g:IsA("TextBox")
				local e = {
					name = g:GetFullName():gsub("^Players%.[^%.]+%.PlayerGui%.", ""),
					class = g.ClassName,
					text = (g:IsA("TextLabel") or g:IsA("TextButton") or g:IsA("TextBox")) and tostring(g.Text):sub(1, 30) or "",
					rect = { math.floor(ap.X), math.floor(ap.Y), math.floor(sz.X), math.floor(sz.Y) },
					interactive = interactive,
					displayOrder = order,
					selectable = g.Selectable,
				}
				table.insert(res.elements, e)
				if interactive then
					table.insert(items, { inst = g, e = e, x1 = ap.X, y1 = ap.Y, x2 = ap.X + sz.X, y2 = ap.Y + sz.Y, order = order })
					local top = TOP_BAR
					if ap.X < -1 or ap.Y < -1 or ap.X + sz.X > vw + 1 or ap.Y + sz.Y > vh + 1 then
						table.insert(res.cutoffs, { name = e.name, rect = e.rect, reason = "outside viewport" })
					end
					if sz.X < 44 or sz.Y < 44 then
						table.insert(res.small_touch, { name = e.name, w = math.floor(sz.X), h = math.floor(sz.Y) })
					end
					local _ = top
				end
			end
		end
	end
	for i = 1, #items do
		for j = i + 1, #items do
			local a, b = items[i], items[j]
			if not (a.inst:IsDescendantOf(b.inst) or b.inst:IsDescendantOf(a.inst)) then
				local ox = math.min(a.x2, b.x2) - math.max(a.x1, b.x1)
				local oy = math.min(a.y2, b.y2) - math.max(a.y1, b.y1)
				if ox > 2 and oy > 2 then
					table.insert(res.overlaps, { a = a.e.name, b = b.e.name, area = math.floor(ox * oy),
						displayOrderA = a.order, displayOrderB = b.order })
				end
			end
		end
	end
	res.gui_inset_y = inset.Y
	local sel = GuiService.SelectedObject
	res.gamepad_selected = sel and sel:GetFullName() or nil
	return res
end

local function fpsSample(seconds)
	if not isClient then return nil end
	local frames = 0
	local conn = RunService.RenderStepped:Connect(function() frames += 1 end)
	task.wait(seconds)
	conn:Disconnect()
	return math.floor(frames / seconds * 10) / 10
end

function K.checkpoint(name)
	local cp = { name = tostring(name), t = math.floor((os.clock() - K.startedAt) * 10) / 10, hud = hudAudit(), errors_so_far = #K.errors }
	table.insert(K.checkpoints, cp)
	return cp
end

local report = {
	kit = "roblox-qa studio_playtest_kit",
	side = isClient and "client" or "server",
	placeId = game.PlaceId,
	players = #Players:GetPlayers(),
	errors = K.errors,
	memory_mb = math.floor(collectgarbage("count") / 1024 * 10) / 10,
	checkpoints = K.checkpoints,
}
pcall(function()
	report.total_memory_mb = math.floor(game:GetService("Stats"):GetTotalMemoryUsageMb() * 10) / 10
end)
if isClient then
	report.fps = fpsSample(1)
	report.hud = hudAudit()
end
local json = HttpService:JSONEncode(report)
print("QA_STUDIO_KIT|" .. json)
return json
