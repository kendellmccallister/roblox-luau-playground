-- ===== Roblox datatype doubles (Vector3, CFrame, Color3, BrickColor, UDim2, Enum, Random ...) =====
local T = {}
local sqrt, sin, cos, atan2, asin = math.sqrt, math.sin, math.cos, math.atan2, math.asin
---------------------------------------------------------------- Vector3
local V3 = {}
local V3mt = {}
local function v3(x, y, z) return setmetatable({ X = x or 0, Y = y or 0, Z = z or 0 }, V3mt) end
V3mt.__index = function(v, k)
	if k == "Magnitude" then return sqrt(v.X * v.X + v.Y * v.Y + v.Z * v.Z)
	elseif k == "Unit" then local m = sqrt(v.X * v.X + v.Y * v.Y + v.Z * v.Z); return v3(v.X / m, v.Y / m, v.Z / m)
	elseif k == "x" then return v.X elseif k == "y" then return v.Y elseif k == "z" then return v.Z end
	local f = V3[k]; if f then return f end
	error("'" .. tostring(k) .. "' is not a valid member of Vector3", 2)
end
V3mt.__newindex = function() error("Vector3 is read-only", 2) end
V3mt.__add = function(a, b) return v3(a.X + b.X, a.Y + b.Y, a.Z + b.Z) end
V3mt.__sub = function(a, b) return v3(a.X - b.X, a.Y - b.Y, a.Z - b.Z) end
V3mt.__unm = function(a) return v3(-a.X, -a.Y, -a.Z) end
V3mt.__mul = function(a, b)
	if type(a) == "number" then a, b = b, a end
	if type(b) == "number" then return v3(a.X * b, a.Y * b, a.Z * b) end
	return v3(a.X * b.X, a.Y * b.Y, a.Z * b.Z)
end
V3mt.__div = function(a, b)
	if type(b) == "number" then return v3(a.X / b, a.Y / b, a.Z / b) end
	return v3(a.X / b.X, a.Y / b.Y, a.Z / b.Z)
end
V3mt.__eq = function(a, b) return a.X == b.X and a.Y == b.Y and a.Z == b.Z end
V3mt.__tostring = function(v) return ("%g, %g, %g"):format(v.X, v.Y, v.Z) end
V3mt.__type = "Vector3"
function V3.Dot(a, b) return a.X * b.X + a.Y * b.Y + a.Z * b.Z end
function V3.Cross(a, b) return v3(a.Y * b.Z - a.Z * b.Y, a.Z * b.X - a.X * b.Z, a.X * b.Y - a.Y * b.X) end
function V3.Lerp(a, b, t) return v3(a.X + (b.X - a.X) * t, a.Y + (b.Y - a.Y) * t, a.Z + (b.Z - a.Z) * t) end
function V3.Abs(a) return v3(math.abs(a.X), math.abs(a.Y), math.abs(a.Z)) end
function V3.Max(a, b) return v3(math.max(a.X, b.X), math.max(a.Y, b.Y), math.max(a.Z, b.Z)) end
function V3.Min(a, b) return v3(math.min(a.X, b.X), math.min(a.Y, b.Y), math.min(a.Z, b.Z)) end
function V3.FuzzyEq(a, b, e) e = e or 1e-5; return (a - b).Magnitude <= e end
T.Vector3 = { new = v3, zero = v3(0, 0, 0), one = v3(1, 1, 1), xAxis = v3(1, 0, 0), yAxis = v3(0, 1, 0), zAxis = v3(0, 0, 1) }
T.V3mt = V3mt
---------------------------------------------------------------- CFrame (row-major 3x3)
local CF = {}
local CFmt = {}
local function mk(x, y, z, r) return setmetatable({ x = x, y = y, z = z, r = r }, CFmt) end
local ID = { 1, 0, 0, 0, 1, 0, 0, 0, 1 }
local function mulR(a, b)
	return {
		a[1] * b[1] + a[2] * b[4] + a[3] * b[7], a[1] * b[2] + a[2] * b[5] + a[3] * b[8], a[1] * b[3] + a[2] * b[6] + a[3] * b[9],
		a[4] * b[1] + a[5] * b[4] + a[6] * b[7], a[4] * b[2] + a[5] * b[5] + a[6] * b[8], a[4] * b[3] + a[5] * b[6] + a[6] * b[9],
		a[7] * b[1] + a[8] * b[4] + a[9] * b[7], a[7] * b[2] + a[8] * b[5] + a[9] * b[8], a[7] * b[3] + a[8] * b[6] + a[9] * b[9],
	}
