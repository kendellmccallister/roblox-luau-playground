#!/usr/bin/env python3
"""Phone performance & physics linter: static scan of scripts + .rbxlx XML for mobile hazards."""
import re, xml.etree.ElementTree as ET
from scanner import issue, strip_code, line_of

HEAVY = [
    (r':GetDescendants\s*\(', 'GetDescendants'),
    (r':GetChildren\s*\(', 'GetChildren'),
    (r':FindFirstChild\s*\([^)]*,\s*true\s*\)', 'FindFirstChild(..., true)'),
    (r'Instance\.new\s*\(', 'Instance.new'),
    (r':GetTagged\s*\(', 'CollectionService:GetTagged'),
    (r':GetPartBoundsIn\w+\s*\(', 'spatial bounds query'),
    (r'workspace:Raycast\s*\(', 'Raycast'),
]
LOOP_CONNECT = re.compile(r'(?:RunService\.)?(Heartbeat|RenderStepped|Stepped|PreRender|PostSimulation|PreSimulation)\s*:\s*Connect\s*\(\s*function')


import re

_TOK = re.compile(r'[A-Za-z_]\w*|\d+\.?\d*|\.\.|::|==|~=|<=|>=|[-+*/%^#<>=(){}\[\].,;:]|\S')
# an 'if' right after one of these starts a Luau if-expression (no 'end')
_EXPR_POS = set(['=', '(', ',', '{', '[', 'return', 'and', 'or', 'not', '..', '+', '-', '*', '/', '%', '^', '#', '<', '>', '<=', '>=', '==', '~=', '::'])


def _block_end(code, start):
    """End offset of a block body starting at `start` (depth 1), tracking block keywords.
    - 'elseif ... then' continues the same if block (no extra 'end').
    - Luau if-expressions (`x = if c then a elseif d then b else e`) have no 'end'."""
    depth = 1
    prev = None
    pending = None  # 'stmt' | 'expr' | 'elseif' : if/elseif waiting for its 'then'
    for m in _TOK.finditer(code, start):
        w = m.group(0)
        if w == 'if':
            pending = 'expr' if prev in _EXPR_POS else 'stmt'
        elif w == 'elseif':
            pending = 'elseif'
        elif w == 'then':
            if pending != 'expr' and pending != 'elseif':
                depth += 1
            pending = None
        elif w in ('function', 'do', 'repeat'):
            depth += 1
        elif w in ('end', 'until'):
            depth -= 1
            if depth == 0:
                return m.end()
        prev = w
    return len(code)


def lint_scripts(scripts):
    findings = []
    for key, s in scripts.items():
        code, _ = strip_code(s['source'])
        for m in LOOP_CONNECT.finditer(code):
            body_start = code.find(')', m.end())
            end = _block_end(code, m.end())
            body = code[m.end():end]
            hits = []
            for pat, label in HEAVY:
                n = len(re.findall(pat, body))
                if n and not (label == 'GetChildren' and n < 2):
                    hits.append('%s x%d' % (label, n))
            # while true loops inside frame callbacks
            if hits:
                ln = line_of(code, m.start())
                sev = 'warning' if any(h.startswith(('GetDescendants', 'Instance.new', 'FindFirstChild')) for h in hits) else 'info'
                findings.append(issue('PERF_FRAME_HEAVY', sev, 'performance', s['file'], ln,
                                      '%s callback does heavy work every frame: %s' % (m.group(1), ', '.join(hits)),
                                      'Cache results outside the callback, throttle to a few Hz (accumulator), or reuse instances (pooling).'))
        # unbounded while true without wait (block-aware)
        for m in re.finditer(r'\bwhile\s+true\s+do', code):
            end = _block_end(code, m.end())
            body = code[m.end():end]
            if not re.search(r'\bwait\s*\(|:Wait\s*\(|\breturn\b|\bbreak\b', body):
                findings.append(issue('PERF_BUSY_LOOP', 'warning', 'performance', s['file'], line_of(code, m.start()),
                                      'while true loop without a wait/yield (can freeze the script or hit exhaustion)', 'Add task.wait(...) inside the loop.'))
    return findings


def _num(props, name):
    for p in props:
        if p.get('name') == name:
            try:
                return float(p.text)
            except Exception:
                return None
    return None


