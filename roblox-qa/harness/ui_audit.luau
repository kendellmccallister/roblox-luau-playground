-- ===== Multi-device UI & controller auditor (Phase 3) =====
-- Computes on-screen rects with ScreenGui IgnoreGuiInset (36px top bar), UIScale on any ancestor/panel,
-- AnchorPoint, Scale+Offset, UIPadding, UIListLayout, UIGridLayout, UISizeConstraint, and DisplayOrder/ZIndex.
-- Exports structured per-viewport HUD snapshots for hud_layout.json & 2D HUD PNG rendering.
local C = require("./common")
local R, P, S, W, T = C.R, C.P, C.S, C.W, C.T
local U = {}

U.TOP_BAR_INSET = R.TOP_BAR_INSET or 36

local function colorHex(col, fallback)
	if not col then return fallback or "#2d3748" end
	local r = math.clamp(math.floor((col.R or 0) * 255 + 0.5), 0, 255)
	local g = math.clamp(math.floor((col.G or 0) * 255 + 0.5), 0, 255)
	local b = math.clamp(math.floor((col.B or 0) * 255 + 0.5), 0, 255)
	return string.format("#%02x%02x%02x", r, g, b)
end

local function udimPx(u, total, scale)
	if not u then return 0 end
	return (u.Scale or 0) * total + (u.Offset or 0) * scale
end

local function getUIScale(inst)
	local sc = inst:FindFirstChildOfClass("UIScale")
	if not sc then return 1 end
	local v = rawget(sc, "_p").Scale
	if type(v) ~= "number" or v <= 0 then return 1 end
	return v
end

local function applySizeConstraint(inst, w, h, s)
	local sc = inst:FindFirstChildOfClass("UISizeConstraint")
	if not sc then return w, h end
	local p = rawget(sc, "_p")
	if p.MinSize then
		w = math.max(w, (p.MinSize.X or 0) * s)
		h = math.max(h, (p.MinSize.Y or 0) * s)
	end
	if p.MaxSize then
		if (p.MaxSize.X or 0) > 0 then w = math.min(w, p.MaxSize.X * s) end
		if (p.MaxSize.Y or 0) > 0 then h = math.min(h, p.MaxSize.Y * s) end
	end
	return w, h
end

local function sortLayoutKids(kids, sortOrder)
	local so = tostring(sortOrder or "")
	local byName = so:find("Name") ~= nil
	local indexed = {}
	for i, k in ipairs(kids) do table.insert(indexed, { inst = k, idx = i }) end
	table.sort(indexed, function(a, b)
		if byName then
			if a.inst.Name ~= b.inst.Name then return a.inst.Name < b.inst.Name end
			return a.idx < b.idx
		end
		local la = rawget(a.inst, "_p").LayoutOrder or 0
		local lb = rawget(b.inst, "_p").LayoutOrder or 0
		if la ~= lb then return la < lb end
		return a.idx < b.idx
	end)
	local out = {}
	for _, it in ipairs(indexed) do table.insert(out, it.inst) end
	return out
end

local function clipRect(x, y, w, h, clip)
	if not clip then return false end
	local x2, y2 = x + w, y + h
	local cx1, cy1, cx2, cy2 = clip.x, clip.y, clip.x + clip.w, clip.y + clip.h
	return x2 <= cx1 + 1 or x >= cx2 - 1 or y2 <= cy1 + 1 or y >= cy2 - 1
end

local function intersectClip(a, b)
	if not a then return b end
	local x1 = math.max(a.x, b.x)
	local y1 = math.max(a.y, b.y)
	local x2 = math.min(a.x + a.w, b.x + b.w)
	local y2 = math.min(a.y + a.h, b.y + b.h)
	return { x = x1, y = y1, w = math.max(0, x2 - x1), h = math.max(0, y2 - y1) }
end

local function effectiveBgT(c, cp, w, h, vw, vh)
	if cp.BackgroundTransparency ~= nil then return cp.BackgroundTransparency end
	if c.ClassName == "Frame" and cp.BackgroundColor3 == nil and w >= vw * 0.85 and h >= (vh - U.TOP_BAR_INSET) * 0.85 then
		return 1
	end
	return 0