end
local function rot(r, x, y, z) return r[1] * x + r[2] * y + r[3] * z, r[4] * x + r[5] * y + r[6] * z, r[7] * x + r[8] * y + r[9] * z end
local function tr(r) return { r[1], r[4], r[7], r[2], r[5], r[8], r[3], r[6], r[9] } end
CFmt.__index = function(c, k)
	if k == "Position" or k == "p" then return v3(c.x, c.y, c.z)
	elseif k == "X" then return c.x elseif k == "Y" then return c.y elseif k == "Z" then return c.z
	elseif k == "LookVector" then local r = c.r; return v3(-r[3], -r[6], -r[9])
	elseif k == "RightVector" then local r = c.r; return v3(r[1], r[4], r[7])
	elseif k == "UpVector" then local r = c.r; return v3(r[2], r[5], r[8])
	elseif k == "Rotation" then return mk(0, 0, 0, c.r) end
	local f = CF[k]; if f then return f end
	error("'" .. tostring(k) .. "' is not a valid member of CFrame", 2)
end
CFmt.__newindex = function() error("CFrame is read-only", 2) end
CFmt.__type = "CFrame"
CFmt.__mul = function(a, b)
	if getmetatable(b) == CFmt then
		local x, y, z = rot(a.r, b.x, b.y, b.z)
		return mk(a.x + x, a.y + y, a.z + z, mulR(a.r, b.r))
	elseif getmetatable(b) == V3mt then
		local x, y, z = rot(a.r, b.X, b.Y, b.Z)
		return v3(a.x + x, a.y + y, a.z + z)
	end
	error("bad CFrame multiply", 2)
end
CFmt.__add = function(a, v) return mk(a.x + v.X, a.y + v.Y, a.z + v.Z, a.r) end
CFmt.__sub = function(a, v) return mk(a.x - v.X, a.y - v.Y, a.z - v.Z, a.r) end
CFmt.__tostring = function(c) return ("CF(%g,%g,%g)"):format(c.x, c.y, c.z) end
function CF.Inverse(c) local rt = tr(c.r); local x, y, z = rot(rt, c.x, c.y, c.z); return mk(-x, -y, -z, rt) end
function CF.ToObjectSpace(a, b) return a:Inverse() * b end
function CF.ToWorldSpace(a, b) return a * b end
function CF.PointToObjectSpace(a, v) return a:Inverse() * v end
function CF.PointToWorldSpace(a, v) return a * v end
function CF.VectorToWorldSpace(a, v) local x, y, z = rot(a.r, v.X, v.Y, v.Z); return v3(x, y, z) end
function CF.VectorToObjectSpace(a, v) local x, y, z = rot(tr(a.r), v.X, v.Y, v.Z); return v3(x, y, z) end
function CF.GetComponents(c) local r = c.r; return c.x, c.y, c.z, r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9] end
CF.components = CF.GetComponents
function CF.ToOrientation(c) -- YXZ
	local m = c.r
	local m23 = math.clamp(m[6], -1, 1)
	local x = asin(-m23)
	local y, z
	if math.abs(m23) < 0.9999999 then y = atan2(m[3], m[9]); z = atan2(m[4], m[5]) else y = atan2(-m[7], m[1]); z = 0 end
	return x, y, z
