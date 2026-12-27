local C = require("./common")
local R, P, S, W = C.R, C.P, C.S, C.W
W.IS_STUDIO = false
S.loadPlace(require("./sources"))
S.startServer()
P.run(2)
local o = S.join("swaglord0943", 2463962226, { input = "Keyboard" })
P.run(12)
for _, p in ipairs(W.SERVICES.Players:GetPlayers()) do
  for _, c in ipairs(p:GetChildren()) do
    local n = 0
    for _, g in ipairs(c:GetDescendants()) do if g.ClassName == "ScreenGui" then n += 1 end end
    print(p.Name, c.Name, c.ClassName, #c:GetChildren(), "screenguis", n)
  end
  for _, g in ipairs(p:GetDescendants()) do if g.ClassName == "ScreenGui" then print("  SG", g:GetFullName()) end end
end
for _, g in ipairs(R.game:GetDescendants()) do if g.ClassName == "ScreenGui" then print("  any SG", g:GetFullName()) end end
