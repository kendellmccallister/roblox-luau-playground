-- ===== Roblox runtime double: Instances, signals, scheduler (virtual clock), contexts, physics-lite =====
local T = require("./types")
local Vector3, CFrame, Color3, Enum, typeof = T.Vector3, T.CFrame, T.Color3, T.Enum, T.typeof
local R = {}
R.T = T
R.COV = require("./coverage_rt") -- Phase 5 coverage tracking (off unless enabled)
R.clock = 0
R.frame = 0
R.DT = 1 / 30
R.errors = {}
R.warns = {}
R.log = function(...) print(table.concat({ ... }, "|")) end

---------------------------------------------------------------- contexts
-- ctx = { id, server = bool, player = Player|nil, services = {} }
R.SERVER = { id = "server", server = true, services = {} }
R.CTX = R.SERVER
local threadCtx = setmetatable({}, { __mode = "k" })

---------------------------------------------------------------- scheduler
local queue = {} -- { co, wake, args, ctx }
local deferred = {}
local function resume(co, ctx, ...)
	if coroutine.status(co) ~= "suspended" then return end
	local prev = R.CTX
	R.CTX = ctx or threadCtx[co] or R.SERVER
	threadCtx[co] = R.CTX
	local ok, err = coroutine.resume(co, ...)
	R.CTX = prev
	if not ok then
		local tb = debug.traceback(co, tostring(err))
		table.insert(R.errors, { ctx = (ctx or R.SERVER).id, msg = tostring(err), tb = tb, t = R.clock })
		print(("ERR|%.2f|%s|%s"):format(R.clock, (ctx or R.SERVER).id, tb:gsub("\n", " // ")))
	end
end
R.resume = resume
function R.spawn(fn, ...)
	local co = type(fn) == "thread" and fn or coroutine.create(fn)
	threadCtx[co] = threadCtx[co] or R.CTX
	resume(co, threadCtx[co], ...)
	return co
end
function R.defer(fn, ...)
	local co = type(fn) == "thread" and fn or coroutine.create(fn)
	threadCtx[co] = threadCtx[co] or R.CTX
	table.insert(deferred, { co = co, args = table.pack(...) })
	return co
end
function R.delay(t, fn, ...)
	local co = type(fn) == "thread" and fn or coroutine.create(fn)
	threadCtx[co] = threadCtx[co] or R.CTX
	table.insert(queue, { co = co, wake = R.clock + (t or 0), args = table.pack(...) })
	return co
end
function R.wait(t)
	local co = coroutine.running()
	local start = R.clock
	table.insert(queue, { co = co, wake = R.clock + math.max(t or 0, 1e-6), args = nil, waitStart = start })
	coroutine.yield()
	return R.clock - start
end
local cancelled = setmetatable({}, { __mode = "k" })
function R.cancel(co) cancelled[co] = true end
function R.runDue()
	-- deferred first
	local guard = 0
	while #deferred > 0 and guard < 50 do
		guard += 1
		local d = deferred; deferred = {}
		for _, e in ipairs(d) do if not cancelled[e.co] then resume(e.co, threadCtx[e.co], table.unpack(e.args, 1, e.args.n)) end end
	end
	local due, keep = {}, {}
	for _, e in ipairs(queue) do if e.wake <= R.clock + 1e-9 then table.insert(due, e) else table.insert(keep, e) end end
	queue = keep
	table.sort(due, function(a, b) return a.wake < b.wake end)
	for _, e in ipairs(due) do
		if not cancelled[e.co] then
			if e.waitStart then resume(e.co, threadCtx[e.co], R.clock - e.waitStart)
			else resume(e.co, threadCtx[e.co], table.unpack(e.args, 1, e.args.n)) end
		end
	end
	guard = 0
	while #deferred > 0 and guard < 50 do
		guard += 1
		local d = deferred; deferred = {}
		for _, e in ipairs(d) do if not cancelled[e.co] then resume(e.co, threadCtx[e.co], table.unpack(e.args, 1, e.args.n)) end end
	end
end
R.task = { wait = R.wait, spawn = R.spawn, defer = R.defer, delay = R.delay, cancel = R.cancel, synchronize = function() end, desynchronize = function() end }

---------------------------------------------------------------- signals
local SIGmt = { __type = "RBXScriptSignal" }
SIGmt.__index = SIGmt
local CONNmt = { __type = "RBXScriptConnection" }
CONNmt.__index = CONNmt
function CONNmt:Disconnect() self.Connected = false; local s = self.sig; local i = table.find(s.conns, self); if i then table.remove(s.conns, i) end end
R.allSignals = setmetatable({}, { __mode = "k" })
R.connCreated = 0
function R.newSignal(name) local s = setmetatable({ conns = {}, name = name }, SIGmt); R.allSignals[s] = true; return s end
function R.activeConnections()
	local n = 0
	for s in pairs(R.allSignals) do for _, c in ipairs(s.conns) do if c.Connected then n += 1 end end end
	return n
