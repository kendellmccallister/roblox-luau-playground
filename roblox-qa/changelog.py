#!/usr/bin/env python3
"""Auto "What's New" generator: writes WHATS_NEW.md (player-facing) into the QA output directory.

Sources, in priority order:
  1. the project's Changelog.lua (newest entry) -> headline version/title/items
  2. --baseline diff (diff_vs_baseline in the current qa_report.json) -> "Fixed" lines from fixed issues
  3. script summary: files changed since the baseline (file_hashes) -> friendly area names
Internal QA wording, file paths and line numbers are never shown to players.
"""
import json, os, re

FRIENDLY = [
    (r'Map|Arena|Terrain|Weather|Hazard', 'Maps & arenas'),
    (r'Buddy|Crew|Agent|Recruit', 'Buddies & crew'),
    (r'Shop|Economy|Prize|Quest|Bounty', 'Shop & rewards'),
    (r'Build|Recipe|Fortif|Fortress|Defense|Crate|OutputPad|Workshop', 'Building & bases'),
    (r'Vehicle|Seat|Drive', 'Vehicles'),
    (r'UI|Hud|Menu|Glyph|Settings|Gui', 'Menus & controls'),
    (r'Mode', 'Game modes'),
    (r'Admin', 'Admin tools'),
    (r'Badge|Leaderboard', 'Badges & leaderboards'),
    (r'Combat|Weapon|Boss|Killstreak|Superweapon', 'Combat & weapons'),
    (r'Data|Save', 'Saving'),
    (r'Portal|Lobby|Match|Team', 'Lobby & matchmaking'),
    (r'Audio|Sound|VFX|Effect', 'Sound & effects'),
]


def _friendly(path):
    base = os.path.basename(path)
    for pat, name in FRIENDLY:
        if re.search(pat, base, re.I):
            return name
    return None


def parse_changelog(scripts):
    for s in scripts.values():
        if os.path.basename(s['file']).lower() in ('changelog.lua', 'changelog.luau'):
            src = s['source']
            m = re.search(r'\{', src)
            if not m:
                continue
            # first entry: from first '{' after the table start
            first = src.find('{', m.end())
            if first < 0:
                continue
            depth, end = 0, first
            for i in range(first, len(src)):
                if src[i] == '{':
                    depth += 1
                elif src[i] == '}':
                    depth -= 1
                    if depth == 0:
                        end = i
                        break
            block = src[first:end + 1]
            ver = re.search(r'Version\s*=\s*"([^"]*)"', block)
            date = re.search(r'Date\s*=\s*"([^"]*)"', block)
            title = re.search(r'Title\s*=\s*"([^"]*)"', block)
            items_m = re.search(r'Items\s*=\s*\{(.*?)\}', block, re.S)
            items = re.findall(r'"((?:[^"\\]|\\.)*)"', items_m.group(1)) if items_m else []
            return dict(file=s['file'], version=ver.group(1) if ver else None, date=date.group(1) if date else None,
                        title=title.group(1) if title else None, items=[i.replace('\\"', '"') for i in items])
    return None


def _player_fix(issue):
    area = issue.get('area') or ''
    names = {'runtime': 'a crash', 'ui': 'a menu layout problem', 'maps': 'a map problem', 'admin': 'an admin panel problem',
             'squad': 'bots getting stuck', 'monetization': 'a shop problem', 'datastore': 'a saving problem',
             'replication': 'a sync problem', 'performance': 'a performance problem', 'remotes': 'a network problem'}
    return 'Fixed %s' % names.get(area, 'a bug')


def generate(report, scripts, out_dir, baseline_path=None, game_name=None):
    cl = parse_changelog(scripts)
    d = report.get('diff_vs_baseline') or {}
    L = []
    title = game_name or os.path.basename(str(report.get('project') or 'Game'))
    if cl and cl.get('version'):
        L.append("# What's New in %s %s" % (title, cl['version']))
        if cl.get('title') or cl.get('date'):
            L.append('')
            L.append('*%s*' % ' - '.join(x for x in (cl.get('title'), cl.get('date')) if x))
    else:
        L.append("# What's New in %s" % title)
    L.append('')
    new_items, fixes = [], []
    if cl:
        for it in cl['items']:
            (fixes if it.lower().startswith('fixed') else new_items).append(it)
    if new_items:
        L.append('## New & improved')
        L.append('')
        for it in new_items:
            L.append('- %s' % it)
        L.append('')
    # fixes found by the QA diff
    fixed_lines = []
    # only trust "fixed" issues when the build really changed and both runs used the same mode
    same_mode = True
    if baseline_path and os.path.exists(baseline_path):
        try:
            same_mode = json.load(open(baseline_path)).get('mode') == report.get('mode')
        except Exception:
            pass
    if d and 'error' not in d and not d.get('same_build') and same_mode:
        seen = set()
        for i in d.get('fixed_issues', []):
            t = _player_fix(i)
            if t not in seen:
                seen.add(t)
                fixed_lines.append(t)
    changed_areas = []
    if baseline_path and os.path.exists(baseline_path):
        try:
            base = json.load(open(baseline_path))
            prev = base.get('file_hashes', {})
            cur = report.get('file_hashes', {})
            changed = [f for f in cur if prev.get(f) != cur[f]] + [f for f in prev if f not in cur]
            for f in changed:
                n = _friendly(f)
                if n and n not in changed_areas:
                    changed_areas.append(n)
            report.setdefault('whats_new', {})['changed_files_since_baseline'] = len(changed)
        except Exception:
            pass
    if fixes or fixed_lines:
        L.append('## Fixes')
        L.append('')
        for it in fixes:
            L.append('- %s' % it)
        for it in fixed_lines:
            if it not in fixes:
                L.append('- %s' % it)
        L.append('')
    if changed_areas and not (cl and d.get('same_build')):
        L.append('## Also updated')
        L.append('')
        L.append('- ' + ', '.join(changed_areas))
        L.append('')
    if not new_items and not fixes and not fixed_lines and not changed_areas:
        L.append('- Small improvements and polish.')
        L.append('')
    L.append('Thanks for playing!')
    p = os.path.join(out_dir, 'WHATS_NEW.md')
    open(p, 'w').write('\n'.join(L) + '\n')
    return p, dict(changelog_source=cl['file'] if cl else None, version=cl.get('version') if cl else None,
                   items=len(new_items) + len(fixes), qa_fixed_lines=len(fixed_lines), changed_areas=changed_areas)
