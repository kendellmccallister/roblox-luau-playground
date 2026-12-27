-- ===== AI squad play-test: Kai, Rook, Sage, Wren =====
-- Generic behaviour: explore toward points of interest (ProximityPrompts, seats/vehicles, loose objects,
-- other players), jump over low obstacles, detour around walls, trigger prompts, sit in seats and drive.
-- Records per-frame positions for replay + detects stuck spawns, teleports, wedges and loose-object pileups.
local C = require("./common")
local R, P, S, W, T, X = C.R, C.P, C.S, C.W, C.T, C.X
local Vector3, CFrame = T.Vector3, T.CFrame
local Q = {}

local NAMES = { { "Kai", "Keyboard", 1920, 1080 }, { "Rook", "Gamepad", 1920, 1080 }, { "Sage", "Touch", 390, 844 }, { "Wren", "Touch", 844, 390 } }

local function pois()
	local list = {}
	for _, d in ipairs(R.workspace:GetDescendants()) do
		if d.ClassName == "ProximityPrompt" and rawget(d, "_p").Enabled ~= false then
			local p = d.Parent
			if p and p:IsA("Attachment") then p = p.Parent end
			if p and p:IsA("BasePart") then table.insert(list, { kind = "prompt", part = p, prompt = d }) end
		elseif d:IsA("BasePart") and (d.Name == "QueueZone" or d.Name:match("LaunchPad") or d.Name:match("QueuePad") or d:GetAttribute("QueueMode") ~= nil) then
			table.insert(list, { kind = "zone", part = d })
		elseif (d.ClassName == "VehicleSeat" or d.ClassName == "Seat") and d.Occupant == nil then
			table.insert(list, { kind = "seat", part = d })
		elseif d:IsA("BasePart") and not d.Anchored and d.Parent and d.Parent ~= R.workspace.Terrain then
			local m = d.Parent
			if not P.isCharPart(d) and not d:FindFirstAncestorWhichIsA("Tool") then
				table.insert(list, { kind = "loose", part = d })
			end
		end
	end
	return list
end

local function readyRemote()
	local rs = W.SERVICES.ReplicatedStorage
	local f = rs:FindFirstChild("Remotes") or rs
	return f:FindFirstChild("PortalAction") or f:FindFirstChild("Ready") or f:FindFirstChild("ReadyAction")
end

local function hex(c) return string.format("%02x%02x%02x", math.floor(c.R * 255 + 0.5), math.floor(c.G * 255 + 0.5), math.floor(c.B * 255 + 0.5)) end

