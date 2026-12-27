-- ===== services, players/characters, humanoid + physics-lite, spatial queries, remotes =====
local R = require("./runtime")
local T = R.T
local Vector3, CFrame, Color3, Enum, typeof = T.Vector3, T.CFrame, T.Color3, T.Enum, T.typeof
local new = R.new
local W = {}

---------------------------------------------------------------- DataModel + services
local game = new("DataModel"); rawget(game, "_p").Name = "Game"
R.game = game
local workspace = new("Workspace", game); workspace.Name = "Workspace"
R.workspace = workspace
rawget(workspace, "_p").Gravity = 196.2
local SERVICES = {}
local function svc(name, class)
	local s = new(class or name, game); s.Name = name
	SERVICES[name] = s
	return s
end
SERVICES.Workspace = workspace
local Players = svc("Players"); rawget(Players, "_p").RespawnTime = 5; rawget(Players, "_p").CharacterAutoLoads = true
local ReplicatedStorage = svc("ReplicatedStorage")
local ServerScriptService = svc("ServerScriptService")
local ServerStorage = svc("ServerStorage")
local StarterPlayer = svc("StarterPlayer")
local StarterPlayerScripts = new("StarterPlayerScripts", StarterPlayer); StarterPlayerScripts.Name = "StarterPlayerScripts"
local StarterGui = svc("StarterGui")
local Teams = svc("Teams")
local Lighting = svc("Lighting")
local Debris = svc("Debris")
local SoundService = svc("SoundService")
local TweenService = svc("TweenService")
local MarketplaceService = svc("MarketplaceService")
local DataStoreService = svc("DataStoreService")
local SocialService = svc("SocialService")
local CollectionService = svc("CollectionService")
local HttpService = svc("HttpService")
local TextService = svc("TextService")
local PhysicsService = svc("PhysicsService")
local BadgeService = svc("BadgeService")
local MessagingService = svc("MessagingService")
local GroupService = svc("GroupService")
local PolicyService = svc("PolicyService")
local LocalizationService = svc("LocalizationService")
local ServerRunService = svc("RunService")
W.SERVICES = SERVICES
R.SERVER.services = {}
-- per-client service objects
local CLIENT_SVC = { RunService = true, UserInputService = true, ContextActionService = true, GuiService = true, StarterGui = false, HapticService = true, VRService = true }
function game.GetService(self, name)
	local ctx = R.CTX
	if not ctx.server and CLIENT_SVC[name] then
		local s = ctx.services[name]
		if s then return s end
	end
	if name == "UserInputService" or name == "ContextActionService" or name == "GuiService" or name == "HapticService" or name == "VRService" then
		if ctx.server then
			if not SERVICES[name] then svc(name) end -- exists server side too (mostly inert)
		end
	end
	local s = SERVICES[name]
	if not s then s = svc(name) end
	return s
end
game.FindService = game.GetService
rawget(game, "_p").PlaceId = 0; rawget(game, "_p").JobId = "harness"; rawget(game, "_p").CreatorId = 0; rawget(game, "_p").GameId = 0
function game.BindToClose(self, fn) W.closeHandlers = W.closeHandlers or {}; table.insert(W.closeHandlers, fn) end
function game.IsLoaded() return true end
game.Loaded = R.newSignal("Loaded")
-- RunService
local function makeRunService(isServer)
	local rs = isServer and ServerRunService or new("RunService")
	rawset(rs, "_isServer", isServer)
	return rs
end
makeRunService(true)
R.getHooks.RunService = function(self, k)
	if k == "IsServer" then return true, function(s) return rawget(s, "_isServer") == true end end
	if k == "IsClient" then return true, function(s) return rawget(s, "_isServer") ~= true end end
	if k == "IsStudio" then return true, function() return W.IS_STUDIO == true end end
	if k == "IsRunning" or k == "IsRunMode" then return true, function() return true end end
	if k == "BindToRenderStep" then return true, function(s, name, prio, fn) rawget(s, "_sig").RenderStepped = rawget(s, "_sig").RenderStepped or R.newSignal("RenderStepped"); s.RenderStepped:Connect(fn) end end
	if k == "UnbindFromRenderStep" then return true, function() end end
	return false
