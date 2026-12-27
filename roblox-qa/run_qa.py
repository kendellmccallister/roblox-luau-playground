#!/usr/bin/env python3
"""roblox-qa: unified Roblox QA runner.

Usage: roblox-qa --project <dir> [--rbxlx <file>] --out <dir> [--mode smoke|full] [--baseline prev.json]
                 [--changed-only] [--chaos] [--verify-live-assets] [--telemetry file.json]
Never modifies the project and never publishes.
"""
import argparse, hashlib, json, os, re, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import scanner as SC
import perf_linter
import asset_verify
import render_replay
import render_hud
import report as RP
import bundle as BUNDLE
import monetization_audit
import changelog
import spec_runner as SPECRUN  # Phase 4
import typecheck as TYPECHECK  # Phase 4
import cloud_runner as CLOUD  # Phase 4
import hud_diff as HUDDIFF  # Phase 5
import coverage_map as COVMAP  # Phase 5
import tools as TOOLS

LUAU = TOOLS.find_luau()
HARNESS_FILES = ['types.luau', 'runtime.luau', 'world.luau', 'players.luau', 'sim.luau', 'extensions.luau', 'common.luau',
                 'fuzzer.luau', 'ui_audit.luau', 'ui_walker.luau', 'gamepad_audit.luau', 'leak_watch.luau', 'chaos.luau', 'squad_playtest.luau', 'qa_run.luau',
                 'coverage_rt.luau', 'exploit_fuzzer.luau', 'race_test.luau', 'soak_test.luau']  # Phase 5


def md5(p):
    return SC.md5(p) if p and os.path.exists(p) else None


def tree_fingerprint(project):
    h = hashlib.md5()
    for dp, dns, fns in os.walk(project):
        dns[:] = sorted(d for d in dns if d not in ('.git',))
        for f in sorted(fns):
            full = os.path.join(dp, f)
            try:
                st = os.stat(full)
            except OSError:
                continue
            h.update(('%s|%d|%d' % (os.path.relpath(full, project), st.st_size, int(st.st_mtime))).encode())
    return h.hexdigest()


def lua_val(v):
    if isinstance(v, bool):
        return 'true' if v else 'false'
    if isinstance(v, (int, float)):
        return repr(v)
    if v is None:
        return 'nil'
    return '"%s"' % str(v).replace('\\', '\\\\').replace('"', '\\"')


def map_runtime_loc(file, line, scripts_by_inst):
    """Map harness location like Players.Owner.PlayerScripts.PortalMatchMenu to a source file."""
    if not file:
        return None
    parts = file.split('.')
    if parts[0] == 'Players' and len(parts) >= 3:
        if parts[2] == 'PlayerScripts':
            cand = 'StarterPlayer/StarterPlayerScripts/' + '/'.join(parts[3:])
        elif parts[2] == 'PlayerGui':
            cand = 'ServerStorage/' + '/'.join(parts[3:])
            for k in scripts_by_inst:
                if k.endswith('/' + '/'.join(parts[3:])) or k == '/'.join(parts[3:]):
                    cand = k
                    break
        else:
            cand = '/'.join(parts[2:])
    else:
        cand = file
    s = scripts_by_inst.get(cand)
    return s['file'] if s else cand


