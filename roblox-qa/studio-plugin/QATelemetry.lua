--!strict
-- QATelemetry: drop-in Studio / private-staging telemetry for Roblox games.
-- Hooks LogService.MessageOut, ScriptContext.Error, FPS + memory sampling, stuck-player detection and
-- DataStore / Badge / Marketplace error counters. Export a compact JSON with QATelemetry.ExportJSON()
-- and feed it back into roblox-qa:  roblox-qa --project <dir> --telemetry <file.json> ...
--
-- Usage (server Script, e.g. ServerScriptService.QATelemetryBoot):
--   local QATelemetry = require(game.ReplicatedStorage.QATelemetry)
--   QATelemetry.Start({ StuckSeconds = 20 })
--   -- later, from the Studio command bar:  print(require(game.ReplicatedStorage.QATelemetry).ExportJSON())
-- Client FPS/stuck sampling: put a LocalScript that calls QATelemetry.StartClient().

local RunService = game:GetService("RunService")
local LogService = game:GetService("LogService")
local ScriptContext = game:GetService("ScriptContext")
local Players = game:GetService("Players")
local Stats = game:GetService("Stats")
local HttpService = game:GetService("HttpService")

local QATelemetry = {}

local MAX_ERRORS = 200
local state = {
	started = false,
	startedAt = 0,
	side = RunService:IsServer() and "server" or "client",
	errors = {} :: { { t: number, msg: string, stack: string?, source: string } },
	errorCounts = {} :: { [string]: number },
	warnings = 0,
	fps = { samples = 0, sum = 0, min = math.huge, below30 = 0 },
	memoryMB = { max = 0, last = 0 },
	stuck = {} :: { { player: string, seconds: number, pos: string, t: number } },
	serviceErrors = { DataStore = 0, Badge = 0, Marketplace = 0 },
	connections = {} :: { RBXScriptConnection },
}

local function record(msg: string, stack: string?, source: string)
	local key = (msg:gsub("%d+", "#")):sub(1, 200)
	state.errorCounts[key] = (state.errorCounts[key] or 0) + 1
	if #state.errors < MAX_ERRORS then
		table.insert(state.errors, { t = math.floor((os.clock() - state.startedAt) * 10) / 10, msg = msg:sub(1, 400), stack = stack and stack:sub(1, 800) or nil, source = source })
	end
end

local SERVICE_PATTERNS = {
	DataStore = { "DataStore", "DataStoreService" },
	Badge = { "Badge", "BadgeService" },
	Marketplace = { "Marketplace", "MarketplaceService", "ProductInfo" },
}

local function classify(msg: string)
	for svc, pats in pairs(SERVICE_PATTERNS) do
		for _, p in ipairs(pats) do
			if msg:find(p, 1, true) then
				state.serviceErrors[svc] += 1
				return
			end
		end
	end
end

function QATelemetry.RecordError(msg: string, stack: string?)
	record(msg, stack, "manual")
	classify(msg)
end

-- FPS + memory sampler
local function startSampler()
	local frames, acc = 0, 0
	table.insert(state.connections, RunService.Heartbeat:Connect(function(dt)
		frames += 1
		acc += dt
		if acc >= 1 then
			local fps = frames / acc
			state.fps.samples += 1
			state.fps.sum += fps
			if fps < state.fps.min then state.fps.min = fps end
			if fps < 30 then state.fps.below30 += 1 end
			frames, acc = 0, 0
			local ok, mb = pcall(function() return Stats:GetTotalMemoryUsageMb() end)
			if ok and type(mb) == "number" then
				state.memoryMB.last = mb
				if mb > state.memoryMB.max then state.memoryMB.max = mb end
			end
		end
	end))
end

-- stuck-player detection: a living character that barely moves and receives movement intent is not detectable here,
-- so we flag players whose root stays within 1.5 studs for StuckSeconds while their Humanoid is alive and not seated.
local function startStuckWatch(stuckSeconds: number)
	local track: { [Player]: { pos: Vector3, since: number, flagged: boolean } } = {}
	task.spawn(function()
		while state.started do
			task.wait(1)
			local now = os.clock()
			for _, pl in ipairs(Players:GetPlayers()) do
				local ch = pl.Character
				local root = ch and ch:FindFirstChild("HumanoidRootPart") :: BasePart?
				local hum = ch and ch:FindFirstChildOfClass("Humanoid")
				if root and hum and hum.Health > 0 and not hum.SeatPart then
					local t = track[pl]
					if not t or (root.Position - t.pos).Magnitude > 1.5 then
						track[pl] = { pos = root.Position, since = now, flagged = false }
					elseif not t.flagged and now - t.since >= stuckSeconds and hum.MoveDirection.Magnitude > 0.1 then
						t.flagged = true
						table.insert(state.stuck, { player = pl.Name, seconds = math.floor(now - t.since), pos = tostring(root.Position), t = math.floor(now - state.startedAt) })
					end
				end
			end
		end
	end)
	table.insert(state.connections, Players.PlayerRemoving:Connect(function(pl) track[pl] = nil end))
end

function QATelemetry.Start(opts: { StuckSeconds: number? }?)
	if state.started then return end
	state.started = true
	state.startedAt = os.clock()
	local o = opts or {}
	table.insert(state.connections, LogService.MessageOut:Connect(function(msg, msgType)
		if msgType == Enum.MessageType.MessageError then
			record(msg, nil, "LogService")
			classify(msg)
		elseif msgType == Enum.MessageType.MessageWarning then
			state.warnings += 1
			classify(msg)
		end
	end))
	pcall(function()
		table.insert(state.connections, ScriptContext.Error:Connect(function(msg, stack, scr)
			record(msg, (stack or "") .. (scr and (" @ " .. scr:GetFullName()) or ""), "ScriptContext")
		end))
	end)
	startSampler()
	if RunService:IsServer() then
		startStuckWatch(o.StuckSeconds or 20)
	end
end

function QATelemetry.StartClient(opts: { StuckSeconds: number? }?)
	QATelemetry.Start(opts)
end

function QATelemetry.Stop()
	state.started = false
	for _, c in ipairs(state.connections) do c:Disconnect() end
	state.connections = {}
end

function QATelemetry.Export(): { [string]: any }
	local counts = {}
	for k, v in pairs(state.errorCounts) do table.insert(counts, { key = k, count = v }) end
	table.sort(counts, function(a, b) return a.count > b.count end)
	return {
		kind = "qa_telemetry",
		version = 1,
		side = state.side,
		durationSec = math.floor(os.clock() - state.startedAt),
		placeId = game.PlaceId,
		errors = state.errors,
		errorCounts = counts,
		warnings = state.warnings,
		fps = {
			avg = state.fps.samples > 0 and math.floor(state.fps.sum / state.fps.samples * 10) / 10 or nil,
			min = state.fps.min < math.huge and math.floor(state.fps.min * 10) / 10 or nil,
			secondsBelow30 = state.fps.below30,
		},
		memoryMB = { max = math.floor(state.memoryMB.max * 10) / 10, last = math.floor(state.memoryMB.last * 10) / 10 },
		stuckPlayers = state.stuck,
		serviceErrors = state.serviceErrors,
	}
end

function QATelemetry.ExportJSON(): string
	return HttpService:JSONEncode(QATelemetry.Export())
end

return QATelemetry