end
-- Players
R.getHooks.Players = function(self, k)
	if k == "LocalPlayer" then return true, R.CTX.player end
	if k == "GetPlayers" then return true, function(s) local l = {}; for _, c in ipairs(rawget(s, "_c")) do if c.ClassName == "Player" then table.insert(l, c) end end; return l end end
	if k == "GetPlayerFromCharacter" then return true, function(s, ch)
		if ch == nil then return nil end
		for _, c in ipairs(rawget(s, "_c")) do if c.ClassName == "Player" and rawget(c, "_p").Character == ch then return c end end
		return nil end end
	if k == "GetPlayerByUserId" then return true, function(s, id) for _, c in ipairs(rawget(s, "_c")) do if c.ClassName == "Player" and rawget(c, "_p").UserId == id then return c end end; return nil end end
	if k == "GetNameFromUserIdAsync" then return true, function(_, id) return "User" .. tostring(id) end end
	if k == "GetUserThumbnailAsync" then return true, function() return "rbxthumb://none", true end end
	if k == "GetHumanoidDescriptionFromUserId" then return true, function() return new("HumanoidDescription") end end
	return false
end
-- workspace
R.getHooks.Workspace = function(self, k)
	if k == "CurrentCamera" then return true, R.CTX.camera or rawget(self, "_p").ServerCamera end
	if k == "GetServerTimeNow" then return true, function() return 1.8e9 + R.clock end end
	if k == "GetRealPhysicsFPS" then return true, function() return 60 end end
	if k == "Blockcast" then return true, function(_, cf, sz, dir, params) return W.raycast(cf.Position, dir, params) end end
	if k == "Raycast" then return true, function(_, o, d, p) return W.raycast(o, d, p) end end
	if k == "GetPartBoundsInRadius" then return true, function(_, pos, r, p) return W.boundsInRadius(pos, r, p) end end
	if k == "GetPartBoundsInBox" then return true, function(_, cf, size, p) return W.boundsInRadius(cf.Position, size.Magnitude / 2, p) end end
	if k == "GetPartsInPart" then return true, function() return {} end end
	if k == "Terrain" then return true, W.terrain end
	if k == "DistributedGameTime" then return true, R.clock end
	return false
end
W.terrain = new("Terrain"); W.terrain.Name = "Terrain"; W.terrain.Parent = workspace; rawget(W.terrain, "_p").CanQuery = false; rawget(W.terrain, "_p").Size = Vector3.new(0, 0, 0)
R.allParts[W.terrain] = nil
W.terrainOps = { clears = 0, blocks = 0, cylinders = 0, other = 0 }
R.getHooks.Terrain = function(self, k)
	if k == "Clear" then return true, function() W.terrainOps.clears += 1 end end
	if k == "FillBlock" then return true, function(_, cf, size, mat) W.terrainOps.blocks += 1 end end
	if k == "FillCylinder" then return true, function(_, cf, height, radius, mat) W.terrainOps.cylinders += 1 end end
	if k == "FillBall" or k == "FillWedge" or k == "FillRegion" or k == "WriteVoxels" or k == "SetMaterialColor" then
		return true, function() W.terrainOps.other += 1 end
	end
	if k == "ReadVoxels" then return true, function() return {}, {} end end
	if k == "GetMaterialColor" then return true, function() return Color3.fromRGB(128, 128, 128) end end
	return false
end
-- Debris / TweenService
R.getHooks.Debris = function(self, k)
	if k == "AddItem" then return true, function(_, inst, t) R.delay(t or 10, function() if inst and not rawget(inst, "_destroyed") then inst:Destroy() end end) end end
	return false
end
R.getHooks.TweenService = function(self, k)
	if k == "Create" then return true, function(_, inst, info, goal)
		local tw = new("Tween")
		rawset(tw, "_go", function() for prop, v in pairs(goal) do pcall(function() inst[prop] = v end) end; tw.Completed:Fire(Enum.PlaybackState.Completed) end)
		return tw end end
	if k == "GetValue" then return true, function(_, a) return a end end
	return false
end
R.getHooks.Tween = function(self, k)
	if k == "Play" then return true, function(s) R.delay(0.1, rawget(s, "_go")) end end
	if k == "Cancel" or k == "Pause" then return true, function() end end
	return false
