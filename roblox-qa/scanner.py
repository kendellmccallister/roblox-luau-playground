#!/usr/bin/env python3
"""Fast static & contract scanner for Roblox projects (Rojo src/ and/or .rbxlx).

Each finding is a dict: id, severity, area, file, line, message, suggested_fix.
"""
import hashlib, os, re, shutil, subprocess, sys, tempfile, difflib
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import tools as TOOLS
LUAU_COMPILE = TOOLS.find_luau_compile()
ROJO = TOOLS.find_rojo()
SCRIPT_EXT = ('.lua', '.luau')


def md5(path):
    h = hashlib.md5()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def issue(id_, severity, area, file, line, message, fix=''):
    return dict(id=id_, severity=severity, area=area, file=file, line=line, message=message, suggested_fix=fix)


import functools


@functools.lru_cache(maxsize=4096)
def strip_code(src):
    """code: comments AND string contents blanked. nocom: only comments blanked. Newlines kept."""
    out = list(src)
    nocom = list(src)
    i, n = 0, len(src)

    def blank(a, b, also_nocom=True):
        for k in range(a, min(b, n)):
            if src[k] != '\n':
                out[k] = ' '
                if also_nocom:
                    nocom[k] = ' '

    while i < n:
        c = src[i]
        if src.startswith('--', i):
            m = re.match(r'--\[(=*)\[', src[i:])
            if m:
                close = ']' + m.group(1) + ']'
                j = src.find(close, i + len(m.group(0)))
                j = n if j < 0 else j + len(close)
            else:
                j = src.find('\n', i)
                j = n if j < 0 else j
            blank(i, j)
            i = j
            continue
        m = re.match(r'\[(=*)\[', src[i:])
        if m:
            close = ']' + m.group(1) + ']'
            j = src.find(close, i + len(m.group(0)))
            j = n if j < 0 else j + len(close)
            blank(i + len(m.group(0)), j - len(close), also_nocom=False)
            i = j
            continue
        if c in ('"', "'", '`'):
            j = i + 1
            while j < n and src[j] != c:
                if src[j] == '\\':
                    j += 1
                if j < n and src[j] == '\n' and c != '`':
                    break
                j += 1
            blank(i + 1, j, also_nocom=False)
            i = j + 1
            continue
        i += 1
    return ''.join(out), ''.join(nocom)


def line_of(src, pos):
    return src.count('\n', 0, pos) + 1


def find_rbxlx(project, rbxlx):
    if rbxlx:
        return os.path.abspath(rbxlx)
    if project and os.path.isdir(project):
        cands = [os.path.join(project, f) for f in sorted(os.listdir(project)) if f.endswith('.rbxlx')]
        if cands:
            return max(cands, key=os.path.getmtime)
    return None


def rojo_project_file(project):
    if not project:
        return None
    for f in ('default.project.json', 'place.project.json'):
        p = os.path.join(project, f)
        if os.path.exists(p):
            return p
    js = [f for f in os.listdir(project) if f.endswith('.project.json')]
    return os.path.join(project, js[0]) if js else None


def rojo_build(project, workdir):
    pf = rojo_project_file(project)
    if not pf or not ROJO:
        return None, 'no Rojo project file or rojo binary'
    out = os.path.join(workdir, 'rojo_built.rbxlx')
    r = subprocess.run([ROJO, 'build', pf, '-o', out], capture_output=True, text=True, timeout=300)
    if r.returncode != 0 or not os.path.exists(out):
        return None, (r.stderr or r.stdout)[-800:]
    return out, ''


def extract_scripts_from_rbxlx(path):
    import xml.etree.ElementTree as ET
    t = ET.parse(path)
    out = {}

    def walk(node, p):
        for it in node.findall('Item'):
            cls = it.get('class')
            name, src = cls, None
            pr = it.find('Properties')
            if pr is not None:
                for x in pr:
                    if x.get('name') == 'Name':
                        name = x.text or ''
                    elif x.get('name') == 'Source':
                        src = x.text or ''
            if src is not None and cls in ('Script', 'LocalScript', 'ModuleScript'):
                out['/'.join(p + [name])] = dict(cls=cls, source=src)
            walk(it, p + [name])
    walk(t.getroot(), [])
    return out


def src_scripts(project):
    res = {}
    root = os.path.join(project, 'src') if os.path.isdir(os.path.join(project, 'src')) else project
    for dp, dns, fns in os.walk(root):
        for fn in fns:
            if not fn.endswith(SCRIPT_EXT):
                continue
            full = os.path.join(dp, fn)
            rel = os.path.relpath(full, root)
            parts = rel.split(os.sep)
            stem = parts[-1]
            for ext in SCRIPT_EXT:
                if stem.endswith(ext):
                    stem = stem[: -len(ext)]
                    break
            cls = 'ModuleScript'
            for suf, c in (('.server', 'Script'), ('.client', 'LocalScript')):
                if stem.endswith(suf):
                    stem = stem[: -len(suf)]
                    cls = c
            parts = parts[:-1] if stem == 'init' else parts[:-1] + [stem]
            key = '/'.join(parts)
            res[key] = dict(file=os.path.relpath(full, project), source=open(full, encoding='utf-8', errors='replace').read(), cls=cls)
    return res


