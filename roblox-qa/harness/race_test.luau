-- ===== Phase 5: Multi-player race-condition tester =====
-- 4 concurrent players (RaceA..RaceD) trigger same-tick conflicts:
--   1) all 4 trigger the same ProximityPrompt / pickup on the exact same tick
--   2) all 4 fire shop/economy purchase remotes on the same tick
--   3) one player disconnects on the same tick another joins and fires a round/interaction remote
-- Checks: 0 uncaught server errors (RACE_ERROR), no stuck match state, no obvious duplication (RACE_DUPLICATION).
local C = require("./common")
local R, P, S, W, T, X = C.R, C.P, C.S, C.W, C.T, C.X
local RC = {}

local CUR = { coins = 1, gems = 1, scrap = 1, cash = 1, money = 1, matchscrap = 1 }
local latest = {}
local function scanPush(v, depth, out)
	if type(v) ~= "table" or depth > 3 then return end
	for k, x in pairs(v) do
		if type(k) == "string" and type(x) == "number" and CUR[k:lower()] then out[k] = x end
		if type(k) == "string" and k == "Owned" and type(x) == "table" then
			local n = 0; for _ in pairs(x) do n += 1 end
			out["OwnedCount"] = n
		end
		if type(x) == "table" then scanPush(x, depth + 1, out) end
	end
end

local function wallet(pl)
	local out = {}
	local ls = pl:FindFirstChild("leaderstats")
	if ls then
		for _, v in ipairs(ls:GetChildren()) do
			if (v.ClassName == "IntValue" or v.ClassName == "NumberValue") then out["ls." .. v.Name] = tonumber(v.Value) or 0 end
		end
	end
	for k, v in pairs(pl:GetAttributes()) do if type(v) == "number" and CUR[k:lower()] then out["attr." .. k] = v end end
	for k, v in pairs(latest[pl] or {}) do out["data." .. k] = v end
	local bp = pl:FindFirstChild("Backpack")
	if bp then local n = 0; for _, t in ipairs(bp:GetChildren()) do if t.ClassName == "Tool" then n += 1 end end; out["backpack_tools"] = n end
	local ch = rawget(pl, "_p").Character
	if ch then local n = 0; for _, t in ipairs(ch:GetChildren()) do if t.ClassName == "Tool" then n += 1 end end; out["held_tools"] = n end
	return out
end

local function errsSince(before, label, out)
	for i = before + 1, #R.errors do
		local e = R.errors[i]
		local loc, line = C.errLoc(e)
		table.insert(out, { scenario = label, ctx = e.ctx, msg = tostring(e.msg):sub(1, 240), file = loc, line = line })
	end
end

local function prompts()
	local l = {}
	for _, d in ipairs(R.workspace:GetDescendants()) do
		if d.ClassName == "ProximityPrompt" and rawget(d, "_p").Enabled ~= false then table.insert(l, d) end
	end
	return l
end