end

local function layoutChildren(parent, px, py, pw, ph, s, vis, sg, displayOrder, ignoreInset, depth, clip, out, vw, vh)
	local list = parent:FindFirstChildOfClass("UIListLayout")
	local grid = parent:FindFirstChildOfClass("UIGridLayout")
	local pad = parent:FindFirstChildOfClass("UIPadding")

	local cpx, cpy, cpw, cph = px, py, pw, ph
	if pad then
		local pp = rawget(pad, "_p")
		local l = udimPx(pp.PaddingLeft, pw, s)
		local r_ = udimPx(pp.PaddingRight, pw, s)
		local t = udimPx(pp.PaddingTop, ph, s)
		local b = udimPx(pp.PaddingBottom, ph, s)
		cpx, cpy = px + l, py + t
		cpw, cph = math.max(0, pw - l - r_), math.max(0, ph - t - b)
	end

	local rawKids = parent:GetChildren()
	local guiKids = {}
	for _, c in ipairs(rawKids) do
		if c:IsA("GuiObject") then table.insert(guiKids, c) end
	end

	if list then
		local lp = rawget(list, "_p")
		guiKids = sortLayoutKids(guiKids, lp.SortOrder)
		local horiz = tostring(lp.FillDirection or ""):find("Horizontal") ~= nil
		local gap = udimPx(lp.Padding, horiz and cpw or cph, s)
		local hAlign = tostring(lp.HorizontalAlignment or "Left")
		local vAlign = tostring(lp.VerticalAlignment or "Top")

		local measured = {}
		local totalMain = 0
		local visCount = 0
		for _, c in ipairs(guiKids) do
			local cp = rawget(c, "_p")
			local cVis = vis and cp.Visible ~= false
			local cScale = getUIScale(c)
			local size = cp.Size or T.UDim2.new(0, 100, 0, 100)
			local w = (size.X.Scale * cpw + size.X.Offset * s) * cScale
			local h = (size.Y.Scale * cph + size.Y.Offset * s) * cScale
			w, h = applySizeConstraint(c, w, h, s * cScale)
			table.insert(measured, { inst = c, cp = cp, vis = cVis, w = w, h = h, cScale = cScale })
			if cp.Visible ~= false then
				visCount += 1
				totalMain += (horiz and w or h)
			end
		end
		if visCount > 1 then totalMain += gap * (visCount - 1) end

		local startMain = 0
		if horiz then
			if hAlign:find("Center") then startMain = (cpw - totalMain) * 0.5
			elseif hAlign:find("Right") then startMain = cpw - totalMain end
		else
			if vAlign:find("Center") then startMain = (cph - totalMain) * 0.5
			elseif vAlign:find("Bottom") then startMain = cph - totalMain end
		end

		local cursor = startMain
		for _, m in ipairs(measured) do
			local c, cp, w, h, cScale = m.inst, m.cp, m.w, m.h, m.cScale
			local x, y
			if horiz then
				x = cpx + cursor
				if vAlign:find("Center") then y = cpy + (cph - h) * 0.5
				elseif vAlign:find("Bottom") then y = cpy + cph - h
				else y = cpy end
				if cp.Visible ~= false then cursor += w + gap end
			else
				y = cpy + cursor
				if hAlign:find("Center") then x = cpx + (cpw - w) * 0.5
				elseif hAlign:find("Right") then x = cpx + cpw - w
				else x = cpx end
				if cp.Visible ~= false then cursor += h + gap end
			end
			local isClipped = clipRect(x, y, w, h, clip)
			local effVis = m.vis and not isClipped
			table.insert(out, {
				sg = sg, inst = c, name = c:GetFullName(), class = c.ClassName,
				x = x, y = y, w = w, h = h, vis = effVis, rawVis = m.vis, clipped = isClipped,
				text = tostring(cp.Text or ""), z = cp.ZIndex or 1, displayOrder = displayOrder,
				ignoreInset = ignoreInset, depth = depth,
				interactive = c:IsA("GuiButton") or c.ClassName == "TextBox",
				bgT = effectiveBgT(c, cp, w, h, vw, vh),
				txtT = cp.TextTransparency ~= nil and cp.TextTransparency or 0,
				bgColor = colorHex(cp.BackgroundColor3, "#2d3748"),
				txtColor = colorHex(cp.TextColor3, "#f7fafc"),
				uiScale = s * cScale,
			})
			local nextClip = clip
			if cp.ClipsDescendants or c.ClassName == "ScrollingFrame" then
				nextClip = intersectClip(clip, { x = x, y = y, w = w, h = h })
			end
			layoutChildren(c, x, y, w, h, s * cScale, m.vis, sg, displayOrder, ignoreInset, depth + 1, nextClip, out, vw, vh)
		end
		return
	end

	if grid then
		local gp = rawget(grid, "_p")
		guiKids = sortLayoutKids(guiKids, gp.SortOrder)
		local cs = gp.CellSize or T.UDim2.new(0, 100, 0, 100)
		local cpad = gp.CellPadding or T.UDim2.new(0, 5, 0, 5)
		local cellW = math.max(1, cs.X.Scale * cpw + cs.X.Offset * s)
		local cellH = math.max(1, cs.Y.Scale * cph + cs.Y.Offset * s)
		local padW = cpad.X.Scale * cpw + cpad.X.Offset * s
		local padH = cpad.Y.Scale * cph + cpad.Y.Offset * s
		local vertFill = tostring(gp.FillDirection or "Horizontal"):find("Vertical") ~= nil
		local maxCells = gp.FillDirectionMaxCells or 0
		local perLine
		if vertFill then
			perLine = maxCells > 0 and maxCells or math.max(1, math.floor((cph + padH) / math.max(1, cellH + padH)))
		else
			perLine = maxCells > 0 and maxCells or math.max(1, math.floor((cpw + padW) / math.max(1, cellW + padW)))
		end

		local idx = 0
		for _, c in ipairs(guiKids) do
			local cp = rawget(c, "_p")
			local cVis = vis and cp.Visible ~= false
			local cScale = getUIScale(c)
			local w, h = cellW * cScale, cellH * cScale
			local col, row
			if vertFill then
				row = idx % perLine
				col = math.floor(idx / perLine)
			else
				col = idx % perLine
				row = math.floor(idx / perLine)
			end
			if cp.Visible ~= false then idx += 1 end
			local x = cpx + col * (cellW + padW)
			local y = cpy + row * (cellH + padH)
			local isClipped = clipRect(x, y, w, h, clip)
			local effVis = cVis and not isClipped
			table.insert(out, {
				sg = sg, inst = c, name = c:GetFullName(), class = c.ClassName,
				x = x, y = y, w = w, h = h, vis = effVis, rawVis = cVis, clipped = isClipped,
				text = tostring(cp.Text or ""), z = cp.ZIndex or 1, displayOrder = displayOrder,
				ignoreInset = ignoreInset, depth = depth,
				interactive = c:IsA("GuiButton") or c.ClassName == "TextBox",
				bgT = effectiveBgT(c, cp, w, h, vw, vh),
				txtT = cp.TextTransparency ~= nil and cp.TextTransparency or 0,
				bgColor = colorHex(cp.BackgroundColor3, "#2d3748"),
				txtColor = colorHex(cp.TextColor3, "#f7fafc"),
				uiScale = s * cScale,
			})
			local nextClip = clip
			if cp.ClipsDescendants or c.ClassName == "ScrollingFrame" then
				nextClip = intersectClip(clip, { x = x, y = y, w = w, h = h })
			end
			layoutChildren(c, x, y, w, h, s * cScale, cVis, sg, displayOrder, ignoreInset, depth + 1, nextClip, out, vw, vh)
		end
		return
	end

	-- Standard AnchorPoint + Scale + Offset layout
	for _, c in ipairs(guiKids) do
		local cp = rawget(c, "_p")
		local cScale = getUIScale(c)
		local size = cp.Size or T.UDim2.new(0, 100, 0, 100)
		local pos = cp.Position or T.UDim2.new()
		local ap = cp.AnchorPoint or T.Vector2.new()
		local w = (size.X.Scale * cpw + size.X.Offset * s) * cScale
		local h = (size.Y.Scale * cph + size.Y.Offset * s) * cScale
		w, h = applySizeConstraint(c, w, h, s * cScale)
		local x = cpx + pos.X.Scale * cpw + pos.X.Offset * s - ap.X * w
		local y = cpy + pos.Y.Scale * cph + pos.Y.Offset * s - ap.Y * h
		local cVis = vis and cp.Visible ~= false
		local isClipped = clipRect(x, y, w, h, clip)
		local effVis = cVis and not isClipped
		table.insert(out, {
			sg = sg, inst = c, name = c:GetFullName(), class = c.ClassName,
			x = x, y = y, w = w, h = h, vis = effVis, rawVis = cVis, clipped = isClipped,
			text = tostring(cp.Text or ""), z = cp.ZIndex or 1, displayOrder = displayOrder,
			ignoreInset = ignoreInset, depth = depth,
			interactive = c:IsA("GuiButton") or c.ClassName == "TextBox",
			bgT = effectiveBgT(c, cp, w, h, vw, vh),
			txtT = cp.TextTransparency ~= nil and cp.TextTransparency or 0,
			bgColor = colorHex(cp.BackgroundColor3, "#2d3748"),
			txtColor = colorHex(cp.TextColor3, "#f7fafc"),
			uiScale = s * cScale,
		})
		local nextClip = clip
		if cp.ClipsDescendants or c.ClassName == "ScrollingFrame" then
			nextClip = intersectClip(clip, { x = x, y = y, w = w, h = h })
		end
		layoutChildren(c, x, y, w, h, s * cScale, cVis, sg, displayOrder, ignoreInset, depth + 1, nextClip, out, vw, vh)
	end