def check_freshness(built_scripts, rojo_scripts, rbxlx_path, rojo_path):
    findings, info = [], {}
    if built_scripts is None or rojo_scripts is None:
        info['status'] = 'not_checked'
        info['reason'] = 'need both a built .rbxlx and a Rojo build of src/'
        return findings, info
    same, diff, only_b, only_r = 0, [], [], []
    norm = lambda s: s.replace('\r\n', '\n').rstrip()
    for k, v in built_scripts.items():
        if k not in rojo_scripts:
            only_b.append(k)
        elif norm(v['source']) == norm(rojo_scripts[k]['source']):
            same += 1
        else:
            diff.append(k)
    for k in rojo_scripts:
        if k not in built_scripts:
            only_r.append(k)
    info.update(status='fresh' if not (diff or only_b or only_r) else 'stale', exact_match=same,
                mismatched=sorted(diff), only_in_rbxlx=sorted(only_b), only_in_src=sorted(only_r),
                rbxlx_md5=md5(rbxlx_path) if rbxlx_path else None, rojo_build_md5=md5(rojo_path) if rojo_path else None,
                total_rbxlx_scripts=len(built_scripts), total_src_scripts=len(rojo_scripts))
    if diff or only_b or only_r:
        det = []
        for k in sorted(diff):
            a = built_scripts[k]['source'].splitlines()
            b = rojo_scripts[k]['source'].splitlines()
            changed = sum(1 for l in difflib.unified_diff(a, b, lineterm='', n=0) if l[:1] in '+-' and not l.startswith(('+++', '---')))
            det.append('%s (%d changed lines)' % (k, changed))
        msg = 'Built .rbxlx does not match src/: %d of %d scripts identical; differs: %s%s%s' % (
            same, len(built_scripts), ', '.join(det) or '-',
            ('; only in rbxlx: ' + ', '.join(only_b)) if only_b else '',
            ('; only in src: ' + ', '.join(only_r)) if only_r else '')
        findings.append(issue('BUILD_STALE', 'warning', 'freshness', os.path.basename(rbxlx_path or ''), None, msg,
                              'Rebuild the place from src/ (rojo build) before publishing, or confirm the .rbxlx is intentionally different.'))
    return findings, info


READONLY_PROPS = ['CollisionFidelity', 'ClassName', 'MeshId', 'RenderFidelity', 'UniqueId', 'AbsoluteSize', 'AbsolutePosition',
                  'ViewportSize', 'SeatPart', 'Occupant', 'FloorMaterial', 'MoveDirection', 'AssemblyMass', 'UserId',
                  'AbsoluteContentSize', 'PlaybackLoudness', 'TimeLength']


def check_readonly(scripts):
    findings = []
    prop_re = re.compile(r'([\w\]\)])\.(%s)\s*=(?!=)' % '|'.join(READONLY_PROPS))
    for key, s in scripts.items():
        code, _ = strip_code(s['source'])
        for m in prop_re.finditer(code):
            ln = line_of(code, m.start())
            line = code.split('\n')[ln - 1]
            if re.search(r'\blocal\b', line[:m.start() - code.rfind('\n', 0, m.start())]):
                continue
            tgt = code[max(0, m.start() - 30):m.start() + 1].strip()
            findings.append(issue('READONLY_WRITE', 'blocker', 'readonly', s['file'], ln,
                                  'Runtime write to read-only property %s.%s (throws "Unable to assign property %s. Property is read only")' % (tgt, m.group(2), m.group(2)),
                                  'Remove the assignment; set %s as a Studio property or use a settable alternative.' % m.group(2)))
    return findings


def check_syntax(scripts):
    findings = []
    if not LUAU_COMPILE:
        return findings
    with tempfile.TemporaryDirectory() as td:
        for key, s in scripts.items():
            p = os.path.join(td, 'x.luau')
            open(p, 'w', encoding='utf-8').write(s['source'])
            r = subprocess.run([LUAU_COMPILE, '--null', p], capture_output=True, text=True)
            if r.returncode != 0:
                err = (r.stderr or r.stdout).strip().splitlines()
                msg = err[-1] if err else 'compile error'
                m = re.search(r'\((\d+),', msg)
                findings.append(issue('SYNTAX_ERROR', 'blocker', 'syntax', s['file'], int(m.group(1)) if m else None,
                                      'Script does not compile: ' + msg[:300], 'Fix the syntax error.'))
    return findings


# ------------------------------------------------------------------ Config alias scopes
from alias_scopes import tokenize, compute_blocks, ancestors

import re

_IDENT = re.compile(r'^[A-Za-z_]\w*$')
_STMT_KW = set('local if for while return end else elseif do repeat until function break continue then'.split())


def _is_ident(w):
    return bool(_IDENT.match(w)) and w not in _STMT_KW and w not in ('nil', 'true', 'false', 'and', 'or', 'not', 'in')


def _skip_type(toks, j):
    """skip a Luau type annotation starting at toks[j] == ':'; returns index after it (best effort)."""
    n = len(toks)
    j += 1
    d = 0
    while j < n:
        w = toks[j][0]
        if w in '({<[':
            d += 1
        elif w in ')}>':
            if d == 0:
                break
            d -= 1
        elif w == ']':
            if d == 0:
                break
            d -= 1
        elif d == 0 and (w in (',', '=', ';') or w in _STMT_KW):
            break
        elif d == 0 and w == '-' and j + 1 < n and toks[j + 1][0] == '>':
            j += 2
            continue
        j += 1
    return j


def _rhs_end(toks, j, line_of_pos, code):
    """tokens of one RHS expression starting at j: stop at depth-0 ',', ';', statement keyword,
    or a newline at depth 0 when the next line does not continue the expression."""
    n = len(toks)
    d = 0
    k = j
    while k < n:
        w = toks[k][0]
        if w in '([{':
            d += 1
        elif w in ')]}':
            if d == 0:
                break
            d -= 1
        elif d == 0:
            if w in (',', ';'):
                break
            if w in _STMT_KW and not (w == 'function'):
                break
            if w == 'end':
                break
            if k > j:
                gap = code[toks[k - 1][2]:toks[k][1]]
                if '\n' in gap and w not in ('.', ':', '[', '(') and toks[k - 1][0] not in ('.', ':', '=', ',', '(', '{', '[', 'and', 'or', '..', '+', '-', '*', '/', '%', '^', '==', '~=', '<', '>', '<=', '>='):
                    break
        k += 1
    return k


