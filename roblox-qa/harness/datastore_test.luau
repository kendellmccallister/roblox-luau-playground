-- ===== roblox-qa DataStore save/load, migration & outage/wipe tester =====
-- Runs in a private copy of the harness dir (work/ds_harness). Boots the game with NO players, then drives
-- joins/leaves itself while seeding and inspecting the in-memory DataStore.
-- Emits QAJSON|{"kind":"datastore", ...}
local C = require("./common")
local R, P, S, W, T, X = C.R, C.P, C.S, C.W, C.T, C.X
local OPTS = require("./qa_opts")

local res = { scenarios = {}, findings = {}, stores = {}, errors = {} }
local function finding(id, sev, msg, fix)
	table.insert(res.findings, { id = id, severity = sev, message = msg, fix = fix or "" })
end
local function scen(name, status, detail)
	table.insert(res.scenarios, { name = name, status = status, detail = detail or "" })
end

local function deepCopy(v)
	if type(v) ~= "table" then return v end
	local c = {}
	for k, x in pairs(v) do c[k] = deepCopy(x) end
	return c
end
local function deepEq(a, b)
	if type(a) ~= type(b) then return false end
	if type(a) ~= "table" then return a == b end
	for k, v in pairs(a) do if not deepEq(v, b[k]) then return false end end
	for k in pairs(b) do if a[k] == nil then return false end end
	return true
end
local function countKeys(t)
	local n = 0
	if type(t) == "table" then for _ in pairs(t) do n += 1 end end
	return n
end