end
R.getHooks.SoundService = function(self, k) if k == "PlayLocalSound" then return true, function() end end; return false end
R.getHooks.MarketplaceService = function(self, k)
	if k == "UserOwnsGamePassAsync" then return true, function() return false end end
	if k == "PlayerOwnsAsset" then return true, function() return false end end
	if k:match("^Prompt") and not k:match("Finished$") and not k:match("Closed$") then return true, function() end end
	if k == "GetProductInfo" then return true, function() return { Name = "x", PriceInRobux = 0 } end end
	return false
end
R.getHooks.SocialService = function(self, k)
	if k == "CanSendGameInviteAsync" then return true, function() return false end end
	if k == "PromptGameInvite" then return true, function() error("not available") end end
	return false
end
R.getHooks.CollectionService = function(self, k)
	if k == "GetTagged" then return true, function() return {} end end
	if k == "AddTag" or k == "RemoveTag" then return true, function() end end
	if k == "HasTag" then return true, function() return false end end
	if k == "GetInstanceAddedSignal" or k == "GetInstanceRemovedSignal" then return true, function() return R.newSignal("tag") end end
	return false
end
R.getHooks.HttpService = function(self, k)
	if k == "GenerateGUID" then return true, function() return ("GUID-%d"):format(math.random(1, 1e9)) end end
	if k == "JSONEncode" then return true, function(_, v) return "json" end end
	if k == "JSONDecode" then return true, function() return {} end end
	return false