end
function SIGmt:Connect(fn)
	assert(type(fn) == "function", "Attempt to connect failed: Passed value is not a function")
	if R.COV and R.COV.enabled then fn = R.COV.wrap(fn, "handler:" .. tostring(self.name)) end -- Phase 5 coverage
	local c = setmetatable({ fn = fn, ctx = R.CTX, sig = self, Connected = true }, CONNmt)
	table.insert(self.conns, c)
	R.connCreated += 1
	return c
end
function SIGmt:Once(fn)
	if R.COV and R.COV.enabled then fn = R.COV.wrap(fn, "handler:" .. tostring(self.name)) end -- Phase 5 coverage
	local c; c = self:Connect(function(...) c:Disconnect(); fn(...) end)
	return c
end
function SIGmt:Wait()
	local co = coroutine.running()
	local c; c = self:Connect(function(...) c:Disconnect(); R.resume(co, threadCtx[co], ...) end)
	return coroutine.yield()
end
-- filter(ctx) -> bool selects which connections receive the event
function SIGmt:FireFiltered(filter, ...)
	for _, c in ipairs(table.clone(self.conns)) do
		if c.Connected and (not filter or filter(c.ctx)) then
			local co = coroutine.create(c.fn)
			threadCtx[co] = c.ctx
			resume(co, c.ctx, ...)
		end
	end
end
function SIGmt:Fire(...) self:FireFiltered(nil, ...) end

---------------------------------------------------------------- instances
local INST = {} -- methods
local Imt = { __type = "Instance" }
R.Imt = Imt
local CLASS_PARENT = {
	Part = "FormFactorPart", FormFactorPart = "BasePart", SpawnLocation = "Part", Seat = "Part", VehicleSeat = "BasePart", MeshPart = "BasePart", WedgePart = "BasePart", TrussPart = "BasePart", Terrain = "BasePart",
	BasePart = "PVInstance", Model = "PVInstance", PVInstance = "Instance", Workspace = "Model",
	Frame = "GuiObject", CanvasGroup = "GuiObject", ViewportFrame = "GuiObject", TextLabel = "GuiObject", TextButton = "GuiButton", ImageButton = "GuiButton", GuiButton = "GuiObject", ImageLabel = "GuiObject", ScrollingFrame = "GuiObject", TextBox = "GuiObject", GuiObject = "GuiBase2d", GuiBase2d = "Instance",
	ScreenGui = "LayerCollector", SurfaceGui = "LayerCollector", BillboardGui = "LayerCollector", LayerCollector = "GuiBase2d",
	Script = "BaseScript", LocalScript = "Script", BaseScript = "LuaSourceContainer", ModuleScript = "LuaSourceContainer", LuaSourceContainer = "Instance",
	WeldConstraint = "Instance", Weld = "JointInstance", Motor6D = "JointInstance", JointInstance = "Instance",
	PointLight = "Light", SpotLight = "Light", Light = "Instance", IntValue = "ValueBase", StringValue = "ValueBase", BoolValue = "ValueBase", NumberValue = "ValueBase", ValueBase = "Instance",
	ProximityPrompt = "Instance", InputAction = "Instance", InputContext = "Instance", InputBinding = "Instance", StyleRule = "Instance", StyleSheet = "Instance", StyleLink = "Instance", UIScale = "Instance", UIListLayout = "UIGridStyleLayout", UIGridLayout = "UIGridStyleLayout", UIPageLayout = "UIGridStyleLayout", UIGridStyleLayout = "Instance", UIPadding = "Instance", UICorner = "Instance", UIStroke = "Instance", Accessory = "Accoutrement", Hat = "Accoutrement", Accoutrement = "Instance", Shirt = "Clothing", Pants = "Clothing", Clothing = "Instance",
	LinearVelocity = "Constraint", AlignOrientation = "Constraint", Constraint = "Instance",
}
local function isA(class, want)
	local c = class
	while c do if c == want then return true end; c = CLASS_PARENT[c] end
	return want == "Instance"
