-- ===== Chaos & lag simulator =====
-- 1) artificial 150-300 ms remote delivery delay (client->server and server->client)
-- 2) duplicate same-frame remote calls
-- 3) player disconnect mid-round / mid-vehicle / mid-action
local C = require("./common")
local R, P, S, W = C.R, C.P, C.S, C.W
local CH = {}

function CH.run(players, opts)
	opts = opts or {}
	local res = { errors = {}, delayed_calls = 0, duplicate_calls = 0, disconnect = nil }
	local rng = C.T.Random.new(777)
	-- wrap RemoteEvent delivery with delay by monkeypatching task dispatch: intercept via remoteLog hooks is not enough,
	-- so delay the *sending thread*: we re-fire from a delayed thread is complex; instead we add latency by deferring
	-- the handler through a wrapper installed on each remote's OnServerEvent? Not possible from outside.
	-- Simpler faithful approach: each FireServer is delayed by queueing the call in a delayed thread.
	local before = #R.errors
	W.chaosDelay = function() return rng:NextNumber(0.15, 0.30) end
	local remotes = C.allRemotes()
	local pl = players[1]
	local ctx = P.clients[pl]
	local fired = 0
	for _, rem in ipairs(remotes) do
		if rem.ClassName ~= "RemoteFunction" then
			local s = rawget(rem, "_sig").OnServerEvent
			if s and #s.conns > 0 then
				for rep = 1, 2 do -- duplicate same-frame calls
					local co = coroutine.create(function() rem:FireServer() end)
					R.resume(co, ctx)
					fired += 1
				end
				res.duplicate_calls += 2
			end
		end
	end
	res.delayed_calls = fired
	P.run(2)
	-- disconnect a player while possibly seated / mid action
	local victim = players[#players]
	if victim and victim.Parent then
		local _, ch = C.root(victim)
		local hum = ch and ch:FindFirstChildOfClass("Humanoid")
		local seated = hum and rawget(hum, "_p").SeatPart ~= nil
		local nm = victim.Name
		P.removePlayer(victim)
		P.run(3)
		res.disconnect = { player = nm, was_seated = seated and true or false }
	end
	P.run(2)
	W.chaosDelay = nil
	for i = before + 1, #R.errors do
		local e = R.errors[i]
		local loc, line = C.errLoc(e)
		table.insert(res.errors, { ctx = e.ctx, msg = tostring(e.msg):sub(1, 240), file = loc, line = line })
	end
	return res
end

return CH
