#!/usr/bin/env python3
"""Block-model replay renderer: turns replay.json (from the AI squad play-test) into short MP4/GIF clips
(<= 15 s) and a BEST_*.jpg still. Pure Pillow + ffmpeg; does not touch LuauPlayground.html."""
import json, math, os, shutil, subprocess
from PIL import Image, ImageDraw, ImageFont

W, H = 960, 540
SQUAD_COLORS = {'Kai': (255, 90, 90), 'Rook': (80, 150, 255), 'Sage': (90, 220, 120), 'Wren': (250, 210, 70)}


def _font(size, bold=False):
    try:
        import tools as TOOLS
        candidates = TOOLS.font_candidates(bold=bold)
    except Exception:
        candidates = ['/usr/share/fonts/truetype/dejavu/DejaVuSans%s.ttf' % ('-Bold' if bold else '')]
    for path in candidates:
        try:
            if os.path.exists(path):
                return ImageFont.truetype(path, size)
        except Exception:
            pass
    return ImageFont.load_default()


def hexc(s, default=(160, 160, 160)):
    try:
        return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))
    except Exception:
        return default


def shade(c, f):
    return tuple(max(0, min(255, int(v * f))) for v in c)


class Cam:
    def __init__(self, eye, look):
        self.eye = eye
        fx, fy, fz = (look[i] - eye[i] for i in range(3))
        n = math.sqrt(fx * fx + fy * fy + fz * fz) or 1
        f = (fx / n, fy / n, fz / n)
        # right = f x up
        r = (f[2], 0, -f[0])
        rn = math.sqrt(r[0] ** 2 + r[2] ** 2) or 1
        r = (r[0] / rn, 0, r[2] / rn)
        u = (r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0])
        self.f, self.r, self.u = f, r, u
        self.focal = W * 0.9

    def proj(self, p):
        d = (p[0] - self.eye[0], p[1] - self.eye[1], p[2] - self.eye[2])
        z = sum(d[i] * self.f[i] for i in range(3))
        if z < 1:
            return None
        x = sum(d[i] * self.r[i] for i in range(3))
        y = sum(d[i] * self.u[i] for i in range(3))
        return (W / 2 + x / z * self.focal, H / 2 - y / z * self.focal, z)


def rot_y(x, z, deg):
    a = math.radians(deg)
    return x * math.cos(a) + z * math.sin(a), -x * math.sin(a) + z * math.cos(a)


def box_faces(p, s, ry=0):
    hx, hy, hz = s[0] / 2, s[1] / 2, s[2] / 2
    corners = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            for sz in (-1, 1):
                x, z = rot_y(sx * hx, sz * hz, ry)
                corners.append((p[0] + x, p[1] + sy * hy, p[2] + z))
    # index = sx*4+sy*2+sz with sx,sy,sz in {0,1}
    idx = lambda sx, sy, sz: (sx * 4 + sy * 2 + sz)
    faces = [
        [idx(0, 0, 0), idx(1, 0, 0), idx(1, 0, 1), idx(0, 0, 1)],
        [idx(0, 1, 0), idx(1, 1, 0), idx(1, 1, 1), idx(0, 1, 1)],
        [idx(0, 0, 0), idx(0, 1, 0), idx(0, 1, 1), idx(0, 0, 1)],
        [idx(1, 0, 0), idx(1, 1, 0), idx(1, 1, 1), idx(1, 0, 1)],
        [idx(0, 0, 0), idx(1, 0, 0), idx(1, 1, 0), idx(0, 1, 0)],
        [idx(0, 0, 1), idx(1, 0, 1), idx(1, 1, 1), idx(0, 1, 1)],
    ]
    return [[corners[i] for i in f] for f in faces]


def draw_box(draw, cam, p, s, color, ry=0, outline=(30, 30, 30)):
    faces = box_faces(p, s, ry)
    prims = []
    for k, f in enumerate(faces):
        pr = [cam.proj(c) for c in f]
        if any(q is None for q in pr):
            continue
        depth = sum(q[2] for q in pr) / 4
        prims.append((depth, [(q[0], q[1]) for q in pr], shade(color, [0.6, 1.0, 0.8, 0.75, 0.9, 0.85][k])))
    return prims


