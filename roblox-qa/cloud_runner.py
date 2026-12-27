#!/usr/bin/env python3
"""Open Cloud --cloud real-Roblox-server runner for roblox-qa (Phase 4).

Runs a Luau QA probe on a REAL Roblox server through the Open Cloud v2 Luau Execution API:
  POST /cloud/v2/universes/{u}/places/{p}/luau-execution-session-tasks        (latest version)
  POST /cloud/v2/universes/{u}/places/{p}/versions/{v}/luau-execution-session-tasks
  GET  <task path>                                                            (poll until COMPLETE/FAILED)
  GET  <task path>/logs                                                       (stdout)

SAFETY
- Never publishes and never uploads a place. The only write is creating a Luau execution task, and
  only on a place that passed the staging guard.
- Hard denylist of Kendell's live production universe/place IDs: always refused (dry-run too).
- Any other place is refused unless --allow-staging-upload (staging confirmation) is given.
- The API key is read from an env var and never printed or written.
- --cloud-dry-run validates everything and writes the exact task script without any network call.
"""
import argparse, json, os, re, sys, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
API = 'https://apis.roblox.com'

# Known live production IDs (universe + root place) from the box's publish logs and public Roblox API.
PRODUCTION_DENYLIST = {
    '10773711343': 'Check-Out Time (universe)',
    '120381013832256': 'Check-Out Time / Kayak Rush (place)',
    '10773868644': 'Crate Crew (universe)',
    '140553282903262': 'Crate Crew (place)',
    '10775738276': 'Black budget (universe)',
    '110312707783092': 'Black budget (place)',
    '10775738695': 'Black Budget duplicate (universe)',
    '112236028423831': 'Black Budget duplicate (place)',
    '10775899700': 'BlackBudget99 (universe)',
    '112230663329884': 'BlackBudget99 (place)',
    '10773751568': 'Monster Pet Arena (universe)',
    '131070974210302': 'Monster Pet Arena (place)',
    '10773748889': 'Monster Vehicle Areana (universe)',
    '135991968608737': 'Monster Vehicle Areana (place)',
    '10773720172': 'monster areana (universe)',
    '79724528664042': 'monster areana (place)',
}
DENYLIST_FILE = os.path.join(HERE, 'cloud_production_denylist.json')


def load_denylist():
    deny = dict(PRODUCTION_DENYLIST)
    try:
        extra = json.load(open(DENYLIST_FILE))
        for k, v in (extra.items() if isinstance(extra, dict) else [(x, 'listed') for x in extra]):
            deny[str(k)] = str(v)
    except Exception:
        pass
    extra_env = os.environ.get('ROBLOX_QA_PRODUCTION_IDS', '')
    for part in extra_env.replace(';', ',').split(','):
        part = part.strip()
        if part.isdigit():
            deny.setdefault(part, 'listed in ROBLOX_QA_PRODUCTION_IDS')
    return deny


PROBE_SCRIPT = r'''-- roblox-qa cloud probe: runs on a real Roblox server via Open Cloud Luau Execution.
-- Read-only: inspects the DataModel, requires every ModuleScript (catches load errors), runs any
-- ModuleScript whose name ends in .spec, and returns a JSON summary. Never calls SavePlaceAsync.
local HttpService = game:GetService("HttpService")
local out = { placeId = game.PlaceId, gameId = game.GameId, placeVersion = game.PlaceVersion,
	counts = { scripts = 0, localScripts = 0, moduleScripts = 0, instances = 0, remotes = 0 },
	module_errors = {}, spec_results = {}, services = {} }
local mods = {}
for _, d in ipairs(game:GetDescendants()) do
	out.counts.instances += 1
	if d:IsA("ModuleScript") then out.counts.moduleScripts += 1; table.insert(mods, d)
	elseif d:IsA("LocalScript") then out.counts.localScripts += 1
	elseif d:IsA("Script") then out.counts.scripts += 1
	elseif d:IsA("RemoteEvent") or d:IsA("RemoteFunction") then out.counts.remotes += 1 end
end
for _, s in ipairs({ "Workspace", "ReplicatedStorage", "ServerScriptService", "ServerStorage", "StarterPlayer", "StarterGui" }) do
	local ok, svc = pcall(function() return game:GetService(s) end)
	if ok and svc then out.services[s] = #svc:GetDescendants() end
end
local loaded = 0
for _, m in ipairs(mods) do
	local t0 = os.clock()
	local ok, err = pcall(require, m)
	if ok then loaded += 1 else
		table.insert(out.module_errors, { module = m:GetFullName(), err = tostring(err):sub(1, 300) })
	end
	if m.Name:match("%.spec$") or m.Name:match("%.spec%.luau?$") then
		table.insert(out.spec_results, { spec = m:GetFullName(), ok = ok, detail = ok and "loaded" or tostring(err):sub(1, 300) })
	end
end
out.modules_loaded = loaded
out.modules_total = #mods
print(("QA_CLOUD|modules %d/%d loaded, %d errors"):format(loaded, #mods, #out.module_errors))
return HttpService:JSONEncode(out)
'''


