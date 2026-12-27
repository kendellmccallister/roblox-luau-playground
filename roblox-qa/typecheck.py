#!/usr/bin/env python3
"""Static selene + luau-lsp typecheck stage for roblox-qa (Phase 4).

Finds selene / luau-lsp / rojo on PATH, this package's .tools/bin, ~/.aftman/bin, ~/.rokit/bin, ~/.cargo/bin.
Runs them against a COPY of the project (never writes into the project), with timeouts, and returns
structured errors vs warnings. Missing tools are reported as "skipped: tool not installed".
"""
import json, os, re, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import tools as TOOLS


def find_tool(name):
    return TOOLS.find_tool(name)


def _run(cmd, cwd, timeout):
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout + r.stderr, False
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or '') if isinstance(e.stdout, str) else ''
        return None, out, True
    except Exception as e:
        return None, str(e), False


def run_selene(root, target, timeout):
    exe = find_tool('selene')
    res = dict(tool='selene', path=exe)
    if not exe:
        res.update(status='skipped', detail='skipped: tool not installed')
        return res
    t0 = time.time()
    rc, out, to = _run([exe, '--display-style', 'json', target], root, timeout)
    res['seconds'] = round(time.time() - t0, 2)
    if to:
        res.update(status='timeout', detail='selene timed out after %ds' % timeout)
        return res
    errors, warnings, parse_errors = [], [], []
    for line in out.splitlines():
        line = line.strip()
        if not line.startswith('{'):
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        lab = d.get('primary_label') or {}
        span = lab.get('span') or {}
        item = dict(file=lab.get('filename'), line=(span.get('start_line') + 1) if isinstance(span.get('start_line'), int) else None,
                    code=d.get('code'), message=d.get('message'), severity=str(d.get('severity', '')).lower())
        sev = item['severity']
        if sev == 'error':
            errors.append(item)
        elif sev == 'warning':
            warnings.append(item)
        elif 'parse' in sev:
            parse_errors.append(item)
    by_code = {}
    for w in warnings:
        by_code[w['code']] = by_code.get(w['code'], 0) + 1
    res.update(status='ok', exit_code=rc, errors=errors, parse_errors=parse_errors, warnings_count=len(warnings),
               errors_count=len(errors) + len(parse_errors), warnings_by_code=dict(sorted(by_code.items(), key=lambda kv: -kv[1])[:15]),
               warnings_sample=warnings[:10])
    if rc not in (0, 1) and not (errors or warnings or parse_errors):
        res.update(status='error', detail=out.strip()[-300:])
    return res


LSP_LINE = re.compile(r'^(?P<file>.+?)\((?P<line>\d+),(?P<col>\d+)\): (?P<kind>[A-Za-z]+): (?P<msg>.*)$')
LINT_KINDS = {'LocalUnused', 'ImportUnused', 'FunctionUnused', 'GlobalUsedAsLocal', 'PlaceholderRead', 'UnreachableCode',
              'UnknownPropButFoundLike', 'DeprecatedApi', 'TableOperations', 'DuplicateCondition', 'MisleadingAndOr',
              'CommentDirective', 'IntegerParsing', 'ComparisonPrecedence', 'ImplicitReturn', 'FormatString'}


def run_lsp(root, target, timeout):
    exe = find_tool('luau-lsp')
    res = dict(tool='luau-lsp', path=exe)
    if not exe:
        res.update(status='skipped', detail='skipped: tool not installed')
        return res
    t0 = time.time()
    sourcemap = None
    for cand in ('sourcemap.json',):
        if os.path.exists(os.path.join(root, cand)):
            sourcemap = cand
    rojo = find_tool('rojo')
    proj = None
    for cand in ('default.project.json', 'place.project.json'):
        if os.path.exists(os.path.join(root, cand)):
            proj = cand
            break
    if rojo and proj:
        rc, out, to = _run([rojo, 'sourcemap', proj, '-o', 'sourcemap.qa.json'], root, 60)
        if rc == 0 and os.path.exists(os.path.join(root, 'sourcemap.qa.json')):
            sourcemap = 'sourcemap.qa.json'
    cmd = [exe, 'analyze']
    if sourcemap:
        cmd.append('--sourcemap=' + sourcemap)
    defs = TOOLS.find_global_types()
    if defs:
        cmd.append('--definitions=' + defs)
    cmd += ["--ignore=**/_Index/**", target]
    rc, out, to = _run(cmd, root, timeout)
    res['seconds'] = round(time.time() - t0, 2)
    res['sourcemap'] = sourcemap
    if to:
        res.update(status='timeout', detail='luau-lsp timed out after %ds' % timeout)
        return res
    errors, warnings, lints = [], [], []
    for line in out.splitlines():
        m = LSP_LINE.match(line.strip())
        if not m:
            continue
        item = dict(file=m.group('file'), line=int(m.group('line')), column=int(m.group('col')), kind=m.group('kind'), message=m.group('msg')[:300])
        k = item['kind']
        if k in ('TypeError', 'SyntaxError', 'UnknownRequire'):
            errors.append(item)
        elif k in LINT_KINDS:
            lints.append(item)
        else:
            warnings.append(item)
    by_kind = {}
    for w in lints + warnings:
        by_kind[w['kind']] = by_kind.get(w['kind'], 0) + 1
    res.update(status='ok', exit_code=rc, errors=errors, errors_count=len(errors), lints_count=len(lints) + len(warnings),
               lints_by_kind=dict(sorted(by_kind.items(), key=lambda kv: -kv[1])), errors_sample=errors[:25], lints_sample=(lints + warnings)[:10])
    return res


def run(project, work, timeout=180):
    """project: original project dir (read only). work: QA work dir; uses work/snapshot copy if present."""
    snap = os.path.join(work, 'snapshot')
    if os.path.isdir(snap):
        root = snap
    else:
        root = os.path.join(work, 'typecheck_copy')
        if os.path.exists(root):
            shutil.rmtree(root)
        shutil.copytree(project, root, ignore=shutil.ignore_patterns('.git', 'node_modules', 'backups'))
    target = 'src' if os.path.isdir(os.path.join(root, 'src')) else '.'
    out = dict(target=target, root=root)
    out['selene'] = run_selene(root, target, timeout)
    out['luau_lsp'] = run_lsp(root, target, timeout)
    st = [out['selene'].get('status'), out['luau_lsp'].get('status')]
    if all(s == 'skipped' for s in st):
        out['status'] = 'skipped: tool not installed'
    elif any(s in ('timeout', 'error') for s in st):
        out['status'] = 'ERROR'
    else:
        errs = (out['selene'].get('errors_count') or 0) + (out['luau_lsp'].get('errors_count') or 0)
        out['status'] = 'FAIL' if errs else 'PASS'
    out['errors_total'] = (out['selene'].get('errors_count') or 0) + (out['luau_lsp'].get('errors_count') or 0)
    return out


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description='Run selene + luau-lsp on a copy of a project.')
    ap.add_argument('--project', required=True)
    ap.add_argument('--work', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'selftest', 'phase4', 'typecheck_work'))
    ap.add_argument('--timeout', type=int, default=180)
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    r = run(os.path.abspath(a.project), os.path.abspath(a.work), a.timeout)
    print(json.dumps(r, indent=2))
