-- ===== QA runtime extensions: CollectionService tags, BadgeService (injectable errors), Marketplace,
-- ProximityPrompt, InputAction, spatial queries, JSON, diagnostics =====
local R = require("./runtime")
local W = require("./world")
local T = R.T
local Vector3, CFrame, Enum = T.Vector3, T.CFrame, T.Enum
local new = R.new
local X = {}

---------------------------------------------------------------- CollectionService
local CS = W.SERVICES.CollectionService
local added, removed = {}, {}
R.getHooks.CollectionService = function(self, k)
	if k == "GetTagged" then return true, function(_, tag)
		local out = {}
		for _, root in ipairs({ R.game }) do
			for _, d in ipairs(root:GetDescendants()) do if d:HasTag(tag) then table.insert(out, d) end end
		end
		return out
	end end
	if k == "AddTag" then return true, function(_, inst, tag)
		if not inst:HasTag(tag) then inst:AddTag(tag); if added[tag] then added[tag]:Fire(inst) end end
	end end
	if k == "RemoveTag" then return true, function(_, inst, tag)
		if inst:HasTag(tag) then inst:RemoveTag(tag); if removed[tag] then removed[tag]:Fire(inst) end end
	end end
	if k == "HasTag" then return true, function(_, inst, tag) return inst:HasTag(tag) end end
	if k == "GetTags" then return true, function(_, inst) return inst:GetTags() end end
	if k == "GetInstanceAddedSignal" then return true, function(_, tag) added[tag] = added[tag] or R.newSignal("tag+"); return added[tag] end end
	if k == "GetInstanceRemovedSignal" then return true, function(_, tag) removed[tag] = removed[tag] or R.newSignal("tag-"); return removed[tag] end end
	if k == "GetAllTags" then return true, function() return {} end end
	return false
end

---------------------------------------------------------------- BadgeService with injectable failures
X.badge = { fail = nil, awarded = {}, calls = 0 }
local BS = W.SERVICES.BadgeService
R.getHooks.BadgeService = function(self, k)
	if k == "AwardBadge" or k == "AwardBadgeAsync" then return true, function(_, userId, badgeId)
		X.badge.calls += 1
		if X.badge.fail then error(X.badge.fail, 2) end
		if type(badgeId) ~= "number" or badgeId <= 0 then error("BadgeService: invalid badge id " .. tostring(badgeId), 2) end
		X.badge.awarded[tostring(userId) .. ":" .. tostring(badgeId)] = true
		return true
	end end
	if k == "UserHasBadgeAsync" then return true, function(_, userId, badgeId)
		if X.badge.fail then error(X.badge.fail, 2) end
		return X.badge.awarded[tostring(userId) .. ":" .. tostring(badgeId)] == true
	end end
	if k == "GetBadgeInfoAsync" then return true, function(_, id) if X.badge.fail then error(X.badge.fail, 2) end; return { Name = "Badge" .. tostring(id), IsEnabled = true } end end
	if k == "CheckUserBadgesAsync" then return true, function() return {} end end
	return false
end

---------------------------------------------------------------- MarketplaceService
X.market = { prompts = 0 }
R.getHooks.MarketplaceService = function(self, k)
	if k == "UserOwnsGamePassAsync" or k == "PlayerOwnsAsset" or k == "PlayerOwnsAssetAsync" then return true, function() return false end end
	if k == "PromptProductPurchase" or k == "PromptGamePassPurchase" or k == "PromptPurchase" or k == "PromptPremiumPurchase" then
		return true, function() X.market.prompts += 1 end
	end
	if k == "GetProductInfo" then return true, function() return { Name = "Product", PriceInRobux = 0, IsForSale = true } end end
	if k == "PromptProductPurchaseFinished" or k == "PromptGamePassPurchaseFinished" or k == "PromptPurchaseFinished" then return false end
	return false
end