end
function CF.ToEulerAnglesYXZ(c) return CF.ToOrientation(c) end
function CF.Lerp(a, b, t) -- position lerp + snap rotation (good enough)
	return mk(a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t, a.z + (b.z - a.z) * t, t < 0.5 and a.r or b.r)
end
local function Rx(a) local c, s = cos(a), sin(a); return { 1, 0, 0, 0, c, -s, 0, s, c } end
local function Ry(a) local c, s = cos(a), sin(a); return { c, 0, s, 0, 1, 0, -s, 0, c } end
local function Rz(a) local c, s = cos(a), sin(a); return { c, -s, 0, s, c, 0, 0, 0, 1 } end
local function lookAt(at, target, up)
	up = up or v3(0, 1, 0)
	local look = target - at
	if look.Magnitude < 1e-9 then return mk(at.X, at.Y, at.Z, ID) end
	look = look.Unit
	local right = look:Cross(up)
	if right.Magnitude < 1e-6 then right = look:Cross(v3(0, 0, 1)) end
	right = right.Unit
	local u = right:Cross(look)
	return mk(at.X, at.Y, at.Z, { right.X, u.X, -look.X, right.Y, u.Y, -look.Y, right.Z, u.Z, -look.Z })
end
T.CFrame = {
	new = function(a, b, c, ...)
		if a == nil then return mk(0, 0, 0, ID) end
		if type(a) == "number" then
			local rest = { ... }
			if #rest == 9 then return mk(a, b, c, rest) end
			return mk(a, b, c, ID)
		end
		if b ~= nil then return lookAt(a, b) end
		return mk(a.X, a.Y, a.Z, ID)
	end,
	lookAt = lookAt,
	Angles = function(x, y, z) return mk(0, 0, 0, mulR(mulR(Rx(x or 0), Ry(y or 0)), Rz(z or 0))) end,
	fromOrientation = function(x, y, z) return mk(0, 0, 0, mulR(mulR(Ry(y or 0), Rx(x or 0)), Rz(z or 0))) end,
	fromAxisAngle = function(axis, a)
		local u = axis.Unit; local c, s = cos(a), sin(a); local t = 1 - c; local x, y, z = u.X, u.Y, u.Z
		return mk(0, 0, 0, { t * x * x + c, t * x * y - s * z, t * x * z + s * y, t * x * y + s * z, t * y * y + c, t * y * z - s * x, t * x * z - s * y, t * y * z + s * x, t * z * z + c })
	end,
	identity = mk(0, 0, 0, ID),
}
T.CFrame.fromEulerAnglesXYZ = T.CFrame.Angles
-- re-orthonormalize (Roblox keeps part rotations orthonormal); columns: right, up, back
function T.orthoCF(c)
	local r = c.r
	local rx, ry, rz = r[1], r[4], r[7]
	local ux, uy, uz = r[2], r[5], r[8]
	local l = math.sqrt(rx * rx + ry * ry + rz * rz); if l < 1e-12 then return c end
	rx, ry, rz = rx / l, ry / l, rz / l
	local d = ux * rx + uy * ry + uz * rz
	ux, uy, uz = ux - d * rx, uy - d * ry, uz - d * rz
	l = math.sqrt(ux * ux + uy * uy + uz * uz); if l < 1e-12 then return c end
	ux, uy, uz = ux / l, uy / l, uz / l
	local bx, by, bz = ry * uz - rz * uy, rz * ux - rx * uz, rx * uy - ry * ux
	return mk(c.x, c.y, c.z, { rx, ux, bx, ry, uy, by, rz, uz, bz })