def analyze_bindings(code, cname, modvar):
    """Find local declarations / assignments and resolve which Config subtable each local refers to
    at every point, respecting scopes."""
    toks = tokenize(code)
    block_of, blocks = compute_blocks(toks)
    n = len(toks)
    decls = []   # dict(name, block, tok, kind)
    assigns = [] # dict(name, tok, rhs=(start,end), decl_hint)

    def cur_block(i):
        return block_of[i]

    i = 0
    while i < n:
        w = toks[i][0]
        prevw = toks[i - 1][0] if i > 0 else None
        if w == 'local':
            if i + 1 < n and toks[i + 1][0] == 'function':
                if i + 2 < n:
                    decls.append(dict(name=toks[i + 2][0], block=cur_block(i), tok=i))
                i += 2
                continue
            j = i + 1
            names = []
            while j < n and _is_ident(toks[j][0]):
                names.append((toks[j][0], j))
                j += 1
                if j < n and toks[j][0] == ':':
                    j = _skip_type(toks, j)
                if j < n and toks[j][0] == ',':
                    j += 1
                    continue
                break
            rhss = []
            if j < n and toks[j][0] == '=':
                j += 1
                while j < n:
                    e = _rhs_end(toks, j, None, code)
                    rhss.append((j, e))
                    if e < n and toks[e][0] == ',':
                        j = e + 1
                        continue
                    break
            for idx, (nm, t) in enumerate(names):
                decls.append(dict(name=nm, block=cur_block(i), tok=t))
                rhs = rhss[idx] if idx < len(rhss) else (None, None)
                assigns.append(dict(name=nm, tok=t, rhs=rhs, local=True))
            i = max(j, i + 1)
            continue
        if w == 'function':
            # parameters are locals of the function body; find '('
            j = i + 1
            while j < n and toks[j][0] != '(' and toks[j][0] not in _STMT_KW:
                j += 1
            if j < n and toks[j][0] == '(':
                k = j + 1
                # body block starts at the ')' matching: find it
                d = 0
                e = j
                while e < n:
                    if toks[e][0] == '(':
                        d += 1
                    elif toks[e][0] == ')':
                        d -= 1
                        if d == 0:
                            break
                    e += 1
                body = None
                # the body block is the block whose start token is e
                while k < e:
                    if _is_ident(toks[k][0]):
                        decls.append(dict(name=toks[k][0], block=('fn', e), tok=k))
                    k += 1
            i += 1
            continue
        if w == 'for':
            j = i + 1
            names = []
            while j < n and toks[j][0] != 'do':
                if _is_ident(toks[j][0]) and toks[j][0] != 'in':
                    names.append((toks[j][0], j))
                if toks[j][0] in ('=', 'in'):
                    break
                j += 1
            while j < n and toks[j][0] != 'do':
                j += 1
            for nm, t in names:
                decls.append(dict(name=nm, block=('do', j), tok=t))
            i += 1
            continue
        # plain assignment: name (, name)* =
        if _is_ident(w) and prevw not in ('.', ':', 'local') and not (prevw and _is_ident(prevw)):
            j = i
            names = []
            while j < n and _is_ident(toks[j][0]):
                names.append((toks[j][0], j))
                j += 1
                if j < n and toks[j][0] == ',':
                    j += 1
                    continue
                break
            if names and j < n and toks[j][0] == '=' and (j + 1 >= n or toks[j + 1][0] != '='):
                j += 1
                rhss = []
                while j < n:
                    e = _rhs_end(toks, j, None, code)
                    rhss.append((j, e))
                    if e < n and toks[e][0] == ',':
                        j = e + 1
                        continue
                    break
                for idx, (nm, t) in enumerate(names):
                    rhs = rhss[idx] if idx < len(rhss) else (None, None)
                    assigns.append(dict(name=nm, tok=t, rhs=rhs, local=False))
                i = max(j, i + 1)
                continue
        i += 1

    # resolve deferred block ids for params / for vars
    start_fn = {}
    start_do = {}
    for bi, (par, st, en) in enumerate(blocks):
        if bi == 0:
            continue
        start_fn.setdefault(st, bi)
    for dcl in decls:
        if isinstance(dcl['block'], tuple):
            dcl['block'] = start_fn.get(dcl['block'][1], cur_block(dcl['tok']))
    return toks, block_of, blocks, decls, assigns


def _classify_rhs(toks, rhs, cname, resolve_name):
    """Return ('static', path) | ('entries', path) | None for an RHS token range.
    resolve_name(name, tok_index) -> classification of a local alias, or None."""
    s, e = rhs
    if s is None or s >= e:
        return None
    j = s
    path = None
    w = toks[j][0]
    if w == 'require':
        k = j + 1
        if k >= e or toks[k][0] != '(':
            return None
        d = 0
        names = []
        while k < e:
            if toks[k][0] == '(':
                d += 1
            elif toks[k][0] == ')':
                d -= 1
                if d == 0:
                    break
            elif _IDENT.match(toks[k][0]):
                names.append(toks[k][0])
            k += 1
        if cname not in names:
            return None
        j = k + 1
        path = []
    elif _is_ident(w):
        if w == cname:
            path = []
        else:
            base = resolve_name(w, j)
            if base is None or base[0] != 'static':
                return None
            path = list(base[1])
        j += 1
    else:
        return None
    dynamic = False
    while j < e:
        t = toks[j][0]
        if t == '.' and j + 1 < e and _IDENT.match(toks[j + 1][0]):
            if dynamic:
                return None  # field of an entry: not tracked
            path.append(toks[j + 1][0])
            j += 2
            continue
        if t == '[':
            dynamic = True
            d = 0
            while j < e:
                if toks[j][0] == '[':
                    d += 1
                elif toks[j][0] == ']':
                    d -= 1
                    if d == 0:
                        break
                j += 1
            j += 1
            continue
        # anything else (e.g. 'or {}', 'and x') -> only accept trailing benign fallbacks
        rest = [x[0] for x in toks[j:e]]
        if rest and rest[0] in ('or', '::'):
            break
        return None
    return ('entries' if dynamic else 'static', path)


