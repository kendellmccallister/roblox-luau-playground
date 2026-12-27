-- ===== Multi-round memory leak & cleanup watch =====
local C = require("./common")
local R, P, W = C.R, C.P, C.W
local L = {}

function L.snapshot(players)
	local parts, models, loose = C.countParts()
	local inst = #R.game:GetDescendantsRaw()
	local attrs = {}
	for _, pl in ipairs(players) do
		local a = {}
		for k, v in pairs(pl:GetAttributes()) do a[k] = tostring(v) end
		attrs[pl.Name] = a
	end
	local top = {}
	for _, c in ipairs(R.workspace:GetChildren()) do
		top[c.Name] = (top[c.Name] or 0) + #c:GetDescendantsRaw() + 1
	end
	return { t = R.clock, parts = parts, models = models, unanchored = loose, instances = inst, connections = R.activeConnections(), attrs = attrs, top = top }
end

function L.compare(snaps)
	local res = { rounds = #snaps, samples = {}, leaks = {} }
	for i, s in ipairs(snaps) do
		table.insert(res.samples, { round = i - 1, t = s.t, parts = s.parts, models = s.models, instances = s.instances, connections = s.connections, unanchored = s.unanchored })
	end
	if #snaps >= 3 then
		local a, b = snaps[2], snaps[#snaps] -- compare end of round 1 vs end of last round
		local function chk(metric, tol)
			local d = b[metric] - a[metric]
			if d > tol then table.insert(res.leaks, { metric = metric, before = a[metric], after = b[metric], delta = d }) end
		end
		chk("instances", math.max(25, a.instances * 0.05))
		chk("parts", math.max(25, a.parts * 0.05))
		chk("connections", math.max(20, a.connections * 0.10))
		local grown = {}
		for k, v in pairs(b.top) do
			local prev = a.top[k] or 0
			if v - prev > 20 then table.insert(grown, { name = k, before = prev, after = v }) end
		end
		res.grown_workspace_children = grown
		local stuck = {}
		for name, a2 in pairs(b.attrs) do
			local a1 = a.attrs[name] or {}
			for k, v in pairs(a2) do
				if a1[k] == nil and (k:lower():find("round") or k:lower():find("ingame") or k:lower():find("carry")) then
					table.insert(stuck, { player = name, attr = k, value = v })
				end
			end
		end
		res.new_round_attrs = stuck
	end
	return res
end

return L
