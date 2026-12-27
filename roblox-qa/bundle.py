#!/usr/bin/env python3
"""Bundle an .rbxlx place into a Luau table the harness can load: every instance with the
properties that matter for simulation (geometry, gui layout, scripts, attributes, tags)."""
import base64, struct, sys, xml.etree.ElementTree as ET

KEEP = {
    # geometry
    'Size', 'size', 'CFrame', 'Anchored', 'CanCollide', 'CanQuery', 'CanTouch', 'Transparency', 'Color', 'Color3uint8',
    'Material', 'shape', 'Shape', 'CollisionGroup', 'Massless', 'Locked', 'CastShadow',
    # scripts
    'Source', 'Disabled', 'Enabled', 'RunContext',
    # generic
    'Value', 'PrimaryPart', 'TeamColor', 'Neutral', 'Duration', 'AllowTeamChangeOnTouch', 'Team',
    # gui
    'Position', 'AnchorPoint', 'Visible', 'Text', 'BackgroundTransparency', 'BackgroundColor3', 'TextColor3', 'TextSize',
    'ZIndex', 'LayoutOrder', 'IgnoreGuiInset', 'ScreenInsets', 'DisplayOrder', 'ResetOnSpawn', 'ClipsDescendants',
    'AutomaticSize', 'FillDirection', 'Padding', 'PaddingLeft', 'PaddingRight', 'PaddingTop', 'PaddingBottom', 'Scale',
    'HorizontalAlignment', 'VerticalAlignment', 'Active', 'Selectable', 'AutoButtonColor', 'Image', 'PlaceholderText',
    'TextScaled', 'TextWrapped', 'Rotation', 'SizeConstraint', 'SortOrder', 'CellSize', 'CellPadding', 'CanvasSize',
    # prompts / sounds / seats / humanoid
    'ActionText', 'ObjectText', 'HoldDuration', 'MaxActivationDistance', 'RequiresLineOfSight', 'KeyboardKeyCode',
    'GamepadKeyCode', 'SoundId', 'Volume', 'Looped', 'MaxSpeed', 'WalkSpeed', 'JumpPower', 'JumpHeight', 'UseJumpPower',
    'MaxHealth', 'Health', 'HipHeight', 'Texture', 'TextureID', 'MeshId', 'Face', 'AlwaysOnTop', 'Adornee', 'StudsOffset',
    'Brightness', 'Range', 'Rate', 'Gravity', 'Part0', 'Part1', 'Attachment0', 'Attachment1', 'Selector',
}

def lua_str(s):
    n = 0
    while (']' + '=' * n + ']') in s or ('[' + '=' * n + '[') in s:
        n += 1
    return '[' + '=' * n + '[\n' + s + ']' + '=' * n + ']'

def q(s):
    return '"' + s.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n').replace('\r', '') + '"'

def fnum(x):
    try:
        v = float(x)
    except Exception:
        return '0'
    if v != v or v in (float('inf'), float('-inf')):
        return '0'
    return repr(round(v, 4))

def decode_attrs(b64):
    """Roblox AttributesSerialize: u32 count, then [u32 namelen, name, u8 type, value]."""
    out = {}
    try:
        b = base64.b64decode(b64)
        i = 0
        def u32():
            nonlocal i
            v = struct.unpack_from('<I', b, i)[0]; i += 4; return v
        def s():
            nonlocal i
            n = u32(); v = b[i:i + n].decode('utf-8', 'replace'); i += n; return v
        n = u32()
        for _ in range(n):
            name = s(); t = b[i]; i += 1
            if t == 0x02:
                out[name] = s()
            elif t == 0x03:
                out[name] = bool(b[i]); i += 1
            elif t == 0x06:
                out[name] = struct.unpack_from('<f', b, i)[0]; i += 4
            elif t == 0x05:
                out[name] = struct.unpack_from('<d', b, i)[0]; i += 8
            elif t == 0x0F:
                v = struct.unpack_from('<3f', b, i); i += 12; out[name] = ('Vector3', v)
            elif t == 0x0E:
                v = struct.unpack_from('<2f', b, i); i += 8; out[name] = ('Vector2', v)
            elif t == 0x11:
                v = b[i:i + 3]; i += 3; out[name] = ('Color3', tuple(v))
            elif t == 0x09:
                v = struct.unpack_from('<4f', b, i); i += 16; out[name] = ('UDim2', v)
            elif t == 0x0A:
                out[name] = ('BrickColor', struct.unpack_from('<I', b, i)[0]); i += 4
            else:
                break
    except Exception:
        pass
    return out

def attr_lua(v):
    if isinstance(v, bool):
        return 'true' if v else 'false'
    if isinstance(v, (int, float)):
        return fnum(v)
    if isinstance(v, str):
        return q(v)
    if isinstance(v, tuple):
        kind, vals = v
        if kind == 'Color3':
            return '{t="C3",%s}' % ','.join(fnum(x / 255) for x in vals)
        return '{t="%s",%s}' % ({'Vector3': 'V3', 'Vector2': 'V2', 'UDim2': 'U2'}.get(kind, kind), ','.join(fnum(x) for x in vals))
    return 'nil'

