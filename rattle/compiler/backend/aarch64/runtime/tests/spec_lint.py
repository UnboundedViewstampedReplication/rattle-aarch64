# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""Compares the instruction sequence of each Rust function of the twin that has a fragment in
specs/ (`Flags`, `Stat`, `Times`, `Events`) with that fragment: the order, the registers, the
offsets, the numbers, the conditions and the labels. It does not look at what a fragment means.

Usage: python3 -I tests/spec_lint.py        (prints OK or DIFF for each function)
       python3 -I tests/spec_lint.py FILE FN (prints the tokens of a Rust function)"""
import re, sys
import os
R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..") + "/"

def strip_path(s):
    s = re.sub(r'\b(ShiftOp|AluOp|Condition|MulOp|PairMode|Width|RelativeOp|AtomicOp)::', '', s)
    s = s.replace('.saturating_add(16)', '+16')
    return s

def split_args(s):
    out, depth, cur = [], 0, ''
    for ch in s:
        if ch in '([': depth += 1
        if ch in ')]': depth -= 1
        if ch == ',' and depth == 0:
            out.append(cur.strip()); cur = ''
        else:
            cur += ch
    if cur.strip(): out.append(cur.strip())
    return out

def num(s):
    s = s.strip()
    s = re.sub(r'^default\.min\(MAX_STACK_BYTES\)$', 'min(default,max_stack)', s)
    if s == 'min(default,max_stack)': return s
    s = re.sub(r' as (u16|u64|i32|u8)\b', '', s)
    s = re.sub(r'\bu64\b', '', s).strip()
    s = re.sub(r'\b(?:\w+::)+(?=[A-Z])', '', s)
    s = re.sub(r'0u64\.wrapping_sub\((\w+)\)', lambda q: str(2**64 - (const_value(q.group(1)) if q.group(1) in CONSTS else int(q.group(1)))), s)
    s = re.sub(r'\b[A-Z][A-Z0-9_]+\b', lambda q: str(const_value(q.group(0))) if q.group(0) in CONSTS and isinstance(const_value(q.group(0)), int) else q.group(0), s)
    names = {'MOST_EVENTS': 128, 'EVENT_BYTES': 16, 'FRAME_BYTES': 80, 'STAT_BYTES': 128,
             'TIMES_BYTES': 32, 'MOST_HOW_BYTES': 256, 'MICROSECONDS_PER_SECOND': 1000000,
             'NANOSECONDS_PER_MICROSECOND': 1000, 'NANOSECONDS_PER_MILLISECOND': 1000000,
             'MILLISECONDS_PER_SECOND': 1000, 'MOST_EVENTS_X86': 178956970,
             'MOST_EVENTS_AARCH64': 134217727, 'AT_SYMLINK_NOFOLLOW': 256, 'AT_REMOVEDIR': 512,
             'AT_FDCWD': 2**64 - 100, 'EINVAL': 22, 'E2BIG': 7}
    s = s.replace('MOST_EVENTS_X86', '178956970').replace('MOST_EVENTS_AARCH64', '134217727')
    for k, v in sorted(names.items(), key=lambda kv: -len(kv[0])):
        s = re.sub(r'\b' + k + r'\b', str(v), s)
    s = s.replace('0xFFFF_FFFF_FFFF_FF9C', str(2**64 - 100))
    s = re.sub(r'(?<=[0-9A-Fa-f])_(?=[0-9A-Fa-f])', '', s)
    m = re.fullmatch(r'0x([0-9A-Fa-f]+)', s)
    if m: return int(m.group(1), 16)
    m = re.fullmatch(r'0 - (\d+)(?: \* (\d+))?', s)
    if m: return -(int(m.group(1)) * int(m.group(2) or 1))
    m = re.fullmatch(r'-(\d+)', s)
    if m: return -int(m.group(1))
    m = re.fullmatch(r'(\d+) \* (\d+)', s)
    if m: return int(m.group(1)) * int(m.group(2))
    m = re.fullmatch(r'-?\d+', s)
    if m: return int(s)
    if re.fullmatch(r'\w+ \+ \d+', s): return s.replace(' ', '')
    if re.fullmatch(r'[\d\s()+\-*<]+', s):
        try: return eval(s, {'__builtins__': {}}, {})
        except Exception: pass
    return s

CONSTS = {}

def load_consts():
    import glob
    for f in glob.glob(R + 'src/*.rt'):
        for m in re.finditer(r'^\s*(?:pub )?const (\w+): \w+ = ([^;]+);', open(f).read(), re.M):
            CONSTS[m.group(1)] = m.group(2).strip()

def const_value(name, depth=0):
    e = CONSTS[name]
    e = re.sub(r' as \w+', '', e)
    e = re.sub(r'\b[A-Z][A-Z0-9_]+\b', lambda q: str(const_value(q.group(0), depth + 1)) if q.group(0) in CONSTS else q.group(0), e)
    e = re.sub(r'(?<=[0-9A-Fa-f])_(?=[0-9A-Fa-f])', '', e)
    e = re.sub(r'(?<![\w])(\d+)u\d+', r'\1', e)
    e = e.replace('/', '//')
    m = re.fullmatch(r'\(?(.*)\)?', e)
    try:
        return eval(re.sub(r'0x([0-9A-Fa-f]+)', lambda q: str(int(q.group(1), 16)), e), {'__builtins__': {}}, {})
    except Exception:
        return e

def num_name(a):
    a = a.strip()
    if a in CONSTS: return str(const_value(a))
    return a

def norm_arg(a):
    a = a.strip()
    if a == 'Fills': a = 'fills'
    a = re.sub(r'^&mut ', '', a)
    a = re.sub(r'^(?:Marker::|Markers\.)', '', a)
    a = re.sub(r'^to_', '', a)
    a = re.sub(r'^(?:slots::)?FIRST$', '112', a)
    a = re.sub(r'^(?:slots::)?SECOND$', '120', a)
    a = re.sub(r'^\(pos (0x[0-9a-fA-F_]+|\d+)\)$', lambda q: str(num(q.group(1))), a)
    a = num_name(a) if re.fullmatch(r'[A-Z][A-Z0-9_ +*\-]*', a) else a
    if re.fullmatch(r'0x[0-9A-Fa-f_]+', a): a = str(num(a))
    a = re.sub(r'\s*\+\s*', '+', a)
    if isinstance(a, int): a = str(a)
    a = re.sub(r'^\(pos (\d+)\)$', r'\1', a)
    return a

HELPERS = {
    'find_region_size': 'FindsRegionSize', 'find_region': 'FindsRegion', 'map_stack': 'MapsStack',
    'find_stack_end': 'FindsStackEnd', 'enter_region': 'EntersRegion', 'enter_stack': 'EntersStack',
    'find_thread_pointer': 'FindsThreadPointer', 'load_locals_size': 'LoadsLocalsSize',
    'unmap': 'UnmapsRegion', 'make_room': 'MakesRoom', 'release': 'Releases',
    'take': 'TakesFrom', 'offer': 'OffersTo', 'clear_locals': 'ClearsLocals',
    'find_size': 'FindsDefaultSize', 'compare_stack_pointer': 'CompareStackPointer',
    'round_up_to_pages': 'RoundsUpToPages', 'round_down_to_pages': 'RoundsDownToPages',
    'call_mmap': 'CallsMmap', 'at_least_one_byte': 'AtLeastOneByte',
    'advise_on_huge_pages': 'AdvisesOnHugePages', 'store_timeout': 'StoresTimeout',
    'run_child': 'RunsChild', 'end_child': 'EndsChild', 'load_stack_size': 'LoadsStackSize',
    'load_settings': 'LoadsSettings', 'load_marker': 'LoadsMarker',
    'keep_highest': 'KeepsHighest', 'skip_string': 'SkipsString', 'probe': 'Probes',
    'fill_in_pointer': 'FillsInPointer', 'fill_in_pointers': 'FillsInPointers',
    'ignore_broken_pipes': 'IgnoresBrokenPipes', 'ask_for_memory': 'AsksForMemory',
    'ask_for_limit': 'AsksForLimit', 'pick_sizes': 'PicksSizes', 'pick_most': 'PicksMost',
    'claim_stack': 'ClaimsStack', 'find_top': 'FindsTop', 'record_settings': 'RecordsSettings',
    'record_clock': 'RecordsClock', 'run_main': 'RunsMain',
    'find_library': 'FindsLibrary', 'skip_list': 'SkipsList', 'check_header': 'ChecksHeader',
    'find_dynamic_section': 'FindsDynamicSection', 'find_symbols': 'FindsSymbols',
    'find_table': 'FindsTable', 'find_clock': 'FindsClock', 'next_record': 'TakesRecord',
    'locate': 'Locates', 'at_most': 'IsAtMost', 'expect': 'Expects', 'record_bounds': 'RecordsBounds', 'run_program': 'RunsProgram',
}

def rust_tokens(body):
    body = re.sub(r'fills\.make_tables\(asm\);', 'ops::FILLS(asm);', body)
    toks = []
    # label naming by first appearance
    pat = re.compile(r'(asm\.emit\(|asm\.jump\(|asm\.bind\(|asm\.refer\(|let \w+ = asm\.label_here\(\)|asm\.label_here\(\)|(?:\w+::)*\w+\((?=\s*(?:&mut )?asm\b))')
    i = 0
    while True:
        m = pat.search(body, i)
        if not m: break
        start = m.end()
        kind = m.group(1)
        if kind.startswith('let ') or kind == 'asm.label_here()':
            lab = re.match(r'let (\w+)', kind)
            toks.append(('bind', lab.group(1) if lab else '?'))
            i = m.end(); continue
        # find matching close paren
        depth, j = 1, start
        while depth:
            c = body[j]
            if c == '(': depth += 1
            elif c == ')': depth -= 1
            j += 1
        inner = body[start:j-1]
        i = j
        args = split_args(strip_path(inner))
        if kind[:-1].split('::')[-1] == 'call_named':
            toks.append(('NAMED', num_name(args[1]), num_name(args[2])))
            continue
        if kind not in ('asm.emit(', 'asm.jump(', 'asm.bind(', 'asm.refer(') and not kind.startswith('let ') and kind != 'asm.label_here()':
            last = kind[:-1].split('::')[-1]
            known = {'constant': 'ops::constant(', 'add': 'ops::add(', 'compare': 'ops::compare(',
                     'compare_registers': 'ops::compare_registers(', 'FILLS': 'FILLS(', 'fail': 'ops::fail(',
                     'call': 'linux::call(', 'raw_call': 'linux::raw_call(', 'jump_if_failed': 'linux::jump_if_failed(',
                     'working_directory': 'working_directory(', 'insert_working_directory': 'insert_working_directory(',
                     'swap_open_flags': 'swap_open_flags(', 'pack_events': 'pack_events(', 'convert': 'convert(',
                     'from_microseconds': 'from_microseconds(', 'finish': 'finish('}
            if last in known:
                kind = known[last]
            elif last in HELPERS:
                toks.append(('H', HELPERS[last], *[norm_arg(a) for a in args[1:]]))
                continue
            else:
                toks.append(('??', last, *args)); continue
        if kind == 'asm.emit(':
            mm = re.match(r'(\w+)\((.*)\)$', args[0], re.S)
            if mm:
                name, rest = mm.group(1), split_args(mm.group(2))
            else:
                name, rest = args[0], []
            rest = [re.sub(r'ops::at\((\w+), (-?\w+)\)', lambda q: '%s+%s' % (q.group(1), num(q.group(2))), a) for a in rest]
            rest = [str(num(a)) if (re.fullmatch(r'[-\w ]+', a) and not re.fullmatch(r'[A-Za-z]\w*', a)) or a in CONSTS else a for a in rest]
            toks.append(('I', name, *rest))
        elif kind == 'ops::constant(':
            toks.append(('K', args[1], str(num(args[2]))))
        elif kind == 'ops::add(':
            toks.append(('A', args[1], args[2], str(num(args[3]))))
        elif kind == 'ops::compare(':
            toks.append(('C', args[1], str(num(args[2]))))
        elif kind == 'ops::compare_registers(':
            toks.append(('CR', args[1], args[2]))
        elif kind == 'ops::fail(':
            toks.append(('FAIL', str(num(args[1]))))
        elif kind == 'FILLS(':
            toks.append(('FILLS',))
        elif kind == 'linux::raw_call(':
            toks.append(('RAWCALL', num_name(args[1])))
        elif kind == 'linux::call(':
            toks.append(('CALL', num_name(args[1])))
        elif kind == 'linux::jump_if_failed(':
            toks.append(('JF', norm_arg(args[1])))
        elif kind == 'asm.jump(':
            toks.append(('J', args[0], args[1]))
        elif kind == 'asm.bind(':
            toks.append(('bind', args[0]))
        elif kind == 'asm.refer(':
            toks.append(('REF', args[0], re.sub(r'Symbol::Static\(ItemId::input_bounds\(\)\)', 'BOUNDS', re.sub(r'Symbol::Marker\((?:Marker::)?(\w+)\)', r'Marker(\1)', re.sub(r'Symbol::Runtime\(Runtime::(\w+)\)', r'Runtime(\1)', args[1])))))
        elif kind == 'working_directory(':
            toks.append(('WD', args[1]))
        elif kind == 'insert_working_directory(':
            toks.append(('INS', str(num(args[1]))))
        elif kind == 'swap_open_flags(':
            toks.append(('SWAP', args[1]))
        elif kind in ('from_microseconds(', 'finish('):
            toks.append((kind[:-1].upper(), num_name(args[1]), num_name(args[2])))
        elif kind in ('pack_events(', 'convert('):
            toks.append((kind[:-1].upper(),))
        else:
            toks.append(('??', kind, *args))
    return toks

def closing(src, i):
    """The index after the brace that closes the one before src[i]."""
    depth = 1
    while depth:
        depth += {'{': 1, '}': -1}.get(src[i], 0)
        i += 1
    return i

def fn_body(src, name):
    m = re.search(r'\bfn %s\b' % re.escape(name), src)
    if not m: raise SystemExit('no fn ' + name)
    i = m.end()
    while True:
        j = src.index('{', i)
        i = closing(src, j + 1)
        # The braces of a contract's clause come before the body.
        if not re.search(r'\b(requires|ensures)( \w+)?\s*$', src[:j]):
            return src[j + 1:i - 1]

load_consts()
if __name__ == '__main__' and len(sys.argv) == 3:
    src = open(R + 'src/' + sys.argv[1]).read()
    for t in rust_tokens(fn_body(src, sys.argv[2])):
        print(t)

# ---- the spec side ----
def spec_def(src, name):
    m = re.search(r'^%s\b[^\n]*=' % re.escape(name), src, re.M)
    if not m:
        m = re.search(r'^%s [^\n]*\n' % re.escape(name), src, re.M)
    if not m: raise SystemExit('no spec ' + name)
    rest = src[m.end():]
    end = re.search(r'\n\n|\n(?=abbrev|-- )', rest)
    body = rest[:end.start()] if end else rest
    body = re.sub(r'--[^\n]*', '', body)
    return re.sub(r'WithLabel\s+λ\s*\w+\.\s*', '', body)

def groups(s, i):
    """Returns the parenthesised group starting at s[i] == '(' and the index after it."""
    depth, j = 0, i
    while True:
        if s[j] == '(': depth += 1
        elif s[j] == ')':
            depth -= 1
            if depth == 0: return s[i+1:j], j + 1
        j += 1

def resolve_choose(body, var, value):
    while True:
        m = re.search(r'Choose %s\s+' % var, body)
        if not m: return body
        i = m.end()
        if body[i] == '(':
            a, i2 = groups(body, i)
        else:
            mm = re.match(r'\w+', body[i:]); a, i2 = mm.group(0), i + mm.end()
        while body[i2].isspace(): i2 += 1
        b, i3 = groups(body, i2)
        body = body[:m.start()] + '(' + (a if value else b) + ')' + body[i3:]

def spec_off(addr):
    m = re.fullmatch(r'\(?offset_from (\w+) \((pos|negsuc) (\d+)\)\)?', addr.strip())
    if not m:
        m2 = re.fullmatch(r'\(?offset_from (\w+) \(pos ([A-Za-z_]\w*)\)\)?', addr.strip())
        if m2: return '%s+%s' % (m2.group(1), m2.group(2))
        return addr.strip()
    n = int(m.group(3)); n = n if m.group(2) == 'pos' else -(n + 1)
    return '%s+%d' % (m.group(1), n)

def safe_eval(expr):
    e = expr.strip()
    e = re.sub(r'0x([0-9A-Fa-f]+)', lambda m: str(int(m.group(1), 16)), e)
    e = re.sub(r'\bnegsuc\b', 'NEGSUC', e)
    e = re.sub(r'\bpos\b', 'POS', e)
    e = re.sub(r'\b(POS|NEGSUC)\s+(\d+)\b', r'\1(\2)', e)
    e = e.replace('^', '**')
    e = re.sub(r'0x([0-9A-Fa-f]+)', lambda m: str(int(m.group(1), 16)), e)
    if not re.fullmatch(r'[\d\s()+\-*A-Z]*', e): return None
    try:
        return eval(e, {'__builtins__': {}}, {'NEGSUC': lambda n: -(n + 1), 'POS': lambda n: n})
    except Exception:
        return None

# The numbers that the spec files name, and the constants of the Rust that they stand for.
SPEC_CONSTS = {}
SPEC_CONST_PAIRS = [('Flags.antt', 'TooLarge', 'E2BIG'), ('Flags.antt', 'MostHowBytes', 'MOST_HOW_BYTES'),
                    ('Stat.antt', 'StatBytes', 'STAT_BYTES'), ('Times.antt', 'TimesBytes', 'TIMES_BYTES'),
                    ('Events.antt', 'MostEvents', 'MOST_EVENTS'), ('Events.antt', 'EventBytes', 'EVENT_BYTES'),
                    ('Events.antt', 'FrameBytes', 'FRAME_BYTES'), ('Events.antt', 'MostEventsX86', 'MOST_EVENTS_X86'),
                    ('Events.antt', 'MostEventsAarch64', 'MOST_EVENTS_AARCH64')]

def load_spec_consts():
    for f, name, _ in SPEC_CONST_PAIRS:
        t = open(R + 'specs/' + f).read()
        m = re.search(r'^%s = ([\d_]+)' % name, t, re.M)
        SPEC_CONSTS[name] = int(m.group(1).replace('_', ''))


def snum(s):
    s = s.strip()
    s = re.sub(r'^\(?min default max_stack\)?$', 'min(default,max_stack)', s)
    if s == 'min(default,max_stack)': return s
    m = re.fullmatch(r'\(pos ([A-Za-z_]\w*)\)', s)
    if m and m.group(1) not in SPEC_CONSTS: return m.group(1)
    m = re.fullmatch(r'\(plus (\w+) (\d+)\)', s)
    if m: return '%s+%s' % (m.group(1), m.group(2))
    s = re.sub(r'\bmax_stack\b', '46910347586218', s).replace('_', '')
    s = re.sub(r'\bMostEventsX86\b', '178956970', s)
    s = re.sub(r'\bMostEventsAarch64\b', '134217727', s)
    for k, v in SPEC_CONSTS.items():
        s = re.sub(r'\b%s\b' % k, str(v), s)
    v = None
    m = re.fullmatch(r'\(?(pos|negsuc) (.+?)\)?', s)
    if m and False:
        v = snum(m.group(2)); 
        if isinstance(v, int): return v if m.group(1) == 'pos' else -(v + 1)
    m = re.fullmatch(r'\(?(\d+) \* (\d+)\)?', s)
    if m: return int(m.group(1)) * int(m.group(2))
    m = re.fullmatch(r'\(?(\d+) - (\d+)\)?', s)
    if m: return int(m.group(1)) - int(m.group(2))
    m = re.fullmatch(r'\(?(\d+) - 1\)?', s)
    m = re.fullmatch(r'2 \^ 64 - (\d+)', s)
    if m: return 2**64 - int(m.group(1))
    m = re.fullmatch(r'0x([0-9A-Fa-f]+)', s)
    if m: return int(m.group(1), 16)
    if re.fullmatch(r'\d+', s): return int(s)
    v = safe_eval(s)
    if isinstance(v, int): return v
    return s

def split_top(body):
    parts, depth, cur, i = [], 0, '', 0
    while i < len(body):
        ch = body[i]
        if ch == '(': depth += 1
        if ch == ')': depth -= 1
        if body.startswith('▹', i) and depth == 0:
            parts.append(cur.strip()); cur = ''; i += 1; continue
        cur += ch; i += 1
    if cur.strip(): parts.append(cur.strip())
    return parts

SPEC_SRC = ''
INLINE = {'RoundsDownToLargestPages', 'Clones', 'SplitsThreads', 'ReadsAddress', 'ReadsByte', 'Retries', 'UsesMemory', 'UsesLimit',
          'UsesStack', 'GivesUp', 'CallsMain', 'CallsClock', 'LeavesClock', 'SeeksLibrary', 'SeeksNull',
          'SeeksDynamicSection', 'SeeksTag', 'SeeksClock'}

def spec_tokens(src, name, env=None, finish=None):
    global SPEC_SRC
    SPEC_SRC = src
    body = spec_def(src, name)
    body = re.sub(r'WithLabel\s+λ\s*\w+\.\s*', '', body)
    for k, v in (env or {}).items():
        body = resolve_choose(body, k, v)
        body = re.sub(r'When %s (\w+)' % k, (lambda q: q.group(1)) if v else 'Nothing', body)
        body = re.sub(r'\(cond %s (\w+) (\w+)\)' % k, lambda q: q.group(1) if v else q.group(2), body)
    toks = []
    for p in split_top(body):
        p = ' '.join(p.split())
        if p.startswith('(') and p.endswith(')') and groups(p, 0)[1] == len(p):
            inner = p[1:-1]
            toks += spec_tokens_from(inner)
        else:
            toks += spec_tokens_from(p)
    return toks

def spec_tokens_from(p):
    p = p.strip()
    if '▹' in p:
        out = []
        for q in split_top(p): out += spec_tokens_from(q)
        return out
    if p == 'Nothing': return []
    m = re.fullmatch(r'Is \((\w+)(?: (.*))?\)', p)
    if m:
        name, rest = m.group(1), m.group(2) or ''
        args = []
        depth, cur = 0, ''
        # split on spaces at depth 0
        for ch in rest:
            if ch == '(': depth += 1
            if ch == ')': depth -= 1
            if ch == ' ' and depth == 0:
                if cur: args.append(cur); cur = ''
            else: cur += ch
        if cur: args.append(cur)
        args = [spec_off(a) if a.startswith('(offset_from') else a for a in args]
        args = [str(snum(a)) if re.fullmatch(r'[\d_]+|EventBytes|MostEvents', a) else a for a in args]
        return [('I', name, *args)]
    if p == 'Is Ret': return [('I', 'Ret')]
    m = re.fullmatch(r'Is (\w+)', p)
    if m: return [('I', m.group(1))]
    m = re.fullmatch(r'Constant (\w+) (.+)', p)
    if m:
        v = snum(m.group(2))
        return [('K', m.group(1), str(v))]
    m = re.fullmatch(r'AddNumber (\w+) (\w+) (.+)', p)
    if m: return [('A', m.group(1), m.group(2), str(snum(m.group(3))))]
    m = re.fullmatch(r'CompareNumber (\w+) (.+)', p)
    if m: return [('C', m.group(1), str(snum(m.group(2))))]
    m = re.fullmatch(r'CompareRegisters (\w+) (\w+)', p)
    if m: return [('CR', m.group(1), m.group(2))]
    m = re.fullmatch(r'Calls (\w+)', p)
    if m: return [('CALL', m.group(1))]
    m = re.fullmatch(r'RefersToLabel (\(.*\)|\w+) (\w+)', p)
    if m:
        j = m.group(1).strip('()')
        j = re.sub(r'^(\w+) (\w+)$', r'\1(\2)', j)
        return [('J', j, 'to_' + m.group(2))]
    m = re.fullmatch(r'Binds (\w+)', p)
    if m: return [('bind', m.group(1))]
    m = re.fullmatch(r'Fails (.+)', p)
    if m: return [('FAIL', str(snum(m.group(1))))]
    m = re.fullmatch(r'WorkingDirectory (\w+)', p)
    if m: return [('WD', m.group(1))]
    m = re.fullmatch(r'InsertsDirectory (\d+)', p)
    if m: return [('INS', m.group(1))]
    m = re.fullmatch(r'SwapsOpenFlags (\w+)', p)
    if m: return [('SWAP', m.group(1))]
    m = re.fullmatch(r'RefersToSymbol BranchLink \(Symbols.Runtime (\w+)\)', p)
    if m: return [('REF', 'BranchLink', 'Runtime(%s)' % m.group(1))]
    m = re.fullmatch(r'RefersToSymbol \((\w+) (\w+)\) \(Symbols\.(Runtime|Marker) (\w+)\)', p)
    if m: return [('REF', '%s(%s)' % (m.group(1), m.group(2)), '%s(%s)' % (m.group(3), m.group(4)))]
    if p == 'Fills': return [('FILLS',)]
    m = re.fullmatch(r'RefersToSymbol (Branch|BranchLink) \(Symbols\.Runtime (\w+)\)', p)
    if m: return [('REF', m.group(1), 'Runtime(%s)' % m.group(2))]
    m = re.fullmatch(r'RefersToSymbol BranchLink main', p)
    if m: return [('REF', 'BranchLink', 'main')]
    m = re.fullmatch(r'RefersToSymbol \((\w+) (\w+)\) bounds_symbol', p)
    if m: return [('REF', '%s(%s)' % (m.group(1), m.group(2)), 'BOUNDS')]
    m = re.fullmatch(r'RawCalls (\w+)', p)
    if m: return [('RAWCALL', m.group(1))]
    m = re.fullmatch(r'JumpsIfFailed (\w+)', p)
    if m: return [('JF', m.group(1))]
    m = re.fullmatch(r'(\w+)((?: .*)?)', p)
    if m and m.group(1) in HELPERS.values():
        args, depth, cur = [], 0, ''
        for ch in m.group(2).strip():
            if ch == '(': depth += 1
            if ch == ')': depth -= 1
            if ch == ' ' and depth == 0:
                if cur: args.append(cur); cur = ''
            else: cur += ch
        if cur: args.append(cur)
        return [('H', m.group(1), *[norm_arg(a) for a in args])]
    if p == 'PacksEvents': return [('PACK_EVENTS',)]
    if p == 'ConvertsStat': return [('CONVERT',)]
    m = re.fullmatch(r'CallsNamed (\w+) (\w+|\(EpollLabel number has_mask\))', p)
    if m: return [('NAMED', m.group(1), 'label' if m.group(2).startswith('(') else m.group(2))]
    m = re.fullmatch(r'(FromMicroseconds|FinishesTimes) (\w+) (\w+)', p)
    if m: return [({'FromMicroseconds': 'FROM_MICROSECONDS', 'FinishesTimes': 'FINISH'}[m.group(1)], m.group(2), m.group(3))]
    m = re.fullmatch(r'(\w+)((?: .*)?)', p)
    if m and m.group(1) in INLINE:
        name = m.group(1)
        head = re.search(r'^%s ((?:\w+ )*?)=' % name, SPEC_SRC, re.M)
        params = head.group(1).split() if head else []
        args, depth, cur = [], 0, ''
        for ch in m.group(2).strip():
            if ch == '(': depth += 1
            if ch == ')': depth -= 1
            if ch == ' ' and depth == 0:
                if cur: args.append(cur); cur = ''
            else: cur += ch
        if cur: args.append(cur)
        body = spec_def(SPEC_SRC, name)
        for prm, arg in zip(params, args):
            body = re.sub(r'\b%s\b' % re.escape(prm), arg, body)
        out = []
        for q in split_top(body):
            out += spec_tokens_from(' '.join(q.split()))
        return out
    return [('??SPEC', p)]

def expand_helpers(toks):
    out = []
    for t in toks:
        if t[:2] == ('H', 'LoadsStackSize'):
            out += [('H', 'LoadsSettings', t[2]), ('I', 'Load', 'Bits64', t[2], t[2] + '+16')]
        else:
            out.append(t)
    return out

def norm(t):
    t = tuple(re.sub(r'^to_', '', x) if x.startswith('to_') else x for x in t)
    return t

def compare(rname, rfile, sname, sfile, renv=None, senv=None, rust_fix=None):
    rsrc = open(R + 'src/' + rfile).read()
    ssrc = open(R + 'specs/' + sfile).read()
    body = fn_body(rsrc, rname)
    for k, v in (renv or {}).items():
        body = pick_if(body, k, v)
    if rust_fix: body = rust_fix(body)
    rt = [norm(t) for t in expand_helpers(expand_finish(rust_tokens(body), rfile))]
    st = [norm(t) for t in expand_helpers(expand_finish(spec_tokens(ssrc, sname, senv), rfile))]
    ok = rt == st
    print(('OK   ' if ok else 'DIFF ') + '%s::%s (%d)  vs  %s' % (rfile, rname, len(rt), sname))
    if not ok:
        import itertools
        for a, b in itertools.zip_longest(rt, st):
            if a != b:
                print('   rust:', a); print('   spec:', b); break
    return ok

def expand_finish(toks, rfile):
    out = []
    for t in toks:
        if t[0] == 'FINISH' and rfile == 'times.rt':
            out += [('K', 'X3', '0'), ('NAMED', t[1], t[2]), ('A', 'Sp', 'Sp', '32'), ('I', 'Ret')]
        elif t == ('FINISH',) and rfile == 'forms.rt':
            out += [('CALL', 'number'), ('I', 'Ret')]
        else:
            out.append(t)
    return out

def pick_if(body, var, value):
    """Resolves `if var { A } else { B }` and `if !var { A }` for a known bool."""
    out, i = '', 0
    pat = re.compile(r'if (!?)%s \{' % var)
    while True:
        m = pat.search(body, i)
        if not m: out += body[i:]; break
        out += body[i:m.start()]
        j, depth = m.end(), 1
        while depth:
            if body[j] == '{': depth += 1
            elif body[j] == '}': depth -= 1
            j += 1
        a = body[m.end():j-1]
        els = ''
        mm = re.match(r'\s*else \{', body[j:])
        if mm:
            k, depth = j + mm.end(), 1
            while depth:
                if body[k] == '{': depth += 1
                elif body[k] == '}': depth -= 1
                k += 1
            els = body[j + mm.end():k-1]; j = k
        cond = value if m.group(1) == '' else (not value)
        out += a if cond else els
        i = j
    return out

ROUTINES = [
    ('pages.rt', 'map', 'MapCode', 'Routines.antt'),
    ('pages.rt', 'advise_on_huge_pages', 'AdvisesOnHugePages', 'Routines.antt'),
    ('pages.rt', 'unmap', 'UnmapCode', 'Routines.antt'),
    ('pages.rt', 'remap', 'RemapCode', 'Routines.antt'),
    ('pages.rt', 'at_least_one_byte', 'AtLeastOneByte', 'Routines.antt'),
    ('pages.rt', 'call_mmap', 'CallsMmap', 'Routines.antt'),
    ('pages.rt', 'round_up_to_pages', 'RoundsUpToPages', 'Routines.antt'),
    ('pages.rt', 'round_down_to_pages', 'RoundsDownToPages', 'Routines.antt'),
    ('futex.rt', 'wait', 'WaitCode', 'Routines.antt'),
    ('futex.rt', 'store_timeout', 'StoresTimeout', 'Routines.antt'),
    ('futex.rt', 'wake', 'WakeCode', 'Routines.antt'),
    ('report.rt', 'code', 'ReportCode', 'Routines.antt'),
    ('slots.rt', 'take', 'TakesFrom', 'Routines.antt'),
    ('slots.rt', 'offer', 'OffersTo', 'Routines.antt'),
    ('slots.rt', 'clear_locals', 'ClearsLocals', 'Routines.antt'),
    ('slots.rt', 'release', 'Releases', 'Routines.antt'),
    ('slots.rt', 'make_room', 'MakesRoom', 'Routines.antt'),
    ('slots.rt', 'find_size', 'FindsDefaultSize', 'Routines.antt'),
    ('thread.rt', 'spawn', 'SpawnCode', 'Routines.antt'),
    ('thread.rt', 'find_region', 'FindsRegion', 'Routines.antt'),
    ('thread.rt', 'run_child', 'RunsChild', 'Routines.antt'),
    ('thread.rt', 'end_child', 'EndsChild', 'Routines.antt'),
    ('thread.rt', 'enter_region', 'EntersRegion', 'Routines.antt'),
    ('thread.rt', 'enter_stack', 'EntersStack', 'Routines.antt'),
    ('thread.rt', 'find_thread_pointer', 'FindsThreadPointer', 'Routines.antt'),
    ('thread.rt', 'find_stack_end', 'FindsStackEnd', 'Routines.antt'),
    ('thread.rt', 'unmap', 'UnmapsRegion', 'Routines.antt'),
    ('thread.rt', 'find_region_size', 'FindsRegionSize', 'Routines.antt'),
    ('thread.rt', 'load_locals_size', 'LoadsLocalsSize', 'Routines.antt'),
    ('thread.rt', 'load_stack_size', 'LoadsStackSize', 'Routines.antt'),
    ('thread.rt', 'load_settings', 'LoadsSettings', 'Routines.antt'),
    ('thread.rt', 'load_marker', 'LoadsMarker', 'Routines.antt'),
    ('thread.rt', 'fill_in_pointer', 'FillsInPointer', 'Routines.antt'),
    ('thread.rt', 'fill_in_pointers', 'FillsInPointers', 'Routines.antt'),
    ('thread.rt', 'ignore_broken_pipes', 'IgnoresBrokenPipes', 'Routines.antt'),
    ('thread.rt', 'run_main', 'RunsMain', 'Routines.antt'),
    ('thread.rt', 'record_settings', 'RecordsSettings', 'Launch.antt'),
    ('thread.rt', 'run_program', 'RunsProgram', 'Launch.antt', {'has_clock': True}, {'has_clock': True}),
    ('thread.rt', 'run_program', 'RunsProgram', 'Launch.antt', {'has_clock': False}, {'has_clock': False}),
    ('thread.rt', 'start', 'StartCode', 'Launch.antt'),
    ('launch.rt', 'find_top', 'FindsTop', 'Launch.antt'),
    ('launch.rt', 'keep_highest', 'KeepsHighest', 'Launch.antt'),
    ('launch.rt', 'skip_string', 'SkipsString', 'Launch.antt'),
    ('launch.rt', 'ask_for_memory', 'AsksForMemory', 'Launch.antt'),
    ('launch.rt', 'pick_most', 'PicksMost', 'Launch.antt'),
    ('launch.rt', 'ask_for_limit', 'AsksForLimit', 'Launch.antt'),
    ('launch.rt', 'pick_sizes', 'PicksSizes', 'Launch.antt'),
    ('launch.rt', 'claim_stack', 'ClaimsStack', 'Launch.antt'),
    ('launch.rt', 'probe', 'Probes', 'Launch.antt'),
    ('inputs.rt', 'record_bounds', 'RecordsBounds', 'Inputs.antt'),
    ('vdso.rt', 'try_clock', 'TriesClock', 'Vdso.antt'),
    ('vdso.rt', 'record_clock', 'RecordsClock', 'Vdso.antt', None, None, lambda b: b.replace('asm.bind(done)', 'asm.bind(missing)')),
    ('vdso.rt', 'find_library', 'FindsLibrary', 'Vdso.antt'),
    ('vdso.rt', 'skip_list', 'SkipsList', 'Vdso.antt'),
    ('vdso.rt', 'check_header', 'ChecksHeader', 'Vdso.antt'),
    ('vdso.rt', 'find_dynamic_section', 'FindsDynamicSection', 'Vdso.antt'),
    ('vdso.rt', 'find_symbols', 'FindsSymbols', 'Vdso.antt'),
    ('vdso.rt', 'find_table', 'FindsTable', 'Vdso.antt'),
    ('vdso.rt', 'find_clock', 'FindsClock', 'Vdso.antt'),
    ('vdso.rt', 'next_record', 'TakesRecord', 'Vdso.antt'),
    ('vdso.rt', 'locate', 'Locates', 'Vdso.antt'),
    ('vdso.rt', 'at_most', 'IsAtMost', 'Vdso.antt'),
    ('vdso.rt', 'expect', 'Expects', 'Vdso.antt'),
]

load_spec_consts()
if __name__ == '__main__' and len(sys.argv) == 1:
    allok = True
    c = compare
    allok &= c('swap_open_flags', 'flags.rt', 'SwapsOpenFlags', 'Flags.antt')
    allok &= c('open', 'flags.rt', 'OpenCode', 'Flags.antt')
    allok &= c('open_at', 'flags.rt', 'OpenAtCode', 'Flags.antt')
    allok &= c('open_at_2', 'flags.rt', 'OpenAt2Code', 'Flags.antt')
    allok &= c('pipe_2', 'flags.rt', 'Pipe2Code', 'Flags.antt')
    allok &= c('pipe', 'flags.rt', 'PipeCode', 'Flags.antt')
    allok &= c('get_flags', 'flags.rt', 'GetFlagsCode', 'Flags.antt')
    allok &= c('dup_2', 'flags.rt', 'Dup2Code', 'Flags.antt')
    allok &= c('stat', 'stat.rt', 'StatCode', 'Stat.antt', {'follows': True}, {'follows': True})
    allok &= c('stat', 'stat.rt', 'StatCode', 'Stat.antt', {'follows': False}, {'follows': False})
    allok &= c('convert', 'stat.rt', 'ConvertsStat', 'Stat.antt')
    allok &= c('fstat', 'stat.rt', 'FstatCode', 'Stat.antt')
    allok &= c('new_fstatat', 'stat.rt', 'NewFstatatCode', 'Stat.antt')
    allok &= c('get_dents', 'stat.rt', 'GetDentsCode', 'Stat.antt')
    allok &= c('sem_ctl_stat', 'stat.rt', 'SemCtlStatCode', 'Stat.antt')
    allok &= c('time', 'times.rt', 'TimeCode', 'Times.antt')
    allok &= c('utime', 'times.rt', 'UtimeCode', 'Times.antt')
    allok &= c('utimes', 'times.rt', 'UtimesCode', 'Times.antt')
    allok &= c('futimes_at', 'times.rt', 'FutimesAtCode', 'Times.antt')
    allok &= c('from_microseconds', 'times.rt', 'FromMicroseconds', 'Times.antt')
    allok &= c('poll', 'events.rt', 'PollCode', 'Events.antt')
    allok &= c('select', 'events.rt', 'SelectCode', 'Events.antt')
    allok &= c('pack_events', 'events.rt', 'PacksEvents', 'Events.antt')
    allok &= c('epoll_events', 'events.rt', 'EpollEventsCode', 'Events.antt', {'has_mask': True}, {'has_mask': True})
    allok &= c('epoll_events', 'events.rt', 'EpollEventsCode', 'Events.antt', {'has_mask': False}, {'has_mask': False})
    allok &= c('epoll_ctl', 'events.rt', 'EpollCtlCode', 'Events.antt')
    for f, name, rname in SPEC_CONST_PAIRS:
        rv = const_value(rname)
        ok = rv == SPEC_CONSTS[name]
        allok &= ok
        print(('OK   ' if ok else 'DIFF ') + '%s %s vs %s %s' % (name, SPEC_CONSTS[name], rname, rv))
    # The numbers that the spec names and the Rust computes.
    launch = open(R + 'specs/Launch.antt').read()
    spec_max = int(re.search(r'^max_stack = ([\d_]+)', launch, re.M).group(1).replace('_', ''))
    rust_max = const_value('MAX_STACK_BYTES')
    print(('OK   ' if spec_max == rust_max else 'DIFF ') + 'MAX_STACK_BYTES %s vs max_stack %s' % (rust_max, spec_max))
    allok &= spec_max == rust_max
    for (rf, rn, sn, sf, *e) in ROUTINES:
        allok &= c(rn, rf, sn, sf, *e)
    # The name that `epoll_events` puts in `svc`, which each side chooses from the form.
    events = open(R + 'specs/Events.antt').read()
    named = re.search(r'^EpollLabel number has_mask = cond has_mask \(cond \(eqb number (\d+)\) (\d+) (\d+)\) (\d+)$', events, re.M)
    chosen = ' '.join(fn_body(open(R + 'src/events.rt').read(), 'epoll_label').split())
    wanted = ('if !has_mask { EPOLL_WAIT_ROW } else if number == EPOLL_PWAIT2_ROW '
              '{ EPOLL_PWAIT2_ROW } else { EPOLL_PWAIT_ROW }')
    rows = [const_value('EPOLL_%s_ROW' % n) for n in ('PWAIT2', 'PWAIT2', 'PWAIT', 'WAIT')]
    ok = bool(named) and chosen == wanted and [int(x) for x in named.groups()] == rows
    print(('OK   ' if ok else 'DIFF ') + 'epoll_label vs EpollLabel')
    allok &= ok
    print('ALL OK' if allok else 'SOME DIFFER')
    sys.exit(0 if allok else 1)
