-- ===== loader: instance tree from bundled rbxlx, script envs, require, players/clients =====
local R = require("./runtime")
local W = require("./world")
local P = require("./players")
local T = R.T
local S = {}
local typeof = T.typeof
local game, workspace = R.game, R.workspace
local SV = W.SERVICES
local new = R.new

local scriptSrc = setmetatable({}, { __mode = "k" }) -- [inst] = source
S.scriptSrc = scriptSrc
R.ctors.ModuleScript = function(i) end
-- Clone must carry the source
local baseClone = nil

local function logLine(kind, ctx, ...)
	local parts = {}
	for i = 1, select("#", ...) do parts[i] = tostring((select(i, ...))) end
	local msg = table.concat(parts, " ")
	print(("%s|%.2f|%s|%s"):format(kind, R.clock, ctx.id, msg))
	if kind == "WARN" then table.insert(R.warns, { ctx = ctx.id, msg = msg, t = R.clock }) end
end

local function fullName(inst)
	local l = {}
	local n = inst
	while n and n ~= game do table.insert(l, 1, n.Name); n = n.Parent end
	return table.concat(l, ".")
end
S.fullName = fullName

local runScript
local function makeEnv(scriptInst, ctx)
	local env = {}
	local base = {
		game = game, Game = game, workspace = workspace, Workspace = workspace, script = scriptInst,
		task = R.task, wait = function(t) return R.wait(t or 0.03), R.clock end,
		spawn = function(f) R.defer(f) end, delay = function(t, f) R.delay(t, f) end,
		tick = function() return 1.8e9 + R.clock end, time = function() return R.clock end, elapsedTime = function() return R.clock end,
		os = setmetatable({ clock = function() return R.clock end, time = function() return math.floor(1.8e9 + R.clock) end }, { __index = os }),
		Instance = { new = function(c, parent) return new(c, parent) end, fromExisting = function(i) return i:Clone() end },
		Vector3 = T.Vector3, Vector2 = T.Vector2, CFrame = T.CFrame, Color3 = T.Color3, BrickColor = T.BrickColor,
		UDim = T.UDim, UDim2 = T.UDim2, Enum = T.Enum, Random = T.Random, typeof = T.typeof,
		TweenInfo = T.TweenInfo, NumberSequence = T.NumberSequence, ColorSequence = T.ColorSequence, NumberRange = T.NumberRange,
		NumberSequenceKeypoint = T.NumberSequenceKeypoint, ColorSequenceKeypoint = T.ColorSequenceKeypoint, Rect = T.Rect,
		PhysicalProperties = T.PhysicalProperties, Font = T.Font, RaycastParams = W.RaycastParams, OverlapParams = W.OverlapParams,
		DateTime = { now = function() return { UnixTimestamp = math.floor(1.8e9 + R.clock), UnixTimestampMillis = math.floor((1.8e9 + R.clock) * 1000) } end },
		print = function(...) logLine("PRINT", R.CTX, ...) end,
		warn = function(...) logLine("WARN", R.CTX, ...) end,
		require = nil, shared = S.shared, _G = S.G,
	}
	base.require = function(m)
		if type(m) == "number" then error("require(assetId) not supported in harness", 2) end
		if typeof(m) ~= "Instance" or m.ClassName ~= "ModuleScript" then error("Attempted to call require with invalid argument(s).", 2) end
		local c = R.CTX
		c.modules = c.modules or {}
		local e = c.modules[m]
		if e then
			if e.loading then
				local guard = 0
				while e.loading and guard < 3000 do R.wait(); guard += 1 end
			end
			if e.err then error("Requested module experienced an error while loading", 2) end
			return e.value
		end
		e = { loading = true }
		c.modules[m] = e
		local fn, cerr = loadstring(scriptSrc[m] or "", "=" .. fullName(m))
		if not fn then e.loading = false; e.err = cerr; error(cerr, 2) end
		setfenv(fn, makeEnv(m, c))
		local ok, res = pcall(fn)
		e.loading = false
		if ok and R.COV and R.COV.enabled then res = R.COV.moduleLoaded(fullName(m), c.id, res) end -- Phase 5 coverage
		if not ok then e.err = res; logLine("ERR", c, "module " .. fullName(m) .. ": " .. tostring(res)); table.insert(R.errors, { ctx = c.id, msg = tostring(res), t = R.clock }); error("Requested module experienced an error while loading", 2) end
		e.value = res
		return res
	end
	return setmetatable(env, { __index = function(_, k) local v = base[k]; if v ~= nil then return v end; return _G[k] end })
