local R = require("./runtime")
local W = require("./world")
local P = require("./players")
local S = require("./sim")
local X = require("./extensions")
W.IS_STUDIO = false
S.loadPlace(require("./sources"))
S.startServer()
print("serverscripts", table.concat(S.serverScriptsRun, ","))
P.run(1)
local K = S.join("swaglord0943", 2463962226, { input = "Keyboard", vw = 1920, vh = 1080 })
local Kai = S.join("Kai", 9100001, { input = "Keyboard" })
P.run(20)
print("ERRORS", #R.errors, "WARNS", #R.warns, "RO", #R.readonlyAttempts, "CONNS", R.activeConnections())
local sp, cp = X.diag()
print("PROBES", #sp, #cp)
for _, v in ipairs(sp) do print("SP", v.container, v.name, v.class, v.count, v.creator) end
for _, p in ipairs(W.SERVICES.Players:GetPlayers()) do local ch = p.Character; print("PLR", p.Name, ch and tostring(ch:GetPivot().Position)) end
print("parts", #W.worldParts())
