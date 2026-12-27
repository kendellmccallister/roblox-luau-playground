#!/usr/bin/env python3
"""Phase 5: code coverage & blind-spot map.

Combines the harness coverage hits (QACOV: scripts run/required, function/handler definition lines invoked)
with every .lua/.luau file in the project's src/ to report script execution % and untested scripts/functions.
"""
import argparse, json, os, re, sys

SCRIPT_EXT = ('.lua', '.luau')


def rojo_map(project):
    """Map instance path (tuple of names) -> src file, using default.project.json / *.project.json when present."""
    mapping = []
    if not project:
        return mapping
    pj = None
    for cand in ('default.project.json',):
        p = os.path.join(project, cand)
        if os.path.exists(p):
            pj = p
    if not pj:
        for f in sorted(os.listdir(project)):
            if f.endswith('.project.json'):
                pj = os.path.join(project, f)
                break
    if not pj:
        return mapping
    try:
        data = json.load(open(pj))
    except Exception:
        return mapping

    def walk(node, path):
        if not isinstance(node, dict):
            return
        if '$path' in node:
            mapping.append((tuple(path), os.path.normpath(node['$path'])))
        for k, v in node.items():
            if k.startswith('$'):
                continue
            walk(v, path + [k])
    walk(data.get('tree', {}), [])
    return mapping


def src_files(project):
    out = []
    src = os.path.join(project, 'src') if project else None
    if not src or not os.path.isdir(src):
        return out
    for dp, dns, fns in os.walk(src):
        for f in fns:
            if f.endswith(SCRIPT_EXT):
                out.append(os.path.relpath(os.path.join(dp, f), project))
    return sorted(out)


def _strip_suffix(name):
    for suf in ('.server.lua', '.client.lua', '.server.luau', '.client.luau', '.lua', '.luau'):
        if name.endswith(suf):
            return name[: -len(suf)]
    return name


def file_to_instances(project, files, mapping):
    """Return {file: [candidate instance full names]}"""
    res = {}
    for f in files:
        cands = set()
        parts = f.split(os.sep)
        # default Rojo layout: src/<Service>/a/b.lua -> Service.a.b
        if parts and parts[0] == 'src' and len(parts) >= 2:
            inst = parts[1:]
            inst[-1] = _strip_suffix(inst[-1])
            if inst[-1] == 'init':
                inst = inst[:-1]
            cands.add('.'.join(inst))
        # project.json $path mappings
        for ipath, mpath in mapping:
            fm = os.path.normpath(f)
            if fm == mpath:
                if os.path.isdir(os.path.join(project, mpath)):
                    cands.add('.'.join(ipath))
                else:
                    cands.add('.'.join(ipath))
            elif fm.startswith(mpath + os.sep) and os.path.isdir(os.path.join(project, mpath)):
                rel = fm[len(mpath) + 1:].split(os.sep)
                rel[-1] = _strip_suffix(rel[-1])
                if rel[-1] == 'init':
                    rel = rel[:-1]
                cands.add('.'.join(list(ipath) + rel))
        res[f] = sorted(cands)
    return res


FUNC_RE = re.compile(r'^\s*(?:local\s+)?function\s+([\w\.:]+)?\s*\(|^\s*(?:local\s+)?[\w\.]+\s*=\s*function\s*\(')


def defined_functions(path):
    defs = []
    try:
        lines = open(path, encoding='utf-8', errors='replace').read().splitlines()
    except Exception:
        return defs
    for i, l in enumerate(lines, 1):
        if l.strip().startswith('--'):
            continue
        m = FUNC_RE.match(l)
        if m:
            name = m.group(1)
            if not name:
                mm = re.match(r'^\s*(?:local\s+)?([\w\.]+)\s*=', l)
                name = mm.group(1) if mm else '(anonymous)'
            defs.append(dict(line=i, name=name))
    return defs


def normalize_runtime_name(n):
    """Players.<p>.PlayerScripts.X -> StarterPlayer.StarterPlayerScripts.X ; PlayerGui/Character -> None (handled by suffix)."""
    parts = n.split('.')
    if parts[0] == 'Players' and len(parts) >= 3:
        if parts[2] == 'PlayerScripts':
            return 'StarterPlayer.StarterPlayerScripts.' + '.'.join(parts[3:])
        if parts[2] == 'Backpack':
            return 'StarterPack.' + '.'.join(parts[3:])
        return None
    return n


