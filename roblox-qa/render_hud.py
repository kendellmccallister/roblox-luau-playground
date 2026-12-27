#!/usr/bin/env python3
"""2D HUD wireframe/mockup PNG renderer for roblox-qa (Phase 3).

Reads hud_layout.json and produces:
  - hud/hud_844x390.png
  - hud/hud_390x844.png
  - hud/hud_1920x1080.png
  - hud/hud_overview.png (combined contact sheet)
"""
import json
import os
from PIL import Image, ImageDraw, ImageFont


def _hex_to_rgb(h, fallback=(45, 55, 72)):
    if not isinstance(h, str) or not h.startswith('#') or len(h) != 7:
        return fallback
    try:
        return (int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16))
    except ValueError:
        return fallback


def _load_font(size):
    try:
        import tools as TOOLS
        candidates = TOOLS.font_candidates(bold=True) + TOOLS.font_candidates(bold=False)
    except Exception:
        candidates = [
            '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
            '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
            '/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf',
        ]
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _render_viewport(vp):
    W = int(vp.get('w', 1920))
    H = int(vp.get('h', 1080))
    inset = int(vp.get('inset', 36))
    elements = vp.get('elements') or []
    overlaps = vp.get('overlaps') or []
    overflows = vp.get('overflows') or []

    base = Image.new('RGBA', (W, H), (22, 27, 34, 255))
    bg_draw = ImageDraw.Draw(base)

    # Subtle background grid
    step = 40 if W <= 900 else 80
    for gx in range(0, W, step):
        bg_draw.line([(gx, 0), (gx, H)], fill=(33, 38, 45, 255), width=1)
    for gy in range(0, H, step):
        bg_draw.line([(0, gy), (W, gy)], fill=(33, 38, 45, 255), width=1)

    # 36px Roblox top-bar safe area
    if inset > 0:
        bar_ov = Image.new('RGBA', (W, H), (0, 0, 0, 0))
        bd = ImageDraw.Draw(bar_ov)
        bd.rectangle([0, 0, W, inset], fill=(40, 58, 92, 165))
        for hx in range(-inset, W + inset, 16):
            bd.line([(hx, 0), (hx + inset, inset)], fill=(90, 125, 180, 90), width=1)
        bd.line([(0, inset), (W, inset)], fill=(250, 204, 21, 220), width=2)
        base = Image.alpha_composite(base, bar_ov)

    font_sm = _load_font(11 if W <= 900 else 14)
    font_xs = _load_font(9 if W <= 900 else 11)
    font_alert = _load_font(12 if W <= 900 else 16)

    # Sort elements in real Roblox paint order: DisplayOrder, ZIndex, depth
    sorted_els = sorted(
        elements,
        key=lambda e: (int(e.get('displayOrder', 0)), int(e.get('zIndex', 1)), int(e.get('depth', 1)))
    )

    overlay = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)

    for e in sorted_els:
        x = int(e.get('x', 0))
        y = int(e.get('y', 0))
        w = int(e.get('w', 0))
        h = int(e.get('h', 0))
        if w <= 1 or h <= 1:
            continue
        x2, y2 = x + w, y + h
        bg_t = float(e.get('bgTransparency', 0))
        txt_t = float(e.get('txtTransparency', 0))
        bg_rgb = _hex_to_rgb(e.get('bgColor'), (45, 55, 72))
        txt_rgb = _hex_to_rgb(e.get('txtColor'), (240, 246, 252))
        interactive = bool(e.get('interactive'))
        cls = e.get('class', '')

        if bg_t < 0.98:
            alpha = max(20, min(235, int((1.0 - bg_t) * 225)))
            od.rectangle([x, y, x2, y2], fill=(bg_rgb[0], bg_rgb[1], bg_rgb[2], alpha))

        # Outline color by role
        if cls == 'ViewportFrame':
            outline = (188, 140, 255, 220)
        elif interactive:
            outline = (88, 166, 255, 220)
        elif bg_t < 0.95:
            outline = (139, 148, 158, 150)
        else:
            outline = None
        if outline:
            od.rectangle([x, y, x2, y2], outline=outline, width=1)

        # Label text
        txt = (e.get('text') or '').replace('\n', ' ').strip()
        if txt and txt_t < 0.95 and w >= 16 and h >= 10:
            max_chars = max(3, int((w - 6) / (6 if W <= 900 else 8)))
            label = txt[:max_chars] + ('...' if len(txt) > max_chars else '')
            # Ensure contrast on dark canvas if transparent bg
            lum = 0.299 * txt_rgb[0] + 0.587 * txt_rgb[1] + 0.114 * txt_rgb[2]
            if bg_t >= 0.8 and lum < 80:
                txt_rgb = (230, 237, 243)
            od.text((x + 4, y + max(1, (h - (12 if W <= 900 else 15)) // 2)), label, fill=(txt_rgb[0], txt_rgb[1], txt_rgb[2], 245), font=font_sm)

        # DisplayOrder tag on notable panels
        if int(e.get('depth', 1)) <= 2 and w >= 90 and h >= 28 and bg_t < 0.9:
            do_tag = 'DO:%s %s' % (e.get('displayOrder', 0), (e.get('sg') or '')[:14])
            od.text((x + 3, y + 2), do_tag, fill=(250, 204, 21, 200), font=font_xs)

    base = Image.alpha_composite(base, overlay)

    # Top-bar label (drawn above elements so it stays legible)
    top_draw = ImageDraw.Draw(base)
    if inset > 0:
        top_draw.text((8, max(2, (inset - 12) // 2)), 'Roblox Top Bar (%dpx safe inset)' % inset, fill=(250, 204, 21, 255), font=font_xs)

    # Red highlights for overlaps & cutoffs
    alert_ov = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    ad = ImageDraw.Draw(alert_ov)

    for ov in overlaps:
        box = ov.get('box')
        if box:
            bx, by, bw, bh = int(box['x']), int(box['y']), int(box['w']), int(box['h'])
            ad.rectangle([bx, by, bx + bw, by + bh], fill=(255, 59, 48, 95), outline=(255, 59, 48, 255), width=3)
            tag = 'OVERLAP'
            ad.rectangle([bx, max(0, by - 18), bx + 78, max(18, by)], fill=(220, 38, 38, 235))
            ad.text((bx + 4, max(1, by - 16)), tag, fill=(255, 255, 255, 255), font=font_xs)

    for of in overflows:
        rect = of.get('rect')
        if rect and len(rect) == 4:
            rx, ry, rw, rh = [int(v) for v in rect]
            cx1, cy1 = max(0, min(W - 4, rx)), max(0, min(H - 4, ry))
            cx2, cy2 = max(cx1 + 4, min(W - 1, rx + rw)), max(cy1 + 4, min(H - 1, ry + rh))
            ad.rectangle([cx1, cy1, cx2, cy2], fill=(255, 59, 48, 70), outline=(255, 59, 48, 255), width=3)
            tag = 'CUTOFF +%dpx' % int(of.get('px', 0))
            ad.rectangle([cx1, max(0, cy1 - 18), min(W, cx1 + 108), max(18, cy1)], fill=(220, 38, 38, 235))
            ad.text((cx1 + 4, max(1, cy1 - 16)), tag, fill=(255, 255, 255, 255), font=font_xs)

    base = Image.alpha_composite(base, alert_ov)
    return base.convert('RGB')


def _build_overview(vp_items, out_path):
    CW, CH = 1600, 1080
    canvas = Image.new('RGB', (CW, CH), (13, 17, 23))
    draw = ImageDraw.Draw(canvas)
    f_title = _load_font(24)
    f_sub = _load_font(15)
    f_sm = _load_font(13)

    total_ov = sum(len(v.get('overlaps') or []) for v, _ in vp_items)
    total_of = sum(len(v.get('overflows') or []) for v, _ in vp_items)

    # Header bar
    draw.rectangle([0, 0, CW, 62], fill=(22, 27, 34))
    draw.line([(0, 62), (CW, 62)], fill=(48, 54, 61), width=2)
    draw.text((24, 16), 'roblox-qa  2D HUD Layout Overview', fill=(240, 246, 252), font=f_title)
    badge_bg = (35, 134, 54) if (total_ov == 0 and total_of == 0) else (218, 54, 51)
    badge_txt = 'PASS: 0 overlaps, 0 cutoffs' if (total_ov == 0 and total_of == 0) else ('ALERT: %d overlap(s), %d cutoff(s)' % (total_ov, total_of))
    draw.rounded_rectangle([CW - 380, 14, CW - 24, 48], radius=8, fill=badge_bg)
    draw.text((CW - 364, 22), badge_txt, fill=(255, 255, 255), font=f_sub)

    by_dim = {'%dx%d' % (int(v['w']), int(v['h'])): (v, img) for v, img in vp_items}

    def place_card(key, bx, by, max_w, max_h, label):
        item = by_dim.get(key)
        if not item:
            return
        v, img = item
        abs_sz = v.get('screengui_abs_size') or [v['w'], max(0, v['h'] - v.get('inset', 36))]
        ov_n = len(v.get('overlaps') or [])
        of_n = len(v.get('overflows') or [])
        hdr = '%s %dx%d (SG %dx%d | %d els | %dov %dcut)' % (
            label, v['w'], v['h'], abs_sz[0], abs_sz[1], v.get('visible_elements', 0), ov_n, of_n
        )
        draw.text((bx, by), hdr, fill=(201, 209, 217), font=f_sm)
        scale = min(max_w / img.width, (max_h - 26) / img.height)
        nw, nh = max(1, int(img.width * scale)), max(1, int(img.height * scale))
        resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
        canvas.paste(resized, (bx, by + 24))
        border_col = (48, 54, 61) if (ov_n == 0 and of_n == 0) else (248, 81, 73)
        draw.rectangle([bx - 1, by + 23, bx + nw, by + 24 + nh], outline=border_col, width=2)

    place_card('1920x1080', 24, 80, 1080, 560, 'Desktop')
    place_card('390x844', 1140, 80, 436, 960, 'Phone Portrait')
    place_card('844x390', 24, 660, 860, 396, 'Phone Landscape')

    # Legend box (bottom middle)
    lx, ly = 905, 684
    draw.rounded_rectangle([lx, ly, 1120, 1020], radius=10, fill=(22, 27, 34), outline=(48, 54, 61), width=1)
    draw.text((lx + 14, ly + 14), 'Legend', fill=(240, 246, 252), font=f_sub)
    legend_rows = [
        ((250, 204, 21), '36px Roblox Top Bar'),
        ((88, 166, 255), 'Interactive Button'),
        ((188, 140, 255), 'ViewportFrame (3D)'),
        ((139, 148, 158), 'Panel / Label'),
        ((255, 59, 48), 'Overlap / Cutoff'),
    ]
    for idx, (col, text) in enumerate(legend_rows):
        ry = ly + 48 + idx * 34
        draw.rectangle([lx + 14, ry, lx + 32, ry + 18], fill=col)
        draw.text((lx + 42, ry + 1), text, fill=(201, 209, 217), font=f_sm)

    canvas.save(out_path)


def render(hud_json_path, out_dir):
    data = json.load(open(hud_json_path))
    os.makedirs(out_dir, exist_ok=True)
    artifacts = {}
    vp_items = []
    for vp in data.get('viewports', []):
        img = _render_viewport(vp)
        dim = '%dx%d' % (int(vp['w']), int(vp['h']))
        p = os.path.join(out_dir, 'hud_%s.png' % dim)
        img.save(p)
        artifacts['hud_' + dim] = p
        vp_items.append((vp, img))
    if vp_items:
        ov_path = os.path.join(out_dir, 'hud_overview.png')
        _build_overview(vp_items, ov_path)
        artifacts['hud_overview'] = ov_path
    return artifacts


if __name__ == '__main__':
    import sys
    if len(sys.argv) < 3:
        print('Usage: render_hud.py <hud_layout.json> <out_hud_dir>')
        sys.exit(1)
    res = render(sys.argv[1], sys.argv[2])
    print(json.dumps(res, indent=2))