---------------------------------------------------------------- HttpService JSON (real encoder/decoder-lite)
local HttpService = W.SERVICES.HttpService
local function jenc(v, depth)
	depth = depth or 0
	if depth > 40 then return "null" end
	local t = type(v)
	if v == nil then return "null" end
	if t == "boolean" then return tostring(v) end
	if t == "number" then if v ~= v or v == math.huge or v == -math.huge then return "null" end; return string.format("%.14g", v) end
	if t == "string" then return '"' .. v:gsub('[%c"\\]', function(c) local m = { ['"'] = '\\"', ['\\'] = '\\\\', ['\n'] = '\\n', ['\r'] = '\\r', ['\t'] = '\\t' }; return m[c] or string.format('\\u%04x', c:byte()) end) .. '"' end
	if t == "table" then
		local n, isArr = 0, true
		for k in pairs(v) do n += 1; if type(k) ~= "number" then isArr = false end end
		if isArr and n == #v then
			local o = {}; for i = 1, #v do o[i] = jenc(v[i], depth + 1) end
			return "[" .. table.concat(o, ",") .. "]"
		end
		local o = {}; for k, x in pairs(v) do if type(x) ~= "function" then table.insert(o, jenc(tostring(k)) .. ":" .. jenc(x, depth + 1)) end end
		return "{" .. table.concat(o, ",") .. "}"
	end
	if t == "userdata" or T.typeof(v) ~= t then
		local ok, s = pcall(tostring, v); return jenc(ok and s or "userdata")
	end
	return "null"
end
X.jsonEncode = jenc
local function jdec(s)
	local i = 1
	local function skip() while i <= #s and s:sub(i, i):match("%s") do i += 1 end end
	local val
	local function str()
		i += 1; local o = {}
		while i <= #s do
			local c = s:sub(i, i)
			if c == '"' then i += 1; return table.concat(o) end
			if c == "\\" then
				local e = s:sub(i + 1, i + 1)
				local m = { n = "\n", t = "\t", r = "\r", b = "\b", f = "\f" }
				if e == "u" then local h = tonumber(s:sub(i + 2, i + 5), 16) or 63; table.insert(o, h < 128 and string.char(h) or "?"); i += 6
				else table.insert(o, m[e] or e); i += 2 end
			else table.insert(o, c); i += 1 end
		end
		error("bad json string")
	end
	val = function()
		skip()
		local c = s:sub(i, i)
		if c == '"' then return str() end
		if c == "{" then
			i += 1; local o = {}; skip()
			if s:sub(i, i) == "}" then i += 1; return o end
			while true do
				skip(); local k = str(); skip(); i += 1
				o[k] = val(); skip()
				local d = s:sub(i, i); i += 1
				if d == "}" then return o end
			end
		end
		if c == "[" then
			i += 1; local o = {}; skip()
			if s:sub(i, i) == "]" then i += 1; return o end
			while true do
				table.insert(o, val()); skip()
				local d = s:sub(i, i); i += 1
				if d == "]" then return o end
			end
		end
		if s:sub(i, i + 3) == "true" then i += 4; return true end
		if s:sub(i, i + 4) == "false" then i += 5; return false end
		if s:sub(i, i + 3) == "null" then i += 4; return nil end
		local num = s:match("^-?%d+%.?%d*[eE]?[-+]?%d*", i)
		if num and #num > 0 then i += #num; return tonumber(num) end
		error("bad json at " .. i)
	end
	return val()
end
X.jsonDecode = jdec
R.getHooks.HttpService = function(self, k)
	if k == "JSONEncode" then return true, function(_, v) return jenc(v) end end
	if k == "JSONDecode" then return true, function(_, s) return jdec(s) end end
	if k == "GenerateGUID" then return true, function(_, braces) local g = ("%08x-%04x-4%03x-%04x-%012x"):format(math.random(0, 2^31), math.random(0, 65535), math.random(0, 4095), math.random(0, 65535), math.random(0, 2^31)); return braces == false and g or ("{" .. g .. "}") end end
	if k == "UrlEncode" then return true, function(_, s) return (tostring(s):gsub("[^%w%-_%.~]", function(c) return ("%%%02X"):format(c:byte()) end)) end end
	if k == "GetAsync" or k == "RequestAsync" then return true, function() error("HTTP requests are not available offline", 2) end end
	return false
end

---------------------------------------------------------------- ProximityPrompt
R.ctors.ProximityPrompt = function(p)
	local q = rawget(p, "_p")
	q.Enabled = true; q.HoldDuration = 0; q.MaxActivationDistance = 10; q.ActionText = "Interact"; q.ObjectText = ""