local finished = false
R.spawn(function()
local ok, err = xpcall(function()
	W.IS_STUDIO = false
	S.loadPlace(require("./sources"))
	for _, c in ipairs(W.SERVICES.StarterPlayer.StarterPlayerScripts:GetChildren()) do if c.ClassName ~= "StarterPlayerScripts" then c:Destroy() end end
	for _, c in ipairs(W.SERVICES.StarterGui:GetChildren()) do c:Destroy() end
	S.startServer()
	P.run(2)
end, debug.traceback)
if not ok then
	res.status = "ERROR"
	res.errors = { tostring(err):sub(1, 400) }
	C.emit("datastore", res)
	finished = true
	return
end

-- ---- discover player-data modules & stores
local DSS = W.SERVICES.DataStoreService or R.game:GetService("DataStoreService")
local mods, cfg = {}, nil
pcall(function() cfg = S.mod("Config") end)
local sss = W.SERVICES.ServerScriptService
local candidates = {}
for _, d in ipairs(sss:GetDescendants()) do
	if d.ClassName == "ModuleScript" then table.insert(candidates, d.Name) end
end
for _, n in ipairs(candidates) do
	if n:match("Data") or n:match("Save") or n:match("Profile") or n:match("Persist") then
		local m = S.mod(n)
		if type(m) == "table" and (type(m.Get) == "function" or type(m.GetData) == "function" or type(m.GetProfile) == "function") then
			table.insert(mods, { name = n, mod = m })
		end
	end
end
local DS = mods[1] and mods[1].mod or nil
for _, m in ipairs(mods) do table.insert(res.stores, m.name) end

if not DS then
	res.status = "SKIP"
	scen("discover", "SKIP", "no player-data module (DataService/SaveService/Profile...) found; DataStore test not applicable")
	C.emit("datastore", res)
	finished = true
	return
end

local storeName = nil
pcall(function() storeName = cfg.Data.StoreName end)
local storeNames = {}
if storeName then table.insert(storeNames, storeName) end
-- other literal store names in sources (player data only; ordered boards excluded)
local srcText = ""
for _, s in ipairs(require("./sources")) do
	if type(s) == "table" and type(s.source) == "string" then srcText ..= s.source .. "\n" end
end
for n in srcText:gmatch('GetDataStore%s*%(%s*"([^"]+)"') do
	if not table.find(storeNames, n) then table.insert(storeNames, n) end
end
if #storeNames == 0 then table.insert(storeNames, "PlayerData") end
local stores = {}
for _, n in ipairs(storeNames) do stores[n] = DSS:GetDataStore(n) end
local mainStore = stores[storeNames[1]]
res.store_names = storeNames

-- ---- raw store access + fault injection (runs on the real in-memory tables, bypassing wrappers)
local raw = {}
for _, st in pairs(stores) do
	raw[st] = { GetAsync = st.GetAsync, SetAsync = st.SetAsync, UpdateAsync = st.UpdateAsync, RemoveAsync = st.RemoveAsync }
end
local log = {} -- every write: { store, method, key, value }
local fault = nil -- nil | "throw"  (all Get/Set/Update/Increment throw)
for st, r in pairs(raw) do
	st.GetAsync = function(self, key, ...)
		if fault then R.wait(0.05); error("QA simulated DataStore outage (GetAsync)", 0) end
		return r.GetAsync(self, key, ...)
	end
	st.SetAsync = function(self, key, v, ...)
		table.insert(log, { store = self, method = "SetAsync", key = key, value = deepCopy(v) })
		if fault then R.wait(0.05); error("QA simulated DataStore outage (SetAsync)", 0) end
		return r.SetAsync(self, key, v, ...)
	end
	st.UpdateAsync = function(self, key, fn, ...)
		if fault then R.wait(0.05); error("QA simulated DataStore outage (UpdateAsync)", 0) end
		local wrapped = function(old)
			local nv = fn(old)
			table.insert(log, { store = self, method = "UpdateAsync", key = key, value = deepCopy(nv), cancelled = nv == nil })
			return nv
		end
		return r.UpdateAsync(self, key, wrapped, ...)
	end
	st.IncrementAsync = function(self, key, n, ...)
		if fault then error("QA simulated DataStore outage (IncrementAsync)", 0) end
		return (rawget(self, "_qa_inc") or function() end)(self, key, n, ...)
	end
end

local function seed(key, value, st)
	st = st or mainStore
	raw[st].SetAsync(st, key, deepCopy(value))
end
local function peek(key, st)
	st = st or mainStore
	return deepCopy(raw[st].GetAsync(st, key))
end
-- payload = the saved profile inside whatever envelope the game uses ({Data=...} lock envelope or bare table)
local function payload(v)
	if type(v) == "table" and type(v.Data) == "table" then return v.Data end
	return v
end

local function keyFor(uid)
	return "Player_" .. tostring(uid)
end
-- find which key holds this user's data (default Player_<id>; otherwise scan for the id in the key)
local function findKey(uid, st)
	local k = keyFor(uid)
	if peek(k, st) ~= nil then return k end
	return k
end

local function getProfile(player)
	for _, f in ipairs({ "Get", "GetData", "GetProfile" }) do
		if type(DS[f]) == "function" then
			local ok2, d = pcall(DS[f], player)
			if ok2 and type(d) == "table" then
				if type(d.Data) == "table" and d.Data.Coins ~= nil then return d.Data end
				return d
			end
		end
	end
	return nil
end

local errBase = 0
local seenErr = {}
local function normErr(m) return (tostring(m):gsub("Players%.[^%.%s:/]+%.", "Players.<player>."):gsub("%d+", "#")) end
local ignoredClient = 0
local function newErrors()
	local l = {}
	for i = errBase + 1, #R.errors do
		local e = R.errors[i]
		local k = normErr(e.msg)
		if tostring(e.ctx):match("^client") then
			ignoredClient += 1
		elseif not seenErr[k] then
			local loc, line = C.errLoc(e)
			table.insert(l, { msg = tostring(e.msg):sub(1, 250), file = loc, line = line })
		end
		seenErr[k] = true
	end
	errBase = #R.errors
	return l
end

newErrors() -- baseline: ignore server errors that already happen at boot
local uidSeq = 880000
local function joinWait(name, uid, secs)
	local p = S.join(name, uid, { input = "Keyboard", vw = 1280, vh = 720 })
	local t = 0
	while t < (secs or 6) do
		P.run(0.5); t += 0.5
		if p.Parent == nil then break end
		if getProfile(p) then break end
	end
	P.run(0.5)
	return p
end
local function leave(p)
	if p and p.Parent ~= nil then P.removePlayer(p) end
	P.run(2)
end
local function coinsOf(d) return type(d) == "table" and d.Coins or nil end

-- ================= 1. empty (nil) profile: brand-new player
local tmpl = nil
do
	uidSeq += 1
	local uid = uidSeq
	local p = joinWait("DS_New", uid)
	local d = getProfile(p)
	tmpl = d and deepCopy(d) or nil
	local loaded = d ~= nil
	if d then d.Coins = 4242 end
	if type(DS.MarkChanged) == "function" and p.Parent then pcall(DS.MarkChanged, p) end
	leave(p)
	local saved = payload(peek(findKey(uid)))
	local e = newErrors()
	local okSave = type(saved) == "table" and saved.Coins == 4242
	scen("empty_profile_new_player", (loaded and okSave and #e == 0) and "PASS" or "FAIL",
		("loaded=%s saved_coins=%s errors=%d"):format(tostring(loaded), tostring(coinsOf(saved)), #e))
	if not loaded then finding("DATASTORE_NEW_PLAYER_NO_PROFILE", "blocker", "A brand-new player (no saved data) never got a profile.", "Check the load path when GetAsync/UpdateAsync returns nil.") end
	if loaded and not okSave then finding("DATASTORE_SAVE_MISSING", "warning", "After a new player earned progress (Coins=4242) and left, the DataStore does not hold it (saved Coins=" .. tostring(coinsOf(saved)) .. ").", "Save on PlayerRemoving / BindToClose.") end
	for _, x in ipairs(e) do finding("DATASTORE_ERROR", "blocker", "Runtime error while loading a new player: " .. x.msg, "Fix the error in the data load path.") end
end

-- ================= 2. save + fresh-server rejoin
do
	uidSeq += 1
	local uid = uidSeq
	local rich = deepCopy(tmpl or { Version = 1 })
	rich.Coins = 98765
	if type(rich.Owned) == "table" then rich.Owned["QAItem"] = true end
	if type(rich.Stats) == "table" then rich.Stats.Wins = 17 end
	seed(keyFor(uid), { Data = rich })
	local p = joinWait("DS_Rejoin", uid)
	local d = getProfile(p)
	local got = coinsOf(d)
	local owned = d and type(d.Owned) == "table" and d.Owned["QAItem"] == true
	leave(p)
	local saved = payload(peek(keyFor(uid)))
	local e = newErrors()
	local kept = type(saved) == "table" and saved.Coins == 98765 and (not owned or saved.Owned["QAItem"] == true)
	scen("save_and_rejoin", (got == 98765 and kept and #e == 0) and "PASS" or "FAIL",
		("loaded_coins=%s saved_coins_after_leave=%s errors=%d"):format(tostring(got), tostring(coinsOf(saved)), #e))
	if got ~= 98765 then finding("DATASTORE_LOAD_LOST", "blocker", "A saved profile (Coins=98765) was not loaded on rejoin (loaded Coins=" .. tostring(got) .. ").", "Check the key format and how saved data is read.") end
	if got == 98765 and not kept then finding("DATASTORE_REJOIN_WIPE", "blocker", "Saved progress was overwritten after a rejoin + leave (Coins now " .. tostring(coinsOf(saved)) .. ").", "Make sure the loaded profile is what gets saved.") end
	for _, x in ipairs(e) do finding("DATASTORE_ERROR", "blocker", "Runtime error on rejoin: " .. x.msg, "Fix the error in the data load path.") end
end

-- ================= 3. legacy / partial profile (missing fields, old schema)
do
	uidSeq += 1
	local uid = uidSeq
	seed(keyFor(uid), { Data = { Coins = 777 } }) -- no Version, no other fields; bare-minimum old save
	local p = joinWait("DS_Legacy", uid)
	local d = getProfile(p)
	local got = coinsOf(d)
	local filled = d ~= nil and countKeys(d) >= math.max(2, countKeys(tmpl or {}) - 1)
	leave(p)
	local saved = payload(peek(keyFor(uid)))
	local e = newErrors()
	-- A join bonus (e.g. Day 1 daily login +50 -> 827) legitimately ADDS coins on load; only a drop below 777 is data loss.
	local keptLoad = type(got) == "number" and got >= 777
	local savedCoins = coinsOf(saved)
	local keptSave = type(saved) == "table" and type(savedCoins) == "number" and savedCoins >= 777
	scen("legacy_partial_profile", (keptLoad and #e == 0 and keptSave) and "PASS" or "FAIL",
		("loaded_coins=%s missing_fields_filled=%s saved_coins=%s errors=%d"):format(tostring(got), tostring(filled), tostring(coinsOf(saved)), #e))
	if #e > 0 then for _, x in ipairs(e) do finding("DATASTORE_LEGACY_CRASH", "blocker", "Runtime error loading a legacy/partial profile: " .. x.msg, "Reconcile missing fields against the template before use.") end end
	if not keptLoad then finding("DATASTORE_LEGACY_LOST", "blocker", "A legacy/partial profile (Coins=777) lost its values on load (Coins=" .. tostring(got) .. ").", "Keep existing fields when migrating/reconciling.") end
	if keptLoad and not keptSave then finding("DATASTORE_LEGACY_WIPE", "blocker", "A legacy/partial profile was overwritten on leave (Coins now " .. tostring(coinsOf(saved)) .. ").", "Save the migrated profile, not defaults.") end
	if d and not filled then finding("DATASTORE_LEGACY_NOT_RECONCILED", "warning", "A legacy/partial profile was loaded without filling missing fields.", "Fill missing keys from the default template.") end
end

-- ================= 4. corrupted profiles
for _, case in ipairs({ { "string", "CORRUPTED###" }, { "number", 12345 }, { "bad_envelope", { Data = "oops", Lock = "x" } } }) do
	uidSeq += 1
	local uid = uidSeq
	seed(keyFor(uid), case[2])
	local p = joinWait("DS_Corrupt_" .. case[1], uid, 6)
	local d = p.Parent and getProfile(p) or nil
	local kicked = p.Parent == nil
	leave(p)
	local e = newErrors()
	scen("corrupted_profile_" .. case[1], #e == 0 and "PASS" or "FAIL", ("profile_loaded=%s kicked=%s errors=%d"):format(tostring(d ~= nil), tostring(kicked), #e))
	for _, x in ipairs(e) do finding("DATASTORE_CORRUPT_CRASH", "blocker", ("Runtime error loading a corrupted profile (%s): %s"):format(case[1], x.msg), "Validate the loaded value type before using it.") end
end

-- ================= 5. DataStore outage during load: must not overwrite saved progress
do
	uidSeq += 1
	local uid = uidSeq
	local rich = deepCopy(tmpl or { Version = 1 })
	rich.Coins = 55555
	if type(rich.Stats) == "table" then rich.Stats.Wins = 9 end
	seed(keyFor(uid), { Data = rich })
	local before = peek(keyFor(uid))
	fault = "throw"
	local wstart = #log
	local p = joinWait("DS_Outage", uid, 30)
	local d = p.Parent and getProfile(p) or nil
	local playedOnDefaults = d ~= nil
	if d then d.Coins = (d.Coins or 0) + 1 end
	-- outage ends while the player is still here, then they leave: a game that saves after a failed load
	-- would now write its defaults over the real saved profile
	fault = nil
	P.run(1)
	leave(p)
	P.run(1)
	local after = peek(keyFor(uid))
	local e = newErrors()
	local wiped = not deepEq(before, after)
	-- did the game try to write during the outage? (writes that threw are logged too)
	local attempts = 0
	for i = wstart + 1, #log do if log[i].key == keyFor(uid) and not log[i].cancelled then attempts += 1 end end
	scen("outage_during_load_no_wipe", (not wiped and #e == 0) and "PASS" or "FAIL",
		("played_on_defaults=%s saved_unchanged=%s writes_attempted=%d errors=%d"):format(tostring(playedOnDefaults), tostring(not wiped), attempts, #e))
	if wiped then
		finding("DATASTORE_OUTAGE_WIPE", "blocker", ("Saved progress was overwritten after the load failed during a DataStore outage (Coins %s -> %s)."):format(tostring(coinsOf(payload(before))), tostring(coinsOf(payload(after)))),
			"When the load fails, mark the session unsavable (CanSave=false) and never save defaults over real data.")
	end
	for _, x in ipairs(e) do finding("DATASTORE_OUTAGE_CRASH", "blocker", "Uncaught error during a DataStore outage: " .. x.msg, "Wrap every DataStore call in pcall and retry.") end

	-- recovery: outage over, player rejoins -> saved data must load again
	local p2 = joinWait("DS_Recover", uid)
	local d2 = getProfile(p2)
	local got = coinsOf(d2)
	leave(p2)
	local after2 = payload(peek(keyFor(uid)))
	scen("recovery_after_outage", (got == 55555 and coinsOf(after2) == 55555) and "PASS" or "FAIL",
		("loaded_coins=%s saved_coins=%s"):format(tostring(got), tostring(coinsOf(after2))))
	if got ~= 55555 then finding("DATASTORE_RECOVERY_LOST", "blocker", "After the outage ended, the saved profile did not load on rejoin (Coins=" .. tostring(got) .. ").", "Check data after a failed load.") end
	newErrors()
end

-- ================= 6. outage during save (leave while Set/Update throw): no crash, data kept
do
	uidSeq += 1
	local uid = uidSeq
	local rich = deepCopy(tmpl or { Version = 1 })
	rich.Coins = 31337
	seed(keyFor(uid), { Data = rich })
	local p = joinWait("DS_SaveOutage", uid)
	fault = "throw"
	leave(p)
	fault = nil
	local after = payload(peek(keyFor(uid)))
	local e = newErrors()
	scen("outage_during_save", (coinsOf(after) == 31337 and #e == 0) and "PASS" or "FAIL", ("saved_coins=%s errors=%d"):format(tostring(coinsOf(after)), #e))
	if coinsOf(after) ~= 31337 then finding("DATASTORE_SAVE_OUTAGE_WIPE", "blocker", "A failed save during an outage changed the stored profile (Coins=" .. tostring(coinsOf(after)) .. ").", "Use UpdateAsync and only write when the save succeeds.") end
	for _, x in ipairs(e) do finding("DATASTORE_SAVE_OUTAGE_CRASH", "warning", "Error while saving during an outage: " .. x.msg, "Wrap saves in pcall.") end
end

local fails = 0
for _, s in ipairs(res.scenarios) do if s.status == "FAIL" then fails += 1 end end
res.status = fails == 0 and (#res.findings == 0 and "PASS" or "WARN") or "FAIL"
res.data_module = mods[1].name
res.client_errors_ignored = ignoredClient
C.emit("datastore", res)
finished = true
end)
local guard = 0
while not finished and guard < 20000 do P.step(); guard += 1 end
if not finished then C.emit("datastore", { status = "ERROR", errors = { "datastore test did not finish" }, scenarios = {}, findings = {} }) end