class GuardError(Exception):
    pass


def guard(universe, place, allow_staging):
    deny = load_denylist()
    hits = []
    if universe and str(universe) in deny:
        hits.append('universe %s = %s' % (universe, deny[str(universe)]))
    if place and str(place) in deny:
        hits.append('place %s = %s' % (place, deny[str(place)]))
    if hits:
        raise GuardError('REFUSED: target is a known LIVE production experience (%s). Cloud QA only runs on a separate blank staging place.' % '; '.join(hits))
    if not allow_staging:
        raise GuardError('REFUSED: place %s / universe %s is not confirmed as a staging place. Re-run with --allow-staging-upload only if it is a separate blank test place (never a live game).' % (place, universe))
    return True


def build_payload(script, timeout_s=120):
    if len(script.encode()) > 4 * 1024 * 1024:
        raise GuardError('script exceeds the 4 MB Luau Execution limit')
    timeout_s = max(1, min(int(timeout_s), 300))
    return {'script': script, 'timeout': '%ds' % timeout_s}


def create_url(universe, place, version=None):
    if version:
        return '%s/cloud/v2/universes/%s/places/%s/versions/%s/luau-execution-session-tasks' % (API, universe, place, version)
    return '%s/cloud/v2/universes/%s/places/%s/luau-execution-session-tasks' % (API, universe, place)


def task_url_from_path(path):
    """Normalize any returned task path to the pollable sessions form."""
    p = path.lstrip('/')
    if p.startswith('cloud/v2/'):
        p = p[len('cloud/v2/'):]
    return '%s/cloud/v2/%s' % (API, p)


def _redact(text, key):
    if key and text:
        text = text.replace(key, '[REDACTED]')
    return text


def _http(method, url, key, body=None, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header('x-api-key', key)
    if data is not None:
        req.add_header('Content-Type', 'application/json')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode() or '{}')
    except urllib.error.HTTPError as e:
        try:
            body_txt = e.read().decode(errors='replace')
        except Exception:
            body_txt = ''
        return e.code, {'error': _redact(body_txt, key)[:500]}


def parse_logs(pages):
    lines = []
    for pg in pages:
        for chunk in pg.get('luauExecutionSessionTaskLogs', []) or []:
            msgs = chunk.get('messages')
            if isinstance(msgs, list):
                lines += [str(m) for m in msgs]
            elif isinstance(msgs, str):
                lines += msgs.splitlines()
            for sm in chunk.get('structuredMessages', []) or []:
                if isinstance(sm, dict) and 'message' in sm and not msgs:
                    lines.append(str(sm['message']))
    return lines