def config_alias_resolver(code, cname, modvar):
    toks, block_of, blocks, decls, assigns = analyze_bindings(code, cname, modvar)
    starts = [t[1] for t in toks]
    import bisect

    def tok_at(pos):
        return bisect.bisect_right(starts, pos) - 1

    # declarations by name
    byname = {}
    for d in decls:
        byname.setdefault(d['name'], []).append(d)

    def decl_for(name, ti):
        """innermost declaration of name visible at token ti"""
        best = None
        anc = None
        for d in byname.get(name, []):
            b = d['block']
            if d['tok'] >= ti and not (d['tok'] == ti):
                continue
            if d['tok'] > ti:
                continue
            bs, be = blocks[b][1], blocks[b][2]
            # visible if token ti is inside the declaration block (token index)
            if not (bs <= ti <= be or b == 0):
                continue
            if best is None or len(ancestors(blocks, b)) > len(ancestors(blocks, best['block'])) or (b == best['block'] and d['tok'] > best['tok']):
                best = d
        return best

    assigns_by_decl = {}
    assign_class = {}

    def visible_decl_id(name, ti):
        d = decl_for(name, ti)
        return id(d) if d is not None else None

    # order assignments by token
    assigns.sort(key=lambda a: a['tok'])
    decl_of_assign = []
    for a in assigns:
        d = decl_for(a['name'], a['tok'])
        a['decl'] = d

    def resolve_decl_at(d, ti, depth=0):
        if d is None or depth > 4:
            return None
        mine = [a for a in assigns if a['decl'] is d]
        prior = [a for a in mine if a['tok'] < ti or (a['local'] and a['tok'] <= ti)]
        if not prior:
            return None
        bu = block_of[ti]
        anc_u = set(ancestors(blocks, bu))
        scope_block = d['block']

        def reaches(a):
            ba = block_of[a['tok']]
            if ba in anc_u:
                return True
            # find child of an ancestor of use that contains a
            chain = ancestors(blocks, ba)
            branch = None
            for idx, b in enumerate(chain):
                if b in anc_u:
                    branch = chain[idx - 1] if idx > 0 else b
                    break
            if branch is None:
                return False
            bend = blocks[branch][2]
            return bend <= ti
        may = [a for a in prior if reaches(a)]
        definite = [a for a in prior if block_of[a['tok']] in anc_u]
        if not may:
            return None
        last_def = max(definite, key=lambda a: a['tok']) if definite else None
        relevant = [a for a in may if last_def is None or a['tok'] >= last_def['tok']]
        classes = set()
        for a in relevant:
            c = assign_class.get(id(a))
            classes.add(c if c is None else (c[0], tuple(c[1])))
        if len(classes) != 1:
            return None
        c = classes.pop()
        return None if c is None else (c[0], list(c[1]))

    def resolve_name(name, ti, depth=0):
        d = decl_for(name, ti)
        return resolve_decl_at(d, ti, depth)

    for a in assigns:
        assign_class[id(a)] = _classify_rhs(toks, a['rhs'], cname, lambda nm, j: resolve_name(nm, j))

    def resolve_at_pos(name, pos):
        ti = tok_at(pos)
        if ti < 0 or toks[ti][1] != pos:
            return None
        return resolve_name(name, ti)

    return resolve_at_pos


# ------------------------------------------------------------------ Config keys
def _matching(code, i):
    depth = 0
    for j in range(i, len(code)):
        if code[j] == '{':
            depth += 1
        elif code[j] == '}':
            depth -= 1
            if depth == 0:
                return j
    return len(code) - 1


def _split_top(code, a, b):
    parts, depth, start = [], 0, a
    for j in range(a, b):
        c = code[j]
        if c in '{([':
            depth += 1
        elif c in '})]':
            depth -= 1
        elif c in ',;' and depth == 0:
            parts.append((start, j))
            start = j + 1
    parts.append((start, b))
    return parts


class Table:
    def __init__(self):
        self.keys = {}
        self.open = False


def parse_table(code, a, b):
    t = Table()
    for (s, e) in _split_top(code, a + 1, b):
        seg = code[s:e]
        if not seg.strip():
            continue
        m = re.match(r'\s*([A-Za-z_]\w*)\s*=(?!=)', seg)
        m2 = re.match(r'\s*\[\s*(?:"([^"]*)"|\'([^\']*)\'|([A-Za-z_]\w*))\s*\]\s*=(?!=)', seg)
        if m:
            key, vstart = m.group(1), s + m.end()
        elif m2:
            key = next(g for g in m2.groups() if g is not None)
            vstart = s + m2.end()
        else:
            if seg.strip().startswith('['):
                t.open = True
            continue
        vs = code[vstart:e]
        k = vstart + (len(vs) - len(vs.lstrip()))
        if k < len(code) and code[k] == '{':
            t.keys[key] = parse_table(code, k, _matching(code, k))
        elif k < len(code) and code[k:].lstrip().startswith('function'):
            t.keys[key] = None
        else:
            # reference to another table / expression: unknown shape
            t.keys[key] = 'ref'
    return t