def prop_lua(x, refs):
    tag, name = x.tag, x.get('name')
    txt = x.text or ''
    if tag in ('string', 'ProtectedString', 'BinaryString', 'Content', 'ContentId'):
        if tag == 'Content':
            url = x.find('url')
            return q(url.text or '') if url is not None else 'nil'
        if tag == 'BinaryString':
            return None
        return lua_str(txt) if name == 'Source' else q(txt)
    if tag in ('bool',):
        return 'true' if txt.strip() == 'true' else 'false'
    if tag in ('int', 'int64', 'float', 'double', 'token'):
        return fnum(txt)
    if tag == 'Color3':
        r, g, b = (x.findtext(k) or '0' for k in 'RGB')
        return '{t="C3",%s,%s,%s}' % (fnum(r), fnum(g), fnum(b))
    if tag == 'Color3uint8':
        v = int(txt or 0)
        return '{t="C3",%.4f,%.4f,%.4f}' % (((v >> 16) & 255) / 255, ((v >> 8) & 255) / 255, (v & 255) / 255)
    if tag == 'Vector3':
        return '{t="V3",%s}' % ','.join(fnum(x.findtext(k) or 0) for k in 'XYZ')
    if tag == 'Vector2':
        return '{t="V2",%s}' % ','.join(fnum(x.findtext(k) or 0) for k in 'XY')
    if tag == 'CoordinateFrame':
        vals = [fnum(x.findtext(k) or 0) for k in ('X', 'Y', 'Z')]
        rot = [fnum(x.findtext('R%d%d' % (r, c)) or (1 if r == c else 0)) for r in range(3) for c in range(3)]
        return '{t="CF",%s}' % ','.join(vals + rot)
    if tag == 'UDim2':
        return '{t="U2",%s}' % ','.join(fnum(x.findtext(k) or 0) for k in ('XS', 'XO', 'YS', 'YO'))
    if tag == 'UDim':
        return '{t="U",%s,%s}' % (fnum(x.findtext('S') or 0), fnum(x.findtext('O') or 0))
    if tag == 'Ref':
        r = txt.strip()
        return refs.get(r) and q('REF:' + refs[r]) or 'nil'
    if tag == 'BrickColor':
        return None
    return None

def bundle(rbxlx, out):
    tree = ET.parse(rbxlx)
    root = tree.getroot()
    # assign ids for Ref resolution
    ids = {}
    for i, it in enumerate(root.iter('Item')):
        ids[it.get('referent')] = 'i%d' % i
    items = []
    def walk(node, path):
        for it in node.findall('Item'):
            cls = it.get('class')
            props = it.find('Properties')
            name = cls
            if props is not None:
                for p in props:
                    if p.get('name') == 'Name':
                        name = p.text or ''
            items.append((ids[it.get('referent')], path, name, cls, props))
            walk(it, path + [name])
    for svc in root.findall('Item'):
        cls = svc.get('class')
        props = svc.find('Properties')
        name = cls
        if props is not None:
            for p in props:
                if p.get('name') == 'Name':
                    name = p.text or ''
        items.append((ids[svc.get('referent')], [], name, cls, props))
        walk(svc, [name])
    lines = ['return {']
    for iid, path, name, cls, props in items:
        plist, attrs, tags = [], None, None
        if props is not None:
            for p in props:
                pn = p.get('name')
                if pn == 'AttributesSerialize' and p.text:
                    attrs = decode_attrs(p.text)
                elif pn == 'Tags' and p.text:
                    try:
                        tags = [t for t in base64.b64decode(p.text).decode('utf-8', 'replace').split('\x00') if t]
                    except Exception:
                        tags = None
                elif pn in KEEP and pn != 'Name':
                    v = prop_lua(p, ids)
                    if v is not None:
                        key = 'Size' if pn == 'size' else pn
                        plist.append('[%s]=%s' % (q(key), v))
        parts = ['id=%s' % q(iid), 'path={%s}' % ','.join(q(p) for p in path), 'name=%s' % q(name), 'class=%s' % q(cls)]
        if plist:
            parts.append('props={%s}' % ','.join(plist))
        if attrs:
            parts.append('attrs={%s}' % ','.join('[%s]=%s' % (q(k), attr_lua(v)) for k, v in attrs.items()))
        if tags:
            parts.append('tags={%s}' % ','.join(q(t) for t in tags))
        lines.append('{' + ','.join(parts) + '},')
    lines.append('}')
    with open(out, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines))
    return len(items)

if __name__ == '__main__':
    print(bundle(sys.argv[1], sys.argv[2]), 'items')
