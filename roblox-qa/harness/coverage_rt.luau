-- ===== Phase 5: coverage hit tracking (scripts loaded/executed, functions invoked) =====
-- Zero-cost when disabled. When enabled (qa_opts coverage = true):
--  * sim.luau records every Script/LocalScript run and every ModuleScript require (per context)
--  * SIGmt:Connect / Once record the callback definition (debug.info) and wrap it with a thin
--    counter (an xpcall trampoline keeps the original error message + traceback intact)
--  * module tables returned by require get their exported functions wrapped the same way
local R = {}
R.enabled = false
R.scripts = {}   -- key fullName = { class=, contexts = {[ctx]=true}, loads=n, kind= }
R.funcs = {}     -- [src .. ":" .. line] = { src=, line=, name=, kind=, hits=n }
R.wrapped = setmetatable({}, { __mode = "k" })
R.counts = { connects = 0, exports = 0, calls = 0 }

local function scriptRec(name, class, ctx, kind)
	local e = R.scripts[name]
	if not e then e = { class = class, contexts = {}, loads = 0, kind = kind }; R.scripts[name] = e end
	e.loads += 1
	e.contexts[ctx or "?"] = true
	return e
end

function R.scriptRun(name, class, ctx)
	if not R.enabled then return end
	scriptRec(name, class, ctx, "run")
end

function R.funcDef(src, line, name, kind)
	if type(src) ~= "string" or type(line) ~= "number" then return nil end
	local key = src .. ":" .. line
	local e = R.funcs[key]
	if not e then e = { src = src, line = line, name = name, kind = kind, hits = 0 }; R.funcs[key] = e end
	return e
end

local function defOf(fn)
	local ok, src, line, name = pcall(debug.info, fn, "sln")
	if not ok then return nil end
	return src, line, name
end

-- Wrap fn so each call increments its record. Errors propagate unchanged (message + traceback).
function R.wrap(fn, kind)
	if not R.enabled or type(fn) ~= "function" then return fn end
	if R.wrapped[fn] then return fn end
	local src, line, name = defOf(fn)
	if src and src:sub(1, 1) == "=" then src = src:sub(2) end
	-- only project chunks (chunkname "=Service.Path"); harness modules are "./x" or file paths
	if not src or src:sub(1, 1) == "." or src:sub(1, 1) == "/" or src:sub(1, 1) == "[" or src:sub(1, 1) == "(" then return fn end
	local rec = R.funcDef(src, line, name, kind)
	if not rec then return fn end
	-- No xpcall: errors propagate exactly as before, and the runtime's debug.traceback still lists the
	-- original project frames (plus this wrapper frame), so file:line mapping is unchanged.
	local w = function(...)
		rec.hits += 1
		R.counts.calls += 1
		return fn(...)
	end
	R.wrapped[w] = true
	return w
end

function R.moduleLoaded(name, ctx, value)
	if not R.enabled then return value end
	scriptRec(name, "ModuleScript", ctx, "require")
	if type(value) == "function" then
		R.counts.exports += 1
		return R.wrap(value, "export")
	end
	if type(value) ~= "table" then return value end
	local seen = {}
	local function walk(t, depth)
		if seen[t] or depth > 2 then return end
		seen[t] = true
		if table.isfrozen and table.isfrozen(t) then return end
		for k, v in pairs(t) do
			if type(v) == "function" then
				local w = R.wrap(v, "export")
				if w ~= v then
					local ok = pcall(function() t[k] = w end)
					if ok then R.counts.exports += 1 end
				end
			elseif type(v) == "table" and getmetatable(v) == nil then
				walk(v, depth + 1)
			end
		end
	end
	pcall(walk, value, 0)
	return value
end

function R.export()
	local scripts = {}
	for name, e in pairs(R.scripts) do
		local ctxs = {}
		for c in pairs(e.contexts) do table.insert(ctxs, c) end
		table.sort(ctxs)
		table.insert(scripts, { name = name, class = e.class, loads = e.loads, contexts = ctxs })
	end
	table.sort(scripts, function(a, b) return a.name < b.name end)
	local funcs = {}
	for _, e in pairs(R.funcs) do table.insert(funcs, e) end
	table.sort(funcs, function(a, b) if a.src ~= b.src then return a.src < b.src end return a.line < b.line end)
	return { enabled = R.enabled, scripts = scripts, funcs = funcs, counts = R.counts }
end

return R