function Q.run(opts)
	opts = opts or {}
	local seconds = opts.seconds or 60
	local res = { players = {}, events = {}, metrics = {}, frames = {}, static = {} }
	local squad = {}
	for i, n in ipairs(NAMES) do
		local pl = S.join(n[1], 9100000 + i, { input = n[2], vw = n[3], vh = n[4] })
		table.insert(squad, pl)
	end
	P.run(4)
	local st = {}
	for _, pl in ipairs(squad) do
		st[pl] = { name = pl.Name, spawn = C.pos(pl), last = C.pos(pl), moved = 0, teleports = 0, wedge = 0, maxWedge = 0, wedgeStart = nil,
			target = nil, targetKind = nil, retarget = 0, prompts = 0, seats = 0, jumps = 0, detours = 0, falls = 0, stuckSpawn = false, dist = 0, side = 1, deaths = 0 }
	end
	-- static geometry for replay (largest anchored parts)
	local parts = {}
	for _, d in ipairs(R.workspace:GetDescendants()) do
		if d:IsA("BasePart") and d.Anchored and (d.Transparency or 0) < 0.95 and d ~= W.terrain then table.insert(parts, d) end
	end
	table.sort(parts, function(a, b) local sa, sb = a.Size, b.Size; return sa.X * sa.Y * sa.Z > sb.X * sb.Y * sb.Z end)
	for i = 1, math.min(#parts, 450) do
		local d = parts[i]
		local cf = d.CFrame
		local rx, ry, rz = cf:ToOrientation()
		table.insert(res.static, { n = d.Name, s = { d.Size.X, d.Size.Y, d.Size.Z }, p = { cf.X, cf.Y, cf.Z }, r = { math.deg(rx), math.deg(ry), math.deg(rz) }, c = hex(d.Color), t = d.Transparency or 0 })
	end
	local rng = T.Random.new(99)
	local t0 = R.clock
	local frames = 0
	local lastFrame = -1
	local pileMax, pileAt = 0, nil
	while R.clock - t0 < seconds do
		local poi = pois()
		for idx, pl in ipairs(squad) do
			local s = st[pl]
			local root, ch = C.root(pl)
			local hum = ch and ch:FindFirstChildOfClass("Humanoid")
			if root and hum and hum.Health > 0 then
				local pos = root.Position
				-- choose target
				if not s.target or not s.target.part.Parent or R.clock > s.retarget then
					local best, bd = nil, math.huge
					for _, p in ipairs(poi) do
						local d = C.flatDist(p.part.Position, pos) + rng:NextNumber(0, 40) + (p.kind == "prompt" and 0 or 15)
						if d < bd and d > 3 then best, bd = p, d end
					end
					if not best then
						local ang = rng:NextNumber(0, math.pi * 2)
						best = { kind = "wander", point = pos + Vector3.new(math.cos(ang) * 60, 0, math.sin(ang) * 60) }
					end
					s.target = best
					s.targetKind = best.kind
					s.retarget = R.clock + 12
				end
				local tp = s.target.part and s.target.part.Parent and s.target.part.Position or s.target.point
				if tp then
					local seated = rawget(hum, "_p").SeatPart
					local holding = s.zoneUntil and R.clock < s.zoneUntil
					if holding then
						if s.zonePart and s.zonePart.Parent and C.flatDist(s.zonePart.Position, pos) > 2 then pcall(function() hum:MoveTo(s.zonePart.Position) end) end
					elseif seated then
						-- drive: steer vehicle seat toward target
						if seated.ClassName == "VehicleSeat" then
							local lv = seated.CFrame:PointToObjectSpace(tp)
							pcall(function() seated.ThrottleFloat = lv.Z < 0 and 1 or -1; seated.SteerFloat = math.clamp(lv.X / 10, -1, 1) end)
							s.driving = (s.driving or 0) + 0.25
						end
						if R.clock > s.retarget - 2 then pcall(function() hum.Sit = false; hum.Jump = true end) end
					else
						local goal = tp
						if s.detourUntil and R.clock < s.detourUntil then goal = s.detourPoint end
						pcall(function() hum:MoveTo(goal) end)
						local d = C.flatDist(tp, pos)
						if d < 9 then
							if s.target.kind == "prompt" and s.target.prompt and s.target.prompt.Parent and rawget(s.target.prompt, "_p").Enabled ~= false then
								local ok = pcall(function() X.triggerPrompt(s.target.prompt, pl) end)
								if ok then s.prompts += 1; table.insert(res.events, { t = R.clock - t0, type = "prompt", who = pl.Name, what = s.target.prompt:GetFullName() }) end
							elseif s.target.kind == "seat" and s.target.part.Occupant == nil then
								pcall(function() s.target.part:Sit(hum) end)
								s.seats += 1; table.insert(res.events, { t = R.clock - t0, type = "seat", who = pl.Name, what = s.target.part:GetFullName() })
							end
							if s.target.kind == "zone" then
								-- stand on the pad for a while so queue/portal logic can pick the player up
								s.zoneUntil = R.clock + 22
								s.zonePart = s.target.part
								s.zones = (s.zones or 0) + 1
								local ready = readyRemote()
								if ready then pcall(function() S.asClient(pl, function() ready:FireServer({ Action = "Ready" }) end) end) end
								table.insert(res.events, { t = R.clock - t0, type = "zone", who = pl.Name, what = s.target.part:GetFullName(), ready_sent = ready ~= nil })
							end
							s.target = nil
						end
					end
				end
			end
		end
		P.run(0.25)
		-- measurements
		for _, pl in ipairs(squad) do
			local s = st[pl]
			local pos = C.pos(pl)
			if pos and s.last then
				local step = (pos - s.last).Magnitude
				if step > 60 then
					s.teleports += 1
					table.insert(res.events, { t = R.clock - t0, type = "teleport", who = pl.Name, dist = math.floor(step) })
				elseif step < 0.3 then
					s.wedgeStart = s.wedgeStart or R.clock
					local w = R.clock - s.wedgeStart
					if w > s.maxWedge then s.maxWedge = w end
					if w > 1.5 and (not s.jumpedAt or R.clock - s.jumpedAt > 1.0) then
						local hum = C.hum(pl)
						if hum then pcall(function() hum.Jump = true end); s.jumps += 1; s.jumpedAt = R.clock end
					end
					if w > 3.5 then
						-- detour sideways
						s.side = -s.side
						local root = C.root(pl)
						if root then
							local right = root.CFrame.RightVector
							s.detourPoint = pos + Vector3.new(right.X, 0, right.Z) * 18 * s.side
							s.detourUntil = R.clock + 2
							s.detours += 1
						end
						s.wedgeStart = R.clock
					end
				else
					s.wedgeStart = nil
					s.dist += step
				end
				if s.spawn and C.flatDist(pos, s.spawn) > 6 then s.moved = 1 end
				if pos.Y < -200 then s.falls += 1 end
			end
			if pos then s.last = pos end
		end
		-- loose pileups
		local loose = {}
		for _, p in ipairs(poi) do if p.kind == "loose" then table.insert(loose, p.part) end end
		if #loose > 6 then
			for i = 1, math.min(#loose, 120) do
				local c = 0
				for j = 1, math.min(#loose, 120) do if (loose[i].Position - loose[j].Position).Magnitude < 8 then c += 1 end end
				if c > pileMax then pileMax = c; pileAt = loose[i].Position end
			end
		end
		-- frame record at 5 fps
		if R.clock - lastFrame >= 0.2 - 1e-6 then
			lastFrame = R.clock
			local ag = {}
			for _, pl in ipairs(squad) do
				local root = C.root(pl)
				local hum = C.hum(pl)
				if root then
					local _, ry = root.CFrame:ToOrientation()
					local seat = hum and rawget(hum, "_p").SeatPart
					table.insert(ag, { n = pl.Name, p = { root.Position.X, root.Position.Y, root.Position.Z }, yaw = math.deg(ry), hp = hum and math.floor(hum.Health) or 0, seated = seat and true or false, kind = "squad" })
				end
			end
			-- other humanoids (bots/NPCs)
			local others = 0
			for _, d in ipairs(R.workspace:GetChildren()) do
				if d.ClassName == "Model" and others < 40 then
					local h = d:FindFirstChildOfClass("Humanoid")
					if h and not W.SERVICES.Players:GetPlayerFromCharacter(d) then
						local r = d:FindFirstChild("HumanoidRootPart") or d.PrimaryPart
						if r then others += 1; table.insert(ag, { n = d.Name, p = { r.Position.X, r.Position.Y, r.Position.Z }, yaw = 0, hp = math.floor(h.Health), kind = "npc" }) end
					end
				end
			end
			local lo = {}
			local k = 0
			for _, p in ipairs(loose) do if k < 150 then k += 1; table.insert(lo, { p = { p.Position.X, p.Position.Y, p.Position.Z }, s = { p.Size.X, p.Size.Y, p.Size.Z }, c = hex(p.Color) }) end end
			table.insert(res.frames, { t = R.clock - t0, agents = ag, loose = lo })
		end
	end
	for _, pl in ipairs(squad) do
		local s = st[pl]
		s.stuckSpawn = s.moved == 0
		table.insert(res.players, { name = s.name, distance = math.floor(s.dist), teleports = s.teleports, max_wedge_s = math.floor(s.maxWedge * 10) / 10,
			prompts = s.prompts, seats = s.seats, zones = s.zones or 0, jumps = s.jumps, detours = s.detours, falls = s.falls, stuck_at_spawn = s.stuckSpawn, driving_s = s.driving or 0 })
	end
	res.metrics = { pile_max = pileMax, pile_at = pileAt and { pileAt.X, pileAt.Y, pileAt.Z } or nil, seconds = seconds, prompts_in_world = #pois() }
	res.squad = squad
	return res
end

return Q
