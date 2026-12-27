#!/usr/bin/env python3
"""Shop & monetization auditor.

Scans scripts + Config for GamePass / DeveloperProduct ids, MarketplaceService.ProcessReceipt and shop item
tables. Flags 0 / placeholder / duplicate pass & product ids, missing ProcessReceipt error handling
(pcall + NotProcessedYet on failure, PurchaseGranted on success), zero / negative / non-numeric shop prices,
and unguarded grant paths.

run(scripts) -> (findings, info)
"""
import re
import scanner as SC

PLACEHOLDERS = {0, 1, 123, 1234, 12345, 123456, 1234567, 12345678, 123456789, 111111, 999999, 9999999}
PASS_TABLE = re.compile(r'\b(\w*(?:GamePass|Passes)\w*)\s*=\s*\{')
PRODUCT_TABLE = re.compile(r'\b(\w*(?:Products|DevProducts|GemPacks)\w*)\s*=\s*\{')
SHOP_TABLE = re.compile(r'\b(\w*(?:ShopItems|Shop|Catalog|Store|Cosmetics|Upgrades)\w*)\s*=\s*\{')
PRICE_KEYS = ('Price', 'Cost', 'Coins', 'Gems', 'Robux', 'PriceCoins', 'PriceGems', 'CoinCost', 'GemCost')


def _tables(nocom, pat):
    """Yield (name, start_of_brace, end_of_brace) for assignments matching pat."""
    for m in pat.finditer(nocom):
        a = m.end() - 1
        yield m.group(1), a, SC._matching(nocom, a), m.start()


def _entries(nocom, a, b):
    """Top-level entries of a table: list of (key, text, pos)."""
    out, idx = [], 0
    for (s, e) in SC._split_top(nocom, a + 1, b):
        seg = nocom[s:e]
        if not seg.strip():
            continue
        idx += 1
        m = re.match(r'\s*([A-Za-z_]\w*)\s*=(?!=)', seg) or re.match(r'\s*\[\s*["\']([^"\']*)["\']\s*\]\s*=(?!=)', seg)
        key = m.group(1) if m else '#%d' % idx
        if not m:
            dn = re.search(r'\b(?:DisplayName|Name)\s*=\s*["\']([^"\']*)', seg)
            if dn:
                key = dn.group(1)
        out.append((key, seg, s))
    return out


def _num(text):
    t = text.strip()
    if re.fullmatch(r'-?\d+(\.\d+)?', t):
        return float(t)
    return None


def _field(seg, names):
    for n in names:
        m = re.search(r'\b%s\s*=\s*([^,;\n}]+)' % n, seg)
        if m:
            return n, m.group(1).strip()
    return None, None


def _func_body(code, start):
    """Body of a function starting at 'function' keyword position (balanced function/if/do ... end)."""
    depth, i = 0, start
    tok = re.compile(r'\b(function|if|do|end|repeat|until)\b')
    for m in tok.finditer(code, start):
        w = m.group(1)
        if w in ('function', 'if', 'do', 'repeat'):
            depth += 1
        elif w in ('end', 'until'):
            depth -= 1
            if depth == 0:
                return code[start:m.end()]
    return code[start:]


def _handler(code, nocom):
    """Return (file_body, assign_pos) for MarketplaceService.ProcessReceipt = X."""
    m = re.search(r'\.ProcessReceipt\s*=\s*', nocom)
    if not m:
        return None, None
    rest = nocom[m.end():]
    if rest.lstrip().startswith('function'):
        return _func_body(nocom, m.end() + (len(rest) - len(rest.lstrip()))), m.start()
    name = re.match(r'\s*([A-Za-z_][\w\.]*)', rest)
    if not name:
        return None, m.start()
    fn = name.group(1).split('.')[-1]
    d = re.search(r'\b(?:local\s+)?function\s+%s\s*\(' % re.escape(fn), nocom) or \
        re.search(r'\b%s\s*=\s*function\s*\(' % re.escape(fn), nocom)
    if not d:
        return None, m.start()
    return _func_body(nocom, d.start()), m.start()


