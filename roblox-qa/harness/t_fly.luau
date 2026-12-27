local C = require("./common")
local R, P, S, W = C.R, C.P, C.S, C.W
W.IS_STUDIO = false
S.loadPlace(require("./sources"))
S.startServer()
P.run(2)
local o = S.join("swaglord0943", 2463962226, { input = "Keyboard" })
P.run(5)
local Q = require("./squad_playtest")
local log = {}
R.pivotHook = function(m, cur, cf, tb) if math.abs(cf.Y - cur.Y) > 5 then table.insert(log, ("PIVOT %s %.1f -> %.1f %s"):format(m.Name, cur.Y, cf.Y, tb:gsub("\n", " // "):sub(1, 300))) end end
local rook
local n = 0
table.insert(P.onFrame, function()
  n += 1
  if n % 15 == 0 then
    for _, p in ipairs(W.SERVICES.Players:GetPlayers()) do
      if p.Name == "Rook" or p.Name == "Sage" then
        local root, ch = C.root(p)
        local hum = ch and ch:FindFirstChildOfClass("Humanoid")
        if root then print(p.Name, ("T %.1f y=%.1f anchored=%s hp=%s state=%s vy=%s mt=%s parent=%s ground=%s gsize=%s"):format(R.clock, root.Position.Y, tostring(root.Anchored), tostring(hum and hum.Health), "", tostring(hum and rawget(hum, "_p")._vy), tostring(hum and rawget(hum, "_p")._moveTarget), tostring(root.Parent and root.Parent.Parent), tostring(P._lastGround and P._lastGround:GetFullName()), tostring(P._lastGround and P._lastGround.Size))) end
      end
    end
  end
end)
Q.run({ seconds = 20 })
for i = 1, math.min(#log, 8) do print(log[i]) end
