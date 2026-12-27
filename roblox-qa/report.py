#!/usr/bin/env python3
"""Machine-readable handoff (qa_report.json), REPORT.md, prepublish_gate.txt, studio_checklist.md, baseline diff."""
import json, os, re, datetime

SEV_ORDER = {'blocker': 0, 'warning': 1, 'info': 2}


def normalize_msg(msg):
    s = str(msg or '')
    s = re.sub(r'\bt\s*=\s*\d+(?:\.\d+)?s?\b', 't=<T>', s)
    s = re.sub(r'\b\d+\s+occurrence\(s\)', '<N> occurrence(s)', s)
    s = re.sub(r'\b\d+\s+time\(s\)', '<N> time(s)', s)
    s = re.sub(r'Players\.[^.\s:/]+\.', 'Players.<player>.', s)
    return s.strip()


def _extract_occurrences(msg):
    m = re.search(r'\b(\d+)\s+occurrence\(s\)', str(msg or ''))
    return int(m.group(1)) if m else None


def key_of(i):
    return '%s|%s|%s|%s' % (
        i.get('id'),
        os.path.basename(str(i.get('file') or '')),
        i.get('line') or '',
        normalize_msg(i.get('message'))[:120],
    )


def dedupe(issues):
    seen, out = set(), []
    for i in issues:
        k = key_of(i)
        if k not in seen:
            seen.add(k)
            out.append(i)
    return out


def diff_baseline(report, baseline_path):
    if not baseline_path:
        return None
    try:
        base = json.load(open(baseline_path))
    except Exception as e:
        return {'error': 'could not read baseline: %s' % e}
    cur = {key_of(i): i for i in report['blockers'] + report['warnings']}
    old = {key_of(i): i for i in base.get('blockers', []) + base.get('warnings', [])}
    new = [cur[k] for k in cur if k not in old]
    fixed = [old[k] for k in old if k not in cur]
    still = [cur[k] for k in cur if k in old]
    count_deltas = []
    for k in cur:
        if k in old:
            c_n = _extract_occurrences(cur[k].get('message'))
            o_n = _extract_occurrences(old[k].get('message'))
            if c_n is not None and o_n is not None and c_n != o_n:
                count_deltas.append(dict(id=cur[k].get('id'), file=cur[k].get('file'), line=cur[k].get('line'), baseline=o_n, current=c_n, delta=c_n - o_n))
    deltas = {}
    bm = base.get('metrics', {})
    for k, v in report.get('metrics', {}).items():
        if isinstance(v, (int, float)) and isinstance(bm.get(k), (int, float)):
            deltas[k] = {'baseline': bm[k], 'current': v, 'delta': round(v - bm[k], 3)}
    return dict(baseline=os.path.abspath(baseline_path), baseline_verdict=base.get('verdict'), baseline_build_md5=base.get('build_md5'),
                new_issues=new, fixed_issues=fixed, unchanged_issues=len(still), count_deltas=count_deltas, metric_deltas=deltas,
                same_build=(base.get('build_md5') == report.get('build_md5')))


def verdict_of(report):
    if report['blockers']:
        return 'FAIL'
    if report['warnings']:
        return 'PASS_WITH_WARNINGS'
    return 'PASS'