def _merge(dst, src):
    for k, v in src.keys.items():
        if isinstance(dst.keys.get(k), Table) and isinstance(v, Table):
            _merge(dst.keys[k], v)
        else:
            dst.keys[k] = v
    dst.open = dst.open or src.open


def _ensure(root, path):
    cur = root
    for p in path:
        if not isinstance(cur.keys.get(p), Table):
            cur.keys[p] = Table()
        cur = cur.keys[p]
    return cur


def analyze_config(scripts):
    mods = {}
    byname = {k.split('/')[-1]: (k, s) for k, s in scripts.items() if s['cls'] == 'ModuleScript'}
    for name, (key, s) in byname.items():
        if not re.search(r'(Config|Settings|Tuning|Constants|Balance)$', name):
            continue
        code, _ = strip_code(s['source'])
        root = Table()
        ret = re.search(r'\breturn\s+([A-Za-z_]\w*)\s*$', code.rstrip())
        returned = ret.group(1) if ret else None
        found = False
        if returned:
            for m in re.finditer(r'\blocal\s+%s\s*(?::[^=]+)?=\s*\{' % re.escape(returned), code):
                a = m.end() - 1
                _merge(root, parse_table(code, a, _matching(code, a)))
                found = True
        else:
            m = re.search(r'\breturn\s*\{', code)
            if m:
                a = m.end() - 1
                _merge(root, parse_table(code, a, _matching(code, a)))
                found = True
        if not found:
            continue
        var = returned or name
        for m in re.finditer(r'(?<![\w.:])%s((?:\.[A-Za-z_]\w*)+)\s*=(?!=)' % re.escape(var), code):
            path = m.group(1).split('.')[1:]
            rest = code[m.end():]
            k = m.end() + (len(rest) - len(rest.lstrip()))
            parent = _ensure(root, path[:-1])
            if k < len(code) and code[k] == '{':
                tbl = parse_table(code, k, _matching(code, k))
                if isinstance(parent.keys.get(path[-1]), Table):
                    _merge(parent.keys[path[-1]], tbl)
                else:
                    parent.keys[path[-1]] = tbl
            else:
                parent.keys[path[-1]] = 'ref'
        # function members: function Settings.Sanitize(...)  /  function Settings:Foo(...)
        for m in re.finditer(r'\bfunction\s+%s[.:]([A-Za-z_]\w*)' % re.escape(var), code):
            root.keys.setdefault(m.group(1), None)
        mods[name] = dict(root=root, file=s['file'], var=var, dynamic=False, key=key, dyn_paths=[])
    # Install(config) extensions: X.Install(Config)
    for key, s in scripts.items():
        code, _ = strip_code(s['source'])
        _, code = strip_code(s['source'])
        for call in re.finditer(r'require\s*\(((?:[^()]|\([^()]*\))*)\)\s*\.\s*Install\s*\(\s*([\w.]+)\s*\)|(\w+)\.Install\s*\(\s*([\w.]+)\s*\)', code):
            modexpr = call.group(1) or call.group(3) or ''
            target = call.group(2) or call.group(4)
            mm = re.findall(r'["\']?(\w+)["\']?', modexpr)
            inst_name = None
            for cand in reversed(mm):
                if cand in byname:
                    inst_name = cand
                    break
            tname = target.split('.')[-1]
            tmod = None
            if tname in mods:
                tmod = mods[tname]
            else:
                # local target = require(...Config)
                lm = re.search(r'\blocal\s+%s\s*=\s*require\([^)]*\b(\w+)\b[^)]*\)' % re.escape(tname), code)
                if lm and lm.group(1) in mods:
                    tmod = mods[lm.group(1)]
                elif tname in ('Config',) and 'Config' in mods:
                    tmod = mods['Config']
            if not inst_name or not tmod:
                continue
            icode, _ = strip_code(byname[inst_name][1]['source'])
            fm = re.search(r'function\s+[\w.]+[.:]Install\s*\(\s*(\w+)', icode)
            if not fm:
                continue
            param = fm.group(1)
            for a in re.finditer(r'(?<![\w.:])%s((?:\.[A-Za-z_]\w*)+)\s*=(?!=)' % re.escape(param), icode[fm.end():]):
                path = a.group(1).split('.')[1:]
                pos = fm.end() + a.end()
                rest = icode[pos:]
                k = pos + (len(rest) - len(rest.lstrip()))
                parent = _ensure(tmod['root'], path[:-1])
                if k < len(icode) and icode[k] == '{':
                    tbl = parse_table(icode, k, _matching(icode, k))
                    if isinstance(parent.keys.get(path[-1]), Table):
                        _merge(parent.keys[path[-1]], tbl)
                    else:
                        parent.keys[path[-1]] = tbl
                else:
                    parent.keys[path[-1]] = 'ref'
    # dynamic writes mark only the written subtree as open (e.g. Config.Recipes[k] = ... opens Recipes)
    for key, s in scripts.items():
        code, _ = strip_code(s['source'])
        for cname, mod in mods.items():
            for v in {mod['var'], cname}:
                for m in re.finditer(r'(?<![\w.:])%s((?:\.[A-Za-z_]\w*)*)\s*\[[^\]]+\]\s*=(?!=)' % re.escape(v), code):
                    path = m.group(1).split('.')[1:] if m.group(1) else []
                    mod['dyn_paths'].append(path)
                if re.search(r'\b(setmetatable|rawset)\s*\(\s*%s\b' % re.escape(v), code):
                    mod['dynamic'] = True
    for mod in mods.values():
        for path in mod['dyn_paths']:
            if not path:
                mod['root'].open = True
                continue
            cur = mod['root']
            for p in path:
                if isinstance(cur, Table) and isinstance(cur.keys.get(p), Table):
                    cur = cur.keys[p]
                else:
                    cur = None
                    break
            if isinstance(cur, Table):
                cur.open = True
    return mods