def _name(it):
    pr = it.find('Properties')
    if pr is not None:
        for p in pr:
            if p.get('name') == 'Name':
                return p.text or ''
    return it.get('class')


def lint_place(rbxlx):
    findings, metrics = [], dict(parts=0, unanchored=0, particle_emitters=0, sounds=0, meshparts=0)
    if not rbxlx:
        return findings, metrics
    root = ET.parse(rbxlx).getroot()
    unanchored_static = []

    def walk(it, path):
        cls = it.get('class')
        nm = _name(it)
        pr = it.find('Properties')
        props = list(pr) if pr is not None else []
        where = '/'.join(path + [nm])
        if cls == 'ParticleEmitter':
            metrics['particle_emitters'] += 1
            rate = _num(props, 'Rate')
            life = None
            for p in props:
                if p.get('name') == 'Lifetime':
                    try:
                        life = float(p.findtext('max') or p.text or 0)
                    except Exception:
                        life = None
            enabled = not any(p.get('name') == 'Enabled' and (p.text or '').strip() == 'false' for p in props)
            if rate is not None and rate > 60 and enabled:
                findings.append(issue('PERF_PARTICLES', 'warning', 'performance', where, None,
                                      'ParticleEmitter Rate %.0f (> 60) is heavy on phones' % rate, 'Lower Rate (<= 30-40) or disable on low-end devices.'))
            if life is not None and life > 10:
                findings.append(issue('PERF_PARTICLES', 'info', 'performance', where, None,
                                      'ParticleEmitter Lifetime up to %.1fs keeps many particles alive' % life, 'Shorten Lifetime.'))
        elif cls == 'Sound':
            metrics['sounds'] += 1
            vol = _num(props, 'Volume')
            rmax = _num(props, 'RollOffMaxDistance')
            if vol is not None and vol > 2:
                findings.append(issue('PERF_SOUND', 'info', 'audio', where, None, 'Sound Volume %.1f is very loud' % vol, 'Cap Volume at <= 1-2.'))
            if rmax is not None and rmax >= 10000 and any(p.get('name') in ('SoundId', 'AudioContent') for p in props):
                parent_is_part = False
                findings.append(issue('PERF_SOUND_ROLLOFF', 'info', 'audio', where, None,
                                      'Sound RollOffMaxDistance %.0f (effectively global)' % rmax, 'Set a sensible RollOffMaxDistance for 3D sounds.'))
        elif cls in ('MeshPart', 'Part', 'UnionOperation', 'PartOperation'):
            metrics['parts'] += 1
            anchored = any(p.get('name') == 'Anchored' and (p.text or '').strip() == 'true' for p in props)
            if not anchored:
                metrics['unanchored'] += 1
                if path and path[0] == 'Workspace' and not any(seg in ('NPCTemplates',) for seg in path):
                    unanchored_static.append(where)
            for p in props:
                if p.get('name') == 'CollisionFidelity' and (p.text or '').strip() == '3':
                    findings.append(issue('PERF_COLLISION_FIDELITY', 'warning', 'physics', where, None,
                                          'CollisionFidelity PreciseConvexDecomposition is expensive on phones', 'Use Default or Box/Hull collision fidelity.'))
        for ch in it.findall('Item'):
            walk(ch, path + [nm])

    for svc in root.findall('Item'):
        walk(svc, [])
    if len(unanchored_static) > 0:
        metrics['unanchored_in_workspace'] = len(unanchored_static)
        findings.append(issue('PERF_UNANCHORED', 'info', 'physics', 'Workspace', None,
                              '%d unanchored BaseParts in Workspace (may be intentional physics objects, or static scenery that will fall/drift): %s%s' % (
                                  len(unanchored_static), ', '.join(unanchored_static[:6]), ' ...' if len(unanchored_static) > 6 else ''),
                              'Anchor static scenery.'))
    if metrics['parts'] > 20000:
        findings.append(issue('PERF_PART_COUNT', 'warning', 'performance', rbxlx, None, '%d parts in the place' % metrics['parts'], 'Reduce part count / merge meshes for phones.'))
    return findings, metrics


def run(scripts, rbxlx):
    f1 = lint_scripts(scripts)
    f2, m = lint_place(rbxlx)
    return f1 + f2, m