def checklist(report):
    """5 tailored bullets: only things that need human eyes."""
    items = []
    areas = {}
    for i in report['blockers'] + report['warnings'] + report.get('infos', []):
        areas.setdefault(i.get('area'), []).append(i)
    m = report.get('metrics', {})
    if 'ui' in areas or m.get('ui_overflows') or m.get('ui_overlaps'):
        items.append('Phone + PlayStation UI: open every new menu/HUD on a phone (portrait 390x844 and landscape 844x390) and with a PlayStation controller; confirm nothing is cut off, buttons are tappable, glyphs show PlayStation shapes, and every panel closes with Circle/B.')
    if 'admin' in areas or m.get('admin_checked'):
        items.append('Admin panel: as the owner, open the admin panel in Studio and click through each tab (including LOGS/DEBUG); join as a second non-admin test player and confirm the panel never appears and admin remotes are ignored.')
    if any(a in areas for a in ('performance', 'physics', 'audio')):
        items.append('Phone performance & physics: on a real phone, play 2-3 minutes and watch for frame drops, falling/drifting unanchored scenery, particle spam, and sounds that are too loud or play everywhere.')
    if any(a in areas for a in ('squad', 'maps', 'runtime', 'chaos', 'leak')):
        items.append('Gameplay feel: play a full round on each map (and ride any vehicle/seat), checking spawns, water/edges, bots getting stuck, and that leaving mid-round cleans up.')
    if any(a in areas for a in ('assets',)) or m.get('badge_ids'):
        items.append('Cloud services: in a published/staging server check that badges award, DataStores save/load across rejoin, and purchase prompts show the right products (Studio API access must be enabled).')
    if 'freshness' in areas:
        items.append('Build freshness: confirm the .rbxlx you publish was rebuilt from the latest src/ (the QA run found differences).')
    defaults = [
        'Visuals: walk the lobby and arena and look for missing models, floating parts or broken previews.',
        'Audio: confirm music/SFX volumes and that nothing loops or overlaps badly.',
        'Controller: play with the PlayStation controller for a minute and check prompts and camera feel.',
        'Rejoin: leave and rejoin to confirm saved data and settings persist.',
        'Multiplayer: with 2 players, check team assignment and that one player leaving does not break the round.',
    ]
    for d in defaults:
        if len(items) >= 5:
            break
        if d not in items:
            items.append(d)
    return items[:5]