end
T.CFrame.fromEulerAnglesYXZ = T.CFrame.fromOrientation
T.CFmt = CFmt
---------------------------------------------------------------- Color3 / BrickColor
local C3mt = { __type = "Color3" }
local C3 = {}
C3mt.__index = function(c, k) local f = C3[k]; if f then return f end; error("bad Color3 member " .. tostring(k), 2) end
C3mt.__eq = function(a, b) return a.R == b.R and a.G == b.G and a.B == b.B end
C3mt.__tostring = function(c) return ("%g, %g, %g"):format(c.R, c.G, c.B) end
local function c3(r, g, b) return setmetatable({ R = r or 0, G = g or 0, B = b or 0 }, C3mt) end
function C3.Lerp(a, b, t) return c3(a.R + (b.R - a.R) * t, a.G + (b.G - a.G) * t, a.B + (b.B - a.B) * t) end
function C3.ToHSV(c) return 0, 0, math.max(c.R, c.G, c.B) end
function C3.ToHex(c) return ("%02X%02X%02X"):format(math.floor(c.R * 255 + .5), math.floor(c.G * 255 + .5), math.floor(c.B * 255 + .5)) end
T.Color3 = {
	new = c3,
	fromRGB = function(r, g, b) return c3((r or 0) / 255, (g or 0) / 255, (b or 0) / 255) end,
	fromHSV = function(h, s, v)
		local i = math.floor(h * 6); local f = h * 6 - i; local p, q, t2 = v * (1 - s), v * (1 - f * s), v * (1 - (1 - f) * s)
		i = i % 6
		if i == 0 then return c3(v, t2, p) elseif i == 1 then return c3(q, v, p) elseif i == 2 then return c3(p, v, t2) elseif i == 3 then return c3(p, q, v) elseif i == 4 then return c3(t2, p, v) end
		return c3(v, p, q)
	end,
	fromHex = function(h) h = h:gsub("#", ""); return c3(tonumber(h:sub(1, 2), 16) / 255, tonumber(h:sub(3, 4), 16) / 255, tonumber(h:sub(5, 6), 16) / 255) end,
}
local BCmt = { __type = "BrickColor" }
BCmt.__tostring = function(b) return b.Name end
local BRICKS = { ["Bright red"] = { 196, 40, 28 }, ["Bright blue"] = { 13, 105, 172 }, ["Bright green"] = { 75, 151, 75 }, ["Bright yellow"] = { 245, 205, 48 }, ["Medium stone grey"] = { 163, 162, 165 }, White = { 242, 243, 243 } }
local bcCache = {}
T.BrickColor = {
	new = function(name)
		if type(name) ~= "string" then name = "Medium stone grey" end
		if not bcCache[name] then
			local rgb = BRICKS[name] or { 163, 162, 165 }
			bcCache[name] = setmetatable({ Name = name, Color = T.Color3.fromRGB(rgb[1], rgb[2], rgb[3]) }, BCmt)
		end
		return bcCache[name]
	end,
}
T.BrickColor.White = function() return T.BrickColor.new("White") end
---------------------------------------------------------------- UDim / UDim2 / Vector2 / misc
local UDmt = { __type = "UDim" }
local function udim(s, o) return setmetatable({ Scale = s or 0, Offset = o or 0 }, UDmt) end
T.UDim = { new = udim }
local U2mt = { __type = "UDim2" }
U2mt.__index = function(u, k) if k == "Width" then return u.X elseif k == "Height" then return u.Y end end
local function udim2(xs, xo, ys, yo) return setmetatable({ X = udim(xs, xo), Y = udim(ys, yo) }, U2mt) end
U2mt.__add = function(a, b) return udim2(a.X.Scale + b.X.Scale, a.X.Offset + b.X.Offset, a.Y.Scale + b.Y.Scale, a.Y.Offset + b.Y.Offset) end
T.UDim2 = { new = function(a, b, c, d) if type(a) == "table" then return setmetatable({ X = a, Y = b }, U2mt) end return udim2(a, b, c, d) end,
	fromOffset = function(x, y) return udim2(0, x, 0, y) end, fromScale = function(x, y) return udim2(x, 0, y, 0) end }
