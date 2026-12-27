import re

_TOK = re.compile(r'[A-Za-z_]\w*|\d+\.?\d*|\.\.|::|==|~=|<=|>=|[-+*/%^#<>=(){}\[\].,;:]|\S')
_EXPR_POS = set(['=', '(', ',', '{', '[', 'return', 'and', 'or', 'not', '..', '+', '-', '*', '/', '%', '^', '#', '<', '>', '<=', '>=', '==', '~=', '::'])


def tokenize(code):
    return [(m.group(0), m.start(), m.end()) for m in _TOK.finditer(code)]


def compute_blocks(toks):
    """Return (block_of_token, blocks) where blocks[b] = (parent, start_tok, end_tok).
    Block 0 is the whole chunk. Handles function/do/repeat blocks, if-statement branches
    (elseif/else start new branch blocks), and skips Luau if-expression 'then'."""
    blocks = [[None, 0, len(toks)]]
    block_of = [0] * len(toks)
    # stack entries: dict(block=b, kind='fn'|'do'|'repeat'|'if'|'branch')
    stack = []
    cur = 0
    prev = None
    pending = None
    paren = 0

    def push(kind, i):
        nonlocal cur
        b = len(blocks)
        blocks.append([cur, i, len(toks)])
        stack.append(dict(block=b, kind=kind))
        cur = b

    def close_top(i):
        nonlocal cur
        top = stack.pop()
        blocks[top['block']][2] = i
        cur = blocks[top['block']][0]

    i = 0
    n = len(toks)
    while i < n:
        w = toks[i][0]
        block_of[i] = cur
        if w in '([{':
            paren += 1
        elif w in ')]}':
            paren -= 1
        if w == 'function':
            # skip to the parameter list end, then the body is a block
            j = i + 1
            # name part: a.b.c:d
            while j < n and (toks[j][0] == '.' or toks[j][0] == ':' or re.match(r'[A-Za-z_]', toks[j][0])):
                if toks[j][0] == '(':
                    break
                j += 1
            if j < n and toks[j][0] == '(':
                d = 0
                while j < n:
                    block_of[j] = cur
                    if toks[j][0] == '(':
                        d += 1
                    elif toks[j][0] == ')':
                        d -= 1
                        if d == 0:
                            break
                    j += 1
                push('fn', j)
                prev = ')'
                i = j + 1
                continue
        elif w == 'if':
            pending = 'expr' if prev in _EXPR_POS else 'stmt'
            if pending == 'stmt':
                stack.append(dict(block=None, kind='if'))
        elif w == 'elseif':
            # close current branch block of the innermost if
            if stack and stack[-1]['kind'] == 'branch':
                close_top(i)
            pending = 'elseif'
        elif w == 'then':
            if pending == 'stmt':
                push('branch', i)
            elif pending == 'elseif':
                push('branch', i)
            pending = None
        elif w == 'else':
            if stack and stack[-1]['kind'] == 'branch':
                close_top(i)
                push('branch', i)
        elif w == 'do':
            push('do', i)
        elif w == 'repeat':
            push('repeat', i)
        elif w == 'until':
            if stack and stack[-1]['kind'] == 'repeat':
                close_top(i)
        elif w == 'end':
            if stack:
                if stack[-1]['kind'] == 'branch':
                    close_top(i)
                    if stack and stack[-1]['kind'] == 'if':
                        stack.pop()
                elif stack[-1]['kind'] in ('fn', 'do'):
                    close_top(i)
                elif stack[-1]['kind'] == 'if':
                    stack.pop()
        prev = w
        i += 1
    return block_of, blocks


def ancestors(blocks, b):
    out = []
    while b is not None:
        out.append(b)
        b = blocks[b][0]
    return out