end
S.G = {}
S.shared = {}
S.ran = {}
-- Harness cleanup: drop cached source strings / run flags for instances that belonged to a player who left,
-- so removed players' cloned LocalScripts (and their source) are not retained by the simulator itself.
function R.forgetScripts(list)
	local n = 0
	for _, inst in ipairs(list) do
		if scriptSrc[inst] ~= nil or S.ran[inst] ~= nil then n += 1 end
		scriptSrc[inst] = nil
		S.ran[inst] = nil
	end
	return n
end
runScript = function(inst, ctx)
	if S.ran[inst] then return end
	S.ran[inst] = true
	if rawget(inst, "_p").Disabled or rawget(inst, "_p").Enabled == false then return end
	local fn, cerr = loadstring(scriptSrc[inst] or "", "=" .. fullName(inst))
	if not fn then logLine("ERR", ctx, "compile " .. tostring(cerr)); table.insert(R.errors, { ctx = ctx.id, msg = cerr }); return end
	setfenv(fn, makeEnv(inst, ctx))
	print(("RUN|%.2f|%s|%s"):format(R.clock, ctx.id, fullName(inst)))
	if R.COV and R.COV.enabled then R.COV.scriptRun(fullName(inst), inst.ClassName, ctx.id) end -- Phase 5 coverage
	local co = coroutine.create(fn)
	R.resume(co, ctx)
end
S.runScript = runScript

-- clones carry source
R.onClone = function(orig, copy) if scriptSrc[orig] then scriptSrc[copy] = scriptSrc[orig] end end

-- LocalScripts start running when they land under a player's PlayerGui/PlayerScripts/Backpack/Character
R.onReparent = function(inst, old, v)
	if not v then return end
	local list = { inst }
	for _, d in ipairs(inst:GetDescendants()) do table.insert(list, d) end
	for _, d in ipairs(list) do
		if d.ClassName == "LocalScript" and not S.ran[d] then
			local n = d.Parent
			local player
			while n do
				if n.ClassName == "Player" then player = n; break end
				if n.ClassName == "Model" then player = SV.Players:GetPlayerFromCharacter(n); if player then break end end
				n = n.Parent
			end
			if player then
				local ctx = P.clients[player]
				if ctx then R.defer(function() runScript(d, ctx) end) end
			end
		end
	end
end


local function conv(v)
	if type(v) == "table" and v.t then
		local t = v.t
		if t == "V3" then return T.Vector3.new(v[1], v[2], v[3]) end
		if t == "V2" then return T.Vector2.new(v[1], v[2]) end
		if t == "C3" then return T.Color3.new(v[1], v[2], v[3]) end
		if t == "CF" then return T.CFrame.new(v[1], v[2], v[3], v[4], v[5], v[6], v[7], v[8], v[9], v[10], v[11], v[12]) end
		if t == "U2" then return T.UDim2.new(v[1], v[2], v[3], v[4]) end
		if t == "U" then return T.UDim.new(v[1], v[2]) end
	end
	return v
