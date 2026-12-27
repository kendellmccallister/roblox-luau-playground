#!/usr/bin/env python3
"""Jest-compatible .spec.lua / .spec.luau runner for roblox-qa (Phase 4).

Discovers *.spec.lua / *.spec.luau under the project's tests/, __tests__/ (anywhere) and src/,
embeds them plus every project .lua/.luau source into a bundle, and runs harness/spec_runner.luau
inside the Luau CLI (with the runtime double when a place bundle is available).

Read-only on the project: everything is written under the work dir.
"""
import json, os, re, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import tools as TOOLS
LUAU = TOOLS.find_luau()
SPEC_RE = re.compile(r'\.spec\.luau?$')
SRC_EXT = ('.lua', '.luau')
SKIP_DIRS = {'.git', 'node_modules', 'backups', '__pycache__'}


def lua_long(s):
    n = 0
    while (']' + '=' * n + ']') in s:
        n += 1
    return '[' + '=' * n + '[\n' + s + ']' + '=' * n + ']'


def lua_str(s):
    return '"' + s.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n').replace('\r', '') + '"'


def discover(project, extra_dirs=()):
    specs, files = [], []
    project = os.path.abspath(project)
    roots = []
    for d in ('tests', 'src'):
        p = os.path.join(project, d)
        if os.path.isdir(p):
            roots.append(p)
    for dp, dns, fns in os.walk(project):
        dns[:] = [d for d in dns if d not in SKIP_DIRS]
        if '__tests__' in dns:
            roots.append(os.path.join(dp, '__tests__'))
    for e in extra_dirs:
        if os.path.isdir(e):
            roots.append(os.path.abspath(e))
    seen = set()
    for root in roots:
        for dp, dns, fns in os.walk(root):
            dns[:] = [d for d in dns if d not in SKIP_DIRS]
            for f in sorted(fns):
                full = os.path.join(dp, f)
                if full in seen or not f.endswith(SRC_EXT):
                    continue
                seen.add(full)
                rel = os.path.relpath(full, project) if full.startswith(project + os.sep) else os.path.join(os.path.basename(root), os.path.relpath(full, root))
                if SPEC_RE.search(f):
                    specs.append(rel)
    # all sources (for require), relative to project
    for dp, dns, fns in os.walk(project):
        dns[:] = [d for d in dns if d not in SKIP_DIRS]
        for f in sorted(fns):
            if f.endswith(SRC_EXT):
                full = os.path.join(dp, f)
                files.append(os.path.relpath(full, project))
    for e in extra_dirs:
        e = os.path.abspath(e)
        if os.path.isdir(e) and not e.startswith(project + os.sep):
            for dp, dns, fns in os.walk(e):
                for f in sorted(fns):
                    if f.endswith(SRC_EXT):
                        files.append(os.path.join(os.path.basename(e), os.path.relpath(os.path.join(dp, f), e)))
    return sorted(set(specs)), sorted(set(files)), project


def _read(project, rel, extra_dirs):
    p = os.path.join(project, rel)
    if os.path.exists(p):
        return open(p, encoding='utf-8', errors='replace').read()
    for e in extra_dirs:
        e = os.path.abspath(e)
        cand = os.path.join(os.path.dirname(e), rel)
        if os.path.exists(cand):
            return open(cand, encoding='utf-8', errors='replace').read()
    return ''


def _rojo_tree(project):
    for name in ('default.project.json',):
        p = os.path.join(project, name)
        if os.path.exists(p):
            try:
                return json.load(open(p)).get('tree')
            except Exception:
                return None
    for f in sorted(os.listdir(project)) if os.path.isdir(project) else []:
        if f.endswith('.project.json'):
            try:
                return json.load(open(os.path.join(project, f))).get('tree')
            except Exception:
                return None
    return None


def _json_to_lua(v):
    if isinstance(v, dict):
        return '{' + ','.join('[%s]=%s' % (lua_str(str(k)), _json_to_lua(x)) for k, x in v.items()) + '}'
    if isinstance(v, list):
        return '{' + ','.join(_json_to_lua(x) for x in v) + '}'
    if isinstance(v, bool):
        return 'true' if v else 'false'
    if v is None:
        return 'nil'
    if isinstance(v, (int, float)):
        return repr(v)
    return lua_str(str(v))