SKIP_FIELDS = set('new find format lower upper sub gsub match gmatch len rep byte split reverse getn concat insert remove sort maxn unpack pack clone freeze isfrozen clear move create'.split())


def check_config_keys(scripts):
    mods = analyze_config(scripts)
    findings, seen = [], set()
    for key, s in scripts.items():
        code, _ = strip_code(s['source'])
        for cname, mod in mods.items():
            if mod['dynamic']:
                continue
            alias_resolve = None
            alias_names = set()
            for am in re.finditer(r'\blocal\s+([A-Za-z_]\w*)\s*=\s*(?:require\s*\([^)]*\)|%s)\b' % re.escape(cname), code):
                alias_names.add(am.group(1))
            alias_names.discard(cname)
            for nm in [cname] + sorted(alias_names):
                for m in re.finditer(r'(?<![\w.:])%s((?:\.[A-Za-z_]\w*)+)' % re.escape(nm), code):
                    if nm == cname:
                        base = []
                    else:
                        if alias_resolve is None:
                            try:
                                alias_resolve = config_alias_resolver(code, cname, mod['var'])
                            except Exception:
                                alias_resolve = False
                        r_ = alias_resolve(nm, m.start()) if alias_resolve else None
                        if r_ is None:
                            continue  # not a Config table here (other value, out of scope, or ambiguous)
                        base = r_[1]
                        from_entries = r_[0] == 'entries'
                        if from_entries:
                            # cfg.Key with cfg = Config.Dict[k]: Key lives in Dict's entries
                            entries_depth = len(base)
                            base = base + ['*']
                    path = base + m.group(1).split('.')[1:]
                    path = [q for q in path if q != '*']
                    tail = code[m.end():m.end() + 4]
                    if tail.lstrip()[:1] in ('(', ':') or tail.lstrip().startswith('='):
                        if not tail.lstrip().startswith('=='):
                            continue
                    cur = mod['root']
                    bad = None
                    for idx, p in enumerate(path):
                        if cur == 'ref' or not isinstance(cur, Table):
                            break
                        if cur.open:
                            break
                        if p not in cur.keys:
                            if len(cur.keys) == 0:
                                break
                            bad = (idx, p)
                            break
                        cur = cur.keys[p]
                    if bad is None:
                        continue
                    idx, p = bad
                    if p in SKIP_FIELDS:
                        continue
                    pt_check = mod['root']
                    for q in path[:idx]:
                        pt_check = pt_check.keys.get(q) if isinstance(pt_check, Table) else None
                    # dictionary access? the missing key is a field of the parent's entries (Config.Weapons.Damage)
                    if isinstance(pt_check, Table):
                        child_tables = [v for v in pt_check.keys.values() if isinstance(v, Table)]
                        if child_tables and any(p in v.keys for v in child_tables):
                            continue
                        # cfg.Key where cfg = Config.Dict[k] and no entry defines Key: optional per-entry field, not a missing key
                        if from_entries and idx == entries_depth:
                            entry_keys = set()
                            if isinstance(pt_check, Table):
                                for v in pt_check.keys.values():
                                    if isinstance(v, Table):
                                        entry_keys.update(v.keys.keys())
                            # only flag if it looks like a typo of a key some entry does define
                            if not difflib.get_close_matches(p, sorted(entry_keys), n=1, cutoff=0.75):
                                continue
                        # parent is a dictionary of uniform entries and key is a variable-like lookup: skip if accessed via [ ]
                    # guarded read: `X.Y and` / `X.Y or` / `if X.Y then` with fallback is still reported but as warning
                    ln = line_of(code, m.start())
                    parent_path = '.'.join([cname] + path[:idx])
                    full = '.'.join([cname] + path[:idx + 1])
                    sig = (s['file'], ln, full)
                    if sig in seen:
                        continue
                    seen.add(sig)
                    pt = mod['root']
                    for q in path[:idx]:
                        pt = pt.keys.get(q) if isinstance(pt, Table) else None
                    known = sorted(pt.keys.keys()) if isinstance(pt, Table) else []
                    close = difflib.get_close_matches(p, known, n=2, cutoff=0.6)
                    tail2 = code[m.end():m.end() + 40]
                    guarded = bool(re.match(r'\s*(and|or)\b', tail2)) or bool(re.search(r'\b(if|elseif)\s+(not\s+)?$', code[max(0, m.start() - 12):m.start()])) and bool(re.match(r'\s*(then|and|or|==|~=)', tail2))
                    cfg_assign = re.compile(r'(?<![\w.:])(?:%s)((?:\.[A-Za-z_]\w*)*)\.%s\s*=(?!=)' % ('|'.join(re.escape(v) for v in ({mod['var'], cname} | alias_names)), re.escape(p)))
                    assigned_any = False
                    for x in scripts.values():
                        xc = strip_code(x['source'])[0]
                        for am in cfg_assign.finditer(xc):
                            pre = am.group(1).split('.')[1:] if am.group(1) else []
                            alias_base = None
                            assigned_any = True
                    line_txt = s['source'].split('\n')[ln - 1]
                    if re.search(r'%s\s+and\s' % re.escape(full.split('.')[-2] + '.' + p) if len(full.split('.')) > 1 else r'$^', line_txt):
                        guarded = True
                    sev = 'warning' if (guarded or assigned_any) else 'blocker'
                    note = ' (guarded by and/or, so it falls back safely)' if guarded else (' (assigned elsewhere at runtime)' if assigned_any else '')
                    findings.append(issue('CONFIG_MISSING_KEY', sev, 'config', s['file'], ln,
                                          '%s is read here but %s has no key "%s"%s, so it is nil at runtime' % (
                                              full, parent_path, p, ('; did you mean %s?' % ' / '.join(close)) if close else '') + note,
                                          'Add %s = <value> to %s in %s, or guard the read (%s or <default>).' % (p, parent_path, mod['file'], full)))
    return findings, dict(config_modules=sorted(mods.keys()), dynamic_config=[k for k, v in mods.items() if v['dynamic']])