end

function U.dump(player, VW, VH, inset)
	inset = inset or U.TOP_BAR_INSET
	local pg = player:FindFirstChild("PlayerGui")
	local out = {}
	if not pg then return out end
	local guis = {}
	for _, sgui in ipairs(pg:GetChildren()) do
		if sgui:IsA("LayerCollector") and sgui.ClassName == "ScreenGui" then
			table.insert(guis, sgui)
		end
	end
	table.sort(guis, function(a, b)
		return (rawget(a, "_p").DisplayOrder or 0) < (rawget(b, "_p").DisplayOrder or 0)
	end)
	for _, sgui in ipairs(guis) do
		local sp = rawget(sgui, "_p")
		local enabled = sp.Enabled ~= false
		local si = tostring(sp.ScreenInsets or "")
		local ignore = sp.IgnoreGuiInset == true or si:find("None") ~= nil
		local top = ignore and 0 or inset
		local s = getUIScale(sgui)
		local displayOrder = sp.DisplayOrder or 0
		layoutChildren(sgui, 0, top, VW, math.max(0, VH - top), s, enabled, sgui.Name, displayOrder, ignore, 1, nil, out, VW, VH)
	end
	return out
end

local function overlapBox(a, b)
	local x1 = math.max(a.x, b.x)
	local y1 = math.max(a.y, b.y)
	local x2 = math.min(a.x + a.w, b.x + b.w)
	local y2 = math.min(a.y + a.h, b.y + b.h)
	local ow, oh = x2 - x1, y2 - y1
	if ow <= 1 or oh <= 1 then return 0, nil end
	return ow * oh, { x = math.floor(x1), y = math.floor(y1), w = math.floor(ow), h = math.floor(oh) }