def write_all(report, out_dir, baseline_path=None):
    report['blockers'] = dedupe(report['blockers'])
    report['warnings'] = dedupe(report['warnings'])
    report['verdict'] = verdict_of(report)
    report['diff_vs_baseline'] = diff_baseline(report, baseline_path)
    report['generated_at'] = datetime.datetime.now().astimezone().isoformat(timespec='seconds')
    os.makedirs(out_dir, exist_ok=True)
    jp = os.path.join(out_dir, 'qa_report.json')
    json.dump(report, open(jp, 'w'), indent=2, default=str)

    L = []
    L.append('# roblox-qa report: %s' % report['verdict'])
    L.append('')
    L.append('- Mode: `%s`%s' % (report.get('mode'), ' + chaos' if report.get('chaos') else ''))
    L.append('- Project: `%s`' % report.get('project'))
    L.append('- Build: `%s` (md5 `%s`)' % (report.get('build'), report.get('build_md5')))
    fr = report.get('freshness') or {}
    L.append('- Freshness: %s%s' % (fr.get('status'), (' (%s/%s scripts identical)' % (fr.get('exact_match'), fr.get('total_rbxlx_scripts'))) if fr.get('exact_match') is not None else ''))
    L.append('- Runtime: %.1f s' % report.get('runtime_s', 0))
    L.append('')
    def sec(title, items):
        L.append('## %s (%d)' % (title, len(items)))
        L.append('')
        for i in items:
            loc = '%s%s' % (i.get('file') or '-', (':%s' % i['line']) if i.get('line') else '')
            L.append('- **[%s] %s** `%s` — %s' % (i.get('severity'), i.get('id'), loc, i.get('message')))
            if i.get('suggested_fix'):
                L.append('  - Fix: %s' % i['suggested_fix'])
        if not items:
            L.append('- none')
        L.append('')
    sec('Blockers', report['blockers'])
    sec('Warnings', report['warnings'])
    L.append('## Passed checks (%d)' % len(report['passed_checks']))
    L.append('')
    for p in report['passed_checks']:
        L.append('- %s' % p)
    L.append('')
    L.append('## Metrics')
    L.append('')
    for k, v in report.get('metrics', {}).items():
        if not isinstance(v, (dict, list)):
            L.append('- %s: %s' % (k, v))
    L.append('')
    d = report.get('diff_vs_baseline')
    if d and 'error' not in d:
        L.append('## Diff vs baseline (`%s`, verdict %s)' % (d['baseline'], d.get('baseline_verdict')))
        L.append('')
        L.append('- New issues: %d' % len(d['new_issues']))
        for i in d['new_issues']:
            L.append('  - [%s] %s `%s:%s` — %s' % (i.get('severity'), i.get('id'), i.get('file'), i.get('line'), i.get('message')))
        L.append('- Fixed issues: %d' % len(d['fixed_issues']))
        for i in d['fixed_issues']:
            L.append('  - [%s] %s `%s:%s` — %s' % (i.get('severity'), i.get('id'), i.get('file'), i.get('line'), i.get('message')))
        L.append('- Unchanged issues: %d' % d['unchanged_issues'])
        for k, v in d['metric_deltas'].items():
            if v['delta']:
                L.append('- metric %s: %s -> %s (%+g)' % (k, v['baseline'], v['current'], v['delta']))
        L.append('')
    if report.get('infos'):
        sec('Info', report['infos'])
    L.append('## Artifacts')
    L.append('')
    for k, v in (report.get('artifacts') or {}).items():
        L.append('- %s: `%s`' % (k, v))
    open(os.path.join(out_dir, 'REPORT.md'), 'w').write('\n'.join(L) + '\n')

    G = ['PRE-PUBLISH GATE: %s' % ('GO' if report['verdict'] == 'PASS' else ('GO WITH WARNINGS' if report['verdict'] == 'PASS_WITH_WARNINGS' else 'NO-GO')),
         'build md5: %s   mode: %s   runtime: %.1fs' % (report.get('build_md5'), report.get('mode'), report.get('runtime_s', 0)), '']
    checks = report.get('gate_checks', [])
    for c in checks:
        G.append('[%s] %s' % (c['status'], c['name']))
    G.append('')
    G.append('Blockers: %d   Warnings: %d' % (len(report['blockers']), len(report['warnings'])))
    for i in report['blockers']:
        G.append('  BLOCKER %s %s:%s %s' % (i['id'], i.get('file'), i.get('line') or '', i['message'][:150]))
    if d and 'error' not in d:
        G.append('vs baseline: %d new, %d fixed' % (len(d['new_issues']), len(d['fixed_issues'])))
    G.append('')
    G.append('This tool never publishes. A GO is a QA result, not permission to publish.')
    open(os.path.join(out_dir, 'prepublish_gate.txt'), 'w').write('\n'.join(G) + '\n')

    cl = checklist(report)
    C = ['# 5-minute Studio / device playtest checklist', '', 'Tailored to this build (%s, verdict %s).' % (os.path.basename(str(report.get('build'))), report['verdict']), '']
    for n, b in enumerate(cl, 1):
        C.append('%d. %s' % (n, b))
    open(os.path.join(out_dir, 'studio_checklist.md'), 'w').write('\n'.join(C) + '\n')
    report['artifacts']['studio_checklist'] = os.path.join(out_dir, 'studio_checklist.md')

    # Phase 2 sections: monetization + datastore details appended to REPORT.md
    X = []
    mo = report.get('monetization')
    if mo:
        X.append('## Shop & monetization')
        X.append('')
        X.append('- Game passes found: %d, developer products found: %d, priced shop items: %d' % (len(mo.get('game_passes', [])), len(mo.get('developer_products', [])), mo.get('shop_items', 0)))
        for pr in mo.get('process_receipt', []):
            X.append('- ProcessReceipt set in `%s:%s`' % (pr.get('file'), pr.get('line')))
        mf = [i for i in report['blockers'] + report['warnings'] + report.get('infos', []) if i.get('area') == 'monetization']
        X.append('- Findings: %d' % len(mf))
        X.append('')
    ds = report.get('datastore')
    if ds:
        X.append('## DataStore save/load & outage test (%s)' % ds.get('status'))
        X.append('')
        for sc in ds.get('scenarios', []):
            X.append('- [%s] %s: %s' % (sc.get('status'), sc.get('name'), sc.get('detail')))
        X.append('')
    uw = report.get('ui_walker')
    arts = report.get('artifacts') or {}
    if uw or arts.get('hud_overview'):
        X.append('## HUD layout & modal walker')
        X.append('')
        if arts.get('hud_overview'):
            X.append('- HUD overview PNG: `%s`' % arts.get('hud_overview'))
            for k in ('hud_844x390', 'hud_390x844', 'hud_1920x1080'):
                if arts.get(k):
                    X.append('- %s: `%s`' % (k, arts[k]))
        if uw and not uw.get('skipped'):
            X.append('- Modals discovered: %s, opened: %s, tabs cycled: %s' % (uw.get('modals_discovered', 0), uw.get('modals_opened', 0), uw.get('tabs_cycled', 0)))
            X.append('- ViewportFrames: before=%s, peak=%s, after=%s (leak=%s)' % (
                uw.get('viewport_frames_before', 0), uw.get('viewport_frames_peak', 0), uw.get('viewport_frames_after', 0), uw.get('viewport_frame_leak', 0)))
            X.append('- Connections: before=%s, after=%s (delta=%+d)' % (
                uw.get('connections_before', 0), uw.get('connections_after', 0), int(uw.get('connection_delta', 0))))
            X.append('- Modal overlaps: %d, modal cutoffs: %d, walker errors: %d' % (
                len(uw.get('modal_overlaps') or []), len(uw.get('modal_overflows') or []), len(uw.get('errors') or [])))
        X.append('')
    # Phase 4 sections: gamepad audit, spec tests, typecheck, Open Cloud
    gp = report.get('gamepad_audit')
    if gp:
        gs = gp.get('summary') or {}
        X.append('## PlayStation / gamepad focus & navigation audit')
        X.append('')
        X.append('- Modal opens: %s, focused on open: %s, closed cleanly with Circle (ButtonB): %s, tabs cycled: %s, findings: %d' % (
            gs.get('modal_opens', 0), gs.get('focus_ok', 0), gs.get('circle_close_ok', 0), gs.get('tabs_cycled', 0), len(gp.get('findings') or [])))
        X.append('')
        X.append('| Mode | Modal | Opened via | Focus on open (SelectedObject) | Tabs | Circle closes | Selected after Circle |')
        X.append('|---|---|---|---|---|---|---|')
        for md in gp.get('modes') or []:
            for m in md.get('modals') or []:
                if not m.get('opened'):
                    continue
                X.append('| %s | %s | %s | %s (%s) | %s | %s | %s |' % (
                    md.get('mode'), m.get('trigger'), m.get('open_via'), 'yes' if m.get('focus_on_open') else 'NO', m.get('focus_on_open_detail'),
                    m.get('tabs_cycled', 0), 'yes' if (m.get('circle_closed') and not m.get('stale_focus_after_circle')) else 'NO', m.get('selected_after_circle')))
        X.append('')
        for f in gp.get('findings') or []:
            X.append('- **%s**: %s' % (f.get('id'), f.get('message')))
        if gp.get('findings'):
            X.append('')
    sr = report.get('spec_tests')
    if sr:
        X.append('## Jest-compatible spec tests (%s)' % sr.get('status'))
        X.append('')
        if sr.get('status') == 'SKIP':
            X.append('- %s' % sr.get('detail', 'skipped'))
        else:
            X.append('- Spec files: %d, passed: %s, failed: %s, total: %s, duration: %s ms' % (
                sr.get('specs_found', 0), sr.get('passed', 0), sr.get('failed', 0), sr.get('total', 0), sr.get('duration_ms', 0)))
            for f in sr.get('files') or []:
                X.append('- `%s`: %s passed, %s failed (%s ms)' % (f.get('file'), f.get('passed', 0), f.get('failed', 0), f.get('duration_ms', 0)))
            for x in sr.get('failures') or []:
                X.append('  - FAIL `%s` — %s: %s' % (x.get('file'), x.get('test'), str(x.get('message')).replace('\n', ' | ')[:300]))
            if sr.get('detail'):
                X.append('- %s' % sr.get('detail'))
        X.append('')
    tc = report.get('typecheck')
    if tc:
        X.append('## Static typecheck: selene + luau-lsp (%s)' % tc.get('status'))
        X.append('')
        for key, label in (('selene', 'selene'), ('luau_lsp', 'luau-lsp')):
            t = tc.get(key) or {}
            if t.get('status') == 'skipped':
                X.append('- %s: skipped: tool not installed' % label)
            elif t.get('status') != 'ok':
                X.append('- %s: %s (%s)' % (label, t.get('status'), t.get('detail', '')))
            elif key == 'selene':
                X.append('- selene (`%s`): %s errors, %s warnings in %ss%s' % (t.get('path'), t.get('errors_count'), t.get('warnings_count'), t.get('seconds'),
                         ('; warnings by code: ' + ', '.join('%s %s' % (k, v) for k, v in (t.get('warnings_by_code') or {}).items())) if t.get('warnings_by_code') else ''))
            else:
                X.append('- luau-lsp (`%s`): %s type errors, %s lints in %ss%s' % (t.get('path'), t.get('errors_count'), t.get('lints_count'), t.get('seconds'),
                         ('; lints by kind: ' + ', '.join('%s %s' % (k, v) for k, v in (t.get('lints_by_kind') or {}).items())) if t.get('lints_by_kind') else ''))
            for x in (t.get('errors') or [])[:10]:
                X.append('  - `%s:%s` %s' % (x.get('file'), x.get('line'), x.get('message')))
        X.append('')
    cr = report.get('cloud')
    if cr:
        X.append('## Open Cloud real-Roblox-server run (%s)' % cr.get('status'))
        X.append('')
        X.append('- Mode: %s, universe: %s, place: %s, network calls: %s, published: %s' % (cr.get('mode'), cr.get('universe'), cr.get('place'), cr.get('network_calls'), cr.get('published')))
        if cr.get('detail'):
            X.append('- %s' % cr.get('detail'))
        if cr.get('request'):
            X.append('- Request: %s `%s` (script %s bytes, timeout %s)' % (cr['request'].get('method'), cr['request'].get('url'), cr['request'].get('script_bytes'), cr['request'].get('timeout')))
        if cr.get('state'):
            X.append('- Task state: %s' % cr.get('state'))
        if cr.get('error'):
            X.append('- Task error: %s' % cr.get('error'))
        for l in (cr.get('logs') or [])[:20]:
            X.append('  - log: %s' % str(l)[:200])
        for rv in (cr.get('return_values') or [])[:3]:
            X.append('- return: `%s`' % json.dumps(rv, default=str)[:400])
        if cr.get('script_path'):
            X.append('- Task script: `%s`' % cr.get('script_path'))
        X.append('')
    # Phase 5 sections
    ef = report.get('exploit_fuzz')
    if ef:
        X.append('## Anti-cheat & RemoteEvent exploit fuzzer')
        X.append('')
        at = ef.get('attacker') or {}
        X.append('- Attacker: %s (UserId %s, non-admin), remotes found: %s (%s with server listeners), hostile calls: %s (%s payload kinds per remote + 30-call burst)' % (
            at.get('name'), at.get('userId'), ef.get('remote_count'), ef.get('listeners'), ef.get('calls'), ef.get('payloads_per_remote')))
        X.append('- EXPLOIT_SERVER_CRASH: %d, EXPLOIT_ADMIN_BYPASS: %d, EXPLOIT_CURRENCY_GAIN: %d' % (
            len(ef.get('server_crashes') or []), len(ef.get('admin_bypass') or []), len(ef.get('currency_gains') or [])))
        X.append('')
        X.append('| Remote | Class | Server listener | Calls | Errors |')
        X.append('|---|---|---|---|---|')
        for r in ef.get('remotes') or []:
            X.append('| %s | %s | %s | %s | %s |' % (r.get('name'), r.get('class'), 'yes' if r.get('listener') else 'no', r.get('calls'), r.get('errors')))
        X.append('')
        finds = (ef.get('server_crashes') or []) + (ef.get('admin_bypass') or []) + (ef.get('currency_gains') or [])
        for e in finds:
            X.append('- finding: %s' % json.dumps(e, default=str)[:300])
        if finds:
            X.append('')
    rc = report.get('race_test')
    if rc:
        X.append('## Multi-player race-condition test')
        X.append('')
        X.append('- Players: %s; prompts in world: %s; errors: %d; duplication anomalies: %d; stuck states: %d' % (
            ', '.join('%s%s' % (p.get('name'), '' if p.get('spawned') else ' (no character)') for p in rc.get('players') or []),
            rc.get('prompts_found'), len(rc.get('errors') or []), len(rc.get('duplications') or []), len(rc.get('stuck') or [])))
        for sc in rc.get('scenarios') or []:
            if sc.get('name') == 'same_tick_prompt':
                X.append('- Same-tick prompt race: %s prompts tried, %s triggers by 4 players; tools %s -> %s' % (sc.get('prompts_tried'), sc.get('triggers'), sc.get('tools_before'), sc.get('tools_after')))
                for d in sc.get('details') or []:
                    X.append('  - `%s`: triggered by %s/4, still exists: %s' % (d.get('prompt'), d.get('triggered_by'), d.get('still_exists')))
            elif sc.get('name') == 'same_tick_purchase':
                X.append('- Same-tick purchase race: remotes %s, %s calls; wallet changes: %s' % (', '.join(sc.get('remotes') or []) or 'none', sc.get('attempts'), json.dumps(sc.get('wallet_changes'), default=str)[:400]))
            else:
                X.append('- Disconnect + join on one tick: %s left, %s joined (spawned: %s), remote fired: %s' % (sc.get('leaver'), sc.get('joiner'), sc.get('joiner_spawned'), sc.get('remote')))
        for e in (rc.get('errors') or []) + (rc.get('duplications') or []) + (rc.get('stuck') or []):
            X.append('- finding: %s' % json.dumps(e, default=str)[:300])
        X.append('')
    hd = report.get('hud_diff')
    if hd:
        X.append('## HUD visual regression diff (%s)' % hd.get('status'))
        X.append('')
        X.append('- Baseline: `%s`, shift threshold: %s%% pixels changed' % (hd.get('baseline'), hd.get('threshold_pct')))
        if hd.get('detail'):
            X.append('- %s' % hd['detail'])
        for vp, v in (hd.get('viewports') or {}).items():
            X.append('- %s: %s%% changed (%s px)%s%s' % (vp, v.get('pct_changed'), v.get('changed_pixels'), ' - SHIFTED' if v.get('shifted') else '', (' - diff `%s`' % v['diff_png']) if v.get('diff_png') else ''))
        if hd.get('overview_png'):
            X.append('- Overview: `%s`' % hd['overview_png'])
        X.append('')
    so = report.get('soak_test')
    if so:
        X.append('## Long-session soak test (%s rounds)' % so.get('rounds'))
        X.append('')
        w = so.get('slope_window') or {}
        X.append('- Slope window: rounds %s-%s (second half, warmup ignored); leaks flagged: %d; churn cycles: %s' % (w.get('from_round'), w.get('to_round'), len(so.get('leaks') or []), so.get('churn_cycles')))
        X.append('')
        X.append('| Round | t (s) | Workspace instances | PlayerGui descendants | Connections | Lua KB | Players |')
        X.append('|---|---|---|---|---|---|---|')
        for smp in so.get('samples') or []:
            X.append('| %s | %s | %s | %s | %s | %s | %s |' % (smp.get('round'), smp.get('t'), smp.get('workspace_instances'), smp.get('playergui_descendants'), smp.get('connections'), smp.get('lua_kb'), smp.get('players')))
        X.append('')
        sl = so.get('slopes') or {}
        X.append('- Per-round slopes: instances %s, PlayerGui %s, connections %s, Lua KB %s (thresholds %s)' % (
            sl.get('workspace_instances'), sl.get('playergui_descendants'), sl.get('connections'), sl.get('lua_kb'), json.dumps(so.get('thresholds'))))
        for l in so.get('leaks') or []:
            X.append('- **%s**: %s slope %s/round' % (l.get('id'), l.get('metric'), l.get('slope_per_round')))
        X.append('')
    cv = report.get('coverage')
    if cv:
        X.append('## Coverage & Blind Spots')
        X.append('')
        if cv.get('error'):
            X.append('- %s' % cv['error'])
        else:
            X.append('- Script execution: %s/%s src scripts (%.1f%%)' % (cv.get('scripts_executed'), cv.get('src_scripts'), cv.get('script_coverage_pct') or 0))
            X.append('- Named functions invoked (handlers/callbacks/module exports): %s/%s (%s%%)' % (cv.get('functions_invoked'), cv.get('functions_defined'), cv.get('function_coverage_pct')))
            bl = cv.get('blind_spots') or []
            X.append('- Blind spots (never executed in this run): %d' % len(bl))
            for b in bl:
                X.append('  - `%s`' % b)
            X.append('')
            X.append('| Script | Executed | Functions invoked / defined |')
            X.append('|---|---|---|')
            for r in cv.get('scripts') or []:
                X.append('| `%s` | %s | %s / %s |' % (r.get('file'), 'yes' if r.get('executed') else 'NO', r.get('functions_invoked'), r.get('functions_defined')))
            if cv.get('note'):
                X.append('')
                X.append('_%s_' % cv['note'])
        X.append('')
    if X:
        rp = os.path.join(out_dir, 'REPORT.md')
        txt = open(rp).read()
        txt = txt.replace('## Artifacts\n', '\n'.join(X) + '\n## Artifacts\n', 1)
        open(rp, 'w').write(txt)
    json.dump(report, open(jp, 'w'), indent=2, default=str)
    return jp
