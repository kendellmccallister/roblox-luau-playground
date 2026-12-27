#!/usr/bin/env python3
"""Optional live Roblox asset & badge verifier (rate-limited, graceful offline fallback)."""
import json, time, urllib.request, urllib.error
from scanner import issue

UA = {'User-Agent': 'roblox-qa/1.0'}


def _get(url, timeout=8):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode('utf-8', 'replace')


def verify(ids_info, max_ids=40, delay=0.25):
    """ids_info: scanner check_assets info dict. Returns (findings, summary)."""
    findings = []
    ids = ids_info.get('ids', {})
    badges = set(ids_info.get('badge_ids', []))
    summary = dict(checked=0, ok=0, bad=0, offline=False, results={})
    todo = [int(k) for k in ids.keys() if int(k) > 1][:max_ids]
    for i, v in enumerate(todo):
        uses = ids[str(v)]
        f, ln, kind = uses[0]
        try:
            if v in badges:
                st, body = _get('https://badges.roblox.com/v1/badges/%d' % v)
                data = json.loads(body)
                summary['results'][str(v)] = dict(kind='badge', name=data.get('name'), enabled=data.get('enabled'))
                if data.get('enabled') is False:
                    findings.append(issue('LIVE_BADGE_DISABLED', 'warning', 'assets', f, ln, 'Badge %d (%s) exists but is disabled' % (v, data.get('name')), 'Enable the badge or update the id.'))
            else:
                st, body = _get('https://thumbnails.roblox.com/v1/assets?assetIds=%d&size=150x150&format=Png' % v)
                data = json.loads(body)
                d = (data.get('data') or [{}])[0]
                state = d.get('state')
                summary['results'][str(v)] = dict(kind='asset', state=state)
                if state in ('Blocked', 'Error'):
                    findings.append(issue('LIVE_ASSET_UNAVAILABLE', 'warning', 'assets', f, ln, 'Asset %d thumbnail state is %s (deleted/moderated/private?)' % (v, state), 'Check the asset exists and is public.'))
            summary['checked'] += 1
            summary['ok'] += 1
        except urllib.error.HTTPError as e:
            summary['checked'] += 1
            if e.code in (400, 404):
                summary['bad'] += 1
                findings.append(issue('LIVE_ID_INVALID', 'warning', 'assets', f, ln, '%s id %d was not found by Roblox (HTTP %d)' % ('Badge' if v in badges else 'Asset', v, e.code), 'Verify the id on the Roblox website.'))
            else:
                summary['results'][str(v)] = dict(error='HTTP %d' % e.code)
        except Exception as e:
            summary['offline'] = True
            summary['offline_reason'] = str(e)[:160]
            break
        time.sleep(delay)
    return findings, summary