end

local function clippedByAncestor(e)
	local n = e.inst.Parent
	while n do
		if n:IsA("GuiObject") and rawget(n, "_p").ClipsDescendants then return true end
		if n.ClassName == "ScrollingFrame" then return true end
		n = n.Parent
	end
	return false
end

local function shortName(fullName)
	return tostring(fullName or ""):gsub("^Players%.[^%.]+%.PlayerGui%.", "")
end

local function isDrawn(e)
	return e.interactive or (e.text ~= "" and e.txtT < 0.95) or e.bgT < 0.95 or e.class == "ViewportFrame" or e.class == "ImageLabel"
end

function U.analyze(elements, VW, VH, touch, inset)
	inset = inset or U.TOP_BAR_INSET
	local issues = { overflow = {}, overlap = {}, small = {} }
	local vis = {}
	for _, e in ipairs(elements) do
		if e.vis and e.w > 1 and e.h > 1 then
			table.insert(vis, e)
		end
	end

	local vpArea = VW * VH
	local opaquePanels = {}
	local modalPanels = {}
	for _, e in ipairs(vis) do
		local area = e.w * e.h
		if (e.class == "Frame" or e.class == "ScrollingFrame" or e.class == "CanvasGroup" or e.class == "ImageLabel") and e.bgT < 0.85 and area >= vpArea * 0.12 then
			table.insert(opaquePanels, e)
			local ln = e.inst.Name:lower()
			local looksModal = ln:find("panel") or ln:find("modal") or ln:find("shop") or ln:find("menu") or ln:find("window") or ln:find("admin") or ln:find("board") or ln:find("dialog") or ln:find("popup")
			if looksModal and area >= vpArea * 0.12 and area <= vpArea * 0.96 then
				table.insert(modalPanels, e)
			end
		end
	end

	local covered = {}
	for _, e in ipairs(vis) do
		local eArea = e.w * e.h
		for _, panel in ipairs(opaquePanels) do
			if panel.displayOrder > e.displayOrder and not e.inst:IsDescendantOf(panel.inst) and not panel.inst:IsDescendantOf(e.inst) then
				local ov = overlapBox(e, panel)
				if ov >= eArea * 0.95 then
					covered[e] = panel
					break
				end
			end
		end
	end

	for _, e in ipairs(vis) do
		if not covered[e] and isDrawn(e) and not clippedByAncestor(e) then
			local overLeft = math.max(0, -e.x)
			local overTop = math.max(0, -e.y)
			local overRight = math.max(0, e.x + e.w - VW)
			local overBottom = math.max(0, e.y + e.h - VH)
			local over = overLeft + overTop + overRight + overBottom
			if over > 3 then
				table.insert(issues.overflow, {
					name = shortName(e.name),
					sg = e.sg,
					displayOrder = e.displayOrder,
					px = math.floor(over),
					rect = { math.floor(e.x), math.floor(e.y), math.floor(e.w), math.floor(e.h) },
					text = e.text:sub(1, 30),
				})
			end
		end
		if not covered[e] and touch and e.interactive and math.min(e.w, e.h) < 44 and math.min(e.w, e.h) > 4 then
			table.insert(issues.small, {
				name = shortName(e.name),
				w = math.floor(e.w),
				h = math.floor(e.h),
				text = e.text:sub(1, 24),
			})
		end
	end

	local btns = {}
	for _, e in ipairs(vis) do
		if e.interactive and not covered[e] then table.insert(btns, e) end
	end
	local seenPairs = {}
	for i = 1, #btns do
		for j = i + 1, #btns do
			local a, b = btns[i], btns[j]
			if not a.inst:IsDescendantOf(b.inst) and not b.inst:IsDescendantOf(a.inst) then
				local ov, box = overlapBox(a, b)
				if ov > 200 and ov > 0.25 * math.min(a.w * a.h, b.w * b.h) then
					local pk = a.name .. "|" .. b.name
					if not seenPairs[pk] then
						seenPairs[pk] = true
						table.insert(issues.overlap, {
							a = shortName(a.name),
							b = shortName(b.name),
							area = math.floor(ov),
							box = box,
							ta = a.text:sub(1, 20),
							tb = b.text:sub(1, 20),
							da = a.displayOrder,
							db = b.displayOrder,
							reason = "interactive_overlap",
						})
					end
				end
			end
		end
	end

	for _, modal in ipairs(modalPanels) do
		if not covered[modal] then
			for _, hud in ipairs(vis) do
				if hud.displayOrder > modal.displayOrder
					and hud.sg ~= modal.sg
					and not covered[hud]
					and isDrawn(hud)
					and (hud.bgT < 0.9 or (hud.text ~= "" and hud.txtT < 0.9))
					and hud.w * hud.h < vpArea * 0.5
					and not hud.inst:IsDescendantOf(modal.inst)
					and not modal.inst:IsDescendantOf(hud.inst)
				then
					local inHigherModal = false
					for _, mp in ipairs(modalPanels) do
						if mp.displayOrder > modal.displayOrder and (hud == mp or hud.inst:IsDescendantOf(mp.inst)) then
							inHigherModal = true
							break
						end
					end
					local parentDrawn = false
					local pInst = hud.inst.Parent
					if pInst and pInst:IsA("GuiObject") then
						local pp = rawget(pInst, "_p")
						if pp.Visible ~= false and (pp.BackgroundTransparency or 0) < 0.9 then
							parentDrawn = true
						end
					end
					if not inHigherModal and not parentDrawn then
						local ov, box = overlapBox(hud, modal)
						if ov > 200 and ov > 0.15 * (hud.w * hud.h) then
							local pk = "hud_over_modal|" .. hud.name .. "|" .. modal.name
							if not seenPairs[pk] then
								seenPairs[pk] = true
								table.insert(issues.overlap, {
									a = shortName(hud.name),
									b = shortName(modal.name),
									area = math.floor(ov),
									box = box,
									ta = hud.text:sub(1, 20),
									tb = modal.inst.Name:sub(1, 20),
									da = hud.displayOrder,
									db = modal.displayOrder,
									reason = "higher_displayorder_over_modal",
								})
							end
						end
					end
				end
			end
		end
	end

	return issues, #vis