end
R.isA = isA
local EVENTS = { Changed = 1, ChildAdded = 1, ChildRemoved = 1, DescendantAdded = 1, DescendantRemoving = 1, AncestryChanged = 1, AttributeChanged = 1, Touched = 1, TouchEnded = 1, Died = 1, HealthChanged = 1, Activated = 1, MouseButton1Click = 1, MouseButton1Down = 1, MouseButton1Up = 1, InputBegan = 1, InputEnded = 1, InputChanged = 1, MouseEnter = 1, MouseLeave = 1, FocusLost = 1, OnServerEvent = 1, OnClientEvent = 1, PlayerAdded = 1, PlayerRemoving = 1, CharacterAdded = 1, CharacterRemoving = 1, CharacterAppearanceLoaded = 1, Heartbeat = 1, RenderStepped = 1, Stepped = 1, PreSimulation = 1, PostSimulation = 1, PreRender = 1, LastInputTypeChanged = 1, TouchStarted = 1, TouchEnded2 = 1, GameInvitePromptClosed = 1, PromptGamePassPurchaseFinished = 1, PromptProductPurchaseFinished = 1, MoveToFinished = 1, Running = 1, StateChanged = 1, Seated = 1, Completed = 1, Ended = 1, Played = 1, Event = 1, Destroying = 1, Idled = 1, Chatted = 1, MouseButton2Click = 1, SelectionGained = 1, SelectionLost = 1, GamepadConnected = 1, GamepadDisconnected = 1, WindowFocused = 1, WindowFocusReleased = 1, TextChanged = 1, Triggered = 1, TriggerEnded = 1, PromptShown = 1, PromptHidden = 1, Pressed = 1, Released = 1, MouseClick = 1, RightMouseClick = 1, PromptButtonHoldBegan = 1, PromptButtonHoldEnded = 1, OnInvoke = 0 }
local READONLY = { UniqueId = true, MoveDirection = true, AssemblyMass = true, Mass = true, AbsoluteContentSize = true, AbsoluteWindowSize = true, PlaybackLoudness = true,  ClassName = true, UserId = true, SeatPart = true, Occupant = true, AbsolutePosition = true, AbsoluteSize = true, ViewportSize = true, LocalPlayer = true, MeshId = true, CollisionFidelity = true, RenderFidelity = true, FloorMaterial = true, MoveDirection = true, AssemblyRootPart = true, AssemblyMass = true, Mass = true, DistributedGameTime = true, MaxPlayers = true, PreferredPlayers = true, FilteringEnabled = true, Terrain = true, PlaceId = true, JobId = true, GameId = true, ThrottleFloat = false, AccountAge = true, MembershipType = true }
R.readonlyAttempts = {}
local nextId = 0
local allParts = {} -- [part] = true (every BasePart ever made, alive)
R.allParts = allParts
local DEFAULTS = {
	BasePart = { Anchored = false, CanCollide = true, CanQuery = true, CanTouch = true, Transparency = 0, Massless = false, Size = Vector3.new(4, 1, 2), Color = Color3.fromRGB(163, 162, 165), Material = Enum.Material.Plastic, Reflectance = 0, Locked = false, CastShadow = true },
	Model = { PrimaryPart = nil }, Humanoid = { Health = 100, MaxHealth = 100, WalkSpeed = 16, JumpPower = 50, HipHeight = 2, Jump = false, Sit = false, PlatformStand = false, AutoRotate = true, DisplayName = "" },
	SpawnLocation = { Neutral = true, AllowTeamChangeOnTouch = false, Duration = 10, Enabled = true, TeamColor = T.BrickColor.new("Medium stone grey") },
	VehicleSeat = { Disabled = false, MaxSpeed = 25, Throttle = 0, Steer = 0, ThrottleFloat = 0, SteerFloat = 0, HeadsUpDisplay = true },
	Seat = { Disabled = false }, GuiObject = { Visible = true, AbsolutePosition = T.Vector2.new(0, 0), AbsoluteSize = T.Vector2.new(100, 100), BackgroundTransparency = 0, Size = T.UDim2.new(0, 100, 0, 100), Position = T.UDim2.new(0, 0, 0, 0), AnchorPoint = T.Vector2.new(0, 0), ZIndex = 1, LayoutOrder = 0, Text = "" },
	LayerCollector = { Enabled = true, ResetOnSpawn = true, IgnoreGuiInset = false, AbsolutePosition = T.Vector2.new(0, 0), AbsoluteSize = T.Vector2.new(1280, 720) }, UIListLayout = { AbsoluteContentSize = T.Vector2.new(0, 0) }, UIGridLayout = { AbsoluteContentSize = T.Vector2.new(0, 0) }, WeldConstraint = { Enabled = true }, Weld = { Enabled = true },
	Player = { Neutral = true, Team = nil, Character = nil, RespawnLocation = nil, DisplayName = "", AccountAge = 100 },
	Team = { AutoAssignable = true, TeamColor = T.BrickColor.new("White") }, Sound = { Volume = 0.5, Playing = false, PlaybackSpeed = 1, TimePosition = 0, Looped = false },
	TextLabel = { TextTransparency = 0, TextColor3 = Color3.fromRGB(27, 42, 53), BackgroundColor3 = Color3.fromRGB(163, 162, 165) },
	TextButton = { TextTransparency = 0, TextColor3 = Color3.fromRGB(27, 42, 53), BackgroundColor3 = Color3.fromRGB(163, 162, 165) },
	TextBox = { TextTransparency = 0, TextColor3 = Color3.fromRGB(27, 42, 53), BackgroundColor3 = Color3.fromRGB(163, 162, 165) },
	Attachment = { CFrame = CFrame.new(), Visible = false },
	UIScale = { Scale = 1 },
	ScrollingFrame = { CanvasPosition = T.Vector2.new(0, 0), CanvasSize = T.UDim2.new(0, 0, 2, 0), ClipsDescendants = true },
	ParticleEmitter = { Enabled = true, Rate = 5 }, Explosion = { BlastRadius = 4, BlastPressure = 500000, DestroyJointRadiusPercent = 1 },
}
local function defaultFor(class, k)
	local c = class
	while c do local d = DEFAULTS[c]; if d and d[k] ~= nil then return d[k], true end; c = CLASS_PARENT[c] end
	return nil, false