local function fireAs(pl, rem, args)
	local ctx = P.clients[pl]
	if not ctx then return end
	local co = coroutine.create(function()
		pcall(function()
			if rem.ClassName == "RemoteFunction" then rem:InvokeServer(table.unpack(args, 1, #args))
			else rem:FireServer(table.unpack(args, 1, #args)) end
		end)
	end)
	R.resume(co, ctx)
end

local function findRemote(names)
	local all = C.allRemotes()
	for _, want in ipairs(names) do
		for _, r in ipairs(all) do if r.Name == want then return r end end
	end
	for _, want in ipairs(names) do
		for _, r in ipairs(all) do if r.Name:lower():find(want:lower(), 1, true) then return r end end
	end
	return nil
end

local function stateSnapshot()
	local s = {}
	for k, v in pairs(R.workspace:GetAttributes()) do s["ws." .. k] = tostring(v) end
	local gs = W.SERVICES.ReplicatedStorage:FindFirstChild("GameState")
	if gs then
		for _, v in ipairs(gs:GetChildren()) do if v:IsA("ValueBase") then s["gs." .. v.Name] = tostring(v.Value) end end
		for k, v in pairs(gs:GetAttributes()) do s["gs." .. k] = tostring(v) end
	end
	return s
end

local function shopItemNames()
	local names = {}
	local cfg = W.SERVICES.ReplicatedStorage:FindFirstChild("Shared")
	cfg = cfg and cfg:FindFirstChild("Config")
	local m = cfg and R.SERVER.modules and R.SERVER.modules[cfg]
	local v = m and m.value
	if type(v) == "table" and type(v.ShopItems) == "table" then
		for k in pairs(v.ShopItems) do if type(k) == "string" then table.insert(names, k) end end
	end
	table.sort(names)
	return names
end

function RC.run(opts)
	opts = opts or {}
	local res = { players = {}, scenarios = {}, errors = {}, duplications = {}, stuck = {}, prompts_found = 0 }
	local prevLog = W.clientLog
	W.clientLog = function(name, plr, args)
		if prevLog then prevLog(name, plr, args) end
		if plr then
			local o = latest[plr] or {}
			for i = 1, (args.n or #args) do scanPush(args[i], 0, o) end
			latest[plr] = o
		end
	end
	local names = { "RaceA", "RaceB", "RaceC", "RaceD" }
	local racers = {}
	for i, n in ipairs(names) do
		local pl = S.join(n, 9920000 + i, { input = i % 2 == 0 and "Gamepad" or "Keyboard", vw = 1920, vh = 1080 })
		table.insert(racers, pl)
	end
	P.run(5)
	local req = findRemote({ "RequestData" })
	if req then for _, pl in ipairs(racers) do fireAs(pl, req, {}) end end
	P.run(1.5)
	for _, pl in ipairs(racers) do table.insert(res.players, { name = pl.Name, spawned = C.pos(pl) ~= nil, wallet = wallet(pl) }) end

	------------------------------------------------------------------ 1) same-tick prompt race
	local prs = prompts()
	res.prompts_found = #prs
	local sc1 = { name = "same_tick_prompt", prompts_tried = 0, triggers = 0, details = {} }
	local before = #R.errors
	local wBefore = {}
	for _, pl in ipairs(racers) do wBefore[pl] = wallet(pl) end
	local toolsBefore = 0
	for _, pl in ipairs(racers) do toolsBefore += (wBefore[pl].backpack_tools or 0) + (wBefore[pl].held_tools or 0) end
	for pi = 1, math.min(#prs, opts.maxPrompts or 6) do
		local pr = prs[pi]
		if pr.Parent then
			-- move everyone next to the prompt so distance checks pass for all four
			local host = pr.Parent
			if host:IsA("Attachment") then host = host.Parent end
			if host and host:IsA("BasePart") then
				for _, pl in ipairs(racers) do
					local root = C.root(pl)
					if root then pcall(function() root.CFrame = host.CFrame + T.Vector3.new(0, 3, 2) end) end
				end
			end
			P.run(0.3)
			local ok = 0
			for _, pl in ipairs(racers) do -- same tick: no P.step between triggers
				local good = pcall(function() if X.triggerPrompt(pr, pl) then ok += 1 end end)
			end
			sc1.prompts_tried += 1
			sc1.triggers += ok
			P.run(1.0)
			table.insert(sc1.details, { prompt = pr:GetFullName(), triggered_by = ok, still_exists = pr.Parent ~= nil })
		end
	end
	P.run(1)
	errsSince(before, sc1.name, res.errors)
	local toolsAfter = 0
	local carry = {}
	for _, pl in ipairs(racers) do
		local w = wallet(pl)
		toolsAfter += (w.backpack_tools or 0) + (w.held_tools or 0)
		for k, v in pairs(pl:GetAttributes()) do
			if k:lower():find("carrying") and v == true then carry[k] = (carry[k] or 0) + 1 end
		end
		-- currency must never go negative from a race
		for k, v in pairs(w) do if type(v) == "number" and v < 0 then table.insert(res.duplications, { scenario = sc1.name, kind = "negative " .. k, player = pl.Name, value = v }) end end
	end
	sc1.tools_before, sc1.tools_after = toolsBefore, toolsAfter
	sc1.carrying_counts = carry
	table.insert(res.scenarios, sc1)

	------------------------------------------------------------------ 2) same-tick purchase race
	local sc2 = { name = "same_tick_purchase", remotes = {}, attempts = 0 }
	before = #R.errors
	local buy = {}
	for _, r in ipairs(C.allRemotes()) do
		local n = r.Name:lower()
		if r.ClassName ~= "RemoteFunction" and (n:find("buy") or n:find("purchase") or n:find("shop")) and not n:find("open") then table.insert(buy, r) end
	end
	local items = shopItemNames()
	sc2.shop_items_known = #items
	local wb = {}
	for _, pl in ipairs(racers) do wb[pl] = wallet(pl) end
	for _, rem in ipairs(buy) do
		table.insert(sc2.remotes, rem.Name)
		local argSets = { { items[1] or "Item1" }, { items[2] or items[1] or "Item1" } }
		for rep = 1, 3 do
			for _, a in ipairs(argSets) do
				for _, pl in ipairs(racers) do fireAs(pl, rem, a) end -- same tick
				sc2.attempts += 4
			end
			-- also race different items per player
			for i, pl in ipairs(racers) do fireAs(pl, rem, { items[i] or items[1] or "Item1" }) end
			sc2.attempts += 4
			P.run(0.4)
		end
	end
	P.run(1.5)
	errsSince(before, sc2.name, res.errors)
	sc2.wallet_changes = {}
	for _, pl in ipairs(racers) do
		local wa = wallet(pl)
		local ch = {}
		for k, v in pairs(wa) do
			local b = wb[pl][k]
			if b ~= nil and b ~= v then ch[k] = { before = b, after = v } end
			if type(v) == "number" and v < 0 and (k:find("Coins") or k:find("Gems") or k:find("Scrap") or k:find("Cash")) then
				table.insert(res.duplications, { scenario = sc2.name, kind = "negative balance " .. k, player = pl.Name, value = v })
			end
		end
		sc2.wallet_changes[pl.Name] = ch
	end
	table.insert(res.scenarios, sc2)

	------------------------------------------------------------------ 3) disconnect + join + remote on the same tick
	local sc3 = { name = "disconnect_join_same_tick" }
	before = #R.errors
	local stBefore = stateSnapshot()
	local leaver = racers[1]
	sc3.leaver = leaver.Name
	local act = findRemote({ "PortalAction", "LobbyAction", "GameplayAction", "Ready" })
	sc3.remote = act and act.Name or nil
	P.removePlayer(leaver) -- PlayerRemoving now
	local joiner = S.join("RaceE", 9920005, { input = "Touch", vw = 844, vh = 390 }) -- PlayerAdded same tick
	sc3.joiner = joiner.Name
	for _, pl in ipairs({ racers[2], racers[3], racers[4], joiner }) do
		if act then
			fireAs(pl, act, { { Action = "Ready" } })
			fireAs(pl, act, { "Ready" })
		end
	end
	for _, pr in ipairs(prompts()) do
		pcall(function() X.triggerPrompt(pr, racers[2]) end)
		break
	end
	P.run(6)
	errsSince(before, sc3.name, res.errors)
	sc3.joiner_spawned = C.pos(joiner) ~= nil
	sc3.leaver_removed = leaver.Parent == nil
	local stAfter = stateSnapshot()
	sc3.state_before, sc3.state_after = stBefore, stAfter
	if not sc3.joiner_spawned then table.insert(res.stuck, { scenario = sc3.name, kind = "joiner never spawned a character" }) end
	if not sc3.leaver_removed then table.insert(res.stuck, { scenario = sc3.name, kind = "leaving player still parented" }) end
	-- players still present must have characters
	for _, pl in ipairs(W.SERVICES.Players:GetPlayers()) do
		if not C.pos(pl) and W.SERVICES.Players.CharacterAutoLoads ~= false then
			table.insert(res.stuck, { scenario = sc3.name, kind = "player without character after churn", player = pl.Name })
		end
	end
	table.insert(res.scenarios, sc3)
	W.clientLog = prevLog
	res.error_count = #res.errors
	return res
end

return RC
