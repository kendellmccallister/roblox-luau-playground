#!/usr/bin/env python3
"""Phase 5: 2D HUD visual regression diff.

Compares the new run's hud/hud_<viewport>.png against the baseline run's (the directory holding the
baseline qa_report.json) pixel by pixel with Pillow ImageChops. Writes hud/diff_<viewport>.png
(baseline | new | magenta overlay of changed pixels) and hud/hud_diff_overview.png when anything differs.
"""
import argparse, json, os, sys

VIEWPORTS = ['1920x1080', '844x390', '390x844']


def _changed_mask(a, b, tol):
    from PIL import ImageChops
    diff = ImageChops.difference(a, b).convert('RGB')
    r, g, bl = diff.split()
    mx = ImageChops.lighter(ImageChops.lighter(r, g), bl)
    return mx.point(lambda v: 255 if v > tol else 0)


def diff_images(base_path, new_path, out_path=None, tol=8):
    from PIL import Image, ImageDraw, ImageFont
    a = Image.open(base_path).convert('RGB')
    b = Image.open(new_path).convert('RGB')
    resized = False
    if a.size != b.size:
        a = a.resize(b.size)
        resized = True
    mask = _changed_mask(a, b, tol)
    hist = mask.histogram()
    changed = hist[255] if len(hist) > 255 else 0
    total = b.size[0] * b.size[1]
    pct = 100.0 * changed / max(1, total)
    bbox = mask.getbbox()
    res = dict(changed_pixels=changed, total_pixels=total, pct_changed=round(pct, 3),
               changed_bbox=list(bbox) if bbox else None, size=list(b.size), resized_baseline=resized, tolerance=tol)
    if out_path and changed:
        w, h = b.size
        overlay = b.copy()
        magenta = Image.new('RGB', b.size, (255, 0, 255))
        overlay.paste(magenta, (0, 0), mask)
        # dim unchanged pixels slightly so magenta pops
        label_h = 22
        canvas = Image.new('RGB', (w * 3 + 8, h + label_h), (20, 20, 24))
        canvas.paste(a, (0, label_h))
        canvas.paste(b, (w + 4, label_h))
        canvas.paste(overlay, (2 * w + 8, label_h))
        d = ImageDraw.Draw(canvas)
        try:
            font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', 14)
        except Exception:
            font = ImageFont.load_default()
        d.text((4, 3), 'baseline', fill=(230, 230, 230), font=font)
        d.text((w + 8, 3), 'new', fill=(230, 230, 230), font=font)
        d.text((2 * w + 12, 3), 'diff %.2f%% changed (magenta)' % pct, fill=(255, 120, 255), font=font)
        if bbox:
            for ox in (w + 4, 2 * w + 8):
                d.rectangle([ox + bbox[0], label_h + bbox[1], ox + bbox[2] - 1, label_h + bbox[3] - 1], outline=(255, 255, 0))
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        canvas.save(out_path)
        res['diff_png'] = out_path
    return res


def run(out_dir, baseline_report, threshold=5.0, tol=8, viewports=VIEWPORTS):
    """Returns a dict for qa_report.json['hud_diff']."""
    res = dict(status='SKIP', baseline=baseline_report, threshold_pct=threshold, tolerance=tol, viewports={}, shifted=[])
    if not baseline_report:
        res['detail'] = 'no --baseline given'
        return res
    base_dir = os.path.dirname(os.path.abspath(baseline_report))
    base_hud = os.path.join(base_dir, 'hud')
    new_hud = os.path.join(out_dir, 'hud')
    if not os.path.isdir(base_hud) or not any(f.startswith('hud_') and f.endswith('.png') for f in os.listdir(base_hud)):
        res['detail'] = 'baseline directory has no hud/hud_*.png'
        return res
    panels = []
    missing = []
    for vp in viewports:
        bp = os.path.join(base_hud, 'hud_%s.png' % vp)
        npth = os.path.join(new_hud, 'hud_%s.png' % vp)
        if not (os.path.exists(bp) and os.path.exists(npth)):
            missing.append(vp)
            continue
        try:
            r = diff_images(bp, npth, os.path.join(new_hud, 'diff_%s.png' % vp), tol)
        except Exception as e:
            res['viewports'][vp] = dict(error=str(e))
            continue
        r['baseline_png'] = bp
        r['new_png'] = npth
        r['shifted'] = r['pct_changed'] > threshold
        if r['shifted']:
            res['shifted'].append(vp)
        res['viewports'][vp] = r
        if r.get('diff_png'):
            panels.append((vp, r['diff_png'], r['pct_changed']))
    if missing:
        res['missing_viewports'] = missing
    if not res['viewports']:
        res['detail'] = 'no matching HUD PNGs to compare'
        return res
    res['status'] = 'SHIFT' if res['shifted'] else 'OK'
    res['any_changed'] = any((v.get('changed_pixels') or 0) > 0 for v in res['viewports'].values())
    if panels:
        from PIL import Image, ImageDraw
        ims = [(vp, Image.open(p).convert('RGB'), pct) for vp, p, pct in panels]
        width = 1400
        scaled = []
        for vp, im, pct in ims:
            s = min(1.0, width / im.size[0])
            scaled.append((vp, im.resize((int(im.size[0] * s), int(im.size[1] * s))) if s < 1 else im, pct))
        H = sum(im.size[1] + 6 for _, im, _ in scaled) + 6
        W = max(im.size[0] for _, im, _ in scaled) + 12
        canvas = Image.new('RGB', (W, H), (12, 12, 16))
        y = 6
        for vp, im, pct in scaled:
            canvas.paste(im, (6, y))
            y += im.size[1] + 6
        ov = os.path.join(new_hud, 'hud_diff_overview.png')
        canvas.save(ov)
        res['overview_png'] = ov
    return res


def main():
    ap = argparse.ArgumentParser(description='HUD visual regression diff (baseline run dir vs new run dir)')
    ap.add_argument('--out', required=True, help='new run output dir (contains hud/)')
    ap.add_argument('--baseline', required=True, help='baseline qa_report.json (its dir must contain hud/)')
    ap.add_argument('--threshold', type=float, default=5.0)
    ap.add_argument('--tolerance', type=int, default=8)
    a = ap.parse_args()
    r = run(a.out, a.baseline, a.threshold, a.tolerance)
    print(json.dumps(r, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