end
local new
local function sig(self, k)
	local s = self._sig[k]; if not s then s = R.newSignal(k); self._sig[k] = s end; return s
end
local inWorkspaceCache -- forward
R.workspace = nil
local function ancestorIsWorkspace(inst)
	local n = inst
	while n do if n == R.workspace then return true end; n = rawget(n, "_p").Parent end
	return false
end
-- assembly bookkeeping: welds per part
local weldsOf = setmetatable({}, { __mode = "k" }) -- [part] = { weld = true }
local function weldActive(w)
	local p = rawget(w, "_p")
	return p.Parent ~= nil and p.Enabled ~= false and p.Part0 and p.Part1 and not rawget(w, "_destroyed")
end
local function registerWeld(w)
	local p = rawget(w, "_p")
	for _, part in ipairs({ p.Part0, p.Part1 }) do
		if part then weldsOf[part] = weldsOf[part] or {}; weldsOf[part][w] = true end
	end
end
function R.assembly(part)
	local set, list = { [part] = true }, { part }
	local i = 1
	while i <= #list do
		local cur = list[i]; i += 1
		local ws = weldsOf[cur]
		if ws then
			for w in pairs(ws) do
				if weldActive(w) then
					local p = rawget(w, "_p")
					local other = (p.Part0 == cur) and p.Part1 or p.Part0
					if other and not set[other] then set[other] = true; table.insert(list, other) end
				else
					ws[w] = nil
				end
			end
		end
	end
	return list
end
local function rawSetCF(part, cf) rawget(part, "_p").CFrame = T.orthoCF(cf) end
function R.moveRigid(parts, delta) -- delta: CFrame applied in world space
	for _, p in ipairs(parts) do rawSetCF(p, delta * rawget(p, "_p").CFrame) end
end
local function setPartCFrame(part, cf)
	local old = rawget(part, "_p").CFrame
	local asm = R.assembly(part)
	if #asm > 1 and old then
		local delta = cf * old:Inverse()
		R.moveRigid(asm, delta)
	end
	rawSetCF(part, cf)
end
R.setPartCFrame = setPartCFrame

local function fireChanged(self, k, v)
	local ps = self._psig and self._psig[k]
	if ps then ps:Fire() end
	local ch = self._sig.Changed
	if ch then ch:Fire(k) end
end
Imt.__index = function(self, k)
	local p = rawget(self, "_p")
	local m = INST[k]
	if m then return m end
	local cls = p.ClassName
	local hook = R.getHooks[cls]
	if hook then local handled, v = hook(self, k); if handled then return v end end
	if k == "Position" and p.CFrame then return p.CFrame.Position end
	if k == "Orientation" and p.CFrame then local x, y, z = p.CFrame:ToOrientation(); return Vector3.new(math.deg(x), math.deg(y), math.deg(z)) end
	if k == "AssemblyLinearVelocity" or k == "Velocity" then return p.AssemblyLinearVelocity or Vector3.zero end
	if k == "AssemblyAngularVelocity" then return Vector3.zero end
	local v = p[k]
	if v ~= nil then return v end
	if k == "Parent" then return nil end
	local d, has = defaultFor(cls, k)
	if has then return d end
	for _, c in ipairs(visibleChildren(self)) do if rawget(c, "_p").Name == k then return c end end
	if EVENTS[k] then return sig(self, k) end
	return nil
end
R.getHooks = {}
R.setHooks = {}

-- Attachment WorldCFrame / WorldPosition derived from parent BasePart.CFrame * Attachment.CFrame
local function attachWorldCF(self)
	local p = rawget(self, "_p")
	local cf = p.CFrame or CFrame.new()
	local parent = p.Parent
	if parent and parent:IsA("BasePart") then
		return (rawget(parent, "_p").CFrame or CFrame.new()) * cf
	end
	return cf
end
R.getHooks.Attachment = function(self, k)
	local p = rawget(self, "_p")
	if k == "WorldCFrame" then return true, attachWorldCF(self) end
	if k == "WorldPosition" then return true, attachWorldCF(self).Position end
	if k == "WorldOrientation" then
		local x, y, z = attachWorldCF(self):ToOrientation()
		return true, Vector3.new(math.deg(x), math.deg(y), math.deg(z))
	end
	if k == "Position" then return true, (p.CFrame or CFrame.new()).Position end
	if k == "Orientation" then
		local x, y, z = (p.CFrame or CFrame.new()):ToOrientation()
		return true, Vector3.new(math.deg(x), math.deg(y), math.deg(z))
	end
	return false