# ------------------------------------------------------------------ remotes
def check_remotes(scripts, place_remotes=None):
    findings = []
    declared, created = {}, {}
    listeners, fires, client_recv = defaultdict(list), defaultdict(list), defaultdict(list)
    server_fires = defaultdict(list)
    for key, s in scripts.items():
        code, nocom = strip_code(s['source'])
        base = key.split('/')[-1]
        if 'remote' in base.lower():
            for m in re.finditer(r'["\']([A-Za-z_]\w+)["\']', nocom):
                declared.setdefault(m.group(1), (s['file'], line_of(nocom, m.start())))
        for m in re.finditer(r'Instance\.new\(\s*["\'](RemoteEvent|RemoteFunction|UnreliableRemoteEvent)["\']\s*\)', nocom):
            seg = nocom[m.end():m.end() + 300]
            nm = re.search(r'\.Name\s*=\s*["\'](\w+)["\']', seg)
            if nm:
                created[nm.group(1)] = (s['file'], line_of(nocom, m.start()))
        for m in re.finditer(r'([\w.]+)\.(OnServerEvent|OnServerInvoke)\b', code):
            listeners[m.group(1).split('.')[-1]].append((s['file'], line_of(code, m.start())))
        for m in re.finditer(r'([\w.]+)\s*[.:]\s*(FireServer|InvokeServer)\b', code):
            fires[m.group(1).split('.')[-1]].append((s['file'], line_of(code, m.start())))
        for m in re.finditer(r'([\w.]+)\s*[.:]\s*(FireClient|FireAllClients|InvokeClient)\b', code):
            server_fires[m.group(1).split('.')[-1]].append((s['file'], line_of(code, m.start())))
        for m in re.finditer(r'([\w.]+)\.(OnClientEvent|OnClientInvoke)\b', code):
            client_recv[m.group(1).split('.')[-1]].append((s['file'], line_of(code, m.start())))
    known = set(declared) | set(created) | set(place_remotes or [])
    info = dict(declared=sorted(known), place_remotes=sorted(place_remotes or []), server_listeners=sorted(listeners),
                client_fires=sorted(fires), server_fires=sorted(server_fires))
    ignore = {'Event', 'Changed', 'RemoteEvent', 'remote', 'signal', 'Signal'}
    for name, uses in sorted(fires.items()):
        if name in ignore or name in known:
            continue
        if not name[:1].isupper():
            continue  # lowercase local variable holding a remote reference
        if known and (name in listeners or re.search(r'(Remote|Event|Action|Request|State)', name)):
            f, ln = uses[0]
            findings.append(issue('REMOTE_UNDECLARED', 'warning', 'remotes', f, ln,
                                  'Remote "%s" is fired from a client but is not declared in a Remotes module or created with Instance.new' % name,
                                  'Declare "%s" in the Remotes module (or fix the name) so WaitForChild does not hang.' % name))
    for name in sorted(known):
        if name in fires and name not in listeners and name not in server_fires:
            f, ln = fires[name][0]
            findings.append(issue('REMOTE_NO_LISTENER', 'warning', 'remotes', f, ln,
                                  'Remote "%s" is fired by clients but nothing connects OnServerEvent/OnServerInvoke' % name,
                                  'Connect a server handler or remove the unused remote call.'))
    return findings, info


# ------------------------------------------------------------------ assets / badges
PLACEHOLDERS = {0, 1, 123, 1234, 12345, 123456, 1234567, 12345678, 123456789, 1234567, 111111, 999999, 9999999, 99999999}


def discover_ids(scripts):
    ids = defaultdict(list)
    pat = re.compile(r'(rbxassetid://|rbxasset://|rbxthumb://)([^\s"\'\)\]]*)')
    malformed = []
    for key, s in scripts.items():
        _, nocom = strip_code(s['source'])
        for ln_no, line in enumerate(nocom.split('\n'), 1):
            for m in pat.finditer(line):
                scheme, val = m.group(1), m.group(2)
                if scheme != 'rbxassetid://':
                    continue
                if val == '':
                    malformed.append((s['file'], ln_no, 'empty'))
                elif not re.fullmatch(r'\d+', val):
                    if '%' not in val and '{' not in val:
                        malformed.append((s['file'], ln_no, val[:40]))
                else:
                    ids[int(val)].append((s['file'], ln_no, 'asset'))
            for m in re.finditer(r'\b(\w*[Bb]adge\w*|\w*(?:Sound|Image|Icon|Asset|Texture|Mesh|Animation|Decal)\w*Id)\s*=\s*(\d+)\b', line):
                ids[int(m.group(2))].append((s['file'], ln_no, 'badge' if 'adge' in m.group(1) else 'asset'))
            for m in re.finditer(r'(?:AwardBadge\w*|UserHasBadgeAsync)\s*\(\s*[^,]+,\s*(\d+)', line):
                ids[int(m.group(1))].append((s['file'], ln_no, 'badge'))
    return ids, malformed