def run_cloud(universe=None, place=None, key_env='ROBLOX_OPEN_CLOUD_KEY', dry_run=False, allow_staging=False,
              version=None, script=None, timeout_s=120, poll_s=3, max_wait_s=330, out_dir=None, http=_http):
    universe = universe or os.environ.get('ROBLOX_QA_STAGING_UNIVERSE_ID')
    place = place or os.environ.get('ROBLOX_QA_STAGING_PLACE_ID')
    res = dict(mode='dry-run' if dry_run else 'live', universe=universe, place=place, version=version, key_env=key_env,
               status='PENDING', published=False, uploaded_place=False, network_calls=0)
    script = script if script is not None else PROBE_SCRIPT
    try:
        if not universe or not place:
            raise GuardError('missing --cloud-universe/--cloud-place (or ROBLOX_QA_STAGING_UNIVERSE_ID / ROBLOX_QA_STAGING_PLACE_ID)')
        if not (str(universe).isdigit() and str(place).isdigit()):
            raise GuardError('universe and place IDs must be numeric')
        guard(universe, place, allow_staging)
        payload = build_payload(script, timeout_s)
    except GuardError as e:
        res.update(status='REFUSED' if str(e).startswith('REFUSED') else 'ERROR', detail=str(e))
        _write(res, out_dir, script)
        return res
    key = os.environ.get(key_env) or ''
    res['key_present'] = bool(key)
    res['request'] = dict(method='POST', url=create_url(universe, place, version), body_fields=sorted(payload.keys()),
                          script_bytes=len(script.encode()), timeout=payload['timeout'])
    res['script_path'] = None
    if dry_run:
        res['status'] = 'DRY_RUN_OK' if key else 'DRY_RUN_NO_KEY'
        if not key:
            res['detail'] = 'environment variable %s is not set (key value never printed)' % key_env
        _write(res, out_dir, script)
        return res
    if not key:
        res.update(status='ERROR', detail='environment variable %s is not set' % key_env)
        _write(res, out_dir, script)
        return res
    t0 = time.time()
    code, task = http('POST', res['request']['url'], key, payload)
    res['network_calls'] += 1
    if code != 200 or not task.get('path'):
        res.update(status='ERROR', detail='create task failed: HTTP %s %s' % (code, _redact(json.dumps(task), key)[:300]))
        _write(res, out_dir, script)
        return res
    poll = task_url_from_path(task['path'])
    res['task_path'] = task['path']
    state = task.get('state')
    while state not in ('COMPLETE', 'FAILED', 'CANCELLED') and time.time() - t0 < max_wait_s:
        time.sleep(poll_s)
        code, task = http('GET', poll + '?view=FULL', key)
        res['network_calls'] += 1
        if code == 429:
            time.sleep(poll_s * 2)
            continue
        if code != 200:
            res.update(status='ERROR', detail='poll failed: HTTP %s %s' % (code, _redact(json.dumps(task), key)[:300]))
            _write(res, out_dir, script)
            return res
        state = task.get('state')
    logs = []
    pages, token = [], None
    for _ in range(20):
        url = poll + '/logs?view=FLAT' + (('&pageToken=' + token) if token else '')
        code, pg = http('GET', url, key)
        res['network_calls'] += 1
        if code != 200:
            break
        pages.append(pg)
        token = pg.get('nextPageToken')
        if not token:
            break
    logs = parse_logs(pages)
    res['state'] = state
    res['logs'] = logs[:500]
    results = ((task.get('output') or {}).get('results')) or []
    parsed = []
    for r in results:
        if isinstance(r, str):
            try:
                parsed.append(json.loads(r))
                continue
            except Exception:
                pass
        parsed.append(r)
    res['return_values'] = parsed
    if task.get('error'):
        res['error'] = {k: task['error'].get(k) for k in ('code', 'message')}
    res['status'] = 'PASS' if state == 'COMPLETE' else ('FAIL' if state in ('FAILED', 'CANCELLED') else 'TIMEOUT')
    # probe-level failures
    for rv in parsed:
        if isinstance(rv, dict) and rv.get('module_errors'):
            res['status'] = 'FAIL'
    res['elapsed_s'] = round(time.time() - t0, 2)
    _write(res, out_dir, script)
    return res


def _write(res, out_dir, script):
    if not out_dir:
        return
    os.makedirs(out_dir, exist_ok=True)
    sp = os.path.join(out_dir, 'cloud_task_script.luau')
    open(sp, 'w').write(script)
    res['script_path'] = sp
    key = os.environ.get(res.get('key_env') or '') or ''
    txt = _redact(json.dumps(res, indent=2, default=str), key)
    open(os.path.join(out_dir, 'cloud_result.json'), 'w').write(txt)


def add_arguments(ap):
    g = ap.add_argument_group('Open Cloud real-Roblox-server runner (Phase 4)')
    g.add_argument('--cloud', action='store_true', help='also run the Luau probe on a real Roblox server via Open Cloud Luau Execution (staging place only)')
    g.add_argument('--cloud-universe', help='staging universe ID (or ROBLOX_QA_STAGING_UNIVERSE_ID)')
    g.add_argument('--cloud-place', help='staging place ID (or ROBLOX_QA_STAGING_PLACE_ID)')
    g.add_argument('--cloud-key-env', default='ROBLOX_OPEN_CLOUD_KEY', help='env var holding the Open Cloud key (never printed)')
    g.add_argument('--cloud-version', help='optional place version')
    g.add_argument('--cloud-dry-run', action='store_true', help='validate guard/payload/key presence and write the task script; no network calls')
    g.add_argument('--allow-staging-upload', action='store_true', help='confirm the target is a separate blank staging place (required for any non-denylisted place)')
    g.add_argument('--cloud-script', help='custom Luau task script file (default: built-in read-only probe)')
    g.add_argument('--cloud-timeout', type=int, default=120)
    return ap


def main():
    ap = add_arguments(argparse.ArgumentParser(description='Open Cloud Luau Execution runner (staging only, never publishes).'))
    ap.add_argument('--out', default=os.path.join(HERE, 'selftest', 'phase4', 'cloud'))
    a = ap.parse_args()
    script = open(a.cloud_script).read() if a.cloud_script else None
    r = run_cloud(a.cloud_universe, a.cloud_place, a.cloud_key_env, a.cloud_dry_run, a.allow_staging_upload,
                  a.cloud_version, script, a.cloud_timeout, out_dir=a.out)
    print(json.dumps({k: v for k, v in r.items() if k != 'logs'}, indent=2))
    return 0 if r['status'] in ('PASS', 'DRY_RUN_OK') else 1


if __name__ == '__main__':
    sys.exit(main())