def main():
    ap = argparse.ArgumentParser(prog='roblox-qa', description='Unified Roblox QA suite (read-only on the project, never publishes).')
    ap.add_argument('--project', help='Rojo project dir (or any dir containing the game)')
    ap.add_argument('--rbxlx', help='built .rbxlx place (defaults to newest .rbxlx in --project)')
    ap.add_argument('--out', required=True, help='output directory for reports/artifacts')
    ap.add_argument('--mode', choices=['smoke', 'full'], default='smoke')
    ap.add_argument('--baseline', help='previous qa_report.json to diff against')
    ap.add_argument('--changed-only', action='store_true', help='only report issues in files changed since the baseline')
    ap.add_argument('--chaos', action='store_true', help='add chaos & lag pass (always on in --mode full)')
    ap.add_argument('--verify-live-assets', action='store_true', help='check badge/asset ids against public Roblox APIs')
    ap.add_argument('--telemetry', help='QATelemetry JSON exported from a Studio/staging playtest')
    ap.add_argument('--squad-seconds', type=float, default=45)
    ap.add_argument('--round-seconds', type=float, default=30)
    ap.add_argument('--no-project-tests', action='store_true', help='skip running the project tests/ runners')
    ap.add_argument('--timeout', type=int, default=1200)  # raised from 600: Phase 5 full runs (soak + coverage) take ~8-10 min
    ap.add_argument('--no-datastore-test', action='store_true', help='skip the DataStore save/load & outage test')
    ap.add_argument('--no-spec-tests', action='store_true', help='Phase 4: skip the Jest-compatible *.spec.luau runner')
    ap.add_argument('--specs-dir', action='append', default=[], help='Phase 4: extra directory with *.spec.luau files')
    ap.add_argument('--no-typecheck', action='store_true', help='Phase 4: skip the selene + luau-lsp stage')
    ap.add_argument('--no-gamepad-audit', action='store_true', help='Phase 4: skip the PlayStation/gamepad focus audit')
    CLOUD.add_arguments(ap)
    # Phase 5 flags
    ap.add_argument('--no-exploit-fuzz', action='store_true', help='Phase 5: skip the anti-cheat / RemoteEvent exploit fuzzer')
    ap.add_argument('--no-race-test', action='store_true', help='Phase 5: skip the multi-player race-condition tester')
    ap.add_argument('--soak', action='store_true', help='Phase 5: run the long-session soak test (also automatic in --mode full)')
    ap.add_argument('--no-soak', action='store_true', help='Phase 5: disable the soak test in --mode full')
    ap.add_argument('--soak-rounds', type=int, default=None, help='Phase 5: soak rounds (default 15 in full, 5 in smoke with --soak)')
    ap.add_argument('--soak-round-seconds', type=float, default=6, help='Phase 5: simulated seconds per soak round')
    ap.add_argument('--no-hud-diff', action='store_true', help='Phase 5: skip the 2D HUD visual regression diff vs --baseline')
    ap.add_argument('--hud-diff-threshold', type=float, default=5.0, help='Phase 5: %% pixels changed above which HUD_VISUAL_SHIFT is flagged')
    ap.add_argument('--no-coverage', action='store_true', help='Phase 5: skip coverage & blind-spot tracking')
    a = ap.parse_args()

    def progress(msg):
        print('[qa] ' + msg, flush=True)

    t_start = time.time()
    progress('starting %s check' % a.mode)
    project = os.path.abspath(a.project) if a.project else None
    if not project and a.rbxlx:
        project = None
    if not project and not a.rbxlx:
        ap.error('give --project and/or --rbxlx')
    out = os.path.abspath(a.out)
    work = os.path.join(out, 'work')
    os.makedirs(work, exist_ok=True)
    fp_before = tree_fingerprint(project) if project else None
    playground_html = os.path.join(os.path.dirname(HERE), 'index.html')
    pg_md5_before = md5(playground_html)

    rep = dict(schema='roblox-qa/1', mode=a.mode, chaos=bool(a.chaos or a.mode == 'full'), project=project, build=None, build_md5=None,
               freshness={}, blockers=[], warnings=[], infos=[], passed_checks=[], metrics={}, artifacts={}, gate_checks=[], notes=[])
    gate = rep['gate_checks']

    # ---------------- snapshot (read-only copy of the project)
    snap = os.path.join(work, 'snapshot')
    if os.path.exists(snap):
        shutil.rmtree(snap)
    rbxlx = SC.find_rbxlx(project, a.rbxlx)
    if project:
        shutil.copytree(project, snap, ignore=shutil.ignore_patterns('.git', 'node_modules'))
    if rbxlx and (not project or not os.path.abspath(rbxlx).startswith(project + os.sep)):
        os.makedirs(snap, exist_ok=True)
        shutil.copy2(rbxlx, os.path.join(snap, os.path.basename(rbxlx)))
        rbxlx_snap = os.path.join(snap, os.path.basename(rbxlx))
    elif rbxlx:
        rbxlx_snap = os.path.join(snap, os.path.relpath(rbxlx, project))
    else:
        rbxlx_snap = None
    rep['build'] = rbxlx
    rep['build_md5'] = md5(rbxlx)

    # ---------------- place to simulate: rbxlx if given/found, else rojo build of src
    rojo_built, rojo_err = (None, 'no project')
    if project and SC.rojo_project_file(snap):
        rojo_built, rojo_err = SC.rojo_build(snap, work)
    place = rbxlx_snap or rojo_built
    if not place:
        print('ERROR: no .rbxlx and Rojo build failed: %s' % rojo_err, file=sys.stderr)
        return 2
    if not rbxlx_snap:
        rep['build'] = place + ' (rojo build of src/)'
        rep['build_md5'] = md5(place)
        rep['notes'].append('No .rbxlx found; simulated a fresh Rojo build of src/.')

    # scripts under test (prefer src when present, since that is what gets edited)
    src_dir = os.path.join(snap, 'src') if project else None
    has_src = bool(src_dir and os.path.isdir(src_dir))
    scripts = SC.src_scripts(snap) if has_src else {}
    built_scripts = SC.extract_scripts_from_rbxlx(rbxlx_snap) if rbxlx_snap else None
    if not scripts:
        for k, v in SC.extract_scripts_from_rbxlx(place).items():
            scripts[k] = dict(file=k, source=v['source'], cls=v['cls'])
    inst_index = {}
    for k, v in scripts.items():
        inst_index[k] = v

    # changed files vs baseline (for --changed-only)
    changed = None
    if a.changed_only and a.baseline:
        try:
            base = json.load(open(a.baseline))
            prev_hashes = base.get('file_hashes', {})
            changed = {v['file'] for v in scripts.values() if prev_hashes.get(v['file']) != hashlib.md5(v['source'].encode()).hexdigest()}
        except Exception as e:
            rep['notes'].append('changed-only ignored: %s' % e)
    rep['file_hashes'] = {v['file']: hashlib.md5(v['source'].encode()).hexdigest() for v in scripts.values()}

    def add(items):
        for i in items:
            if changed is not None and i.get('file') and not any(str(i['file']).endswith(c) or c.endswith(str(i['file'])) for c in changed) and i.get('area') != 'freshness':
                continue
            {'blocker': rep['blockers'], 'warning': rep['warnings']}.get(i['severity'], rep['infos']).append(i)

    # ---------------- static & contract scan
    progress('static scan, monetization audit, performance linter')
    t0 = time.time()
    rojo_scripts = SC.extract_scripts_from_rbxlx(rojo_built) if rojo_built else None
    f, fresh = SC.check_freshness(built_scripts, rojo_scripts, rbxlx_snap, rojo_built)
    rep['freshness'] = fresh
    add(f)
    gate.append(dict(name='Build matches src/ (freshness)', status={'fresh': 'PASS', 'stale': 'WARN'}.get(fresh.get('status'), 'SKIP')))
    f = SC.check_syntax(scripts); add(f)
    if not SC.LUAU_COMPILE:
        gate.append(dict(name='All scripts compile', status='SKIP'))
        rep['notes'].append('luau-compile not found; syntax compile check skipped. Install the Luau release zip (setup) so luau-compile is on PATH.')
    else:
        gate.append(dict(name='All scripts compile', status='FAIL' if f else 'PASS'))
        if not f: rep['passed_checks'].append('All %d scripts compile' % len(scripts))
    f, cinfo = SC.check_config_keys(scripts); add(f)
    nb = len([x for x in f if x['severity'] == 'blocker'])
    gate.append(dict(name='Config keys exist', status='FAIL' if nb else ('WARN' if f else 'PASS')))
    if not f: rep['passed_checks'].append('Config key references resolve (%s)' % ', '.join(cinfo['config_modules']))
    rep['metrics']['config_missing_keys'] = len(f)
    f = SC.check_readonly(scripts); add(f)
    gate.append(dict(name='No read-only property writes', status='FAIL' if f else 'PASS'))
    if not f: rep['passed_checks'].append('No runtime writes to read-only Roblox properties')
    place_remotes = []
    try:
        import xml.etree.ElementTree as ET
        for it in ET.parse(place).iter('Item'):
            if it.get('class') in ('RemoteEvent', 'RemoteFunction', 'UnreliableRemoteEvent'):
                pr = it.find('Properties')
                for p in (pr if pr is not None else []):
                    if p.get('name') == 'Name':
                        place_remotes.append(p.text or '')
    except Exception:
        pass
    f, rinfo = SC.check_remotes(scripts, place_remotes); add(f)
    rep['metrics']['remotes_in_place'] = len(place_remotes)
    gate.append(dict(name='Remote contract (declared/listened)', status='WARN' if f else 'PASS'))
    if not f: rep['passed_checks'].append('Remote contract: %d remotes in place, no undeclared client fires' % len(place_remotes))
    f, ainfo = SC.check_assets(scripts); add(f)
    rep['metrics']['asset_ids'] = ainfo['asset_ids']
    rep['metrics']['badge_ids'] = ainfo['badge_ids']
    gate.append(dict(name='Asset & badge ID preflight', status='WARN' if f else 'PASS'))
    f, tinfo = SC.check_test_runners(snap, scripts); add(f)
    stale_tests = bool(f)
    if a.mode == 'full' or True:
        f2, pm = perf_linter.run(scripts, place)
        add(f2)
        rep['metrics'].update({'place_' + k: v for k, v in pm.items()})
        rep['metrics']['perf_findings'] = len(f2)
    try:
        f, minfo = monetization_audit.run(scripts)
        add(f)
        rep['monetization'] = minfo
        mb = [x for x in f if x['severity'] == 'blocker']
        mw = [x for x in f if x['severity'] == 'warning']
        rep['metrics']['monetization_findings'] = len(mb) + len(mw)
        gate.append(dict(name='Shop & monetization audit', status='FAIL' if mb else ('WARN' if mw else 'PASS')))
        if not mb and not mw:
            rep['passed_checks'].append('Shop & monetization: pass/product ids, ProcessReceipt handling and shop prices look OK')
    except Exception as e:
        rep['notes'].append('monetization audit failed: %s' % e)
        gate.append(dict(name='Shop & monetization audit', status='SKIP'))
    rep['metrics']['static_scan_s'] = round(time.time() - t0, 2)

    # project tests on the snapshot copy
    if project and not a.no_project_tests and os.path.isdir(os.path.join(snap, 'tests')):
        trs = SC.run_project_tests(snap)
        rep['project_tests'] = trs
        fails = [t for t in trs if not t['passed']]
        for t in fails:
            rep['warnings'].append(SC.issue('PROJECT_TEST_FAIL', 'warning', 'tests', t['runner'], None,
                                            'Project test runner failed: %s' % (t['summary'] or t['tail'][-200:]).replace('\n', ' | ')[:240],
                                            'Fix the runner or the failing assertion (see work/snapshot run output).'))
        gate.append(dict(name='Project test runners (%d)' % len(trs), status='WARN' if fails else ('PASS' if trs else 'SKIP')))
        if trs and not fails:
            rep['passed_checks'].append('Project tests pass: ' + ', '.join('%s (%s)' % (t['runner'], t['summary'][:40]) for t in trs))
        if stale_tests:
            pass
    gate.append(dict(name='Project test runners are not stale', status='WARN' if stale_tests else 'PASS'))

    if a.verify_live_assets:
        f, vs = asset_verify.verify(ainfo)
        add(f)
        rep['live_asset_check'] = vs
        gate.append(dict(name='Live asset/badge verification', status='SKIP' if vs.get('offline') else ('WARN' if f else 'PASS')))

    # ---------------- harness
    progress('bundling place and running the Luau simulator harness')
    hdir = os.path.join(work, 'harness')
    if os.path.exists(hdir):
        shutil.rmtree(hdir)
    os.makedirs(hdir)
    for fn in HARNESS_FILES:
        shutil.copy2(os.path.join(HERE, 'harness', fn), os.path.join(hdir, fn))
    BUNDLE.bundle(place, os.path.join(hdir, 'sources.luau'))
    owner_id, owner_name = SC.detect_owner(scripts)
    replay_path = os.path.join(out, 'replay.json')
    opts = dict(mode=a.mode, chaos=rep['chaos'], ownerId=owner_id, ownerName=owner_name, squadSeconds=a.squad_seconds,
                roundSeconds=a.round_seconds, rounds=3, replayPath=replay_path, noGamepadAudit=bool(a.no_gamepad_audit),
                noExploitFuzz=bool(a.no_exploit_fuzz), noRaceTest=bool(a.no_race_test),
                soak=bool((a.soak or a.mode == 'full') and not a.no_soak),
                soakRounds=a.soak_rounds or (15 if a.mode == 'full' else 5), soakRoundSeconds=a.soak_round_seconds,
                coverage=not a.no_coverage)
    open(os.path.join(hdir, 'qa_opts.luau'), 'w').write('return { %s }\n' % ', '.join('%s = %s' % (k, lua_val(v)) for k, v in opts.items()))
    ds_proc, ds_dir, ds_t0 = None, None, None
    if LUAU and not a.no_datastore_test:
        ds_dir = os.path.join(work, 'ds_harness')
        if os.path.exists(ds_dir):
            shutil.rmtree(ds_dir)
        shutil.copytree(hdir, ds_dir)
        shutil.copy2(os.path.join(HERE, 'harness', 'datastore_test.luau'), os.path.join(ds_dir, 'datastore_test.luau'))
        ds_t0 = time.time()
        ds_proc = subprocess.Popen([LUAU, 'datastore_test.luau'], cwd=ds_dir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    stages = {}
    cov_dump = None
    if LUAU:
        t1 = time.time()
        try:
            r = subprocess.run([LUAU, 'qa_run.luau'], cwd=hdir, capture_output=True, text=True, timeout=a.timeout)
            log = r.stdout + r.stderr
        except subprocess.TimeoutExpired as e:
            log = (e.stdout or '') if isinstance(e.stdout, str) else ''
            rep['notes'].append('Harness timed out after %ds' % a.timeout)
        open(os.path.join(work, 'harness.log'), 'w').write(log)
        rep['artifacts']['harness_log'] = os.path.join(work, 'harness.log')
        for line in log.splitlines():
            if line.startswith('QAJSON|'):
                try:
                    d = json.loads(line[7:])
                    stages[d.get('kind')] = d
                except Exception:
                    pass
        chunks = [l[9:] for l in log.splitlines() if l.startswith('QAREPLAY|')]
        if chunks:
            open(replay_path, 'w').write(''.join(chunks))
        hud_chunks = [l[6:] for l in log.splitlines() if l.startswith('QAHUD|')]
        cov_chunks = [l[6:] for l in log.splitlines() if l.startswith('QACOV|')]
        cov_dump = None
        if cov_chunks:
            try:
                cov_dump = json.loads(''.join(cov_chunks))
                open(os.path.join(work, 'coverage_hits.json'), 'w').write(json.dumps(cov_dump))
            except Exception as e:
                rep['notes'].append('coverage dump unreadable: %s' % e)
        hud_json_path = os.path.join(out, 'hud_layout.json')
        if hud_chunks:
            open(hud_json_path, 'w').write(''.join(hud_chunks))
            rep['artifacts']['hud_layout_json'] = hud_json_path
            try:
                hud_arts = render_hud.render(hud_json_path, os.path.join(out, 'hud'))
                rep['artifacts'].update(hud_arts)
            except Exception as e:
                rep['notes'].append('hud render failed: %s' % e)
        rep['metrics']['harness_s'] = round(time.time() - t1, 2)
    else:
        msg = TOOLS.missing_luau_message()
        print(msg, file=sys.stderr)
        rep['notes'].append('luau CLI not found; runtime stages skipped')
        rep['blockers'].append(SC.issue('LUAU_MISSING', 'blocker', 'setup', None, None, 'Luau CLI not found; runtime checks cannot run.', 'Run setup.sh or setup.bat, or put luau on PATH.'))

    # boot
    boot = stages.get('boot')
    if boot is None:
        rep['blockers'].append(SC.issue('HARNESS_BOOT_FAILED', 'blocker', 'runtime', None, None, 'Harness did not finish booting (see work/harness.log)', 'Inspect the harness log.'))
        if 'stage_error' in stages:
            rep['blockers'][-1]['message'] += ': ' + stages['stage_error'].get('err', '')[:300]
        gate.append(dict(name='Boot with no errors', status='FAIL'))
    else:
        errs = boot.get('errors', [])
        seen = set()
        for e in errs:
            k = re.sub(r'\d+', '#', e['msg'])
            if k in seen:
                continue
            seen.add(k)
            rep['blockers'].append(SC.issue('RUNTIME_ERROR', 'blocker', 'runtime', map_runtime_loc(e.get('file'), e.get('line'), inst_index), e.get('line'),
                                            'Runtime error during boot/join (%s): %s' % (e.get('ctx'), e['msg']), 'Fix the error; it runs on every join/boot.'))
        gate.append(dict(name='Boot with no errors', status='FAIL' if errs else 'PASS'))
        if not errs:
            rep['passed_checks'].append('Boot + 2 player joins with no runtime errors')
        unspawned = [p['name'] for p in boot.get('players', []) if not p.get('spawned')]
        if unspawned:
            rep['warnings'].append(SC.issue('SPAWN_MISSING', 'warning', 'maps', None, None, 'Players without a character after join: %s' % ', '.join(unspawned), 'Check CharacterAutoLoads / spawn logic.'))
        sp = boot.get('server_probed_client_only_gui', [])
        for v in sp:
            rep['warnings'].append(SC.issue('SERVER_PROBED_CLIENT_ONLY_GUI', 'warning', 'replication', None, None,
                                            'Server looked for client-only %s "%s" inside %s (%d lookups); on live servers client-created GUIs are invisible to the server' % (v.get('class'), v.get('name'), v.get('container'), v.get('count', 0)),
                                            'Do that UI check on the client and report the result via a RemoteEvent.'))
        rep['metrics']['server_probed_client_only_gui'] = len(sp)
        rep['metrics']['boot_screenguis'] = boot.get('screenguis')

    # runtime errors after boot (later stages)
    final = stages.get('final', {})
    boot_n = len(boot.get('errors', [])) if boot else 0
    later = final.get('errors', [])[boot_n:]
    def norm(msg):
        msg = re.sub(r'Players\.[^.\s:/]+\.', 'Players.<player>.', msg)
        return re.sub(r'\d+', '#', msg)
    boot_keys = {}
    for e in (boot.get('errors', []) if boot else []):
        boot_keys[norm(e['msg'])] = True
    groups = {}
    for e in later:
        k = norm(e['msg'])
        g = groups.setdefault(k, dict(e=e, ctxs=[], n=0, boot=k in boot_keys))
        g['n'] += 1
        c = re.sub(r'^client:', '', str(e.get('ctx')))
        if c not in g['ctxs']:
            g['ctxs'].append(c)
    rep['runtime_error_repeats'] = []
    for k, g in groups.items():
        e = g['e']
        who = ', '.join(g['ctxs'][:6]) + (' ...' if len(g['ctxs']) > 6 else '')
        if g['boot']:
            rep['runtime_error_repeats'].append(dict(file=map_runtime_loc(e.get('file'), e.get('line'), inst_index), line=e.get('line'), occurrences=g['n'], players=g['ctxs'], note='same error as boot blocker, seen again on later joins'))
            continue
        rep['warnings'].append(SC.issue('RUNTIME_ERROR_LATER', 'warning', 'runtime', map_runtime_loc(e.get('file'), e.get('line'), inst_index), e.get('line'),
                                       'Runtime error during play (%s, t=%s; %d occurrence(s)): %s' % (who, e.get('t'), g['n'], e['msg']), 'Reproduce and fix.'))
    rep['metrics']['runtime_errors_total'] = len(final.get('errors', []))

    # fuzz
    fz = stages.get('fuzz')
    if fz:
        rep['metrics']['fuzz_calls'] = fz.get('calls')
        rep['metrics']['fuzz_remotes'] = fz.get('remote_count')
        se = fz.get('server_errors', [])
        seen = set()
        for e in se:
            k = (e['remote'], re.sub(r'\d+', '#', e['msg']))
            if k in seen:
                continue
            seen.add(k)
            rep['warnings'].append(SC.issue('FUZZ_SERVER_ERROR', 'warning', 'remotes', e.get('file'), e.get('line'),
                                            'Fuzz payload "%s" on %s caused a server error: %s' % (e['payload'], e['remote'], e['msg']),
                                            'Validate argument types/ranges at the top of the server handler.'))
        for l in fz.get('admin_leaks', []):
            rep['blockers'].append(SC.issue('ADMIN_LEAK_NONADMIN', 'blocker', 'admin', None, None,
                                            'Non-admin call to %s (payload %s) got admin data back on %s: %s' % (l['remote'], l['payload'], l['reply'], l['sample']),
                                            'Check the sender is an admin before replying with admin state.'))
        gate.append(dict(name='Remote fuzz: no server errors', status='WARN' if se else 'PASS'))
        if not se:
            rep['passed_checks'].append('Remote fuzz: %s bad-input calls on %s remotes, no server errors' % (fz.get('calls'), fz.get('remote_count')))
        gate.append(dict(name='Non-admins get no admin data', status='FAIL' if fz.get('admin_leaks') else 'PASS'))

    # UI
    ui = stages.get('ui')
    if ui:
        ov = ol = sm = 0
        for vp in ui.get('viewports', []):
            for o in vp.get('overflow', [])[:12]:
                ov += 1
                rep['warnings'].append(SC.issue('UI_OVERFLOW', 'warning', 'ui', None, None, '%s: %s overflows the screen by ~%dpx (rect %s) "%s"' % (vp['viewport'], o['name'], o['px'], o['rect'], o.get('text', '')),
                                                'Anchor/scale the element to the viewport (UIScale or scale-based size).'))
            for o in vp.get('overlap', [])[:8]:
                ol += 1
                rep['warnings'].append(SC.issue('UI_OVERLAP', 'warning', 'ui', None, None, '%s: controls overlap: %s "%s" and %s "%s" (%d px^2)' % (vp['viewport'], o['a'], o['ta'], o['b'], o['tb'], o['area']),
                                                'Separate the controls or hide one while the other is open.'))
            sm += len(vp.get('small_touch', []))
            if vp.get('small_touch'):
                names = ', '.join('%s (%dx%d)' % (s['name'], s['w'], s['h']) for s in vp['small_touch'][:6])
                rep['infos'].append(SC.issue('UI_SMALL_TOUCH', 'info', 'ui', None, None, '%s: %d touch targets under 44px: %s' % (vp['viewport'], len(vp['small_touch']), names), 'Make touch buttons at least 44x44 px.'))
            if vp.get('glyphs'):
                g = vp['glyphs']
                rep['metrics']['gamepad_xbox_like_glyphs'] = g.get('xbox_like')
                if g.get('xbox_like'):
                    rep['warnings'].append(SC.issue('UI_GLYPH_XBOX_ON_GAMEPAD', 'warning', 'ui', None, None, 'Gamepad mode shows %d Xbox-style labels (LT/RT/LB/RB): %s' % (g['xbox_like'], '; '.join(g.get('samples', []))), 'Swap to PlayStation glyphs (L1/R1/L2/R2) when a PlayStation controller is detected.'))
        rep['metrics']['ui_overflows'] = ov
        rep['metrics']['ui_overlaps'] = ol
        rep['metrics']['ui_small_touch'] = sm
        gate.append(dict(name='UI layouts at 390x844 / 844x390 / 1920x1080', status='WARN' if (ov or ol) else 'PASS'))
        if not (ov or ol):
            rep['passed_checks'].append('UI audit: no overflows or overlapping controls at phone portrait, phone landscape, desktop')

    # UI modal & tab walker
    uw = stages.get('ui_walker')
    if uw and not uw.get('skipped'):
        rep['ui_walker'] = uw
        rep['metrics']['ui_modals_discovered'] = uw.get('modals_discovered', 0)
        rep['metrics']['ui_modals_opened'] = uw.get('modals_opened', 0)
        rep['metrics']['ui_tabs_cycled'] = uw.get('tabs_cycled', 0)
        rep['metrics']['ui_vpf_peak'] = uw.get('viewport_frames_peak', 0)
        rep['metrics']['ui_vpf_leak'] = uw.get('viewport_frame_leak', 0)
        rep['metrics']['ui_walker_conn_delta'] = uw.get('connection_delta', 0)
        w_ov = uw.get('modal_overlaps') or []
        w_of = uw.get('modal_overflows') or []
        w_err = uw.get('errors') or []
        for o in w_ov[:8]:
            rep['warnings'].append(SC.issue('UI_MODAL_OVERLAP', 'warning', 'ui', None, None,
                                            'Modal "%s": %s overlaps %s (%d px^2, %s)' % (o.get('modal'), o.get('a'), o.get('b'), o.get('area', 0), o.get('reason', 'overlap')),
                                            'Raise the modal ScreenGui DisplayOrder or hide overlapping HUD strips while the modal is open.'))
        for o in w_of[:8]:
            rep['warnings'].append(SC.issue('UI_MODAL_OVERFLOW', 'warning', 'ui', None, None,
                                            'Modal "%s": %s overflows screen by ~%dpx (rect %s)' % (o.get('modal'), o.get('name'), o.get('px', 0), o.get('rect')),
                                            'Clamp or scale the modal inside ScreenGui.AbsoluteSize below the 36px top bar.'))
        if uw.get('viewport_frame_leak', 0) > 0:
            rep['warnings'].append(SC.issue('UI_VIEWPORTFRAME_LEAK', 'warning', 'ui', None, None,
                                            'ViewportFrame leak after closing modals: %d -> %d (+%d)' % (uw.get('viewport_frames_before', 0), uw.get('viewport_frames_after', 0), uw.get('viewport_frame_leak', 0)),
                                            'Destroy ViewportFrame previews when switching tabs or closing the modal.'))
        if w_err:
            for e in w_err[:4]:
                rep['warnings'].append(SC.issue('UI_WALKER_ERROR', 'warning', 'ui', map_runtime_loc(e.get('file'), e.get('line'), inst_index), e.get('line'),
                                                'UI walker error while cycling modals/tabs: %s' % e.get('msg'), 'Fix the UI click/tab handler error.'))
        w_ok = not (w_ov or w_of or w_err or uw.get('viewport_frame_leak', 0) > 0)
        gate.append(dict(name='UI modal & tab walker (%d modals, %d tabs)' % (uw.get('modals_opened', 0), uw.get('tabs_cycled', 0)), status='PASS' if w_ok else 'WARN'))
        if w_ok:
            rep['passed_checks'].append('UI modal walker: %d/%d modals opened, %d tabs cycled, 0 leaks, 0 errors' % (uw.get('modals_opened', 0), uw.get('modals_discovered', 0), uw.get('tabs_cycled', 0)))

    # ---------------- Phase 4: PlayStation / gamepad focus & navigation audit
    gp = stages.get('gamepad')
    if gp:
        rep['gamepad_audit'] = gp
        gs = gp.get('summary') or {}
        rep['metrics'].update(gamepad_modal_opens=gs.get('modal_opens', 0), gamepad_focus_ok=gs.get('focus_ok', 0),
                              gamepad_circle_close_ok=gs.get('circle_close_ok', 0), gamepad_tabs_cycled=gs.get('tabs_cycled', 0),
                              gamepad_findings=len(gp.get('findings') or []))
        fixes = {
            'GAMEPAD_NO_FOCUS': 'When the modal opens and UserInputService.GamepadEnabled, set GuiService.SelectedObject to a visible Selectable button inside the modal.',
            'GAMEPAD_CIRCLE_STUCK': 'Handle Enum.KeyCode.ButtonB (Circle) while the modal is open: close it and clear GuiService.SelectedObject if it points inside the modal.',
            'GAMEPAD_FOCUS_LOST_ON_TAB': 'After switching tabs, re-select a visible Selectable button if SelectedObject is nil, hidden or outside the modal.',
            'GAMEPAD_UNSELECTABLE_BUTTON': 'Set Selectable = true on interactive buttons inside modals so the controller can reach them.',
        }
        for f in (gp.get('findings') or [])[:16]:
            rep['warnings'].append(SC.issue(f.get('id'), 'warning', 'gamepad', None, None, f.get('message'), fixes.get(f.get('id'), 'Check controller navigation.')))
        for md in gp.get('modes') or []:
            for e in (md.get('errors') or [])[:3]:
                rep['warnings'].append(SC.issue('GAMEPAD_AUDIT_ERROR', 'warning', 'gamepad', map_runtime_loc(e.get('file'), e.get('line'), inst_index), e.get('line'),
                                                'Runtime error during gamepad audit (%s, %s): %s' % (md.get('mode'), e.get('ctx'), e.get('msg')), 'Fix the error triggered by controller input.'))
        g_ok = not (gp.get('findings') or []) and not gs.get('errors')
        gate.append(dict(name='PlayStation/gamepad focus & Circle-close (%d modal opens, 2 input modes)' % gs.get('modal_opens', 0), status='PASS' if g_ok else 'WARN'))
        if g_ok:
            rep['passed_checks'].append('Gamepad audit: %d modal opens across gamepad-only and gamepad+keyboard, %d focused on open, %d closed cleanly with Circle' % (
                gs.get('modal_opens', 0), gs.get('focus_ok', 0), gs.get('circle_close_ok', 0)))
    elif not a.no_gamepad_audit and LUAU and boot is not None:
        gate.append(dict(name='PlayStation/gamepad focus & Circle-close', status='SKIP'))
        if 'stage_error' not in stages:
            rep['notes'].append('gamepad audit produced no result')

    # ---------------- Phase 4: Jest-compatible spec runner
    if project and not a.no_spec_tests:
        try:
            sr = SPECRUN.run(snap, work, rbxlx_snap or place, extra_dirs=[os.path.abspath(d) for d in (a.specs_dir or [])])
        except Exception as e:
            sr = dict(status='ERROR', detail='spec runner crashed: %s' % e, failures=[], files=[])
        rep['spec_tests'] = sr
        rep['metrics']['spec_passed'] = sr.get('passed', 0)
        rep['metrics']['spec_failed'] = sr.get('failed', 0)
        for x in (sr.get('failures') or [])[:20]:
            rep['warnings'].append(SC.issue('SPEC_TEST_FAIL', 'warning', 'tests', x.get('file'), None,
                                            'Spec failed: %s — %s' % (x.get('test'), str(x.get('message')).replace('\n', ' | ')[:240]), 'Fix the failing spec or the code it tests.'))
        if sr.get('status') == 'ERROR':
            rep['warnings'].append(SC.issue('SPEC_RUNNER_ERROR', 'warning', 'tests', None, None, 'Spec runner error: %s' % str(sr.get('detail'))[:240], 'Check work/spec_runner.log.'))
        gate.append(dict(name='Jest-compatible spec tests (%d specs, %d passed / %d failed)' % (sr.get('specs_found', 0), sr.get('passed', 0), sr.get('failed', 0)),
                         status={'PASS': 'PASS', 'FAIL': 'WARN', 'SKIP': 'SKIP'}.get(sr.get('status'), 'WARN')))
        if sr.get('status') == 'PASS':
            rep['passed_checks'].append('Spec tests: %d/%d passed in %d *.spec file(s)' % (sr.get('passed', 0), sr.get('total', 0), sr.get('specs_found', 0)))

    # ---------------- Phase 4: selene + luau-lsp typecheck
    if project and not a.no_typecheck:
        try:
            tc = TYPECHECK.run(project, work)
        except Exception as e:
            tc = dict(status='ERROR', detail='typecheck crashed: %s' % e)
        rep['typecheck'] = tc
        se, lp = tc.get('selene') or {}, tc.get('luau_lsp') or {}
        rep['metrics']['selene_errors'] = se.get('errors_count')
        rep['metrics']['selene_warnings'] = se.get('warnings_count')
        rep['metrics']['luau_lsp_type_errors'] = lp.get('errors_count')
        rep['metrics']['luau_lsp_lints'] = lp.get('lints_count')
        for x in (se.get('errors') or [])[:10] + (se.get('parse_errors') or [])[:5]:
            rep['warnings'].append(SC.issue('SELENE_ERROR', 'warning', 'lint', x.get('file'), x.get('line'), 'selene %s: %s' % (x.get('code'), x.get('message')), 'Fix the selene error.'))
        for x in (lp.get('errors') or [])[:15]:
            rep['warnings'].append(SC.issue('LUAU_LSP_TYPE_ERROR', 'warning', 'lint', x.get('file'), x.get('line'), 'luau-lsp %s: %s' % (x.get('kind'), x.get('message')), 'Fix the type error.'))
        def _st(t):
            if t.get('status') == 'skipped':
                return 'SKIP'
            if t.get('status') != 'ok':
                return 'WARN'
            return 'WARN' if t.get('errors_count') else 'PASS'
        gate.append(dict(name='selene lint (%s)' % ('skipped: tool not installed' if se.get('status') == 'skipped' else '%s errors, %s warnings' % (se.get('errors_count'), se.get('warnings_count'))), status=_st(se)))
        gate.append(dict(name='luau-lsp typecheck (%s)' % ('skipped: tool not installed' if lp.get('status') == 'skipped' else '%s type errors, %s lints' % (lp.get('errors_count'), lp.get('lints_count'))), status=_st(lp)))
        if _st(se) == 'PASS' and _st(lp) == 'PASS':
            rep['passed_checks'].append('Static typecheck: selene 0 errors (%s warnings), luau-lsp 0 type errors (%s lints)' % (se.get('warnings_count'), lp.get('lints_count')))

    # ---------------- Phase 4: Open Cloud real-Roblox-server runner (staging only, never publishes)
    if a.cloud or a.cloud_dry_run:
        script = open(a.cloud_script).read() if a.cloud_script else None
        try:
            cr = CLOUD.run_cloud(a.cloud_universe, a.cloud_place, a.cloud_key_env, dry_run=bool(a.cloud_dry_run or not a.cloud),
                                 allow_staging=bool(a.allow_staging_upload), version=a.cloud_version, script=script,
                                 timeout_s=a.cloud_timeout, out_dir=os.path.join(out, 'cloud'))
        except Exception as e:
            cr = dict(status='ERROR', detail='cloud runner crashed: %s' % e)
        rep['cloud'] = cr
        rep['artifacts']['cloud_result'] = os.path.join(out, 'cloud', 'cloud_result.json')
        st = cr.get('status')
        if st in ('REFUSED', 'ERROR', 'FAIL', 'TIMEOUT'):
            rep['warnings'].append(SC.issue('CLOUD_' + str(st), 'warning', 'cloud', None, None, 'Open Cloud run: %s' % (cr.get('detail') or cr.get('error') or st),
                                            'Use a separate blank staging place and confirm with --allow-staging-upload.'))
        if st == 'DRY_RUN_NO_KEY':
            rep['infos'].append(SC.issue('CLOUD_KEY_MISSING', 'info', 'cloud', None, None, cr.get('detail', ''), ''))
        gate.append(dict(name='Open Cloud Luau Execution (%s)' % st, status={'PASS': 'PASS', 'DRY_RUN_OK': 'PASS'}.get(st, 'WARN' if st != 'DRY_RUN_NO_KEY' else 'SKIP')))

    # squad
    sq = stages.get('squad')
    if sq:
        pls = sq.get('players', [])
        rep['squad'] = dict(players=pls, metrics=sq.get('metrics'), events=sq.get('events', [])[:60])
        tele = sum(p.get('teleports', 0) for p in pls)
        stuck = [p['name'] for p in pls if p.get('stuck_at_spawn')]
        falls = sum(p.get('falls', 0) for p in pls)
        rep['metrics'].update(squad_teleports=tele, squad_stuck_spawns=len(stuck), squad_falls=falls,
                              squad_max_wedge_s=max([p.get('max_wedge_s', 0) for p in pls] or [0]),
                              squad_prompts=sum(p.get('prompts', 0) for p in pls), squad_seats=sum(p.get('seats', 0) for p in pls),
                              squad_pile_max=(sq.get('metrics') or {}).get('pile_max'))
        if stuck:
            rep['warnings'].append(SC.issue('SQUAD_STUCK_SPAWN', 'warning', 'squad', None, None, 'Squad players never moved from spawn: %s' % ', '.join(stuck), 'Check spawn placement / movement locks.'))
        if falls:
            rep['warnings'].append(SC.issue('SQUAD_FALL', 'warning', 'squad', None, None, 'Squad players fell out of the world %d time(s)' % falls, 'Check map edges and kill planes.'))
        if (sq.get('metrics') or {}).get('pile_max', 0) >= 12:
            rep['warnings'].append(SC.issue('LOOSE_PILEUP', 'warning', 'squad', None, None, 'Loose-object pileup: up to %d loose parts within 8 studs at %s' % (sq['metrics']['pile_max'], sq['metrics'].get('pile_at')), 'Spread drops or cap piles.'))
        gate.append(dict(name='AI squad play-test (Kai, Rook, Sage, Wren)', status='WARN' if (stuck or falls) else 'PASS'))
        if os.path.exists(replay_path):
            rep['artifacts']['replay_json'] = replay_path
            rep['artifacts']['replay_viewer'] = os.path.join(HERE, 'replay-viewer.html') + '?replay=file://' + replay_path
            try:
                rr = render_replay.render(replay_path, out)
                if rr.get('clips'):
                    rep['artifacts']['clips'] = rr['clips']
                if rr.get('still'):
                    rep['artifacts']['best_still'] = rr['still']
            except Exception as e:
                rep['notes'].append('replay render failed: %s' % e)

    # leak
    lk = stages.get('leak')
    if lk:
        rep['leak'] = lk
        for l in lk.get('leaks', []):
            rep['warnings'].append(SC.issue('LEAK_GROWTH', 'warning', 'leak', None, None, '%s grew from %s to %s (+%s) across rounds' % (l['metric'], l['before'], l['after'], l['delta']), 'Clean up instances/connections at round end.'))
        for g in lk.get('grown_workspace_children', []) or []:
            rep['infos'].append(SC.issue('LEAK_WORKSPACE_CHILD', 'info', 'leak', 'Workspace/' + g['name'], None, 'Workspace.%s grew from %d to %d descendants across rounds' % (g['name'], g['before'], g['after']), 'Check round cleanup.'))
        gate.append(dict(name='Multi-round leak/cleanup watch', status='WARN' if lk.get('leaks') else 'PASS'))
        if not lk.get('leaks'):
            rep['passed_checks'].append('Leak watch: no growth in instances/parts/connections across %d windows' % lk.get('rounds', 0))

    # chaos
    ch = stages.get('chaos')
    if ch:
        rep['chaos_result'] = ch
        seen = set()
        for e in ch.get('errors', []):
            k = re.sub(r'\d+', '#', e['msg'])
            if k in seen:
                continue
            seen.add(k)
            rep['warnings'].append(SC.issue('CHAOS_ERROR', 'warning', 'chaos', e.get('file'), e.get('line'), 'Chaos pass (lag/duplicates/disconnect) error: %s' % e['msg'], 'Make handlers idempotent and clean up on PlayerRemoving.'))
        gate.append(dict(name='Chaos & lag pass', status='WARN' if ch.get('errors') else 'PASS'))
        if not ch.get('errors'):
            rep['passed_checks'].append('Chaos pass: delayed remotes, duplicate calls and mid-game disconnect caused no errors')

    for k in ('stage_error',):
        if k in stages:
            rep['warnings'].append(SC.issue('HARNESS_STAGE_ERROR', 'warning', 'harness', None, None, 'Harness stage %s failed: %s' % (stages[k].get('stage'), stages[k].get('err', '')[:300]), 'Harness limitation; check log.'))

    # telemetry import
    if a.telemetry:
        try:
            tel = json.load(open(a.telemetry))
            rep['telemetry'] = {k: tel.get(k) for k in ('side', 'durationSec', 'fps', 'memoryMB', 'serviceErrors', 'warnings')}
            for e in tel.get('errors', [])[:30]:
                msg = e.get('msg', '')
                m = re.search(r'([\w\.]+):(\d+)', (e.get('stack') or '') + ' ' + msg)
                rep['warnings'].append(SC.issue('STUDIO_TELEMETRY_ERROR', 'warning', 'runtime', m.group(1) if m else None, int(m.group(2)) if m else None, 'Studio/staging telemetry error: %s' % msg[:240], 'Fix the error seen in the real playtest.'))
            for s in tel.get('stuckPlayers', []) or []:
                rep['warnings'].append(SC.issue('STUDIO_STUCK_PLAYER', 'warning', 'maps', None, None, 'Telemetry: %s stuck for %ss at %s' % (s.get('player'), s.get('seconds'), s.get('pos')), 'Check geometry there.'))
        except Exception as e:
            rep['notes'].append('telemetry not read: %s' % e)

    # datastore save/load & outage test (ran in parallel with the main harness)
    if ds_proc is not None:
        try:
            ds_log = ds_proc.communicate(timeout=60)[0] or ''
        except subprocess.TimeoutExpired:
            ds_proc.kill()
            ds_log = ds_proc.communicate()[0] or ''
            rep['notes'].append('DataStore test timed out')
        open(os.path.join(work, 'datastore_test.log'), 'w').write(ds_log)
        rep['artifacts']['datastore_log'] = os.path.join(work, 'datastore_test.log')
        ds = None
        for line in ds_log.splitlines():
            if line.startswith('QAJSON|'):
                try:
                    dd = json.loads(line[7:])
                    if dd.get('kind') == 'datastore':
                        # Prefer a finished SKIP/PASS/WARN/FAIL over a later timeout ERROR.
                        if ds is None or dd.get('status') != 'ERROR' or ds.get('status') == 'ERROR':
                            if not (ds and ds.get('status') in ('SKIP', 'PASS', 'WARN', 'FAIL') and dd.get('status') == 'ERROR'):
                                ds = dd
                except Exception:
                    pass
        rep['metrics']['datastore_test_s'] = round(time.time() - ds_t0, 2)
        if ds is None:
            rep['warnings'].append(SC.issue('DATASTORE_TEST_ERROR', 'warning', 'datastore', None, None, 'DataStore test did not produce a result (see work/datastore_test.log)', 'Harness limitation; check the log.'))
            gate.append(dict(name='DataStore save/load & outage test', status='SKIP'))
        else:
            rep['datastore'] = ds
            dsfile = None
            for v in scripts.values():
                if os.path.basename(v['file']).startswith(str(ds.get('data_module') or 'DataService')):
                    dsfile = v['file']
                    break
            for x in ds.get('findings', []):
                {'blocker': rep['blockers'], 'warning': rep['warnings']}.get(x.get('severity'), rep['infos']).append(
                    SC.issue(x['id'], x.get('severity', 'warning'), 'datastore', dsfile, None, x['message'], x.get('fix', '')))
            st = ds.get('status')
            gate.append(dict(name='DataStore save/load & outage test', status={'PASS': 'PASS', 'WARN': 'WARN', 'FAIL': 'FAIL'}.get(st, 'SKIP')))
            if st == 'PASS':
                rep['passed_checks'].append('DataStore: %d scenarios pass (new player, save + rejoin, legacy/partial, corrupted x3, outage on load without wipe, recovery, outage on save)' % len(ds.get('scenarios', [])))
            if st == 'SKIP':
                rep['infos'].append(SC.issue('DATASTORE_TEST_SKIPPED', 'info', 'datastore', None, None, 'DataStore test skipped: ' + '; '.join(x.get('detail', '') for x in ds.get('scenarios', [])), ''))
            if st == 'ERROR':
                rep['warnings'].append(SC.issue('DATASTORE_TEST_ERROR', 'warning', 'datastore', None, None, 'DataStore test error: %s' % '; '.join(ds.get('errors', []))[:300], 'Harness limitation; check the log.'))


    # ---------------- Phase 5: anti-cheat & RemoteEvent exploit fuzzer
    ef = stages.get('exploit_fuzz')
    if ef:
        rep['exploit_fuzz'] = ef
        rep['metrics'].update(exploit_remotes=ef.get('remote_count'), exploit_remotes_with_listeners=ef.get('listeners'), exploit_calls=ef.get('calls'))
        for e in ef.get('server_crashes', []):
            rep['blockers'].append(SC.issue('EXPLOIT_SERVER_CRASH', 'blocker', 'security', map_runtime_loc(e.get('file'), e.get('line'), inst_index), e.get('line'),
                                            'Exploit fuzz: payload "%s" from non-admin ExploitTester on %s caused an uncaught server error: %s' % (e.get('payload'), e.get('remote'), e.get('msg')),
                                            'Validate argument types/ranges (typeof checks, finite-number checks) at the top of the server handler inside pcall.'))
        for e in ef.get('admin_bypass', []):
            rep['blockers'].append(SC.issue('EXPLOIT_ADMIN_BYPASS', 'blocker', 'security', None, None,
                                            'Exploit fuzz: %s (remote %s, payload %s)%s' % (e.get('kind'), e.get('remote'), e.get('payload'), (': ' + e['sample']) if e.get('sample') else ''),
                                            'Check the sender UserId against the admin list on the server before doing anything or replying.'))
        seen_g = set()
        for e in ef.get('currency_gains', []):
            k = (e.get('remote'), e.get('key'))
            if k in seen_g:
                continue
            seen_g.add(k)
            rep['warnings'].append(SC.issue('EXPLOIT_CURRENCY_GAIN', 'warning', 'security', None, None,
                                            'Exploit fuzz: attacker %s rose %s -> %s right after forged calls to %s (payload %s). Could be a legit timed reward; verify.' % (
                                                e.get('key'), e.get('before'), e.get('after'), e.get('remote'), e.get('payload')),
                                            'Make sure currency is only granted by server-side gameplay, never from client remote arguments.'))
        nf = len(ef.get('server_crashes', [])) + len(ef.get('admin_bypass', []))
        gate.append(dict(name='Anti-cheat exploit fuzz (%s remotes, %s hostile calls)' % (ef.get('remote_count'), ef.get('calls')),
                         status='FAIL' if nf else ('WARN' if ef.get('currency_gains') else 'PASS')))
        if not nf and not ef.get('currency_gains'):
            rep['passed_checks'].append('Exploit fuzz: %s hostile calls from non-admin ExploitTester on %s remotes (%s with server listeners): no server crashes, no admin bypass, no currency gain' % (
                ef.get('calls'), ef.get('remote_count'), ef.get('listeners')))
    elif not a.no_exploit_fuzz and LUAU and boot is not None:
        gate.append(dict(name='Anti-cheat exploit fuzz', status='SKIP'))

    # ---------------- Phase 5: multi-player race-condition tester
    rc = stages.get('race')
    if rc:
        rep['race_test'] = rc
        for e in rc.get('errors', []):
            rep['warnings'].append(SC.issue('RACE_ERROR', 'warning', 'race', map_runtime_loc(e.get('file'), e.get('line'), inst_index), e.get('line'),
                                            'Race test (%s): uncaught error (%s): %s' % (e.get('scenario'), e.get('ctx'), e.get('msg')),
                                            'Make concurrent handlers idempotent and guard shared state.'))
        for e in rc.get('duplications', []):
            rep['blockers'].append(SC.issue('RACE_DUPLICATION', 'blocker', 'race', None, None,
                                            'Race test (%s): %s for %s = %s' % (e.get('scenario'), e.get('kind'), e.get('player'), e.get('value')),
                                            'Use server-side locks / debounce per item and re-check balances inside the same step.'))
        for e in rc.get('stuck', []):
            rep['warnings'].append(SC.issue('RACE_STUCK_STATE', 'warning', 'race', None, None,
                                            'Race test (%s): %s%s' % (e.get('scenario'), e.get('kind'), (' (' + e['player'] + ')') if e.get('player') else ''),
                                            'Clean up on PlayerRemoving and make sure joins during churn still spawn.'))
        bad = rc.get('errors') or rc.get('duplications') or rc.get('stuck')
        sc1 = next((x for x in rc.get('scenarios', []) if x.get('name') == 'same_tick_prompt'), {})
        sc2 = next((x for x in rc.get('scenarios', []) if x.get('name') == 'same_tick_purchase'), {})
        rep['metrics'].update(race_prompts_found=rc.get('prompts_found'), race_prompt_triggers=sc1.get('triggers'), race_purchase_attempts=sc2.get('attempts'))
        gate.append(dict(name='Multi-player race test (4 racers: prompts, purchases, disconnect+join)', status='FAIL' if rc.get('duplications') else ('WARN' if bad else 'PASS')))
        if not bad:
            rep['passed_checks'].append('Race test: 4 simultaneous players, %s same-tick prompt triggers, %s same-tick purchase calls, disconnect+join on one tick: 0 errors, 0 duplication, no stuck state' % (
                sc1.get('triggers'), sc2.get('attempts')))
    elif not a.no_race_test and LUAU and boot is not None:
        gate.append(dict(name='Multi-player race test', status='SKIP'))

    # ---------------- Phase 5: long-session soak test
    so = stages.get('soak')
    if so:
        rep['soak_test'] = so
        for l in so.get('leaks', []):
            tw = so.get('trend_windows') or {}
            rep['warnings'].append(SC.issue(l.get('id'), 'warning', 'performance', None, None,
                                            'Soak test: %s grows ~%+g per round (slope %+g/round); mean %s over middle rounds %s -> mean %s over last rounds %s%s' % (
                                                l.get('metric'), l.get('trend_per_round', l.get('slope_per_round')), l.get('slope_per_round'),
                                                l.get('middle_mean'), '-'.join(str(x) for x in tw.get('middle', [])), l.get('last_mean'), '-'.join(str(x) for x in tw.get('last', [])),
                                                ('; ' + l['note']) if l.get('note') else ''),
                                            'Look for instances/connections created every round and never destroyed/disconnected.'))
        for e in so.get('errors', [])[:5]:
            rep['warnings'].append(SC.issue('SOAK_ERROR', 'warning', 'performance', map_runtime_loc(e.get('file'), e.get('line'), inst_index), e.get('line'),
                                            'Soak test runtime error (%s): %s' % (e.get('ctx'), e.get('msg')), 'Fix the error that appears during long sessions.'))
        for k, v in (so.get('slopes') or {}).items():
            if not k.endswith('_delta'):
                rep['metrics']['soak_slope_' + k] = v
        rep['metrics']['soak_rounds'] = so.get('rounds')
        gate.append(dict(name='Long-session soak test (%s rounds)' % so.get('rounds'), status='WARN' if (so.get('leaks') or so.get('errors')) else 'PASS'))
        if not so.get('leaks'):
            sl = so.get('slopes') or {}
            rep['passed_checks'].append('Soak test: %s accelerated rounds, no leak trend (per-round slope: instances %s, PlayerGui %s, connections %s, Lua KB %s)' % (
                so.get('rounds'), sl.get('workspace_instances'), sl.get('playergui_descendants'), sl.get('connections'), sl.get('lua_kb')))

    # ---------------- Phase 5: 2D HUD visual regression diff vs baseline
    if a.baseline and not a.no_hud_diff:
        try:
            hd = HUDDIFF.run(out, a.baseline, a.hud_diff_threshold)
        except Exception as e:
            hd = dict(status='ERROR', detail='hud diff failed: %s' % e, viewports={}, shifted=[])
        rep['hud_diff'] = hd
        for vp, v in (hd.get('viewports') or {}).items():
            if v.get('diff_png'):
                rep['artifacts']['hud_diff_' + vp] = v['diff_png']
            if 'pct_changed' in v:
                rep['metrics']['hud_diff_pct_' + vp] = v['pct_changed']
        if hd.get('overview_png'):
            rep['artifacts']['hud_diff_overview'] = hd['overview_png']
        for vp in hd.get('shifted', []):
            v = hd['viewports'][vp]
            rep['warnings'].append(SC.issue('HUD_VISUAL_SHIFT', 'warning', 'ui', None, None,
                                            'HUD %s changed %.2f%% of pixels vs baseline (threshold %.1f%%); see %s' % (vp, v['pct_changed'], a.hud_diff_threshold, v.get('diff_png')),
                                            'Check the diff PNG: confirm the change is intended.'))
        if hd.get('status') in ('OK', 'SHIFT'):
            gate.append(dict(name='HUD visual diff vs baseline (%s)' % ', '.join('%s %.2f%%' % (vp, v.get('pct_changed', 0)) for vp, v in hd['viewports'].items()),
                             status='WARN' if hd.get('shifted') else 'PASS'))
            if not hd.get('shifted'):
                rep['passed_checks'].append('HUD visual diff vs baseline: ' + ', '.join('%s %.2f%%' % (vp, v.get('pct_changed', 0)) for vp, v in hd['viewports'].items()) + ' pixels changed')

    # ---------------- Phase 5: coverage & blind-spot map
    if not a.no_coverage and project and cov_dump is not None:
        try:
            cv = COVMAP.build(snap, cov_dump, out)
        except Exception as e:
            cv = dict(error='coverage map failed: %s' % e)
        rep['coverage'] = cv
        if 'path' in cv:
            rep['artifacts']['coverage_report'] = cv['path']
        if cv.get('script_coverage_pct') is not None:
            rep['metrics']['coverage_script_pct'] = cv['script_coverage_pct']
            rep['metrics']['coverage_function_pct'] = cv.get('function_coverage_pct')
            rep['infos'].append(SC.issue('COVERAGE_SUMMARY', 'info', 'coverage', None, None,
                                         'Coverage: %s/%s src scripts executed (%.1f%%), %s/%s named functions invoked via handlers/exports (%s%%); %d blind-spot script(s)' % (
                                             cv['scripts_executed'], cv['src_scripts'], cv['script_coverage_pct'], cv['functions_invoked'], cv['functions_defined'],
                                             cv.get('function_coverage_pct'), len(cv.get('blind_spots') or [])),
                                         'See coverage_report.json and the Coverage & Blind Spots section.'))

    # safety verification
    fp_after = tree_fingerprint(project) if project else None
    pg_md5_after = md5(playground_html)
    rep['safety'] = dict(project_unchanged=(fp_before == fp_after), luau_playground_md5=pg_md5_after,
                         luau_playground_unchanged=(pg_md5_before == pg_md5_after) if pg_md5_before else True, published=False)
    rep['runtime_s'] = round(time.time() - t_start, 2)
    rep['artifacts'].update(report_md=os.path.join(out, 'REPORT.md'), gate=os.path.join(out, 'prepublish_gate.txt'))
    RP.write_all(rep, out, a.baseline)
    try:
        gname = None
        if rbxlx:
            gname = os.path.splitext(os.path.basename(rbxlx))[0]
        elif project:
            gname = os.path.basename(project)
        wp, winfo = changelog.generate(rep, scripts, out, a.baseline, gname)
        rep['artifacts']['whats_new'] = wp
        rp_md = os.path.join(out, 'REPORT.md')
        if os.path.exists(rp_md):
            txt = open(rp_md).read()
            if 'whats_new:' not in txt:
                open(rp_md, 'w').write(txt.rstrip('\n') + '\n- whats_new: ' + chr(96) + '%s' % wp + chr(96) + '\n')
        rep['whats_new'] = dict(rep.get('whats_new') or {}, **winfo)
        json.dump(rep, open(os.path.join(out, 'qa_report.json'), 'w'), indent=2, default=str)
    except Exception as e:
        rep['notes'].append('changelog generation failed: %s' % e)
        json.dump(rep, open(os.path.join(out, 'qa_report.json'), 'w'), indent=2, default=str)
    progress('wrote report')
    print('%s  blockers=%d warnings=%d  %.1fs  -> %s' % (rep['verdict'], len(rep['blockers']), len(rep['warnings']), rep['runtime_s'], os.path.join(out, 'qa_report.json')))
    return 1 if rep['verdict'] == 'FAIL' else 0


if __name__ == '__main__':
    sys.exit(main())