end
R.setHooks.Attachment = function(self, k, v)
	local p = rawget(self, "_p")
	if k == "Position" and typeof(v) == "Vector3" then
		local cf = p.CFrame or CFrame.new()
		p.CFrame = CFrame.new(v) * cf.Rotation
		fireChanged(self, "Position", v)
		fireChanged(self, "CFrame", p.CFrame)
		return true
	end
	if k == "WorldCFrame" and typeof(v) == "CFrame" then
		local parent = p.Parent
		if parent and parent:IsA("BasePart") then
			p.CFrame = (rawget(parent, "_p").CFrame or CFrame.new()):Inverse() * v
		else
			p.CFrame = v
		end
		fireChanged(self, "WorldCFrame", v)
		fireChanged(self, "CFrame", p.CFrame)
		return true
	end
	if k == "WorldPosition" and typeof(v) == "Vector3" then
		local parent = p.Parent
		local localPos = v
		if parent and parent:IsA("BasePart") then
			localPos = (rawget(parent, "_p").CFrame or CFrame.new()):PointToObjectSpace(v)
		end
		local cf = p.CFrame or CFrame.new()
		p.CFrame = CFrame.new(localPos) * cf.Rotation
		fireChanged(self, "WorldPosition", v)
		fireChanged(self, "Position", localPos)
		fireChanged(self, "CFrame", p.CFrame)
		return true
	end
	return false
end

-- ScreenGui viewport-aware AbsolutePosition / AbsoluteSize respecting IgnoreGuiInset (36px Roblox top bar)
R.TOP_BAR_INSET = 36
local function screenGuiViewport(self)
	local n = rawget(self, "_p").Parent
	while n do
		local np = rawget(n, "_p")
		if np.ClassName == "Player" then
			local ctx = rawget(n, "_ctx")
			if ctx and ctx.camera then
				local vs = rawget(ctx.camera, "_p").ViewportSize
				if vs then return vs.X, vs.Y end
			end
			break
		end
		n = np.Parent
	end
	if R.CTX and R.CTX.camera then
		local vs = rawget(R.CTX.camera, "_p").ViewportSize
		if vs then return vs.X, vs.Y end
	end
	return 1920, 1080
end
R.getHooks.ScreenGui = function(self, k)
	if k == "AbsolutePosition" or k == "AbsoluteSize" then
		local sp = rawget(self, "_p")
		local vw, vh = screenGuiViewport(self)
		local si = tostring(sp.ScreenInsets or "")
		local ignore = sp.IgnoreGuiInset == true or si:find("None") ~= nil
		local top = ignore and 0 or R.TOP_BAR_INSET
		if k == "AbsolutePosition" then
			return true, T.Vector2.new(0, top)
		else
			return true, T.Vector2.new(vw, math.max(0, vh - top))
		end
	end
	return false
end
local function setParent(self, v)
	local p = rawget(self, "_p")
	if rawget(self, "_locked") then error("The Parent property of " .. tostring(p.Name) .. " is locked, current parent: NULL, new parent " .. tostring(v and v.Name), 3) end
	local old = p.Parent
	if old == v then return end
	if v and getmetatable(v) ~= Imt then error("bad Parent value", 3) end
	if old then
		local oc = rawget(old, "_c")
		local idx = table.find(oc, self); if idx then table.remove(oc, idx) end
		local s = rawget(old, "_sig").ChildRemoved; if s then s:Fire(self) end
	end
	p.Parent = v
	if v then
		table.insert(rawget(v, "_c"), self)
		local s = rawget(v, "_sig").ChildAdded; if s then s:Fire(self) end
		local n = v
		local descs = nil
		while n do
			local ds = rawget(n, "_sig").DescendantAdded
			if ds then
				descs = descs or { self, table.unpack(self:GetDescendants()) }
				for _, d in ipairs(descs) do ds:Fire(d) end
			end
			n = rawget(n, "_p").Parent
		end
	end
	if v and rawget(v, "_clientOnly") and not rawget(self, "_clientOnly") then
		rawset(self, "_clientOnly", true); rawset(self, "_ownerClient", rawget(v, "_ownerClient"))
		for _, d in ipairs(self:GetDescendantsRaw()) do rawset(d, "_clientOnly", true) end
	end
	if R.onReparent then R.onReparent(self, old, v) end
	local ac = rawget(self, "_sig").AncestryChanged; if ac then ac:Fire(self, v) end