def build(project, cov, out_dir=None):
    files = src_files(project)
    mapping = rojo_map(project)
    f2i = file_to_instances(project, files, mapping)
    inst_to_file = {}
    for f, cands in f2i.items():
        for c in cands:
            inst_to_file[c] = f
    base_index = {}
    for f in files:
        base_index.setdefault(_strip_suffix(os.path.basename(f)) if _strip_suffix(os.path.basename(f)) != 'init' else os.path.basename(os.path.dirname(f)), []).append(f)

    def resolve(inst_name):
        n = normalize_runtime_name(inst_name)
        if n and n in inst_to_file:
            return inst_to_file[n]
        # suffix match (cloned scripts: ServerStorage.AdminAssets.AdminPanel -> .../AdminPanel/init.client.lua,
        # character scripts, PlayerGui clones)
        tail = (n or inst_name).split('.')
        for k in range(len(tail), 0, -1):
            suf = '.'.join(tail[-k:])
            hits = [f for i, f in inst_to_file.items() if i == suf or i.endswith('.' + suf)]
            if len(set(hits)) == 1:
                return hits[0]
        last = tail[-1]
        if last in base_index and len(base_index[last]) == 1:
            return base_index[last][0]
        return None

    executed = {}
    unmapped_runtime = []
    for s in (cov or {}).get('scripts', []):
        f = resolve(s['name'])
        if f:
            e = executed.setdefault(f, dict(instances=[], contexts=set(), loads=0))
            e['instances'].append(s['name'])
            e['contexts'].update(s.get('contexts') or [])
            e['loads'] += s.get('loads', 0)
        else:
            unmapped_runtime.append(s['name'])
    hits_by_file = {}
    invoked_total = 0
    tracked_total = 0
    for fn in (cov or {}).get('funcs', []):
        tracked_total += 1
        f = resolve(fn['src'])
        if not f:
            continue
        hits_by_file.setdefault(f, []).append(fn)
        if fn.get('hits', 0) > 0:
            invoked_total += 1

    rows = []
    for f in files:
        defs = defined_functions(os.path.join(project, f))
        hit_lines = {h['line'] for h in hits_by_file.get(f, []) if h.get('hits', 0) > 0}
        covered = [d for d in defs if d['line'] in hit_lines]
        ex = executed.get(f)
        rows.append(dict(file=f, executed=bool(ex), instances=ex['instances'] if ex else [],
                         contexts=sorted(ex['contexts']) if ex else [], functions_defined=len(defs),
                         functions_invoked=len(covered),
                         uninvoked_functions=[('%s:%d' % (d['name'], d['line'])) for d in defs if d['line'] not in hit_lines][:40]))
    n_exec = sum(1 for r in rows if r['executed'])
    total_defs = sum(r['functions_defined'] for r in rows)
    total_cov = sum(r['functions_invoked'] for r in rows)
    blind = [r['file'] for r in rows if not r['executed']]
    rep = dict(
        enabled=bool(cov and cov.get('enabled')),
        src_scripts=len(files), scripts_executed=n_exec,
        script_coverage_pct=round(100.0 * n_exec / len(files), 1) if files else None,
        functions_defined=total_defs, functions_invoked=total_cov,
        function_coverage_pct=round(100.0 * total_cov / total_defs, 1) if total_defs else None,
        tracked_callbacks_and_exports=tracked_total, invoked_callbacks_and_exports=invoked_total,
        blind_spots=blind, scripts=rows, runtime_scripts_not_in_src=sorted(set(unmapped_runtime)),
        note='Script = loaded/run/required at least once. Function = named function whose body was entered via a signal handler/callback or module export call during the QA run (internal local calls are not counted, so function % is a lower bound).',
    )
    if out_dir:
        p = os.path.join(out_dir, 'coverage_report.json')
        json.dump(rep, open(p, 'w'), indent=2)
        rep['path'] = p
    return rep


def main():
    ap = argparse.ArgumentParser(description='Coverage & blind-spot map from a harness QACOV dump')
    ap.add_argument('--project', required=True)
    ap.add_argument('--cov-json', required=True, help='coverage dump JSON (or harness log with QACOV| lines)')
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    txt = open(a.cov_json).read()
    if 'QACOV|' in txt:
        cov = json.loads(''.join(l[6:] for l in txt.splitlines() if l.startswith('QACOV|')))
    else:
        cov = json.loads(txt)
    r = build(a.project, cov, a.out)
    print(json.dumps({k: r[k] for k in ('src_scripts', 'scripts_executed', 'script_coverage_pct', 'functions_defined', 'functions_invoked', 'function_coverage_pct', 'blind_spots')}, indent=2))


if __name__ == '__main__':
    main()
