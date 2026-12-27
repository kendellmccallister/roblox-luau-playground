#!/usr/bin/env python3
"""Phase 5: post-publish live error watcher (READ-ONLY).

Deduplicates live Roblox server/client error logs by stack-trace signature, ranks by frequency and recency,
maps script paths back to local src/ files, and writes a markdown bug-handoff report for a game bot or routine.

Inputs:
  --from-file errors.json|errors.csv   exported Creator Dashboard / Studio error logs (offline, fully testable)
  --universe <id>                      live read-only query (needs --allow-network; GET only, never mutates)
  --dry-run                            show the read-only request that would be made; no network
"""
import argparse, csv, datetime, json, os, re, sys, urllib.request, urllib.error

SCRIPT_EXT = ('.lua', '.luau')


def _pick(d, *keys):
    for k in keys:
        if isinstance(d, dict) and d.get(k) not in (None, ''):
            return d[k]
    return None


def _ts(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v) / (1000.0 if v > 1e11 else 1.0)
    s = str(v).strip()
    try:
        return datetime.datetime.fromisoformat(s.replace('Z', '+00:00')).timestamp()
    except Exception:
        pass
    for fmt in ('%Y-%m-%d %H:%M:%S', '%m/%d/%Y %H:%M:%S', '%Y-%m-%dT%H:%M:%S'):
        try:
            return datetime.datetime.strptime(s[:19], fmt).replace(tzinfo=datetime.timezone.utc).timestamp()
        except Exception:
            pass
    return None


def load_records(path):
    recs = []
    if path.lower().endswith('.csv'):
        with open(path, newline='', encoding='utf-8-sig') as f:
            for row in csv.DictReader(f):
                low = {(k or '').strip().lower(): v for k, v in row.items()}
                recs.append(dict(
                    message=low.get('message') or low.get('error') or low.get('errormessage') or '',
                    stack=low.get('stacktrace') or low.get('stack trace') or low.get('stack') or low.get('trace') or '',
                    time=low.get('timestamp') or low.get('time') or low.get('lastoccurrence') or low.get('last occurrence') or low.get('date'),
                    count=low.get('count') or low.get('occurrences') or low.get('errorcount') or 1,
                    context=low.get('context') or low.get('side') or low.get('type') or '',
                    place=low.get('placeid') or low.get('place id') or '',
                ))
    else:
        data = json.load(open(path, encoding='utf-8'))
        if isinstance(data, dict):
            for key in ('errors', 'data', 'items', 'results', 'logs', 'entries'):
                if isinstance(data.get(key), list):
                    data = data[key]
                    break
            else:
                data = [data]
        for d in data:
            if not isinstance(d, dict):
                d = dict(message=str(d))
            st = _pick(d, 'stackTrace', 'stack_trace', 'stack', 'trace', 'traceback')
            if isinstance(st, list):
                st = '\n'.join(str(x) if not isinstance(x, dict) else "Script '%s', Line %s" % (
                    _pick(x, 'script', 'source', 'file', 'name') or '?', _pick(x, 'line', 'lineNumber', 'line_number') or '?') for x in st)
            recs.append(dict(
                message=str(_pick(d, 'message', 'error', 'errorMessage', 'msg') or ''),
                stack=str(st or ''),
                time=_pick(d, 'timestamp', 'time', 'lastOccurrence', 'lastSeen', 'created', 'date'),
                count=_pick(d, 'count', 'occurrences', 'errorCount', 'total') or 1,
                context=_pick(d, 'context', 'side', 'type', 'severity') or '',
                place=_pick(d, 'placeId', 'place_id') or '',
            ))
    for r in recs:
        try:
            r['count'] = int(float(r['count']))
        except Exception:
            r['count'] = 1
        r['ts'] = _ts(r['time'])
    return recs


def src_index(project):
    idx = {}
    if not project:
        return idx
    root = os.path.join(project, 'src')
    if not os.path.isdir(root):
        return idx
    for dp, dns, fns in os.walk(root):
        for f in fns:
            if f.endswith(SCRIPT_EXT):
                rel = os.path.relpath(os.path.join(dp, f), project)
                parts = rel.split(os.sep)
                inst = parts[1:]
                base = inst[-1]
                for suf in ('.server.lua', '.client.lua', '.server.luau', '.client.luau', '.lua', '.luau'):
                    if base.endswith(suf):
                        base = base[: -len(suf)]
                        break
                inst[-1] = base
                if base == 'init':
                    inst = inst[:-1]
                idx['.'.join(inst)] = rel
    return idx