def run(scripts):
    findings = []
    info = dict(game_passes=[], developer_products=[], shop_items=0, process_receipt=[], zero_price_items=[])
    ids = {}  # (kind, id) -> [(file, line, key)]
    product_tables_found = 0

    for key, s in scripts.items():
        f = s['file']
        code, nocom = SC.strip_code(s['source'])
        # ---------------- pass / product ids
        for kind, pat in (('game pass', PASS_TABLE), ('developer product', PRODUCT_TABLE)):
            for name, a, b, pos in _tables(nocom, pat):
                if kind == 'developer product':
                    product_tables_found += 1
                for ekey, seg, spos in _entries(nocom, a, b):
                    fk, val = _field(seg, ('Id', 'ID', 'PassId', 'ProductId', 'GamePassId'))
                    if fk is None:
                        continue
                    line = SC.line_of(nocom, spos + (len(seg) - len(seg.lstrip())))
                    rec = dict(table=name, key=ekey, id=val, file=f, line=line)
                    info['game_passes' if kind == 'game pass' else 'developer_products'].append(rec)
                    n = _num(val)
                    if n is None:
                        if not re.search(r'[A-Za-z_]', val):
                            findings.append(SC.issue('MONETIZATION_NON_NUMERIC_ID', 'warning', 'monetization', f, line,
                                                     '%s %s.%s has a non-numeric %s (%s)' % (kind, name, ekey, fk, val[:30]),
                                                     'Use the numeric id from Creator Hub.'))
                        continue
                    n = int(n)
                    if n in PLACEHOLDERS:
                        findings.append(SC.issue('MONETIZATION_PLACEHOLDER_ID', 'warning', 'monetization', f, line,
                                                 '%s %s.%s has id %d (0 / placeholder = not set up; players cannot buy it)' % (kind, name, ekey, n),
                                                 'Create the %s in Creator Hub and paste its real id.' % kind))
                    else:
                        ids.setdefault((kind, n), []).append((f, line, '%s.%s' % (name, ekey)))
        # literal ids in Marketplace prompts
        for m in re.finditer(r'(PromptGamePassPurchase|UserOwnsGamePassAsync|PromptProductPurchase)\s*\(\s*[^,]+,\s*(-?\d+)', nocom):
            n = int(m.group(2))
            if n in PLACEHOLDERS:
                findings.append(SC.issue('MONETIZATION_PLACEHOLDER_ID', 'warning', 'monetization', f, SC.line_of(nocom, m.start()),
                                         '%s called with id %d (placeholder)' % (m.group(1), n), 'Use the real pass/product id.'))

        # ---------------- shop prices
        for name, a, b, pos in _tables(nocom, SHOP_TABLE):
            for ekey, seg, spos in _entries(nocom, a, b):
                if '{' not in seg:
                    continue
                has_price = False
                for pk in PRICE_KEYS:
                    fk, val = _field(seg, (pk,))
                    if fk is None:
                        continue
                    # only treat Coins/Gems as a price when the entry looks like a shop item
                    if pk in ('Coins', 'Gems') and not re.search(r'\b(Slot|DisplayName|Item|Category)\b', seg):
                        continue
                    has_price = True
                    line = SC.line_of(nocom, spos + (len(seg) - len(seg.lstrip())))
                    n = _num(val)
                    if n is None:
                        if re.fullmatch(r'(nil|true|false|"[^"]*"|\'[^\']*\')', val.strip()):
                            findings.append(SC.issue('SHOP_PRICE_NON_NUMERIC', 'warning', 'monetization', f, line,
                                                     '%s.%s has a non-numeric %s (%s)' % (name, ekey, pk, val[:30]), 'Use a positive number.'))
                        continue
                    if n < 0:
                        findings.append(SC.issue('SHOP_PRICE_NEGATIVE', 'blocker', 'monetization', f, line,
                                                 '%s.%s has a negative %s (%s): buying it could pay the player' % (name, ekey, pk, val),
                                                 'Use a positive price and make the server reject negative costs.'))
                    elif n == 0:
                        info['zero_price_items'].append('%s.%s' % (name, ekey))
                if has_price:
                    info['shop_items'] += 1
        if info['zero_price_items']:
            pass

        # ---------------- ProcessReceipt
        if '.ProcessReceipt' in nocom and re.search(r'\.ProcessReceipt\s*=(?!=)', nocom):
            assigns = len(re.findall(r'MarketplaceService\.ProcessReceipt\s*=(?!=)', nocom))
            body, apos = _handler(code, nocom)
            line = SC.line_of(nocom, apos) if apos is not None else None
            info['process_receipt'].append(dict(file=f, line=line, assignments=assigns))
            if assigns > 1:
                findings.append(SC.issue('PROCESS_RECEIPT_SET_TWICE', 'warning', 'monetization', f, line,
                                         'ProcessReceipt is assigned %d times in this script; only the last callback is used' % assigns,
                                         'Set ProcessReceipt once and dispatch to per-product grant functions.'))
            if body is None:
                findings.append(SC.issue('PROCESS_RECEIPT_UNRESOLVED', 'info', 'monetization', f, line,
                                         'ProcessReceipt callback could not be located for analysis', 'Check the handler manually.'))
                continue
            has_granted = 'PurchaseGranted' in body
            has_not = 'NotProcessedYet' in body
            has_pcall = re.search(r'\b(pcall|xpcall)\s*\(', body) is not None
            # grant helpers may pcall internally (e.g. DataService.Save wraps calls); accept a pcall in a save call path
            if not has_pcall and re.search(r'\b\w*(Save|Grant|Award)\w*\s*\(', body):
                has_pcall = 'indirect'
            if not has_granted:
                findings.append(SC.issue('PROCESS_RECEIPT_NO_GRANTED', 'blocker', 'monetization', f, line,
                                         'ProcessReceipt never returns Enum.ProductPurchaseDecision.PurchaseGranted', 'Return PurchaseGranted after the product is granted and saved.'))
            if not has_not:
                findings.append(SC.issue('PROCESS_RECEIPT_NO_NOT_PROCESSED', 'blocker', 'monetization', f, line,
                                         'ProcessReceipt never returns Enum.ProductPurchaseDecision.NotProcessedYet; a failed grant would be lost and the player charged',
                                         'Return NotProcessedYet when the player is missing or the grant/save fails, so Roblox retries.'))
            if not has_pcall:
                findings.append(SC.issue('PROCESS_RECEIPT_NO_PCALL', 'warning', 'monetization', f, line,
                                         'ProcessReceipt has no pcall/xpcall around granting or saving; an error inside it drops the receipt without NotProcessedYet',
                                         'Wrap the grant + save in pcall and return NotProcessedYet on error.'))
            # receipt saved before granting? check duplicate-receipt guard
            if 'PurchaseId' not in body:
                findings.append(SC.issue('PROCESS_RECEIPT_NO_DEDUP', 'warning', 'monetization', f, line,
                                         'ProcessReceipt does not look at receipt.PurchaseId; retried receipts could be granted twice',
                                         'Record granted PurchaseIds in the player data and return PurchaseGranted for repeats.'))

        # ---------------- unguarded grant paths
        if re.search(r'PromptProductPurchaseFinished\s*:\s*Connect', nocom):
            m = re.search(r'PromptProductPurchaseFinished\s*:\s*Connect', nocom)
            findings.append(SC.issue('GRANT_ON_PROMPT_FINISHED', 'blocker', 'monetization', f, SC.line_of(nocom, m.start()),
                                     'Developer products are handled via PromptProductPurchaseFinished, which is client-visible and not reliable; products must be granted in ProcessReceipt',
                                     'Grant developer products only inside MarketplaceService.ProcessReceipt.'))
        m = re.search(r'PromptGamePassPurchaseFinished\s*:\s*Connect\s*\(\s*function\s*\(([^)]*)\)', nocom)
        if m:
            params = [p.strip() for p in m.group(1).split(',')]
            body = _func_body(nocom, m.start())
            if len(params) >= 3 and not re.search(r'\b%s\b' % re.escape(params[2]), body[body.find(')') + 1:]):
                findings.append(SC.issue('GAMEPASS_GRANT_IGNORES_PURCHASED', 'blocker', 'monetization', f, SC.line_of(nocom, m.start()),
                                         'PromptGamePassPurchaseFinished handler ignores the "wasPurchased" argument (%s); cancelled prompts would still grant the pass' % params[2],
                                         'Only grant when wasPurchased is true (and re-check UserOwnsGamePassAsync).'))
        # client -> server "I bought it" remote that grants
        for m in re.finditer(r'(\w*(?:Purchase|Bought|Buy)\w*)\.OnServerEvent\s*:\s*Connect\s*\(\s*function\s*\(([^)]*)\)', nocom):
            body = _func_body(nocom, m.start())
            if re.search(r'\b(GamePass|Pass|Product|Robux)\b', m.group(1)) and not re.search(r'UserOwnsGamePassAsync|ProcessReceipt', body):
                findings.append(SC.issue('GRANT_TRUSTS_CLIENT', 'blocker', 'monetization', f, SC.line_of(nocom, m.start()),
                                         'Server remote %s grants a purchase without checking ownership on the server' % m.group(1),
                                         'Verify with UserOwnsGamePassAsync / ProcessReceipt on the server before granting.'))

    for (kind, n), uses in sorted(ids.items()):
        if len(uses) > 1:
            f, line, k = uses[1]
            findings.append(SC.issue('MONETIZATION_DUPLICATE_ID', 'blocker', 'monetization', f, line,
                                     '%s id %d is used by %d entries: %s' % (kind, n, len(uses), ', '.join(u[2] for u in uses)),
                                     'Give each pass/product its own id.'))
    pr_anywhere = any(re.search(r'\.ProcessReceipt\s*=(?!=)', SC.strip_code(s['source'])[0]) for s in scripts.values())
    real_products = [p for p in info['developer_products'] if _num(p['id']) not in (None,) and int(_num(p['id'])) not in PLACEHOLDERS]
    if info['developer_products'] and not pr_anywhere:
        p0 = info['developer_products'][0]
        findings.append(SC.issue('PROCESS_RECEIPT_MISSING', 'blocker' if real_products else 'warning', 'monetization', p0['file'], p0['line'],
                                 'Developer products are defined (%d) but no script sets MarketplaceService.ProcessReceipt, so purchases are never granted' % len(info['developer_products']),
                                 'Set MarketplaceService.ProcessReceipt on the server.'))
    if info['zero_price_items']:
        findings.append(SC.issue('SHOP_PRICE_ZERO', 'info', 'monetization', None, None,
                                 '%d shop item(s) cost 0 (free): %s' % (len(info['zero_price_items']), ', '.join(info['zero_price_items'][:8])),
                                 'Fine if intentionally free; otherwise set a price.'))
    info['placeholder_ids'] = len([x for x in findings if x['id'] == 'MONETIZATION_PLACEHOLDER_ID'])
    return findings, info