end
-- Generic loader for bundles produced by bundle.py (every instance + simulation-relevant properties).
S.byId = {}
function S.loadPlace(bundle)
	local refs = {}
	local created = {}
	for _, it in ipairs(bundle) do
		local depth = #it.path
		if depth == 0 then
			-- top-level service
			local svcInst = SV[it.name] or SV[it.class]
			if not svcInst then
				svcInst = new(it.class, game); svcInst.Name = it.name; SV[it.name] = svcInst
			end
			S.byId[it.id] = svcInst
			table.insert(created, { svcInst, it, true })
		else
			local parent
			if depth == 1 then
				parent = SV[it.path[1]]
				if not parent then parent = new(it.path[1], game); parent.Name = it.path[1]; SV[it.path[1]] = parent end
			else
				local p = SV[it.path[1]]
				if not p then p = new(it.path[1], game); p.Name = it.path[1]; SV[it.path[1]] = p end
				for i = 2, depth do
					local nm = it.path[i]
					local ch = nil
					for _, c in ipairs(rawget(p, "_c")) do if rawget(c, "_p").Name == nm then ch = c; break end end
					if not ch then error("missing parent " .. table.concat(it.path, ".") .. " at " .. nm) end
					p = ch
				end
				parent = p
			end
			local inst
			if depth == 1 and (SV[it.name] or (it.name == "StarterPlayerScripts" and false)) and it.class == it.name then
				inst = SV[it.name]
			elseif it.name == "StarterPlayerScripts" and parent == SV.StarterPlayer then
				inst = parent:FindFirstChild("StarterPlayerScripts")
			end
			if not inst then
				inst = new(it.class)
				inst.Name = it.name
				inst.Parent = parent
			end
			S.byId[it.id] = inst
			table.insert(created, { inst, it, false, parent })
		end
	end
	-- properties + parenting
	for _, e in ipairs(created) do
		local inst, it, isSvc, parent = e[1], e[2], e[3], e[4]
		if it.props then
			for k, v in pairs(it.props) do
				if type(v) == "string" and v:sub(1, 4) == "REF:" then
					table.insert(refs, { inst, k, v:sub(5) })
				elseif k == "Source" then
					scriptSrc[inst] = v
				else
					v = conv(v)
					pcall(function()
						R.internalWrite = true
						if k == "Material" or k == "shape" or k == "Shape" or k == "FillDirection" or k == "ScreenInsets" or k == "AutomaticSize"
							or k == "HorizontalAlignment" or k == "VerticalAlignment" or k == "KeyboardKeyCode" or k == "GamepadKeyCode" or k == "SortOrder" then
							rawget(inst, "_p")[k == "shape" and "Shape" or k] = v
						elseif k == "PrimaryPart" or k == "Part0" or k == "Part1" or k == "Adornee" then
							-- refs handled above
						else
							inst[k] = v
						end
						R.internalWrite = false
					end)
					R.internalWrite = false
				end
			end
		end
		if it.attrs then for k, v in pairs(it.attrs) do pcall(function() inst:SetAttribute(k, conv(v)) end) end end
		if it.tags then for _, t in ipairs(it.tags) do inst:AddTag(t) end end
		if not isSvc and inst.Parent ~= parent and not (it.name == "StarterPlayerScripts" and parent == SV.StarterPlayer) then
			inst.Parent = parent
		end
	end
	for _, r in ipairs(refs) do
		local target = S.byId[r[3]]
		if target then pcall(function() R.internalWrite = true; rawget(r[1], "_p")[r[2]] = target; R.internalWrite = false end) end
	end
	S.bundleCount = #bundle
end

S.serverScriptsRun = {}
function S.startServer()
	local roots = { SV.ServerScriptService, SV.Workspace, SV.ServerStorage }
	for _, root in ipairs(roots) do
		if root then
			for _, d in ipairs(root:GetDescendantsRaw()) do
				if d.ClassName == "Script" and rawget(d, "_p").RunContext ~= 2 then
					-- scripts in ServerStorage only run if cloned/parented elsewhere; skip unless in SSS/Workspace
					if root ~= SV.ServerStorage then runScript(d, R.SERVER); table.insert(S.serverScriptsRun, fullName(d)) end
				end
			end
		end
	end
	-- RunContext = Client scripts run on each client (handled at join)
end

local nextUser = 1000
function S.join(name, userId, opts)
	opts = opts or {}
	local pl = new("Player")
	R.internalWrite = true
	rawget(pl, "_p").UserId = userId
	R.internalWrite = false
	pl.Name = name; pl.DisplayName = name
	local pg = new("PlayerGui"); pg.Name = "PlayerGui"; pg.Parent = pl
	local ps = new("PlayerScripts"); ps.Name = "PlayerScripts"; ps.Parent = pl
	local bp = new("Backpack"); bp.Name = "Backpack"; bp.Parent = pl
	local ctx = P.makeClient(pl, opts)
	pl.Parent = SV.Players
	R.SERVER_FIRE(function() SV.Players.PlayerAdded:Fire(pl) end)
	-- StarterPlayerScripts -> PlayerScripts (runs in client ctx via onReparent)
	for _, c in ipairs(SV.StarterPlayer.StarterPlayerScripts:GetChildren()) do
		local copy = c:Clone()
		copy.Parent = ps
	end
	for _, c in ipairs(SV.StarterGui:GetChildren()) do local copy = c:Clone(); copy.Parent = pg end
	if SV.Players.CharacterAutoLoads ~= false then
		R.delay(0.1, function() P.loadCharacter(pl) end)
	end
	return pl, ctx
end

function S.mod(name)
	local m = SV.ServerScriptService.Server.Services:FindFirstChild(name) or SV.ReplicatedStorage.Shared:FindFirstChild(name)
	local e = R.SERVER.modules and R.SERVER.modules[m]
	return e and e.value
end
-- run fn inside a client's context (as a coroutine, like a LocalScript thread)
function S.asClient(player, fn)
	local ctx = P.clients[player]
	local co = coroutine.create(fn)
	R.resume(co, ctx)
end
return S