def map_location(script, idx):
    if not script:
        return None
    s = script.replace('/', '.').strip('.')
    parts = s.split('.')
    if parts[0] == 'Players' and len(parts) >= 3 and parts[2] in ('PlayerScripts', 'PlayerGui', 'Backpack'):
        if parts[2] == 'PlayerScripts':
            s = 'StarterPlayer.StarterPlayerScripts.' + '.'.join(parts[3:])
        else:
            s = '.'.join(parts[3:])
    if s in idx:
        return idx[s]
    tail = s.split('.')
    for k in range(len(tail), 0, -1):
        suf = '.'.join(tail[-k:])
        hits = {v for i, v in idx.items() if i == suf or i.endswith('.' + suf)}
        if len(hits) == 1:
            return hits.pop()
    last = tail[-1]
    hits = {v for i, v in idx.items() if i.split('.')[-1] == last}
    if len(hits) == 1:
        return hits.pop()
    return None


SCRIPT_LINE_RE = re.compile(r"Script '([^']+)', Line (\d+)")
DOTTED_RE = re.compile(r'\b((?:ServerScriptService|ReplicatedStorage|ReplicatedFirst|ServerStorage|StarterPlayer|StarterGui|StarterPack|Players|Workspace)[\w\.]*?)[:\.](\d+)\b')


def locations(rec):
    text = (rec.get('stack') or '') + '\n' + (rec.get('message') or '')
    out = []
    for line in text.splitlines():
        m = SCRIPT_LINE_RE.search(line)
        if m:
            out.append((m.group(1), int(m.group(2))))
            continue
        m = DOTTED_RE.search(line)
        if m:
            out.append((m.group(1), int(m.group(2))))
    return out


def signature(rec):
    msg = rec.get('message') or ''
    msg = re.sub(r'Players\.[^.\s]+\.', 'Players.<player>.', msg)
    msg = re.sub(r'\b[0-9a-f]{8}-[0-9a-f-]{27}\b', '<guid>', msg)
    msg = re.sub(r'\d+', '#', msg).strip()
    frames = [re.sub(r'^Players\.[^.]+\.', 'Players.<player>.', '%s:%s' % fl) for fl in locations(rec)]
    return msg[:200] + ' || ' + (frames[0] if frames else '')  # top frame identifies the crash site


def live_request(universe):
    # Read-only GET. Roblox does not document a public error-telemetry REST route; the URL is configurable
    # through ROBLOX_ERROR_API_URL so the watcher can be pointed at the real endpoint once available.
    url = os.environ.get('ROBLOX_ERROR_API_URL') or ('https://apis.roblox.com/cloud/v2/universes/%s:listErrors' % universe)
    return dict(method='GET', url=url, headers={'x-api-key': '<key from env, never printed>'}, read_only=True)


