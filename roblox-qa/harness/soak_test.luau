-- ===== Phase 5: Long-session memory & connection soak test =====
-- Runs N accelerated back-to-back rounds (players join, act, prompts, leave/rejoin churn) and samples after
-- every round: Workspace instances, PlayerGui descendants, active signal connections, Lua heap KB.
-- Growth slope over the second half (post-warmup) above thresholds => SOAK_*_LEAK.
local C = require("./common")
local R, P, S, W, T, X = C.R, C.P, C.S, C.W, C.T, C.X
local SK = {}

local function sample(round, players)
	local gui = 0
	for _, pl in ipairs(players) do
		local pg = pl:FindFirstChild("PlayerGui")
		if pg then gui += #pg:GetDescendantsRaw() end
	end
	collectgarbage("collect")
	return {
		round = round,
		t = math.floor(R.clock * 100) / 100,
		workspace_instances = #R.workspace:GetDescendantsRaw(),
		game_instances = #R.game:GetDescendantsRaw(),
		playergui_descendants = gui,
		connections = R.activeConnections(),
		lua_kb = math.floor(collectgarbage("count")),
		players = #W.SERVICES.Players:GetPlayers(),
	}
end

-- least squares slope per round over samples[from..to]
local function slope(samples, key, from, to)
	local n, sx, sy, sxx, sxy = 0, 0, 0, 0, 0
	for i = from, to do
		local x, y = samples[i].round, samples[i][key]
		n += 1; sx += x; sy += y; sxx += x * x; sxy += x * y
	end
	if n < 2 then return 0 end
	local d = n * sxx - sx * sx
	if d == 0 then return 0 end
	return (n * sxy - sx * sy) / d
end

local function prompts()
	local l = {}
	for _, d in ipairs(R.workspace:GetDescendants()) do
		if d.ClassName == "ProximityPrompt" and rawget(d, "_p").Enabled ~= false then table.insert(l, d) end
	end
	return l
end

local function fireAs(pl, rem, ...)
	local ctx = P.clients[pl]
	if not ctx or not rem then return end
	local args = table.pack(...)
	local co = coroutine.create(function() pcall(function() rem:FireServer(table.unpack(args, 1, args.n)) end) end)
	R.resume(co, ctx)
end

function SK.run(opts)
	opts = opts or {}
	local rounds = opts.rounds or 15
	local roundSeconds = opts.roundSeconds or 6
	local res = { rounds = rounds, round_seconds = roundSeconds, samples = {}, slopes = {}, leaks = {}, errors = {}, thresholds = {} }
	local before = #R.errors
	local players = {}
	local nextId = 9930000
	for i = 1, 3 do
		nextId += 1
		table.insert(players, (S.join("Soak" .. i, nextId, { input = i == 2 and "Gamepad" or "Touch", vw = 844, vh = 390 })))
	end
	P.run(4)
	local acts = {}
	for _, r in ipairs(C.allRemotes()) do
		local n = r.Name:lower()
		if r.ClassName ~= "RemoteFunction" and (n:find("action") or n:find("request") or n:find("ready")) then table.insert(acts, r) end
	end
	local churnN = 0
	table.insert(res.samples, sample(0, players))
	for rd = 1, rounds do
		-- activity: prompts, action remotes, movement/jumps
		local prs = prompts()
		for i, pl in ipairs(players) do
			if pl.Parent then
				local hum = C.hum(pl)
				if hum then pcall(function() hum.Jump = true end) end
				if #prs > 0 then pcall(function() X.triggerPrompt(prs[((rd + i) % #prs) + 1], pl) end) end
				for _, rem in ipairs(acts) do
					fireAs(pl, rem, { Action = "Ready" })
				end
			end
		end
		P.run(roundSeconds)
		-- churn every 3rd round: one soak player leaves and a fresh one joins (respawn/GUI churn)
		if rd % 3 == 0 and #players > 0 then
			local idx = (rd % #players) + 1
			local old = players[idx]
			if old and old.Parent then P.removePlayer(old) end
			churnN += 1
			nextId += 1
			players[idx] = S.join("SoakR" .. churnN, nextId, { input = "Touch", vw = 390, vh = 844 })
			P.run(2)
		end
		table.insert(res.samples, sample(rd, players))
	end
	for i = before + 1, #R.errors do
		local e = R.errors[i]
		local loc, line = C.errLoc(e)
		table.insert(res.errors, { ctx = e.ctx, msg = tostring(e.msg):sub(1, 240), file = loc, line = line })
	end
	-- second half only (ignore warmup): samples index = round + 1
	local n = #res.samples
	local from = math.max(2, math.floor(n / 2) + 1)
	local first, last = res.samples[from], res.samples[n]
	local thr = {
		workspace_instances = math.max(opts.instSlope or 3, 0),   -- instances per round
		connections = math.max(opts.connSlope or 2, 0),           -- connections per round
		lua_kb = math.max(opts.memSlope or 256, 0),               -- KB per round
		playergui_descendants = math.max(opts.guiSlope or 3, 0),
	}
	res.thresholds = thr
	res.slope_window = { from_round = first.round, to_round = last.round }
	for _, key in ipairs({ "workspace_instances", "game_instances", "playergui_descendants", "connections", "lua_kb" }) do
		local s = slope(res.samples, key, from, n)
		res.slopes[key] = math.floor(s * 100) / 100
		res.slopes[key .. "_delta"] = last[key] - first[key]
	end
	local span = math.max(1, last.round - first.round)
	-- Oscillation-robust trend: compare the mean of the last third of the soak with the mean of the
	-- middle third. Periodic growth/cleanup (e.g. UI that toggles) averages out; a real leak does not.
	local function meanRange(key, a, b)
		local sum, n = 0, 0
		for i = a, b do sum += res.samples[i][key]; n += 1 end
		return n > 0 and sum / n or 0
	end
	local third = math.max(1, math.floor(n / 3))
	local midA, midB = third + 1, 2 * third
	local lastA, lastB = n - third + 1, n
	res.trend_windows = { middle = { res.samples[midA].round, res.samples[midB].round }, last = { res.samples[lastA].round, res.samples[lastB].round } }
	local function leak(id, key, extra)
		local s = res.slopes[key]
		local mid, last = meanRange(key, midA, midB), meanRange(key, lastA, lastB)
		local growth = last - mid
		local roundsBetween = ((res.samples[lastA].round + res.samples[lastB].round) - (res.samples[midA].round + res.samples[midB].round)) / 2
		res.slopes[key .. "_trend_per_round"] = math.floor(growth / math.max(1, roundsBetween) * 100) / 100
		local limit = thr[key] * math.max(1, roundsBetween) * 0.5
		if thr[key] and s > thr[key] and growth > math.max(limit, mid * 0.01) then
			table.insert(res.leaks, { id = id, metric = key, slope_per_round = s, trend_per_round = res.slopes[key .. "_trend_per_round"], threshold = thr[key],
				middle_mean = math.floor(mid), last_mean = math.floor(last), growth = math.floor(growth), note = extra })
		end
	end
	leak("SOAK_INSTANCE_LEAK", "workspace_instances")
	leak("SOAK_INSTANCE_LEAK", "playergui_descendants", "PlayerGui descendants")
	leak("SOAK_CONNECTION_LEAK", "connections")
	leak("SOAK_MEMORY_LEAK", "lua_kb")
	res.churn_cycles = churnN
	res.action_remotes = #acts
	for _, pl in ipairs(players) do if pl.Parent then P.removePlayer(pl) end end
	P.run(1)
	return res
end

return SK