local V2mt = { __type = "Vector2" }
V2mt.__index = function(v, k) if k == "Magnitude" then return sqrt(v.X * v.X + v.Y * v.Y) elseif k == "Unit" then local m = sqrt(v.X * v.X + v.Y * v.Y); return T.Vector2.new(v.X / m, v.Y / m) end end
V2mt.__add = function(a, b) return T.Vector2.new(a.X + b.X, a.Y + b.Y) end
V2mt.__sub = function(a, b) return T.Vector2.new(a.X - b.X, a.Y - b.Y) end
V2mt.__div = function(a, b) if type(b) == "number" then return T.Vector2.new(a.X / b, a.Y / b) end return T.Vector2.new(a.X / b.X, a.Y / b.Y) end
V2mt.__unm = function(a) return T.Vector2.new(-a.X, -a.Y) end
V2mt.__mul = function(a, b) if type(b) == "number" then return T.Vector2.new(a.X * b, a.Y * b) end return T.Vector2.new(a.X * b.X, a.Y * b.Y) end
T.Vector2 = { new = function(x, y) return setmetatable({ X = x or 0, Y = y or 0 }, V2mt) end }
T.Vector2.zero = T.Vector2.new(0, 0)
local function simple(tname) local mt = { __type = tname }; return function(...) return setmetatable({ ... }, mt) end end
T.NumberSequence = { new = simple("NumberSequence") }
T.ColorSequence = { new = simple("ColorSequence") }
T.NumberRange = { new = simple("NumberRange") }
T.TweenInfo = { new = simple("TweenInfo") }
T.Rect = { new = simple("Rect") }
T.PhysicalProperties = { new = simple("PhysicalProperties") }
T.NumberSequenceKeypoint = { new = simple("NumberSequenceKeypoint") }
T.ColorSequenceKeypoint = { new = simple("ColorSequenceKeypoint") }
T.Font = { new = simple("Font"), fromEnum = simple("Font") }
---------------------------------------------------------------- Enum
local EImt = { __type = "EnumItem" }
EImt.__tostring = function(e) return "Enum." .. e.EnumType .. "." .. e.Name end
local enumTypes = {}
local ENUM_VALUES = { KeyCode = {} }
T.Enum = setmetatable({}, { __index = function(_, typeName)
	local et = enumTypes[typeName]
	if not et then
		local items = {}
		et = setmetatable({ GetEnumItems = function() local l = {}; for _, v in pairs(items) do table.insert(l, v) end; return l end }, { __index = function(_, name)
			local it = items[name]
			if not it then it = setmetatable({ Name = name, EnumType = typeName, Value = 0 }, EImt); items[name] = it end
			return it
		end })
		enumTypes[typeName] = et
	end
	return et
end })
---------------------------------------------------------------- Random (deterministic xorshift)
local RNmt = {}
RNmt.__index = RNmt
local seedCounter = 12345
function RNmt:_next()
	local s = self.s
	s = bit32.bxor(s, bit32.lshift(s, 13)); s = bit32.bxor(s, bit32.rshift(s, 17)); s = bit32.bxor(s, bit32.lshift(s, 5))
	self.s = s
	return s / 4294967296
end
function RNmt:NextNumber(a, b) local u = self:_next(); if a == nil then return u end; return a + (b - a) * u end
function RNmt:NextInteger(a, b) return a + math.floor(self:_next() * (b - a + 1)) end
T.Random = { new = function(seed)
	seedCounter += 7919
	local s = math.floor((seed or seedCounter) * 2654435761) % 4294967296
	if s == 0 then s = 0x9E3779B9 end
	local r = setmetatable({ s = s }, RNmt); r:_next(); r:_next(); return r
end }
---------------------------------------------------------------- typeof
local DT = { [V3mt] = "Vector3", [CFmt] = "CFrame", [C3mt] = "Color3", [BCmt] = "BrickColor", [UDmt] = "UDim", [U2mt] = "UDim2", [V2mt] = "Vector2", [EImt] = "EnumItem", [RNmt] = "Random" }
T.DT = DT
function T.typeof(v)
	if type(v) == "table" then
		local mt = getmetatable(v)
		if mt then
			if DT[mt] then return DT[mt] end
			if mt.__type then return mt.__type end
		end
	end
	return type(v)
end
return T