end

function U.snapshot(elements, issues, meta)
	local outEls = {}
	for _, e in ipairs(elements) do
		if e.vis and e.w > 1 and e.h > 1 and isDrawn(e) then
			table.insert(outEls, {
				name = shortName(e.name),
				sg = e.sg,
				class = e.class,
				displayOrder = e.displayOrder,
				zIndex = e.z,
				ignoreGuiInset = e.ignoreInset,
				depth = e.depth,
				x = math.floor(e.x + 0.5),
				y = math.floor(e.y + 0.5),
				w = math.floor(e.w + 0.5),
				h = math.floor(e.h + 0.5),
				visible = true,
				interactive = e.interactive,
				text = e.text:sub(1, 60),
				bgColor = e.bgColor,
				bgTransparency = math.floor((e.bgT or 0) * 100) / 100,
				txtColor = e.txtColor,
				txtTransparency = math.floor((e.txtT or 0) * 100) / 100,
			})
		end
	end
	return {
		viewport = meta.viewport,
		w = meta.w,
		h = meta.h,
		inset = meta.inset or U.TOP_BAR_INSET,
		input = meta.input,
		screengui_abs_size = { meta.w, math.max(0, meta.h - (meta.inset or U.TOP_BAR_INSET)) },
		visible_elements = #outEls,
		elements = outEls,
		overlaps = issues.overlap or {},
		overflows = issues.overflow or {},
		small_touch = issues.small or {},
	}