end
Imt.__newindex = function(self, k, v)
	local p = rawget(self, "_p")
	if k == "Parent" then return setParent(self, v) end
	if READONLY[k] and not R.internalWrite then
		table.insert(R.readonlyAttempts, { class = p.ClassName, prop = k, t = R.clock })
		error(("Unable to assign property %s. Property is read only"):format(k), 2)
	end
	local cls = p.ClassName
	local hook = R.setHooks[cls]
	if hook and hook(self, k, v) then return end
	if k == "CFrame" and isA(cls, "BasePart") then
		if typeof(v) ~= "CFrame" then error("bad CFrame", 2) end
		setPartCFrame(self, v); fireChanged(self, k, v); return
	end
	if k == "Position" and isA(cls, "BasePart") then
		local cf = p.CFrame or CFrame.new()
		setPartCFrame(self, CFrame.new(v) * cf.Rotation); return
	end
	if k == "AssemblyLinearVelocity" or k == "Velocity" then p.AssemblyLinearVelocity = v; return end
	if (k == "Part0" or k == "Part1") and (cls == "WeldConstraint" or cls == "Weld" or cls == "Motor6D") then p[k] = v; registerWeld(self); return end
	if k == "Name" then v = tostring(v) end
	local old = p[k]
	p[k] = v
	if old ~= v then fireChanged(self, k, v) end
end
Imt.__tostring = function(self) return rawget(self, "_p").Name end
Imt.__eq = function(a, b) return rawequal(a, b) end

new = function(className, parent)
	nextId += 1
	local self = setmetatable({ _p = { ClassName = className, Name = className }, _c = {}, _sig = {}, _attr = {}, _id = nextId }, Imt)
	if isA(className, "BasePart") then
		rawget(self, "_p").CFrame = CFrame.new()
		rawget(self, "_p").Size = Vector3.new(4, 1, 2)
		allParts[self] = true
	end
	local ctor = R.ctors[className]
	if ctor then ctor(self) end
	if R.CTX and not R.CTX.server and not R.internalCreate then rawset(self, "_clientOnly", true); rawset(self, "_ownerClient", R.CTX.id) end
	if parent then self.Parent = parent end
	return self
end
R.new = new
R.ctors = {}

function INST:AddTag(tag) self._tags = self._tags or {}; self._tags[tag] = true end
function INST:RemoveTag(tag) if self._tags then self._tags[tag] = nil end end
function INST:HasTag(tag) return self._tags ~= nil and self._tags[tag] == true end
function INST:GetTags() local out = {}; if self._tags then for k in pairs(self._tags) do table.insert(out, k) end end; return out end
function INST:SetProperties(tbl) self._styleProps = self._styleProps or {}; if type(tbl) == "table" then for k, v in pairs(tbl) do self._styleProps[k] = v end end end
function INST:SetProperty(k, v) self._styleProps = self._styleProps or {}; self._styleProps[k] = v end
function INST:GetProperty(k) return self._styleProps and self._styleProps[k] end
function INST:GetProperties() return self._styleProps or {} end
function INST:IsA(c) return isA(rawget(self, "_p").ClassName, c) end
---------------------------------------------------------------- strict client/server replication boundary
-- Roblox does not replicate client-created instances to the server, and ServerStorage / ServerScriptService
-- are never replicated to clients. The harness runs both in one process, so we filter lookups by context.
R.boundary = { enabled = true, serverProbes = {}, clientProbes = {}, created = 0 }
local function underClass(inst, classes)
	local n = inst
	while n do
		local c = rawget(n, "_p").ClassName
		if classes[c] then return true end
		n = rawget(n, "_p").Parent
	end
	return false
end
local SERVER_ONLY = { ServerStorage = true, ServerScriptService = true }
local CLIENT_CONTAINERS = { PlayerGui = true, PlayerScripts = true, Backpack = true }
R.underServerOnly = function(i) return underClass(i, SERVER_ONLY) end
local function hidden(child, container)
	if not R.boundary.enabled or R.boundary.inspect then return false end
	local ctx = R.CTX
	if not ctx then return false end
	if ctx.server then
		if rawget(child, "_clientOnly") and rawget(child, "_p").ClassName ~= "LocalScript" then
			-- only client-only instances inside a player's containers are invisible to the server
			local n = container
			while n do
				if CLIENT_CONTAINERS[rawget(n, "_p").ClassName] then
					local key = rawget(child, "_id")
					if not R.boundary.serverProbes[key] then
						R.boundary.serverProbes[key] = { name = rawget(child, "_p").Name, class = rawget(child, "_p").ClassName, container = rawget(n, "_p").Name, count = 0, creator = rawget(child, "_ownerClient") }
					end
					R.boundary.serverProbes[key].count += 1
					return true
				end
				n = rawget(n, "_p").Parent
			end
		end
		return false
	else
		if underClass(child, SERVER_ONLY) then
			local key = rawget(child, "_id")
			R.boundary.clientProbes[key] = R.boundary.clientProbes[key] or { name = rawget(child, "_p").Name, class = rawget(child, "_p").ClassName, count = 0, ctx = ctx.id }
			R.boundary.clientProbes[key].count += 1
			return true
		end
		return false
	end