def fetch_live(universe, key_env):
    req_info = live_request(universe)
    key = os.environ.get(key_env) if key_env else None
    if not key:
        return None, 'no API key in env %s; live query skipped' % key_env, req_info
    req = urllib.request.Request(req_info['url'], method='GET', headers={'x-api-key': key, 'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode('utf-8')), 'HTTP %s' % r.status, req_info
    except urllib.error.HTTPError as e:
        return None, 'HTTP %s from live endpoint' % e.code, req_info
    except Exception as e:
        return None, 'live query failed: %s' % e, req_info


def analyze(recs, project, top=25):
    idx = src_index(project)
    groups = {}
    for r in recs:
        sig = signature(r)
        g = groups.setdefault(sig, dict(message=r['message'], count=0, events=0, last_ts=None, contexts=set(), stack=r.get('stack', ''), locs=locations(r)))
        g['count'] += r['count']
        g['events'] += 1
        if r['ts'] is not None:
            g['last_ts'] = r['ts'] if g['last_ts'] is None else max(g['last_ts'], r['ts'])
        if r.get('context'):
            g['contexts'].add(str(r['context']))
    now = max([g['last_ts'] for g in groups.values() if g['last_ts']] or [0])
    out = []
    for g in groups.values():
        script, line, src = None, None, None
        for s, l in g['locs']:
            m = map_location(s, idx)
            if script is None:
                script, line = s, l
            if m:
                script, line, src = s, l, m
                break
        age_h = round((now - g['last_ts']) / 3600.0, 2) if (g['last_ts'] and now) else None
        score = g['count'] * (1.0 if age_h is None else 1.0 / (1.0 + age_h / 24.0))
        out.append(dict(message=g['message'][:400], count=g['count'], log_entries=g['events'],
                        last_seen=datetime.datetime.fromtimestamp(g['last_ts'], datetime.timezone.utc).isoformat() if g['last_ts'] else None,
                        hours_before_newest=age_h, score=round(score, 2), contexts=sorted(g['contexts']),
                        script=script, line=line, src_file=src, stack=(g['stack'] or '')[:1500]))
    out.sort(key=lambda x: (-x['score'], -x['count']))
    return dict(records=len(recs), unique_errors=len(out), total_occurrences=sum(r['count'] for r in recs),
                mapped_to_src=sum(1 for x in out if x['src_file']), src_scripts_indexed=len(idx), groups=out[:top])


def handoff_md(res, meta):
    L = ['# Live error handoff: %s' % meta.get('game', 'game'), '']
    L.append('- Source: %s' % meta.get('source'))
    if meta.get('universe'):
        L.append('- Universe: %s' % meta['universe'])
    L.append('- Project: `%s`' % meta.get('project'))
    L.append('- Records: %d, unique error signatures: %d, total occurrences: %d, mapped to src/: %d' % (
        res['records'], res['unique_errors'], res['total_occurrences'], res['mapped_to_src']))
    L.append('- Generated: %s (read-only; nothing published)' % datetime.datetime.now().astimezone().isoformat(timespec='seconds'))
    L.append('')
    L.append('## Top errors (ranked by frequency x recency)')
    L.append('')
    for i, g in enumerate(res['groups'], 1):
        if g['src_file']:
            loc = '`%s:%s`' % (g['src_file'], g['line'])
        elif g['script']:
            loc = '`%s:%s` (not mapped to src/)' % (g['script'], g['line'])
        else:
            loc = '(no location)'
        L.append('### %d. %s' % (i, (g['message'] or '(no message)').splitlines()[0][:160]))
        L.append('')
        L.append('- Where: %s' % loc)
        L.append('- Occurrences: %d (in %d log entries)%s' % (g['count'], g['log_entries'], (', last seen %s UTC' % g['last_seen'][:19].replace('T', ' ')) if g['last_seen'] else ''))
        if g['contexts']:
            L.append('- Context: %s' % ', '.join(g['contexts']))
        if g['stack']:
            L.append('- Stack:')
            L.append('  ```')
            for s in g['stack'].splitlines()[:8]:
                L.append('  ' + s)
            L.append('  ```')
        L.append('- Suggested next step: reproduce with the QA suite (`roblox-qa --project %s --mode full`) and fix at the mapped source line.' % meta.get('project'))
        L.append('')
    if not res['groups']:
        L.append('- No errors found.')
        L.append('')
    return '\n'.join(L)


def main():
    ap = argparse.ArgumentParser(description='Read-only post-publish live error watcher / handoff generator')
    ap.add_argument('--project', help='local game project dir (for src/ mapping)')
    ap.add_argument('--universe', help='Roblox Universe ID')
    ap.add_argument('--place', help='optional Place ID')
    ap.add_argument('--from-file', help='exported error log (.json or .csv)')
    ap.add_argument('--dry-run', action='store_true', help='show the read-only live request; no network')
    ap.add_argument('--allow-network', action='store_true', help='permit the read-only live GET (off by default)')
    ap.add_argument('--key-env', default='ROBLOX_OPEN_CLOUD_KEY', help='env var holding the Open Cloud key (never printed)')
    ap.add_argument('--out', default='.', help='output directory')
    ap.add_argument('--game', default=None)
    ap.add_argument('--top', type=int, default=25)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    meta = dict(project=a.project, universe=a.universe, game=a.game or (os.path.basename(os.path.abspath(a.project)) if a.project else 'game'))
    recs = []
    status = {}
    if a.from_file:
        recs = load_records(a.from_file)
        meta['source'] = 'file `%s`' % a.from_file
    elif a.dry_run or not a.allow_network:
        req = live_request(a.universe or '<universe>')
        status = dict(mode='dry-run', request=req, network_calls=0, note='No network call made. Use --from-file for exported logs, or --allow-network for a read-only GET.')
        meta['source'] = 'dry-run (no network)'
    else:
        if not a.universe:
            print('ERROR: --universe required for live query', file=sys.stderr)
            return 2
        data, detail, req = fetch_live(a.universe, a.key_env)
        status = dict(mode='live-readonly', request=req, network_calls=1, detail=detail)
        meta['source'] = 'live read-only GET (%s)' % detail
        if data is not None:
            tmp = os.path.join(a.out, 'live_errors_raw.json')
            json.dump(data, open(tmp, 'w'))
            recs = load_records(tmp)
    res = analyze(recs, a.project, a.top)
    res['status'] = status or dict(mode='from-file', network_calls=0)
    res['published'] = False
    jp = os.path.join(a.out, 'live_errors.json')
    mp = os.path.join(a.out, 'live_error_handoff.md')
    json.dump(res, open(jp, 'w'), indent=2)
    open(mp, 'w').write(handoff_md(res, meta))
    print('live-error-watcher mode=%s records=%d unique=%d mapped=%d -> %s' % (res['status'].get('mode'), res['records'], res['unique_errors'], res['mapped_to_src'], mp))
    return 0


if __name__ == '__main__':
    sys.exit(main())
