-- ===== Players, characters, humanoids, seats, physics-lite, clients =====
local R = require("./runtime")
local W = require("./world")
local T = R.T
local Vector3, CFrame, Color3, Enum, typeof = T.Vector3, T.CFrame, T.Color3, T.Enum, T.typeof
local new = R.new
local P = {}
local Players = W.SERVICES.Players
local workspace = R.workspace
local rng = T.Random.new(4242)

---------------------------------------------------------------- Humanoid
R.ctors.Humanoid = function(h) rawset(h, "_died", false) end
R.setHooks.Humanoid = function(h, k, v)
	local p = rawget(h, "_p")
	if k == "Health" then
		if type(v) ~= "number" or v ~= v then v = 0 end
		local mx = p.MaxHealth or 100
		v = math.clamp(v, 0, mx)
		local old = p.Health or 100
		p.Health = v
		if old ~= v then h.HealthChanged:Fire(v) end
		if v <= 0 and not rawget(h, "_died") and h.Parent then
			rawset(h, "_died", true)
			P.onHumanoidDied(h)
		end
		return true
	end
	if k == "MaxHealth" then p.MaxHealth = v; if (p.Health or 100) > v then p.Health = v end; return true end
	if k == "Sit" then
		p.Sit = v
		if not v and p.SeatPart then P.unseat(h) end
		return true
	end
	if k == "Jump" then p.Jump = v; if v and p.SeatPart then P.unseat(h) end; return true end
	return false
end
R.getHooks.Humanoid = function(h, k)
	if k == "MoveTo" then return true, function(s, pos, part) local tbk = debug.traceback("", 2); if P.moveHook then P.moveHook(s, pos, tbk) end; local lns = {}; for ln in tbk:gmatch("BuddyService:(%d+)") do if #lns < 2 then lns[#lns + 1] = ln end end; rawget(s, "_p")._moveLn = table.concat(lns, ">"); rawget(s, "_p")._moveTarget = pos; rawget(s, "_p")._moveStart = R.clock end end
	if k == "Move" then return true, function(s, dir) rawget(s, "_p")._moveDir = dir end end
	if k == "TakeDamage" then return true, function(s, amt)
		local ch = s.Parent
		if ch and ch:FindFirstChildOfClass("ForceField") then return end
		s.Health = (rawget(s, "_p").Health or 100) - amt
	end end
	if k == "ChangeState" or k == "SetStateEnabled" then return true, function() end end
	if k == "GetState" then return true, function(s) return (rawget(s, "_p").Health or 100) <= 0 and Enum.HumanoidStateType.Dead or Enum.HumanoidStateType.Running end end
	if k == "UnequipTools" or k == "EquipTool" or k == "AddAccessory" or k == "RemoveAccessories" or k == "ApplyDescription" then return true, function() end end
	if k == "GetAppliedDescription" then return true, function() return new("HumanoidDescription") end end
	if k == "LoadAnimation" then return true, function() return { Play = function() end, Stop = function() end } end end
	if k == "RootPart" then local m = h.Parent; return true, m and m:FindFirstChild("HumanoidRootPart") end
	if k == "MoveDirection" then return true, Vector3.zero end
	if k == "FloorMaterial" then return true, Enum.Material.Plastic end
	return false
end
-- Seats
local function seatSit(seat, hum)
	local sp = rawget(seat, "_p")
	if sp.Disabled then return end
	if sp.Occupant then return end
	local ch = hum.Parent
	local root = ch and ch:FindFirstChild("HumanoidRootPart")
	if not root then return end
	local hp = rawget(hum, "_p")
	if hp.SeatPart then P.unseat(hum) end
	R.setPartCFrame(root, sp.CFrame * CFrame.new(0, (sp.Size and sp.Size.Y / 2 or 0.5) + 1.5, 0))
	local w = new("Weld"); w.Name = "SeatWeld"; w.Part0 = seat; w.Part1 = root; w.Parent = seat
	R.internalWrite = true
	seat.Occupant = hum
	R.internalWrite = false
	hp.SeatPart = seat; hp.Sit = true
	if rawget(seat, "_psig") and rawget(seat, "_psig").Occupant then end
	seat:GetPropertyChangedSignal("Occupant"):Fire()
	hum.Seated:Fire(true, seat)
end
for _, cls in ipairs({ "VehicleSeat", "Seat" }) do
	R.getHooks[cls] = function(s, k) if k == "Sit" then return true, function(seat, hum) seatSit(seat, hum) end end; return false end
	R.setHooks[cls] = function(s, k, v)
		if k == "Occupant" and not R.internalWrite then error("Occupant is read only", 3) end
		return false
	end