end
R.getHooks.PolicyService = function(self, k) if k == "GetPolicyInfoForPlayerAsync" then return true, function() return { ArePaidRandomItemsRestricted = false, AllowedExternalLinkReferences = {}, IsSubjectToChinaPolicies = false } end end; return false end
R.getHooks.BadgeService = function(self, k) if k == "AwardBadge" or k == "UserHasBadgeAsync" then return true, function() return false end end; return false end
R.getHooks.MessagingService = function(self, k) if k == "SubscribeAsync" then return true, function() return { Disconnect = function() end } end end; if k == "PublishAsync" then return true, function() end end; return false end
-- DataStoreService (in memory)
local stores = {}
local function makeStore(name, ordered)
	local st = { data = {}, name = name }
	local o = {}
	function o.GetAsync(_, key) R.wait(0.05); return st.data[key] end
	function o.SetAsync(_, key, v) R.wait(0.05); st.data[key] = v; return v end
	function o.UpdateAsync(_, key, fn) R.wait(0.05); local nv = fn(st.data[key]); if nv ~= nil then st.data[key] = nv end; return nv end
	function o.IncrementAsync(_, key, n) st.data[key] = (st.data[key] or 0) + (n or 1); return st.data[key] end
	function o.RemoveAsync(_, key) local v = st.data[key]; st.data[key] = nil; return v end
	function o.GetSortedAsync(_, asc, size)
		local list = {}
		for k2, v in pairs(st.data) do table.insert(list, { key = k2, value = v }) end
		table.sort(list, function(a, b) if asc then return a.value < b.value end return a.value > b.value end)
		local page = {}
		for i = 1, math.min(size or 10, #list) do page[i] = list[i] end
		return { GetCurrentPage = function() return page end, IsFinished = true, AdvanceToNextPageAsync = function() end }
	end
	return o
end
R.getHooks.DataStoreService = function(self, k)
	if k == "GetDataStore" then return true, function(_, name, scope) local key = "D:" .. name .. ":" .. tostring(scope); stores[key] = stores[key] or makeStore(name); return stores[key] end end
	if k == "GetOrderedDataStore" then return true, function(_, name, scope) local key = "O:" .. name .. ":" .. tostring(scope); stores[key] = stores[key] or makeStore(name, true); return stores[key] end end
	if k == "GetRequestBudgetForRequestType" then return true, function() return 100 end end
	if k == "GetGlobalDataStore" then return true, function() stores.G = stores.G or makeStore("G"); return stores.G end end
	return false
end
-- Teams
R.getHooks.Teams = function(self, k)
	if k == "GetTeams" then return true, function(s) return s:GetChildren() end end
	return false
end
R.getHooks.Team = function(self, k)
	if k == "GetPlayers" then return true, function(s) local l = {}; for _, p in ipairs(Players:GetPlayers()) do if rawget(p, "_p").Team == s then table.insert(l, p) end end; return l end end
	return false
end

---------------------------------------------------------------- remotes
R.getHooks.RemoteEvent = function(self, k)
	if k == "FireServer" then return true, function(s, ...)
		local ctx = R.CTX
		if ctx.server then error("FireServer can only be called from the client", 2) end
		local args = W.serialize(table.pack(...))
		W.remoteLog(s.Name, ctx.player, args)
		local plr = ctx.player
		W.deliver(function() sigOf(s, "OnServerEvent"):FireFiltered(function(c) return c.server end, plr, table.unpack(args, 1, args.n)) end)
	end end
	if k == "FireClient" then return true, function(s, plr, ...)
		if not R.CTX.server then error("FireClient can only be called from the server", 2) end
		if typeof(plr) ~= "Instance" or plr.ClassName ~= "Player" then error("FireClient: player argument must be a Player object", 2) end
		local args = W.serialize(table.pack(...))
		if W.clientLog then W.clientLog(s.Name, plr, args) end
		W.deliver(function() sigOf(s, "OnClientEvent"):FireFiltered(function(c) return (not c.server) and c.player == plr end, table.unpack(args, 1, args.n)) end)
	end end
	if k == "FireAllClients" then return true, function(s, ...)
		if not R.CTX.server then error("FireAllClients can only be called from the server", 2) end
		local args = W.serialize(table.pack(...))
		if W.clientLog then W.clientLog(s.Name, nil, args) end
		W.deliver(function() sigOf(s, "OnClientEvent"):FireFiltered(function(c) return not c.server end, table.unpack(args, 1, args.n)) end)
	end end
	return false
end
R.getHooks.UnreliableRemoteEvent = R.getHooks.RemoteEvent
function sigOf(inst, k) return inst[k] end
R.getHooks.RemoteFunction = function(self, k)
	if k == "InvokeServer" then return true, function(s, ...)
		local f = rawget(s, "_p").OnServerInvoke
		if not f then return nil end
		local plr = R.CTX.player
		local prev = R.CTX; R.CTX = R.SERVER
		local res = table.pack(pcall(f, plr, table.unpack(W.serialize(table.pack(...)))))
		R.CTX = prev
		if not res[1] then error(res[2], 2) end
		return table.unpack(W.serialize(res), 2, res.n)
	end end
	return false
end
R.getHooks.BindableEvent = function(self, k) if k == "Fire" then return true, function(s, ...) s.Event:Fire(...) end end; return false end
function W.serialize(t)
	local function cp(v, depth)
		if type(v) == "table" and getmetatable(v) == nil then
			if depth > 20 then return nil end
			local o = {}
			for k2, x in pairs(v) do if type(k2) ~= "function" and type(x) ~= "function" then o[k2] = cp(x, depth + 1) end end
			return o
		end
		if type(v) == "function" or type(v) == "thread" then return nil end
		return v
	end
	local out = { n = t.n }
	for i = 1, t.n do out[i] = cp(t[i], 0) end
	return out
end
W.remoteLog = function() end
-- delivery: deferred normally; delayed 150-300ms when chaos mode sets W.chaosDelay
function W.deliver(fn)
	if W.chaosDelay then R.delay(W.chaosDelay(), fn) else R.defer(fn) end
end

---------------------------------------------------------------- spatial queries
local function partInWorld(p) return rawget(p, "_p").Parent ~= nil and p:IsDescendantOf(workspace) end
W.partInWorld = partInWorld
local function filtered(p, params)
	if not params then return true end
	local list = params.FilterDescendantsInstances or {}
	local inList = false
	for _, f in ipairs(list) do if f and (p == f or p:IsDescendantOf(f)) then inList = true; break end end
	local include = params.FilterType == Enum.RaycastFilterType.Include or params.FilterType == Enum.RaycastFilterType.Whitelist
	if include then return inList end
	return not inList
end
-- world part list cache (rebuilt each frame)
local worldParts = {}
function W.refreshParts()
	worldParts = {}
	for p in pairs(R.allParts) do
		if not rawget(p, "_destroyed") and partInWorld(p) then table.insert(worldParts, p) end
	end
	table.sort(worldParts, function(a, b) return rawget(a, "_id") < rawget(b, "_id") end)
end
function W.worldParts() return worldParts end
local function rayBox(p, o, d, maxT)
	local pp = rawget(p, "_p")
	local cf, size = pp.CFrame, pp.Size or Vector3.new(4, 1, 2)
	local lo = cf:PointToObjectSpace(o)
	local ld = cf:VectorToObjectSpace(d)
	local h = size / 2
	local tmin, tmax = 0, maxT
	local nAxis, nSign = nil, 0
	for _, ax in ipairs({ "X", "Y", "Z" }) do
		local oo, dd, hh = lo[ax], ld[ax], h[ax]
		if math.abs(dd) < 1e-12 then
			if oo < -hh or oo > hh then return nil end
		else
			local t1, t2 = (-hh - oo) / dd, (hh - oo) / dd
			local s = -1
			if t1 > t2 then t1, t2 = t2, t1; s = 1 end
			if t1 > tmin then tmin = t1; nAxis = ax; nSign = s end
			if t2 < tmax then tmax = t2 end
			if tmin > tmax then return nil end
		end
	end
	if tmin <= 0 and nAxis == nil then return nil end -- origin inside: Roblox ignores parts that contain the origin
	local nl = Vector3.new(nAxis == "X" and nSign or 0, nAxis == "Y" and nSign or 0, nAxis == "Z" and nSign or 0)
	return tmin, cf:VectorToWorldSpace(nl)
end
W.rayCount = 0
function W.raycast(o, d, params)
	W.rayCount += 1
	if typeof(o) ~= "Vector3" or typeof(d) ~= "Vector3" then error("Raycast: bad arguments", 3) end
	local len = d.Magnitude
	if len < 1e-9 or len ~= len then return nil end
	local dir = d / len
	local best, bestT, bestN = nil, len, nil
	for _, p in ipairs(worldParts) do
		local pp = rawget(p, "_p")
		if pp.CanQuery ~= false and (pp.Transparency == nil or true) and filtered(p, params) then
			-- bounding sphere reject
			local c = pp.CFrame
			local s = pp.Size or Vector3.new(4, 1, 2)
			local rad = s.Magnitude / 2
			local ox, oy, oz = c.x - o.X, c.y - o.Y, c.z - o.Z
			local proj = ox * dir.X + oy * dir.Y + oz * dir.Z
			local dist2 = ox * ox + oy * oy + oz * oz - proj * proj
			if dist2 <= rad * rad and proj >= -rad and proj <= bestT + rad then
				local t, n = rayBox(p, o, dir, bestT)
				if t and t < bestT then best, bestT, bestN = p, t, n end
			end
		end
	end
	if not best then return nil end
	return setmetatable({ Instance = best, Position = o + dir * bestT, Normal = bestN, Distance = bestT, Material = rawget(best, "_p").Material }, { __type = "RaycastResult" })
end
function W.boundsInRadius(pos, r, params)
	local out = {}
	for _, p in ipairs(worldParts) do
		local pp = rawget(p, "_p")
		if pp.CanQuery ~= false and filtered(p, params) then
			local lp = pp.CFrame:PointToObjectSpace(pos)
			local h = (pp.Size or Vector3.new(4, 1, 2)) / 2
			local cx, cy, cz = math.clamp(lp.X, -h.X, h.X), math.clamp(lp.Y, -h.Y, h.Y), math.clamp(lp.Z, -h.Z, h.Z)
			local dx, dy, dz = lp.X - cx, lp.Y - cy, lp.Z - cz
			if dx * dx + dy * dy + dz * dz <= r * r then table.insert(out, p) end
		end
	end
	return out
end
-- RaycastParams / OverlapParams
local function paramsCtor() return { FilterType = Enum.RaycastFilterType.Exclude, FilterDescendantsInstances = {}, IgnoreWater = false, CollisionGroup = "Default", RespectCanCollide = false, MaxParts = 0 } end
W.RaycastParams = { new = paramsCtor }
W.OverlapParams = { new = paramsCtor }

return W
