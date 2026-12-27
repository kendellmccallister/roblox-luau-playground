local C = require("./common")
local R, P, S, W = C.R, C.P, C.S, C.W
W.IS_STUDIO = false
S.loadPlace(require("./sources"))
S.startServer()
P.run(2)
local p = S.join("UI_phone_portrait", 777390, { input = "Touch", vw = 390, vh = 844 })
P.run(8)
local pg = p:FindFirstChild("PlayerGui")
print("pg", pg, pg and pg.Parent)
for _, d in ipairs(pg:GetDescendants()) do if d:IsA("LayerCollector") then print("LC", d.ClassName, d:GetFullName(), d.Enabled, #d:GetDescendants()) end end
local UI = require("./ui_audit")
local els = UI.dump(p, 390, 844, 58)
print("els", #els)
local vis=0 for _,e in ipairs(els) do if e.vis then vis+=1 end end print("vis", vis)
for i=1,math.min(10,#els) do local e=els[i]; print(e.name, e.vis, e.x, e.y, e.w, e.h, e.sg) end
local n=0
for _, d in ipairs(R.game:GetDescendants()) do if d.ClassName == "ScreenGui" then n+=1; if n<15 then print("SG", d:GetFullName()) end end end
print("total SG", n)
local pg2 = P.clients[p] and P.clients[p].player
print(pg2, pg2 and pg2:FindFirstChild("PlayerGui"), pg2 and #pg2:FindFirstChild("PlayerGui"):GetDescendants())
local cnt={}
for _, d in ipairs(R.game:GetDescendants()) do if d:IsA("GuiObject") or d:IsA("LayerCollector") then cnt[d.ClassName]=(cnt[d.ClassName] or 0)+1 end end
for k,v in pairs(cnt) do print("C",k,v) end
print("pgkids", #pg:GetChildren())
for _,c in ipairs(p.PlayerScripts:GetChildren()) do end
local par={}
for _, d in ipairs(R.game:GetDescendants()) do if d.ClassName=="TextLabel" or d.ClassName=="Frame" then local a=d; while a.Parent and a.Parent ~= R.game and a.Parent.ClassName ~= "Workspace" and a.Parent.ClassName ~= "Player" do a=a.Parent end; local k=a:GetFullName().." ["..a.ClassName.."]"; par[k]=(par[k] or 0)+1 end end
for k,v in pairs(par) do print("P",k,v) end
for _, c in ipairs(p.PlayerScripts:GetChildren()) do print("PS", c.Name, c.ClassName, rawget(c,"_p").Disabled, scriptSrc and "") end
for _, d in ipairs(R.game:GetDescendants()) do if d.Name == "CrewUI" or d.Name == "GameUI" or d.Name == "CrateHUD" then print("N", d:GetFullName(), d.ClassName) end end
local c = p.PlayerScripts:FindFirstChild("CrewUI")
local S2=require("./sim"); local c2 = SV and nil; print("src", #(S2.scriptSrc[c] or ""), #(S2.scriptSrc[W.SERVICES.StarterPlayer.StarterPlayerScripts.CrewUI] or ""))
print("mods", p:FindFirstChild("PlayerGui"))
for _, d in ipairs(R.game:GetDescendants()) do if d:IsA("LuaSourceContainer") and d:GetFullName():find("UI_phone") then end end
print("client modules", (function() local n=0; for k in pairs(P.clients[p].modules or {}) do n+=1 end; return n end)())
for k,e in pairs(P.clients[p].modules or {}) do print("M", k:GetFullName(), e.loading, e.err) end
S.asClient(p, function() local g = R.new("ScreenGui"); g.Name = "Probe"; g.Parent = p.PlayerGui; print("probe", g:GetFullName()); for _, c in ipairs(p.PlayerGui:GetChildren()) do print("PGC", c.Name, c.ClassName, #c:GetDescendants()) end end)