end

-- glyph audit: visible text / images in gamepad mode
function U.glyphs(elements)
	local xbox, ps, samples = 0, 0, {}
	for _, e in ipairs(elements) do
		if e.vis and e.text ~= "" then
			local t = e.text
			if t:find("\226\150") or t:find("\226\151") or t:find("\226\156") or t:find("L1") or t:find("R1") or t:find("L2") or t:find("R2") or t:find("Cross") then ps += 1 end
			for _, pat in ipairs({ "LT", "RT", "LB", "RB" }) do
				if t:match("%f[%a]" .. pat .. "%f[%A]") then
					xbox += 1
					if #samples < 6 then table.insert(samples, shortName(e.name) .. " = " .. t:sub(1, 30)) end
				end
			end
		end
	end
	return { xbox_like = xbox, ps_like = ps, samples = samples }
end

function U.visibleScreens(player)
	local pg = player:FindFirstChild("PlayerGui")
	local out = {}
	if not pg then return out end
	for _, g in ipairs(pg:GetDescendants()) do
		if g:IsA("GuiObject") and g.Visible ~= false then
			local n, ok = g.Parent, true
			while n and n ~= pg do
				if n:IsA("GuiObject") and n.Visible == false then ok = false end
				if n.ClassName == "ScreenGui" and n.Enabled == false then ok = false end
				n = n.Parent
			end
			if ok then out[g] = true end
		end
	end
	return out
end

return U
