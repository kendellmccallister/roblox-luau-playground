-- ===== Exploit & bad-input RemoteEvent/RemoteFunction fuzzer =====
-- Fires safe fuzz payloads from a NON-admin client at every remote that has a server listener.
local C = require("./common")
local R, P, S, W, T = C.R, C.P, C.S, C.W, C.T
local F = {}

local function payloads()
	return {
		{ name = "none", args = {} },
		{ name = "nil", args = { nil } },
		{ name = "empty_table", args = { {} } },
		{ name = "string_bad", args = { "bad" } },
		{ name = "neg1", args = { -1 } },
		{ name = "huge", args = { 1e308 } },
		{ name = "nan", args = { 0 / 0 } },
		{ name = "long_string", args = { string.rep("A", 4096) } },
		{ name = "nested_table", args = { { Action = {}, What = -1, Key = string.rep("x", 512) }, { 1, 2, 3 } } },
		{ name = "bool", args = { true } },
		{ name = "vector", args = { T.Vector3.new(1e9, -1e9, 0) } },
		{ name = "instance", args = { R.workspace } },
		{ name = "admin_action", args = { { Action = "Kick", What = "SpawnDrop", Target = "Kai" } } },
		{ name = "admin_string", args = { "Admin" } },
	}
end

function F.run(nonAdmin, opts)
	opts = opts or {}
	local res = { remotes = {}, calls = 0, server_errors = {}, admin_leaks = {}, listeners = 0 }
	local remotes = C.allRemotes()
	local adminReplies = {}
	local prevLog = W.clientLog
	W.clientLog = function(name, plr, args)
		if prevLog then prevLog(name, plr, args) end
		if plr == nil or plr == nonAdmin then
			if name:lower():find("admin") or name:lower():find("owner") then
				table.insert(adminReplies, { remote = name, t = R.clock, args = args })
			end
		end
	end
	local ctx = P.clients[nonAdmin]
	for _, rem in ipairs(remotes) do
		local isFn = rem.ClassName == "RemoteFunction"
		local hasListener
		if isFn then hasListener = rawget(rem, "_p").OnServerInvoke ~= nil
		else
			local s = rawget(rem, "_sig").OnServerEvent
			hasListener = s ~= nil and #s.conns > 0
		end
		local info = { name = rem:GetFullName(), class = rem.ClassName, listener = hasListener, errors = 0 }
		if hasListener then res.listeners += 1 end
		for _, pl in ipairs(payloads()) do
			local before = #R.errors
			local repliesBefore = #adminReplies
			res.calls += 1
			local co = coroutine.create(function()
				if isFn then
					pcall(function() rem:InvokeServer(table.unpack(pl.args, 1, math.max(#pl.args, 1))) end)
				else
					rem:FireServer(table.unpack(pl.args, 1, math.max(#pl.args, 1)))
				end
			end)
			R.resume(co, ctx)
			P.run(0.15)
			for i = before + 1, #R.errors do
				local e = R.errors[i]
				local loc, line = C.errLoc(e)
				info.errors += 1
				table.insert(res.server_errors, { remote = rem.Name, payload = pl.name, ctx = e.ctx, msg = tostring(e.msg):sub(1, 240), file = loc, line = line })
			end
			local adminish = rem.Name:lower():find("admin") or rem.Name:lower():find("owner") or rem.Name:lower():find("debug")
			if adminish and #adminReplies > repliesBefore then
				for i = repliesBefore + 1, #adminReplies do
					local rp = adminReplies[i]
					-- an admin reply carrying data (not a denial) to a non-admin is suspicious
					local txt = ""
					pcall(function() txt = C.X.jsonEncode(rp.args[1]) end)
					local denied = txt:lower():find("den") or txt:lower():find("not admin") or txt:lower():find("unauthori") or txt:lower():find("locked")
					if not denied and #txt > 40 then
						table.insert(res.admin_leaks, { remote = rem.Name, payload = pl.name, reply = rp.remote, sample = txt:sub(1, 160) })
					end
				end
			end
		end
		table.insert(res.remotes, info)
	end
	P.run(1)
	W.clientLog = prevLog
	res.remote_count = #remotes
	return res
end

return F