end
function visibleChildren(self)
	local out = {}
	for _, c in ipairs(rawget(self, "_c")) do if not hidden(c, self) then table.insert(out, c) end end
	return out
end
local visibleChildren = visibleChildren
R.visibleChildren = visibleChildren
-- children of a client-only instance are client-only; a client-created instance moved by the server stays client-only
function INST:GetChildren() return visibleChildren(self) end
function INST:GetDescendants()
	local out = {}
	local function walk(n) for _, c in ipairs(visibleChildren(n)) do table.insert(out, c); walk(c) end end
	walk(self)
	return out
end
function INST:GetDescendantsRaw()
	local out = {}
	local function walk(n) for _, c in ipairs(rawget(n, "_c")) do table.insert(out, c); walk(c) end end
	walk(self)
	return out
end
function INST:FindFirstChild(name, recursive)
	local kids = visibleChildren(self)
	for _, c in ipairs(kids) do if rawget(c, "_p").Name == name then return c end end
	if recursive then for _, c in ipairs(kids) do local f = c:FindFirstChild(name, true); if f then return f end end end
	return nil
end
function INST:FindFirstChildOfClass(cls) for _, c in ipairs(visibleChildren(self)) do if rawget(c, "_p").ClassName == cls then return c end end; return nil end
function INST:FindFirstChildWhichIsA(cls, recursive)
	local kids = visibleChildren(self)
	for _, c in ipairs(kids) do if c:IsA(cls) then return c end end
	if recursive then for _, c in ipairs(kids) do local f = c:FindFirstChildWhichIsA(cls, true); if f then return f end end end
	return nil
end
function INST:FindFirstAncestor(name) local n = self.Parent; while n do if n.Name == name then return n end; n = n.Parent end; return nil end
function INST:FindFirstAncestorOfClass(cls) local n = self.Parent; while n do if n.ClassName == cls then return n end; n = n.Parent end; return nil end
function INST:FindFirstAncestorWhichIsA(cls) local n = self.Parent; while n do if n:IsA(cls) then return n end; n = n.Parent end; return nil end
function INST:WaitForChild(name, timeout)
	local deadline = R.clock + (timeout or 1e9)
	local warned = false
	while true do
		local c = self:FindFirstChild(name)
		if c then return c end
		if R.clock >= deadline then return nil end
		if not warned and not timeout and R.clock > (rawget(self, "_wfcStart") or R.clock) + 5 then end
		if not coroutine.isyieldable() then error("WaitForChild(" .. tostring(name) .. ") would yield outside a coroutine", 2) end
		R.wait(1 / 30)
		if not timeout and not warned and R.clock - (deadline - 1e9) > 5 then
			warned = true
			print(("WARN|%.2f|%s|Infinite yield possible on '%s:WaitForChild(\"%s\")'"):format(R.clock, R.CTX.id, self:GetFullName(), name))
		end
	end
end
function INST:IsDescendantOf(a) local n = rawget(self, "_p").Parent; while n do if n == a then return true end; n = rawget(n, "_p").Parent end; return false end
function INST:IsAncestorOf(d) return d:IsDescendantOf(self) end
function INST:GetFullName()
	local parts = {}
	local n = self
	while n and n ~= R.game do table.insert(parts, 1, rawget(n, "_p").Name); n = rawget(n, "_p").Parent end
	return table.concat(parts, ".")
end
function INST:ClearAllChildren() for _, c in ipairs(self:GetChildren()) do c:Destroy() end end
function INST:Destroy()
	if rawget(self, "_destroyed") then return end
	local ds = rawget(self, "_sig").Destroying; if ds then ds:Fire() end
	for _, c in ipairs(self:GetChildren()) do c:Destroy() end
	if rawget(self, "_p").Parent then setParent(self, nil) end
	rawset(self, "_destroyed", true)
	rawset(self, "_locked", true)
	allParts[self] = nil
	if R.onDestroy then R.onDestroy(self) end
	for _, s in pairs(rawget(self, "_sig")) do for _, c in ipairs(table.clone(s.conns)) do c:Disconnect() end end
end
INST.Remove = INST.Destroy
local ATTR_OK = { ["nil"] = true, boolean = true, number = true, string = true, Vector3 = true, Color3 = true, CFrame = true, UDim = true, UDim2 = true, Vector2 = true, BrickColor = true, NumberRange = true, NumberSequence = true, ColorSequence = true, Rect = true, EnumItem = true, Font = true }
R.badAttrs = {}
function INST:SetAttribute(name, value)
	local ty = typeof(value)
	if not ATTR_OK[ty] then
		table.insert(R.badAttrs, { name = name, ty = ty })
		error(("SetAttribute: %s is not a supported attribute type (%s)"):format(ty, tostring(name)), 2)
	end
	local a = rawget(self, "_attr")
	local old = a[name]
	a[name] = value
	if old ~= value then
		local s = rawget(self, "_asig") and rawget(self, "_asig")[name]; if s then s:Fire() end
		local ac = rawget(self, "_sig").AttributeChanged; if ac then ac:Fire(name) end
	end