def check_assets(scripts):
    findings = []
    ids, malformed = discover_ids(scripts)
    for f, ln, v in malformed:
        if v == 'empty':
            findings.append(issue('ASSET_EMPTY_ID', 'info', 'assets', f, ln, 'Empty rbxassetid:// reference', 'Fill in the real asset id or remove the reference.'))
        else:
            findings.append(issue('ASSET_MALFORMED', 'warning', 'assets', f, ln, 'Malformed asset reference rbxassetid://%s' % v, 'Use rbxassetid://<digits>.'))
    for v, uses in sorted(ids.items()):
        f, ln, kind = uses[0]
        if v in PLACEHOLDERS:
            findings.append(issue('ASSET_PLACEHOLDER', 'warning', 'assets', f, ln,
                                  '%s id %d looks like a placeholder / unset id (%d use%s)' % (kind, v, len(uses), 's' if len(uses) > 1 else ''),
                                  'Replace with the real uploaded %s id.' % kind))
    badges = sorted({v for v, u in ids.items() if any(k == 'badge' for _, _, k in u)})
    dup = [b for b in badges if len({(f, ln) for f, ln, k in ids[b] if k == 'badge'}) > 1]
    info = dict(asset_ids=len([v for v in ids if v not in PLACEHOLDERS]), badge_ids=badges,
                ids={str(v): [list(u) for u in uses[:3]] for v, uses in ids.items()})
    return findings, info


# ------------------------------------------------------------------ stale test runners
def check_test_runners(project, scripts=None):
    findings, info = [], {'tests_dir': None}
    if not project:
        return findings, info
    tdir = os.path.join(project, 'tests')
    if not os.path.isdir(tdir):
        return findings, info
    info['tests_dir'] = 'tests'
    existing = set()
    for dp, dn, fn in os.walk(project):
        for f in fn:
            existing.add(os.path.relpath(os.path.join(dp, f), project).replace(os.sep, '/'))
    tfiles = set(os.listdir(tdir))
    for fn in sorted(tfiles):
        if not fn.endswith(('.py', '.luau', '.lua', '.sh')):
            continue
        text = open(os.path.join(tdir, fn), encoding='utf-8', errors='replace').read()
        for m in re.finditer(r'["\']([\w\-./]+\.(?:lua|luau))["\']', text):
            ref = m.group(1)
            base = os.path.basename(ref)
            if base in tfiles:
                continue
            if base.startswith('_') or re.search(r'open\([^\n]*%s[^\n]*,\s*["\']w' % re.escape(base), text):
                continue  # generated file written by the runner itself
            if any(e == ref or e.endswith('/' + ref) for e in existing):
                continue
            if '/' not in ref and any(os.path.basename(e) == base for e in existing):
                continue
            ln = text.count('\n', 0, m.start()) + 1
            stem = re.sub(r'\.(client|server)?\.?(lua|luau)$', '', base)
            alt = sorted(e for e in existing if e.endswith('/%s/init.client.lua' % stem) or e.endswith('/%s/init.server.lua' % stem) or e.endswith('/%s/init.lua' % stem) or e.endswith('/%s/init.luau' % stem))
            findings.append(issue('STALE_TEST_PATH', 'warning', 'tests', 'tests/' + fn, ln,
                                  'Test runner references "%s" which does not exist%s' % (ref, (' (it was moved to %s)' % alt[0]) if alt else ''),
                                  ('Update the path to %s.' % alt[0]) if alt else 'Update or remove the stale path.'))
    return findings, info


def run_project_tests(project_copy, timeout=120):
    """Run tests/run_*.py inside a COPY of the project (never the original)."""
    results = []
    tdir = os.path.join(project_copy, 'tests')
    if not os.path.isdir(tdir):
        return results
    for fn in sorted(os.listdir(tdir)):
        if not (fn.startswith('run_') and fn.endswith('.py')) and not fn.endswith('.sh'):
            continue
        if fn.endswith('.py'):
            cmd = [TOOLS.python_exe(), os.path.join('tests', fn)]
        elif os.name == 'nt':
            continue  # .sh runners need bash; skip on Windows with no result rather than crash
        else:
            cmd = ['bash', os.path.join('tests', fn)]
        try:
            r = subprocess.run(cmd, cwd=project_copy, capture_output=True, text=True, timeout=timeout)
            out = (r.stdout + '\n' + r.stderr).strip()
            lines = out.splitlines()
            summ = [l for l in lines if re.search(r'\d+\s*/\s*\d+|pass|fail|error', l, re.I)]
            results.append(dict(runner='tests/' + fn, exit=r.returncode, passed=r.returncode == 0,
                                summary=(summ[-1] if summ else (lines[-1] if lines else ''))[:200], tail='\n'.join(lines[-5:])[-700:]))
        except subprocess.TimeoutExpired:
            results.append(dict(runner='tests/' + fn, exit=None, passed=False, summary='timeout', tail='timeout'))
        except Exception as e:
            results.append(dict(runner='tests/' + fn, exit=None, passed=False, summary=str(e), tail=str(e)))
    return results


def detect_owner(scripts):
    """Find an admin/owner UserId + name from config-like scripts."""
    for key, s in scripts.items():
        _, nocom = strip_code(s['source'])
        m = re.search(r'\b\w*(?:Admins?|Owners?|ADMINS?|OWNERS?)\w*\s*=\s*\{([^}]*)\}', nocom)
        if m:
            body = m.group(1)
            mm = re.search(r'\[\s*(\d{3,})\s*\]\s*=\s*["\']([^"\']+)["\']', body)
            if mm:
                return int(mm.group(1)), mm.group(2)
            mm = re.search(r'\b(\d{5,})\b', body)
            if mm:
                return int(mm.group(1)), 'Owner'
        mm = re.search(r'\b(?:OWNER|ADMIN|CREATOR)_?(?:USER_?)?ID\s*=\s*(\d{3,})', nocom)
        if mm:
            return int(mm.group(1)), 'Owner'
    return 1, 'Owner'
