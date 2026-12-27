-- ===== shared helpers for QA harness stages =====
local R = require("./runtime")
local W = require("./world")
local P = require("./players")
local S = require("./sim")
local X = require("./extensions")
local T = R.T
local C = { R = R, W = W, P = P, S = S, X = X, T = T }
local Vector3 = T.Vector3

C.results = {}
function C.emit(kind, tbl)
	tbl.kind = kind
	print("QAJSON|" .. X.jsonEncode(tbl))
end

function C.parseArgs()
	local a = {}
	-- luau CLI passes args after the script; available via ... only in main chunk, so read from QA_ARGS global set by runner
	return a
end

function C.root(pl)
	local ch = pl and rawget(pl, "_p").Character
	return ch and ch:FindFirstChild("HumanoidRootPart"), ch
end
function C.hum(pl)
	local _, ch = C.root(pl)
	return ch and ch:FindFirstChildOfClass("Humanoid")
end
function C.pos(pl)
	local r = C.root(pl)
	return r and r.Position or nil
end

function C.errorsSince(n)
	local out = {}
	for i = n + 1, #R.errors do table.insert(out, R.errors[i]) end
	return out
end

function C.errKey(e)
	local m = tostring(e.msg)
	return m:gsub("%d+", "#"):sub(1, 220)
end

-- source location from traceback: "ServerScriptService.Server.Main:12"
function C.errLoc(e)
	local tb = tostring(e.tb or e.msg)
	local s, l = tb:match("([%w_%.]+):(%d+)")
	if not s then s, l = tostring(e.msg):match("([%w_%.]+):(%d+)") end
	return s, l and tonumber(l) or nil
end

function C.allRemotes()
	local out = {}
	for _, d in ipairs(R.game:GetDescendantsRaw()) do
		if d.ClassName == "RemoteEvent" or d.ClassName == "RemoteFunction" or d.ClassName == "UnreliableRemoteEvent" then table.insert(out, d) end
	end
	return out
end

function C.flatDist(a, b)
	return Vector3.new(a.X - b.X, 0, a.Z - b.Z).Magnitude
end

function C.countParts()
	local parts, models, loose = 0, 0, 0
	for _, d in ipairs(R.workspace:GetDescendantsRaw()) do
		if d:IsA("BasePart") then
			parts += 1
			if not d.Anchored then loose += 1 end
		elseif d.ClassName == "Model" then models += 1 end
	end
	return parts, models, loose
end

return C