end
function P.unseat(hum)
	local hp = rawget(hum, "_p")
	local seat = hp.SeatPart
	if not seat then return end
	for _, j in ipairs(seat:GetChildren()) do if j.Name == "SeatWeld" then j:Destroy() end end
	hp.SeatPart = nil; hp.Sit = false
	R.internalWrite = true
	if seat.Occupant == hum then seat.Occupant = nil end
	R.internalWrite = false
	seat:GetPropertyChangedSignal("Occupant"):Fire()
	hum.Seated:Fire(false, nil)
end
R.onDestroy = function(inst)
	if inst.ClassName == "Weld" and inst.Name == "SeatWeld" then
		local part1 = rawget(inst, "_p").Part1
		local seat = rawget(inst, "_p").Part0
		if seat and part1 and part1.Parent then
			local hum = part1.Parent:FindFirstChildOfClass("Humanoid")
			if hum and rawget(hum, "_p").SeatPart == seat then
				rawget(hum, "_p").SeatPart = nil; rawget(hum, "_p").Sit = false
				R.internalWrite = true; seat.Occupant = nil; R.internalWrite = false
				seat:GetPropertyChangedSignal("Occupant"):Fire()
			end
		end
	end
	if inst.ClassName == "Humanoid" then
		local seat = rawget(inst, "_p").SeatPart
		if seat then P.unseat(inst) end
	end
end

---------------------------------------------------------------- characters
local function part(parent, name, size, cf, color)
	local p = new("Part"); p.Name = name; p.Size = size; p.CFrame = cf; p.Color = color or Color3.fromRGB(200, 200, 200)
	p.Anchored = false; p.Parent = parent
	return p
end
local function weld(a, b) local w = new("WeldConstraint"); w.Part0 = a; w.Part1 = b; w.Parent = b; return w end
function P.buildCharacter(player, cf)
	local m = new("Model"); m.Name = player.Name
	local root = part(m, "HumanoidRootPart", Vector3.new(2, 2, 1), cf); root.Transparency = 1
	m.PrimaryPart = root
	local function limb(name, size, off) local l = part(m, name, size, cf * off); weld(root, l); return l end
	limb("LowerTorso", Vector3.new(2, 0.4, 1), CFrame.new(0, -0.6, 0))
	limb("UpperTorso", Vector3.new(2, 1.6, 1), CFrame.new(0, 0.4, 0))
	local head = limb("Head", Vector3.new(1.2, 1.2, 1.2), CFrame.new(0, 1.8, 0))
	local face = new("Decal"); face.Name = "face"; face.Parent = head
	limb("LeftUpperArm", Vector3.new(1, 1.2, 1), CFrame.new(-1.5, 0.5, 0)); limb("RightUpperArm", Vector3.new(1, 1.2, 1), CFrame.new(1.5, 0.5, 0))
	limb("LeftLowerArm", Vector3.new(1, 1, 1), CFrame.new(-1.5, -0.6, 0)); limb("RightLowerArm", Vector3.new(1, 1, 1), CFrame.new(1.5, -0.6, 0))
	limb("LeftUpperLeg", Vector3.new(1, 1.2, 1), CFrame.new(-0.5, -1.4, 0)); limb("RightUpperLeg", Vector3.new(1, 1.2, 1), CFrame.new(0.5, -1.4, 0))
	limb("LeftLowerLeg", Vector3.new(1, 0.8, 1), CFrame.new(-0.5, -2.4, 0)); limb("RightLowerLeg", Vector3.new(1, 0.8, 1), CFrame.new(0.5, -2.4, 0))
	local hat = new("Accessory"); hat.Name = "AvatarHat"; hat.Parent = m
	local shirt = new("Shirt"); shirt.Parent = m
	local bc = new("BodyColors"); bc.Parent = m
	local hum = new("Humanoid"); hum.Parent = m
	rawget(hum, "_p").HipHeight = 2
	return m