end
X.prompts = {}
function X.triggerPrompt(prompt, player, opts)
	if prompt.Enabled == false then return false end
	local hold = prompt.HoldDuration or 0
	prompt.PromptButtonHoldBegan:Fire(player)
	-- Hold prompts would wait HoldDuration between HoldBegan and Triggered, but callers
	-- (race_test, soak_test, squad_playtest) invoke this inside pcall, where yielding throws
	-- "thread yielded unexpectedly" and kills the simulator. Complete the hold synchronously.
	-- NOTE: this Luau build reports coroutine.isyieldable() == true even inside pcall, so it
	-- cannot be used to detect a non-yieldable context; hold prompts are completed
	-- synchronously (Began -> Ended -> Triggered) and the hold time is not simulated.
	if hold > 0 and opts == "wait" and coroutine.isyieldable() then R.wait(hold) end
	prompt.PromptButtonHoldEnded:Fire(player)
	prompt.Triggered:Fire(player)
	table.insert(X.prompts, { name = prompt:GetFullName(), player = player.Name, t = R.clock })
	return true
end

---------------------------------------------------------------- InputAction system (inert but constructible)
R.getHooks.InputAction = function(self, k)
	if k == "GetState" then return true, function() local t = rawget(self, "_p").Type; return (t and tostring(t):find("Bool")) and false or 0 end end
	if k == "Fire" then return true, function() end end
	return false
end

---------------------------------------------------------------- spatial queries: better blockcast / spherecast
local function shapeCast(cf, size, dir, params, radius)
	-- sample rays across the shape cross-section; good enough for obstacle checks
	local len = dir.Magnitude
	if len < 1e-9 then return nil end
	local d = dir / len
	local best = nil
	local half = size and size / 2 or Vector3.new(radius or 0, radius or 0, radius or 0)
	local offs = { Vector3.zero }
	if half.Magnitude > 0.01 then
		for _, sx in ipairs({ -1, 1 }) do for _, sy in ipairs({ -1, 1 }) do
			table.insert(offs, cf:VectorToWorldSpace(Vector3.new(sx * half.X, sy * half.Y, 0)))
		end end
	end
	for _, o in ipairs(offs) do
		local origin = cf.Position + o
		local r = W.raycast(origin, dir + d * (half.Z or 0), params)
		if r and (not best or r.Distance < best.Distance) then best = r end
	end
	return best
end
X.shapeCast = shapeCast
local baseWsHook = R.getHooks.Workspace
R.getHooks.Workspace = function(self, k)
	if k == "Blockcast" then return true, function(_, cf, size, dir, params) return shapeCast(cf, size, dir, params) end end
	if k == "Spherecast" then return true, function(_, pos, radius, dir, params) return shapeCast(CFrame.new(pos), nil, dir, params, radius) end end
	if k == "Shapecast" then return true, function(_, part, dir, params) return shapeCast(part.CFrame, part.Size, dir, params) end end
	if k == "GetPartBoundsInBox" then return true, function(_, cf, size, p) return W.boundsInRadius(cf.Position, (size or Vector3.new(4, 4, 4)).Magnitude / 2, p) end end
	if k == "GetPartsInPart" or k == "GetTouchingParts" then return true, function(_, part, p) return W.boundsInRadius(part.Position, (part.Size or Vector3.new(4, 1, 2)).Magnitude / 2, p) end end
	return baseWsHook(self, k)
end

---------------------------------------------------------------- server-only service access from clients
-- Clients may hold a reference to ServerStorage/ServerScriptService but see no children (handled by runtime boundary).
X.diag = function()
	local sp, cp = {}, {}
	for _, v in pairs(R.boundary.serverProbes) do table.insert(sp, v) end
	for _, v in pairs(R.boundary.clientProbes) do table.insert(cp, v) end
	return sp, cp
end

---------------------------------------------------------------- PathfindingService (straight-line stub; harness has no navmesh)
do
	local PFS = W.SERVICES.PathfindingService
	R.getHooks.PathfindingService = function(self, k)
		if k == "CreatePath" then
			return true, function()
				local path = { _status = "NoPath", _wps = {} }
				path.Blocked = R.newSignal and R.newSignal("Blocked") or nil
				function path:ComputeAsync(a, b)
					local pa = typeof(a) == "Instance" and a.Position or a
					local pb = typeof(b) == "Instance" and b.Position or b
					self._wps = { { Position = pa, Action = Enum.PathWaypointAction.Walk }, { Position = pb, Action = Enum.PathWaypointAction.Walk } }
					self._status = "Success"
				end
				function path:GetWaypoints() return self._wps end
				function path:CheckOcclusionAsync() return 0 end
				return setmetatable(path, { __index = function(t, key)
					if key == "Status" then return Enum.PathStatus[rawget(t, "_status")] end
					return rawget(t, key)
				end })
			end
		end
		return false
	end
end

return X