def run(project, work, place_rbxlx=None, extra_dirs=(), timeout=180):
    """Returns a result dict (status PASS/FAIL/SKIP/ERROR)."""
    t0 = time.time()
    specs, files, project = discover(project, extra_dirs)
    res = dict(status='SKIP', specs_found=len(specs), spec_files=specs, passed=0, failed=0, total=0, failures=[], files=[], duration_ms=0)
    if not specs:
        res['detail'] = 'no *.spec.lua / *.spec.luau files under tests/, __tests__/ or src/'
        return res
    if not LUAU:
        res['status'] = 'ERROR'; res['detail'] = 'luau CLI not found'
        return res
    sdir = os.path.join(work, 'spec_harness')
    if os.path.exists(sdir):
        shutil.rmtree(sdir)
    os.makedirs(sdir)
    for fn in ('types.luau', 'runtime.luau', 'world.luau', 'players.luau', 'sim.luau', 'extensions.luau', 'spec_runner.luau'):
        shutil.copy2(os.path.join(HERE, 'harness', fn), os.path.join(sdir, fn))
    place_lua = 'nil'
    if place_rbxlx and os.path.exists(place_rbxlx):
        try:
            import bundle as BUNDLE
            BUNDLE.bundle(place_rbxlx, os.path.join(sdir, 'sources.luau'))
            place_lua = 'require("./sources")'
        except Exception as e:
            res['note'] = 'place bundle failed: %s' % e
    lines = ['return {', 'specs = {']
    for s in specs:
        lines.append('{path=%s, source=%s},' % (lua_str(s), lua_long(_read(project, s, extra_dirs))))
    lines.append('}, files = {')
    for f in files:
        lines.append('{path=%s, source=%s},' % (lua_str(f), lua_long(_read(project, f, extra_dirs))))
    lines.append('},')
    tree = _rojo_tree(project)
    lines.append('tree = %s,' % (_json_to_lua(tree) if tree else 'nil'))
    lines.append('place = %s,' % place_lua)
    lines.append('}')
    open(os.path.join(sdir, 'spec_bundle.luau'), 'w', encoding='utf-8').write('\n'.join(lines))
    try:
        r = subprocess.run([LUAU, 'spec_runner.luau'], cwd=sdir, capture_output=True, text=True, timeout=timeout)
        log = r.stdout + r.stderr
    except subprocess.TimeoutExpired:
        log = 'spec runner timed out after %ds' % timeout
    open(os.path.join(work, 'spec_runner.log'), 'w').write(log)
    res['log'] = os.path.join(work, 'spec_runner.log')
    data = None
    for line in log.splitlines():
        if line.startswith('QASPEC|'):
            try:
                data = json.loads(line[7:])
            except Exception:
                pass
    if data is None:
        res['status'] = 'ERROR'
        res['detail'] = 'spec runner produced no result: ' + log.strip()[-400:]
        return res
    res.update(passed=data.get('passed', 0), failed=data.get('failed', 0), total=data.get('total', 0),
               duration_ms=data.get('duration_ms', 0), suites=data.get('suites', 0), runtime_double=data.get('runtime_double'))
    for f in data.get('files', []):
        res['files'].append(dict(file=f.get('file'), passed=f.get('passed', 0), failed=f.get('failed', 0), duration_ms=f.get('duration_ms', 0),
                                 tests=f.get('tests', [])))
        for x in f.get('failures', []):
            res['failures'].append(dict(file=x.get('file'), test=x.get('test'), message=str(x.get('message'))[:600]))
    res['status'] = 'FAIL' if res['failed'] else 'PASS'
    res['wall_s'] = round(time.time() - t0, 2)
    return res


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description='Run Jest-compatible *.spec.luau files (read-only on the project).')
    ap.add_argument('--project', required=True)
    ap.add_argument('--rbxlx')
    ap.add_argument('--work', default=os.path.join(HERE, 'selftest', 'phase4', 'spec_work'))
    ap.add_argument('--specs-dir', action='append', default=[], help='extra directory containing spec files')
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    sys.path.insert(0, HERE)
    out = run(a.project, a.work, a.rbxlx, a.specs_dir)
    print(json.dumps(out, indent=2))
    sys.exit(0 if out['status'] in ('PASS', 'SKIP') else 1)