end
function INST:GetAttribute(name) return rawget(self, "_attr")[name] end
function INST:GetAttributes() return table.clone(rawget(self, "_attr")) end
function INST:GetAttributeChangedSignal(name)
	local t = rawget(self, "_asig"); if not t then t = {}; rawset(self, "_asig", t) end
	if not t[name] then t[name] = R.newSignal("attr:" .. name) end
	return t[name]
end
function INST:GetPropertyChangedSignal(prop)
	local t = rawget(self, "_psig"); if not t then t = {}; rawset(self, "_psig", t) end
	if not t[prop] then t[prop] = R.newSignal("prop:" .. prop) end
	return t[prop]
end
local function cloneRaw(self, map)
	local p = rawget(self, "_p")
	local c = new(p.ClassName)
	if rawget(self, "_clientOnly") then rawset(c, "_clientOnly", true); rawset(c, "_ownerClient", rawget(self, "_ownerClient")) end
	map[self] = c
	local cp = rawget(c, "_p")
	for k, v in pairs(p) do if k ~= "Parent" then cp[k] = v end end
	for k, v in pairs(rawget(self, "_attr")) do rawget(c, "_attr")[k] = v end
	if R.onClone then R.onClone(self, c) end
	for _, ch in ipairs(rawget(self, "_c")) do
		local cc = cloneRaw(ch, map)
		rawget(cc, "_p").Parent = c
		table.insert(rawget(c, "_c"), cc)
	end
	return c
end
function INST:Clone()
	local map = {}
	local c = cloneRaw(self, map)
	-- remap references inside the cloned subtree (welds, PrimaryPart, ObjectValues...)
	for orig, copy in pairs(map) do
		local cp = rawget(copy, "_p")
		for k, v in pairs(cp) do
			if k ~= "Parent" and type(v) == "table" and getmetatable(v) == Imt and map[v] then cp[k] = map[v] end
		end
		local cls = cp.ClassName
		if cls == "WeldConstraint" or cls == "Weld" or cls == "Motor6D" then registerWeld(copy) end
	end
	return c
end
-- PVInstance
local function modelParts(m) local l = {}; for _, d in ipairs(m:GetDescendants()) do if d:IsA("BasePart") then table.insert(l, d) end end; return l end
R.modelParts = modelParts
function INST:GetPivot()
	if self:IsA("BasePart") then return rawget(self, "_p").CFrame end
	local pp = rawget(self, "_p").PrimaryPart
	if pp and pp.Parent then return rawget(pp, "_p").CFrame end
	local parts = modelParts(self)
	if #parts == 0 then return rawget(self, "_p").WorldPivot or CFrame.new() end
	local sx, sy, sz = 0, 0, 0
	for _, q in ipairs(parts) do local cf = rawget(q, "_p").CFrame; sx += cf.x; sy += cf.y; sz += cf.z end
	return CFrame.new(sx / #parts, sy / #parts, sz / #parts)
end
function INST:PivotTo(cf)
	if self:IsA("BasePart") then self.CFrame = cf; return end
	local cur = self:GetPivot()
	if R.pivotHook then R.pivotHook(self, cur, cf, debug.traceback("", 2)) end
	local delta = cf * cur:Inverse()
	local set, list = {}, {}
	for _, q in ipairs(modelParts(self)) do
		for _, a in ipairs(R.assembly(q)) do if not set[a] then set[a] = true; table.insert(list, a) end end
	end
	R.moveRigid(list, delta)
	if #list == 0 then rawget(self, "_p").WorldPivot = cf end
end
INST.SetPrimaryPartCFrame = INST.PivotTo
function INST:GetBoundingBox() return self:GetPivot(), Vector3.new(4, 4, 4) end
function INST:GetExtentsSize() return Vector3.new(4, 4, 4) end
function INST:SetNetworkOwner() if not ancestorIsWorkspace(self) then error("Can only call SetNetworkOwner on descendants of Workspace", 2) end end
function INST:SetNetworkOwnershipAuto() end
function INST:GetNetworkOwner() return nil end
function INST:CanSetNetworkOwnership() return true end
function INST:BreakJoints() end
function INST:Emit() end
function INST:Play() rawget(self, "_p").Playing = true end
function INST:Stop() rawget(self, "_p").Playing = false end
function INST:Pause() end
function INST:Resume() end
function INST:GetTouchingParts() return {} end
function INST:ApplyImpulse() end
R.Instance = { new = new }
R.isInstance = function(v) return getmetatable(v) == Imt end
return R