end
-- spawn selection: real Roblox rules (enabled spawns; Neutral spawns accept anyone; team spawns need matching TeamColor; random pick)
P.spawnLog = {}
function P.pickSpawn(player)
	local pp = rawget(player, "_p")
	local rl = pp.RespawnLocation
	if rl and rl.Parent and rl.Enabled ~= false and (rl.Neutral or (not pp.Neutral and pp.Team and rl.TeamColor == pp.Team.TeamColor)) then return rl, "RespawnLocation" end
	local cands = {}
	for _, d in ipairs(workspace:GetDescendants()) do
		if d.ClassName == "SpawnLocation" and d.Enabled ~= false then
			local ok = d.Neutral == true
			if not ok and not pp.Neutral and pp.Team and d.TeamColor == pp.Team.TeamColor then ok = true end
			if ok then table.insert(cands, d) end
		end
	end
	if #cands == 0 then return nil, "none" end
	return cands[rng:NextInteger(1, #cands)], ("random of %d"):format(#cands)
end
function P.loadCharacter(player)
	local pp = rawget(player, "_p")
	local old = pp.Character
	if old then
		Players.CharacterRemoving:Fire(old)
		player.CharacterRemoving:Fire(old)
		old:Destroy()
	end
	local spawnLoc, why = P.pickSpawn(player)
	local cf
	if spawnLoc then
		local s = spawnLoc.Size
		cf = spawnLoc.CFrame * CFrame.new(rng:NextNumber(-s.X / 2 + 1, s.X / 2 - 1), s.Y / 2 + 3, rng:NextNumber(-s.Z / 2 + 1, s.Z / 2 - 1))
		cf = CFrame.new(cf.Position) * spawnLoc.CFrame.Rotation
	else
		cf = CFrame.new(0, 50, 0)
	end
	table.insert(P.spawnLog, { player = player.Name, t = R.clock, spawn = spawnLoc and spawnLoc.Name or "none", why = why, team = pp.Team and pp.Team.Name or "-", pos = cf.Position })
	print(("SPAWN|%.2f|%s|team=%s|spawn=%s|%s|pos=%.0f,%.0f,%.0f"):format(R.clock, player.Name, pp.Team and pp.Team.Name or "-", spawnLoc and spawnLoc.Name or "none", why, cf.X, cf.Y, cf.Z))
	local ch = P.buildCharacter(player, cf)
	if spawnLoc and (spawnLoc.Duration or 0) > 0 then
		local ff = new("ForceField"); ff.Visible = true; ff.Parent = ch
		R.delay(spawnLoc.Duration, function() if ff.Parent then ff:Destroy() end end)
	end
	R.internalWrite = true
	player.Character = ch
	R.internalWrite = false
	ch.Parent = workspace
	R.SERVER_FIRE(function() player.CharacterAdded:Fire(ch) end)
	R.delay(0.05, function() player.CharacterAppearanceLoaded:Fire(ch) end)
	return ch
end
function P.onHumanoidDied(h)
	h.Died:Fire()
	local ch = h.Parent
	local player = ch and Players:GetPlayerFromCharacter(ch)
	if player and Players.CharacterAutoLoads ~= false then
		local rt = Players.RespawnTime or 5
		R.delay(rt, function()
			if player.Parent == Players and rawget(player, "_p").Character == ch then P.loadCharacter(player) end
		end)
	end
end
R.SERVER_FIRE = function(fn) local prev = R.CTX; R.CTX = R.SERVER; fn(); R.CTX = prev end
R.getHooks.Player = function(pl, k)
	if k == "LoadCharacter" then return true, function(s)
		if not R.CTX.server then error("LoadCharacter can only be called by the backend server", 2) end
		R.wait(0.05)
		if s.Parent ~= Players then return end
		P.loadCharacter(s)
	end end
	if k == "Kick" then return true, function(s, msg) print(("KICK|%.2f|%s|%s"):format(R.clock, s.Name, tostring(msg))); P.removePlayer(s) end end
	if k == "HasAppearanceLoaded" then return true, function() return true end end
	if k == "GetJoinData" then return true, function() return {} end end
	if k == "IsFriendsWith" then return true, function() return false end end
	if k == "GetRankInGroup" then return true, function() return 0 end end
	if k == "IsInGroup" then return true, function() return false end end
	if k == "GetFriendsOnline" then return true, function() return {} end end
	if k == "GetMouse" then return true, function() return { Hit = CFrame.new(), Target = nil, X = 0, Y = 0, Icon = "" } end end
	if k == "TeamColor" then local t = rawget(pl, "_p").Team; return true, t and t.TeamColor or T.BrickColor.new("White") end
	return false
end
R.setHooks.Player = function(pl, k, v)
	if k == "Team" then
		local p = rawget(pl, "_p")
		p.Team = v
		if v then p.Neutral = false end
		return false -- still store + fire Changed (store again harmless)
	end
	return false
end

---------------------------------------------------------------- clients
P.clients = {}
local function makeClient(player, opts)
	local ctx = { id = "client:" .. player.Name, server = false, player = player, services = {}, modules = {} }
	local rs = new("RunService"); rawset(rs, "_isServer", false); ctx.services.RunService = rs
	local uis = new("UserInputService"); ctx.services.UserInputService = uis
	local cas = new("ContextActionService"); ctx.services.ContextActionService = cas
	local gs = new("GuiService"); ctx.services.GuiService = gs; rawset(gs, "_ctx", ctx)
	ctx.services.HapticService = new("HapticService"); ctx.services.VRService = new("VRService")
	local cam = new("Camera"); cam.Name = "Camera"
	R.internalWrite = true
	cam.ViewportSize = T.Vector2.new(opts.vw or 1920, opts.vh or 1080)
	R.internalWrite = false
	cam.CFrame = CFrame.new(0, 20, 20); cam.FieldOfView = 70
	ctx.camera = cam
	ctx.input = opts.input or "Keyboard"
	rawset(uis, "_ctx", ctx); rawset(cas, "_ctx", ctx); rawset(cam, "_ctx", ctx)
	local isTouch = ctx.input == "Touch"
	rawget(uis, "_p").TouchEnabled = isTouch
	rawget(uis, "_p").KeyboardEnabled = ctx.input == "Keyboard"
	rawget(uis, "_p").MouseEnabled = ctx.input == "Keyboard"
	rawget(uis, "_p").GamepadEnabled = ctx.input == "Gamepad"
	ctx.mouse = T.Vector2.new((opts.vw or 1920) / 2, (opts.vh or 1080) / 2)
	ctx.binds = {}
	ctx.keysDown = {}
	P.clients[player] = ctx
	rawset(player, "_ctx", ctx)
	return ctx
end
P.makeClient = makeClient
R.getHooks.GuiService = function(g, k)
	if k == "GetGuiInset" then return true, function() return T.Vector2.new(0, R.TOP_BAR_INSET or 36), T.Vector2.new(0, 0) end end
	return false
end
R.getHooks.UserInputService = function(u, k)
	local ctx = rawget(u, "_ctx")
	if not ctx then return false end
	if k == "GetMouseLocation" then return true, function() return ctx.mouse end end
	if k == "GetLastInputType" then return true, function() return ctx.input == "Gamepad" and Enum.UserInputType.Gamepad1 or (ctx.input == "Touch" and Enum.UserInputType.Touch or Enum.UserInputType.Keyboard) end end
	if k == "IsKeyDown" then return true, function(_, kc) return ctx.keysDown[kc] == true end end
	if k == "IsGamepadButtonDown" then return true, function(_, _, kc) return ctx.keysDown[kc] == true end end
	if k == "GetConnectedGamepads" then return true, function() return ctx.input == "Gamepad" and { Enum.UserInputType.Gamepad1 } or {} end end
	if k == "GetFocusedTextBox" then return true, function() return nil end end
	if k == "GetGamepadConnected" then return true, function() return ctx.input == "Gamepad" end end
	if k == "GetStringForKeyCode" then return true, function(_, kc) return kc.Name end end
	return false
end
R.getHooks.ContextActionService = function(c, k)
	local ctx = rawget(c, "_ctx")
	if k == "BindAction" or k == "BindActionAtPriority" then return true, function(_, name, fn, touch, ...)
		local args = { ... }
		local prio = 1000
		if k == "BindActionAtPriority" then prio = table.remove(args, 1) end
		if ctx then ctx.binds[name] = { fn = fn, prio = prio, inputs = args } end
	end end
	if k == "UnbindAction" then return true, function(_, name) if ctx then ctx.binds[name] = nil end end end
	if k == "UnbindAllActions" then return true, function() if ctx then ctx.binds = {} end end end
	if k == "SetTitle" or k == "SetImage" or k == "SetPosition" or k == "SetDescription" then return true, function() end end
	if k == "GetButton" then return true, function() return nil end end
	return false
end
R.getHooks.Camera = function(c, k)
	if k == "ViewportPointToRay" or k == "ScreenPointToRay" then return true, function(cam, x, y)
		local cf = rawget(cam, "_p").CFrame
		local vs = rawget(cam, "_p").ViewportSize
		local fov = math.rad(rawget(cam, "_p").FieldOfView or 70)
		local th = math.tan(fov / 2)
		local nx, ny = (x / vs.X) * 2 - 1, 1 - (y / vs.Y) * 2
		local dirL = Vector3.new(nx * th * vs.X / vs.Y, ny * th, -1).Unit
		return { Origin = cf.Position, Direction = cf:VectorToWorldSpace(dirL) }
	end end
	if k == "WorldToViewportPoint" or k == "WorldToScreenPoint" then return true, function(cam, wp)
		local cf = rawget(cam, "_p").CFrame
		local vs = rawget(cam, "_p").ViewportSize
		local th = math.tan(math.rad(rawget(cam, "_p").FieldOfView or 70) / 2)
		local l = cf:PointToObjectSpace(wp)
		local depth = -l.Z
		if depth <= 0.01 then return Vector3.new(0, 0, depth), false end
		local nx = l.X / (depth * th * vs.X / vs.Y)
		local ny = l.Y / (depth * th)
		local x, y = (nx + 1) / 2 * vs.X, (1 - ny) / 2 * vs.Y
		return Vector3.new(x, y, depth), x >= 0 and y >= 0 and x <= vs.X and y <= vs.Y
	end end
	return false
end
-- press a bound key / gamepad button in a client: finds the highest-priority CAS binding for the input and calls it,
-- falling back to UserInputService.InputBegan when nothing sinks it (mirrors CAS dispatch).
function P.press(player, keyCode, state, inputType)
	local ctx = P.clients[player]
	state = state or Enum.UserInputState.Begin
	local input = { KeyCode = keyCode, UserInputType = inputType or (string.find(keyCode.Name, "Button") and Enum.UserInputType.Gamepad1) or Enum.UserInputType.Keyboard, UserInputState = state, Position = Vector3.zero, Delta = Vector3.zero }
	if state == Enum.UserInputState.Begin then ctx.keysDown[keyCode] = true else ctx.keysDown[keyCode] = nil end
	local list = {}
	for name, b in pairs(ctx.binds) do
		for _, inp in ipairs(b.inputs) do if inp == keyCode or inp == input.UserInputType and keyCode == nil then table.insert(list, { name = name, b = b }) end end
	end
	table.sort(list, function(a, b) return a.b.prio > b.b.prio end)
	local handled = {}
	local prev = R.CTX
	for _, e in ipairs(list) do
		local res
		local co = coroutine.create(function() res = e.b.fn(e.name, state, input) end)
		R.resume(co, ctx)
		R.CTX = prev
		table.insert(handled, e.name .. "=" .. tostring(res and res.Name or res))
		if res == Enum.ContextActionResult.Sink or res == nil then break end
	end
	return handled
end
-- mouse button: CAS bindings to MouseButton1 type
function P.mouse(player, state)
	local ctx = P.clients[player]
	local input = { KeyCode = Enum.KeyCode.Unknown, UserInputType = Enum.UserInputType.MouseButton1, UserInputState = state, Position = Vector3.zero }
	local prev = R.CTX
	for name, b in pairs(ctx.binds) do
		for _, inp in ipairs(b.inputs) do
			if inp == Enum.UserInputType.MouseButton1 then R.resume(coroutine.create(b.fn), ctx, name, state, input) end
		end
	end
end
function P.setInputKind(player, kind)
	local ctx = P.clients[player]
	ctx.input = kind
	local uis = ctx.services.UserInputService
	local ty = kind == "Gamepad" and Enum.UserInputType.Gamepad1 or (kind == "Touch" and Enum.UserInputType.Touch or Enum.UserInputType.Keyboard)
	local prev = R.CTX; R.CTX = ctx
	uis.LastInputTypeChanged:Fire(ty)
	R.CTX = prev
end
-- Snapshot every instance under the player (PlayerGui / PlayerScripts / Backpack / ...) and its character.
-- Taken BEFORE PlayerRemoving/Destroy so instances detached by Destroy are still captured.
local function snapshotOwned(player, ch)
	local list = { player }
	for _, d in ipairs(player:GetDescendantsRaw()) do table.insert(list, d) end
	if ch then
		table.insert(list, ch)
		for _, d in ipairs(ch:GetDescendantsRaw()) do table.insert(list, d) end
	end
	return list
end
function P.removePlayer(player)
	local ch = rawget(player, "_p").Character
	local owned = snapshotOwned(player, ch)
	R.SERVER_FIRE(function() Players.PlayerRemoving:Fire(player) end)
	ch = rawget(player, "_p").Character or ch
	if ch then
		-- character may have been swapped by a handler; include the current one too
		table.insert(owned, ch)
		for _, d in ipairs(ch:GetDescendantsRaw()) do table.insert(owned, d) end
		ch:Destroy()
	end
	player.Parent = nil
	-- AFTER PlayerRemoving handlers finished and the player is gone: release harness-owned references
	-- to this player only (never touches other players, server scripts or shared modules).
	local ctx = P.clients[player]
	P.clients[player] = nil
	if ctx then
		ctx.modules = {}
		ctx.binds = {}
		ctx.keysDown = {}
	end
	for _, d in ipairs(player:GetDescendantsRaw()) do table.insert(owned, d) end
	if R.forgetScripts then R.forgetScripts(owned) end
end

---------------------------------------------------------------- physics-lite
local STEP = 2.2
-- parts belonging to a character (model with a Humanoid), incl. accessories/tools welded on: a character
-- must not use another character's limbs as ground/steps, otherwise two overlapping characters climb each other forever
local charCache = setmetatable({}, { __mode = "k" })
local function isCharPart(p)
	local c = charCache[p]
	if c ~= nil then return c end
	c = false
	local a = p.Parent
	while a and a ~= workspace do
		if a.ClassName == "Model" and a:FindFirstChildOfClass("Humanoid") then c = true; break end
		a = a.Parent
		end
	if not c then
		for _, q in ipairs(R.assembly(p)) do
			local m = q.Parent
			if m and m.ClassName == "Model" and m:FindFirstChildOfClass("Humanoid") then c = true; break end
		end
	end
	charCache[p] = c
	return c
end
P.isCharPart = isCharPart
local function groundAt(x, z, fromY, ignore, skipChars)
	-- highest CanCollide part top below fromY+STEP at (x,z)
	local best = nil
	for _, p in ipairs(W.worldParts()) do
		local pp = rawget(p, "_p")
		if pp.CanCollide ~= false and not ignore[p] and not (skipChars and isCharPart(p)) then
			local cf, s = pp.CFrame, pp.Size or p.Size
			local lp = cf:PointToObjectSpace(Vector3.new(x, cf.y, z))
			if math.abs(lp.X) <= s.X / 2 and math.abs(lp.Z) <= s.Z / 2 then
				-- top of the box at that point (assumes upright-ish parts)
				local top = cf.y + math.abs(cf.r[5]) * s.Y / 2 + math.abs(cf.r[4]) * s.X / 2 + math.abs(cf.r[6]) * s.Z / 2
				if top <= fromY + STEP and (not best or top > best) then best = top end
			end
		end
	end
	return best
end
P.groundAt = groundAt
P._charSet = function(m) local s = {}; for _, d in ipairs(m:GetDescendants()) do if d:IsA("BasePart") then s[d] = true end end; return s end
local function charSet(m) local s = {}; for _, d in ipairs(m:GetDescendants()) do if d:IsA("BasePart") then s[d] = true end end; return s end
local function blocked(x, z, feetY, ignore, jumping)
	local lim = feetY + (jumping and 6.5 or STEP)
	for _, p in ipairs(W.worldParts()) do
		local pp = rawget(p, "_p")
		if pp.CanCollide ~= false and not ignore[p] then
			local cf, s = pp.CFrame, pp.Size or p.Size
			local lp = cf:PointToObjectSpace(Vector3.new(x, cf.y, z))
			if math.abs(lp.X) <= s.X / 2 + 0.9 and math.abs(lp.Z) <= s.Z / 2 + 0.9 then
				local top = cf.y + math.abs(cf.r[5]) * s.Y / 2 + math.abs(cf.r[4]) * s.X / 2 + math.abs(cf.r[6]) * s.Z / 2
				local bottom = cf.y - (top - cf.y)
				if top > lim and bottom < feetY + 4.5 then return true, p end
			end
		end
	end
	return false
end
P.blocked = function(...) return blocked(...) end
P.nudges = {}
P.wedges = {}
P.NUDGE = false
function P.stepHumanoids(dt)
	for _, d in ipairs(workspace:GetDescendants()) do
		if d.ClassName == "Humanoid" then
			local hp = rawget(d, "_p")
			local m = d.Parent
			local root = m and m:FindFirstChild("HumanoidRootPart")
			if root and (hp.Health or 100) > 0 and not hp.SeatPart and not rawget(root, "_p").Anchored then
				local rcf = rawget(root, "_p").CFrame
				local pos = rcf.Position
				local ignore = charSet(m)
				-- carried crates etc. welded to the root are part of the assembly
				for _, a in ipairs(R.assembly(root)) do ignore[a] = true end
				local hh = (hp.HipHeight or 2) + rawget(root, "_p").Size.Y / 2
				local feet = pos.Y - hh
				local target = hp._moveTarget
				local moveDir = nil
				if target then
					local flat = Vector3.new(target.X - pos.X, 0, target.Z - pos.Z)
					if flat.Magnitude < 0.6 then hp._moveTarget = nil; d.MoveToFinished:Fire(true)
					elseif R.clock - (hp._moveStart or 0) > 8 then hp._moveTarget = nil; d.MoveToFinished:Fire(false)
					else moveDir = flat.Unit end
				end
				local jumping = hp.Jump == true
				local nx, nz = pos.X, pos.Z
				local face = nil
				if moveDir then
					local spd = hp.WalkSpeed or 16
					local stepLen = math.min(spd * dt, (Vector3.new(target.X - pos.X, 0, target.Z - pos.Z)).Magnitude)
					local tx, tz = pos.X + moveDir.X * stepLen, pos.Z + moveDir.Z * stepLen
					local b1, bp = blocked(tx, tz, feet, ignore, jumping)
					if not b1 then nx, nz = tx, tz
					else
						-- slide along the blocking face (Roblox's character controller projects the move onto the wall)
						local cf = rawget(bp, "_p").CFrame
						local sz = rawget(bp, "_p").Size
						local lp = cf:PointToObjectSpace(pos)
						local ex, ez = math.abs(lp.X) - sz.X / 2, math.abs(lp.Z) - sz.Z / 2
						local n
						if ex > ez then n = cf.RightVector * (lp.X >= 0 and 1 or -1) else n = cf.LookVector * (lp.Z >= 0 and -1 or 1) end
						n = Vector3.new(n.X, 0, n.Z)
						if n.Magnitude > 0.01 then
							n = n.Unit
							local md = Vector3.new(moveDir.X, 0, moveDir.Z)
							local slide = md - n * md:Dot(n)
							local moved = false
							if slide.Magnitude > 0.05 then
								local sx, sz2 = pos.X + slide.X * stepLen, pos.Z + slide.Z * stepLen
								if not blocked(sx, sz2, feet, ignore, jumping) then nx, nz = sx, sz2; moved = true end
							end
							if not moved then
								-- around convex corners (tower + fort wall): try fanned directions, keep forward progress
								local pref = hp._slideSide or 1
								for _, ang in ipairs({ 35, -35, 60, -60, 85, -85 }) do
									local a = math.rad(ang * pref)
									local dx = md.X * math.cos(a) - md.Z * math.sin(a)
									local dz = md.X * math.sin(a) + md.Z * math.cos(a)
									local sx, sz2 = pos.X + dx * stepLen * 0.8, pos.Z + dz * stepLen * 0.8
									if not blocked(sx, sz2, feet, ignore, jumping) then nx, nz = sx, sz2; hp._slideSide = (ang * pref) > 0 and 1 or -1; break end
								end
							end
						end
					end
					face = moveDir
				end
				if jumping then hp.Jump = false end
				-- wedge log (always on): a walker that wants to move but makes no progress; closed when it moves again
				if moveDir then
					if math.abs(nx - pos.X) + math.abs(nz - pos.Z) < 0.02 then
						if not hp._wedgeT0 then hp._wedgeT0 = R.clock; hp._wedgePos = pos; hp._wedgeTgt = hp._moveTarget end
					elseif hp._wedgeT0 then
						local d = R.clock - hp._wedgeT0
						if d >= 0.5 then
							P.wedges[#P.wedges + 1] = { name = m.Name, t = hp._wedgeT0, dur = d, x = hp._wedgePos.X, z = hp._wedgePos.Z, wouldNudge = d > 2 }
							local tg = hp._wedgeTgt; local tgs = tg and ("%.0f,%.0f|%.1f"):format(tg.X, tg.Z, math.sqrt((tg.X - hp._wedgePos.X) ^ 2 + (tg.Z - hp._wedgePos.Z) ^ 2)) or "none|-1"
							print(("WEDGE|%.1f|%s|%.1f|%.0f,%.0f|%s|%s|ln=%s"):format(hp._wedgeT0, m.Name, d, hp._wedgePos.X, hp._wedgePos.Z, d > 2 and "WOULD_NEED_NUDGE" or "self-recovered", tgs, tostring(hp._moveLn)))
						end
						hp._wedgeT0 = nil
					end
				end
				-- harness assist (documented): a walker wedged for 2 s gets nudged 3.5 studs to the free side with the best progress
				if moveDir and P.NUDGE then
					if math.abs(nx - pos.X) + math.abs(nz - pos.Z) < 0.02 then
						hp._stuckSince = hp._stuckSince or R.clock
						if R.clock - hp._stuckSince > 2 then
							local bestX, bestZ, bestScore = nil, nil, -1e9
							for i = 0, 15 do
								local a = i / 16 * math.pi * 2
								local cx, cz = pos.X + math.cos(a) * 3.5, pos.Z + math.sin(a) * 3.5
								if not blocked(cx, cz, feet, ignore, false) then
									local sc = math.cos(a) * moveDir.X + math.sin(a) * moveDir.Z
									if sc > bestScore then bestX, bestZ, bestScore = cx, cz, sc end
								end
							end
							if bestX then nx, nz = bestX, bestZ; P.nudges[m.Name] = (P.nudges[m.Name] or 0) + 1 end
							hp._stuckSince = nil
						end
					else hp._stuckSince = nil end
				end
				local g = groundAt(nx, nz, feet + (jumping and 5 or 0), ignore, true)
				local ny
				local vy = hp._vy or 0
				if g and g >= feet - 0.05 - math.max(0, -vy * dt) then
					ny = g + hh; hp._vy = 0
				else
					vy -= (workspace.Gravity or 196.2) * dt
					ny = pos.Y + vy * dt
					if g and ny - hh <= g then ny = g + hh; vy = 0 end
					hp._vy = vy
				end
				if ny < -500 then ny = -500 end
				local rotPart = rcf.Rotation
				if face and hp.AutoRotate ~= false then rotPart = CFrame.lookAt(Vector3.zero, Vector3.new(face.X, 0, face.Z)) end
				local newCF = CFrame.new(nx, ny, nz) * rotPart
				if (newCF.Position - pos).Magnitude > 1e-5 or face then R.setPartCFrame(root, newCF) end
			end
		end
	end
end
-- free unanchored parts (thrown crates): ballistic + land + Touched against agents
function P.stepFree(dt, folder)
	if not folder then return end
	for _, p in ipairs(folder:GetChildren()) do
		local pp = rawget(p, "_p")
		if p:IsA("BasePart") and not pp.Anchored and #R.assembly(p) == 1 then
			local v = pp.AssemblyLinearVelocity or Vector3.zero
			v = v + Vector3.new(0, -(workspace.Gravity or 196.2) * dt, 0)
			local pos = pp.CFrame.Position
			local np = pos + v * dt
			local half = pp.Size.Y / 2
			local ignore = { [p] = true }
			local g = groundAt(np.X, np.Z, pos.Y - half + 0.5, ignore)
			-- walls: blocked horizontally by tall static parts
			local wall = false
			for _, q in ipairs(W.worldParts()) do
				local qp = rawget(q, "_p")
				if q ~= p and qp.CanCollide ~= false and qp.Anchored and not q:IsDescendantOf(folder) then
					local lp = qp.CFrame:PointToObjectSpace(np)
					local s = qp.Size
					if math.abs(lp.X) <= s.X / 2 + half and math.abs(lp.Z) <= s.Z / 2 + half and math.abs(lp.Y) <= s.Y / 2 + half * 0.5 then
						local top = qp.CFrame.y + s.Y / 2
						if top > np.Y - half + 0.6 then wall = true; break end
					end
				end
			end
			if wall then v = Vector3.new(-v.X * 0.2, v.Y, -v.Z * 0.2); np = Vector3.new(pos.X, np.Y, pos.Z) end
			if g and np.Y - half <= g then np = Vector3.new(np.X, g + half, np.Z); v = Vector3.new(v.X * 0.5, 0, v.Z * 0.5); if v.Magnitude < 2 then v = Vector3.zero end end
			pp.AssemblyLinearVelocity = v
			R.setPartCFrame(p, CFrame.new(np) * pp.CFrame.Rotation)
			-- touches
			if pp.CanTouch ~= false then
				for _, q in ipairs(W.boundsInRadius(np, pp.Size.X * 0.75, nil)) do
					if q ~= p and rawget(q, "_p").CanTouch ~= false and not q:IsDescendantOf(folder) then p.Touched:Fire(q) end
				end
			end
		end
	end
end

---------------------------------------------------------------- main step
P.onFrame = {}
function P.step()
	local dt = R.DT
	R.clock += dt
	R.frame += 1
	W.refreshParts()
	-- default camera: follow behind the character (or behind it towards ctx.aimAt)
	for plr, ctx in pairs(P.clients) do
		local ch = plr.Parent and rawget(plr, "_p").Character
		local root = ch and ch:FindFirstChild("HumanoidRootPart")
		if root and not ctx.camScripted then
			local rp = root.Position
			local dir
			if ctx.aimAt then dir = Vector3.new(ctx.aimAt.X - rp.X, 0, ctx.aimAt.Z - rp.Z) end
			if not dir or dir.Magnitude < 0.5 then local lv = root.CFrame.LookVector; dir = Vector3.new(lv.X, 0, lv.Z) end
			if dir.Magnitude < 0.01 then dir = Vector3.new(0, 0, -1) end
			dir = dir.Unit
			local camPos = rp - dir * 12 + Vector3.new(0, 7, 0)
			local look = ctx.aimAt or (rp + dir * 20)
			rawget(ctx.camera, "_p").CFrame = CFrame.lookAt(camPos, look)
		end
	end
	-- client RenderStepped
	for plr, ctx in pairs(P.clients) do
		if plr.Parent then ctx.services.RunService.RenderStepped:FireFiltered(nil, dt) end
	end
	R.runDue()
	P.stepHumanoids(dt)
	P.stepFree(dt, workspace:FindFirstChild("Crates"))
	R.SERVER_FIRE(function() W.SERVICES.RunService.Heartbeat:Fire(dt) end)
	for plr, ctx in pairs(P.clients) do if plr.Parent then ctx.services.RunService.Heartbeat:FireFiltered(nil, dt) end end
	R.runDue()
	for _, f in ipairs(P.onFrame) do f(dt) end
end
function P.run(seconds) local n = math.floor(seconds / R.DT + 0.5); for _ = 1, n do P.step() end end

return P