def render(replay_path, out_dir, title='AI Squad Play-Test (Kai, Rook, Sage, Wren)', clip_seconds=15, fps=5):
    rep = json.load(open(replay_path))
    frames = rep.get('frames', [])
    static = rep.get('static', [])
    events = rep.get('events', [])
    vdir = os.path.join(out_dir, 'videos'); sdir = os.path.join(out_dir, 'stills'); fdir = os.path.join(out_dir, 'work', 'frames')
    for d in (vdir, sdir, fdir):
        os.makedirs(d, exist_ok=True)
    if not frames:
        return dict(clips=[], still=None, note='no frames')
    max_frames = int(clip_seconds * fps)
    step = max(1, math.ceil(len(frames) / max_frames))
    sel = frames[::step][:max_frames]
    fb, fs = _font(20, True), _font(14)
    cam_state = None
    paths = []
    for i, fr in enumerate(sel):
        ag = [a for a in fr.get('agents', []) if a.get('kind') == 'squad'] or fr.get('agents', [])
        if ag:
            cx = sum(a['p'][0] for a in ag) / len(ag); cy = sum(a['p'][1] for a in ag) / len(ag); cz = sum(a['p'][2] for a in ag) / len(ag)
            spread = max([math.hypot(a['p'][0] - cx, a['p'][2] - cz) for a in ag] + [20])
        else:
            cx = cy = cz = 0; spread = 60
        dist = min(220, max(50, spread * 1.6 + 30))
        want = ((cx + dist * 0.7, cy + dist * 0.6, cz + dist * 0.8), (cx, cy, cz))
        if cam_state is None:
            cam_state = want
        else:
            cam_state = tuple(tuple(c + (w - c) * 0.25 for c, w in zip(cam_state[k], want[k])) for k in range(2))
        cam = Cam(cam_state[0], cam_state[1])
        im = Image.new('RGB', (W, H), (135, 190, 235))
        draw = ImageDraw.Draw(im)
        prims = []
        for s in static:
            if s.get('t', 0) > 0.9:
                continue
            # cull far static parts
            if math.hypot(s['p'][0] - cx, s['p'][2] - cz) > dist * 4 + 200:
                continue
            prims += [(d, pts, col, None) for d, pts, col in draw_box(draw, cam, s['p'], s['s'], hexc(s.get('c', '')), s.get('r', [0, 0, 0])[1])]
        for o in fr.get('loose', []):
            prims += [(d, pts, col, None) for d, pts, col in draw_box(draw, cam, o['p'], o.get('s', [2, 2, 2]), hexc(o.get('c', 'b08050')))]
        labels = []
        for a in fr.get('agents', []):
            col = SQUAD_COLORS.get(a['n'], (200, 200, 200)) if a.get('kind') == 'squad' else (150, 110, 200)
            p = a['p']
            prims += [(d, pts, c, None) for d, pts, c in draw_box(draw, cam, (p[0], p[1], p[2]), (2, 5, 1.2) if not a.get('seated') else (3, 3, 4), col, a.get('yaw', 0))]
            q = cam.proj((p[0], p[1] + 4.5, p[2]))
            if q:
                labels.append((q[0], q[1], a['n'].replace('[BOT] ', ''), col))
        prims.sort(key=lambda x: -x[0])
        for d, pts, col, _ in prims:
            draw.polygon(pts, fill=col, outline=(40, 40, 40))
        for x, y, n, col in labels:
            draw.text((x - 12, y - 16), n, fill=(0, 0, 0), font=fs)
            draw.text((x - 13, y - 17), n, fill=col, font=fs)
        draw.rectangle([0, 0, W, 50], fill=(14, 20, 32))
        draw.text((12, 4), title, fill=(255, 225, 110), font=fb)
        draw.text((12, 28), 't=%.1fs | block-model replay of harness positions (not real models)' % fr.get('t', 0), fill=(225, 235, 248), font=fs)
        recent = [e for e in events if fr.get('t', 0) - 4 <= e.get('t', 0) <= fr.get('t', 0)]
        yy = H - 18 * min(len(recent), 5) - 8
        for e in recent[-5:]:
            draw.rectangle([0, yy - 2, 420, yy + 16], fill=(14, 20, 32))
            draw.text((8, yy), '%s: %s %s' % (e.get('type'), e.get('who', ''), str(e.get('what', e.get('dist', '')))[-40:]), fill=(255, 255, 255), font=fs)
            yy += 18
        p = os.path.join(fdir, 'frame_%04d.jpg' % i)
        im.save(p, quality=88)
        paths.append(p)
    lst = os.path.join(fdir, 'list.txt')
    with open(lst, 'w') as f:
        for p in paths:
            f.write("file '%s'\nduration %.4f\n" % (p, 1.0 / fps))
        f.write("file '%s'\n" % paths[-1])
    mp4 = os.path.join(vdir, 'squad_playtest.mp4'); gif = os.path.join(vdir, 'squad_playtest.gif')
    ffmpeg = None
    try:
        import tools as TOOLS
        ffmpeg = TOOLS.find_ffmpeg()
    except Exception:
        ffmpeg = shutil.which('ffmpeg')
    if ffmpeg:
        subprocess.run([ffmpeg, '-y', '-f', 'concat', '-safe', '0', '-i', lst, '-vf', 'fps=%d,scale=960:540' % fps, '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', mp4], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if os.path.exists(mp4):
            subprocess.run([ffmpeg, '-y', '-i', mp4, '-vf', 'fps=%d,scale=640:-1:flags=lanczos,split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse' % fps, gif], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # stills still work without ffmpeg; clips are skipped with no crash
    # BEST still: frame with most squad activity (events nearby) else middle
    best_i = len(paths) // 2
    if events:
        counts = []
        for i, fr in enumerate(sel):
            counts.append(sum(1 for e in events if abs(e.get('t', 0) - fr.get('t', 0)) < 2))
        if max(counts) > 0:
            best_i = counts.index(max(counts))
    best = os.path.join(sdir, 'BEST_squad_playtest.jpg')
    shutil.copyfile(paths[best_i], best)
    return dict(clips=[p for p in (mp4, gif) if os.path.exists(p)], still=best, frames=len(paths), seconds=round(len(paths) / fps, 1))


if __name__ == '__main__':
    import sys
    print(json.dumps(render(sys.argv[1], sys.argv[2])))
