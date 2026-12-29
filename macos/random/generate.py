#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""A seed to a program: cases across the language's topics, each a list of blocks that add to one word.

usage: generate.py SEED

The programs are plain Rust that meets every condition that Rattle asks of an operator without a
proof (rattle/docs/REFERENCE.md): nothing overflows, every conversion fits, no divisor is zero, no
shift count reaches the width, every index is in bounds and no float result is a NaN. So every
compiler has to print the same, one line for each case. `check` refuses a program text that steps
outside what the prelude allows. A block stands on its own, so any of them can be left out when a failure is
shrunk.
"""
import random
import re
import sys

SMALL = ('u8', 'i8', 'u16', 'i16', 'u32', 'i32')
INTS = (*SMALL, 'u64', 'i64', 'u128', 'i128', 'usize')
CASES_PER_TOPIC = 3


def prelude():
    """The only code with operators that have a condition: `as` and float arithmetic."""
    lines = ['fn to_f32(x: u64) -> f32 { (x & 0xf_ffff) as f32 }',
             'fn to_f64(x: u64) -> f64 { (x & 0xf_ffff) as f64 }',
             'fn to_u64(x: u64) -> u64 { x }',
             'fn to_i64(x: u64) -> i64 { x.cast_signed() }',
             'fn to_usize(x: u64) -> usize { x as usize }',
             'fn to_u128(x: u64) -> u128 { x as u128 }',
             'fn to_i128(x: u64) -> i128 { x.cast_signed() as i128 }',
             'trait Word { fn word(self) -> u64; }',
             'impl Word for u64 { fn word(self) -> u64 { self } }',
             'impl Word for i64 { fn word(self) -> u64 { self.cast_unsigned() } }',
             'impl Word for usize { fn word(self) -> u64 { self as u64 } }',
             'impl Word for u128 { fn word(self) -> u64 { (self & 0xffff_ffff_ffff_ffff) as u64 } }',
             'impl Word for i128 { fn word(self) -> u64 { self.cast_unsigned().word() } }',
             'impl Word for bool { fn word(self) -> u64 { if self { 1 } else { 0 } } }']
    for bits in (8, 16, 32):
        mask = (1 << bits) - 1
        lines += [f'fn to_u{bits}(x: u64) -> u{bits} {{ (x & {mask:#x}) as u{bits} }}',
                  f'fn to_i{bits}(x: u64) -> i{bits} {{ to_u{bits}(x).cast_signed() }}',
                  f'impl Word for u{bits} {{ fn word(self) -> u64 {{ self as u64 }} }}',
                  f'impl Word for i{bits} {{ fn word(self) -> u64 {{ (self as i64).cast_unsigned() }} }}']
    for kind in ('f32', 'f64'):
        for name, sign in (('add', '+'), ('sub', '-'), ('mul', '*'), ('div', '/')):
            lines.append(f'fn {name}_{kind}(l: {kind}, g: {kind}) -> {kind} {{ l {sign} g }}')
    lines.append('#[inline(never)] fn mix(a: &mut u64, v: u64) { '
                 '*a = a.wrapping_mul(1099511628211) ^ v; }')
    return '\n'.join(lines) + '\n'


# What the text after the prelude may not hold. Each has a condition that nothing checks.
RULES = (
    ('a conversion with `as`', r'\bas\b'),
    ('+, - or * between values', r' [-+*] |[-+*/%]='),
    ('a negation of a value', r'(?<![\w\)\]])-[A-Za-z_(]'),
    ('a divisor that may be zero', r' [/%] (?![1-9]\d*\b|\(g \| 1\)\.max\(1\))'),
    ('a shift count that is not a small constant', r' (<<|>>) (?!([0-9]|[1-3]\d|4[0-7])\b)'),
    ('an index that may be out of bounds',
     r'[\w\)\]]\[(?!\d+\]|to_usize\(x % \d+\)\]|\.\.)'),
)
# A `+` that adds a bound to a type, which is no operator.
BOUND = r" \+ (?=(?:Send|Sync|Copy|Drop|Word|'static)\b)"


def check(text):
    """Refuses a program that steps outside the rules."""
    head = prelude()
    if not text.startswith(head):
        raise ValueError('the program does not start with the prelude')
    body = re.sub(BOUND, ' ', text[len(head):])
    for what, pattern in RULES:
        found = re.search(pattern, body)
        if found:
            line = body[:found.start()].count('\n')
            raise ValueError(f'{what}: {body.splitlines()[line].strip()}')


def literal(r, kind):
    bits = {'usize': 64}.get(kind) or int(kind[1:])
    value = r.choice([0, 1, 2, 7, 127, 128, 255, 0x1234, 0x5678, r.getrandbits(bits)])
    value &= (1 << (bits - (kind[0] == 'i'))) - 1
    return f'{value}{kind}'


def narrow(r, kind, x='x'):
    """An expression of one integer type out of the u64 input."""
    base = f'to_{kind}({x})'
    other = literal(r, kind)
    return r.choice([
        f'to_{kind}({x} ^ {literal(r, "u64")})',
        f'{base}.wrapping_add({other})',
        f'{base}.wrapping_mul({other})',
        f'to_{kind}({x} >> {r.randrange(48)})',
        f'{base} ^ {other}',
        f'{base} & {other}',
        f'{base} | {other}',
        f'!{base}',
        f'{base}.rotate_left({r.randrange(8)})',
        other,
    ])


def small_stores(r, n):
    kind = r.choice(SMALL)
    size = r.choice([2, 2, 3, 4, 8])
    items = ', '.join(narrow(r, kind, 't') for _ in range(size))
    fields = [(f'f{i}', r.choice(SMALL)) for i in range(r.choice([2, 3, 4]))]
    values = ', '.join(f'{name}: {narrow(r, k, "t")}' for name, k in fields)
    reads = ' '.join(f'mix(&mut a, {name}.word());' for name, _ in fields)
    names = ', '.join(name for name, _ in fields)
    xor = ', '.join(f'to_{kind}(t ^ {literal(r, "u64")})' for _ in range(2))
    yield ([f'#[inline(never)] fn pair{n}(t: u64) -> [{kind}; 2] {{ [{xor}] }}'],
           f'let p = pair{n}(x); mix(&mut a, p[0].word()); mix(&mut a, p[1].word());')
    # Two neighbouring byte stores of one value under two constants.
    one, two = r.sample([0x1234, 0x5678, 0x9abc, 0xdef0, 0x0f1e, 0x7788], 2)
    yield ([f'#[inline(never)] fn bytes{n}(t: u64) -> [u8; 2] {{ [to_u8(t ^ {one:#x}), to_u8(t ^ {two:#x})] }}'],
           f'let p = bytes{n}(x); mix(&mut a, p[0].word()); mix(&mut a, p[1].word());')
    yield ([f'#[inline(never)] fn array{n}(t: u64) -> [{kind}; {size}] {{ [{items}] }}'],
           f'for v in array{n}(x) {{ mix(&mut a, v.word()); }}')
    yield ([f'struct S{n} {{ ' + ', '.join(f'{name}: {k}' for name, k in fields) + ' }',
            f'#[inline(never)] fn record{n}(t: u64) -> S{n} {{ S{n} {{ {values} }} }}'],
           f'let S{n} {{ {names} }} = record{n}(x); {reads}')
    at = r.randrange(size)
    yield ([], f'let mut v = [{literal(r, kind)}; {size}]; v[{at}] = {narrow(r, kind)}; '
               f'v[to_usize(x % {size})] = {narrow(r, kind)}; v[{(at + 1) % size}] = v[{at}];\n'
               f'    for e in v {{ mix(&mut a, e.word()); }}')
    yield ([], f'let mut t = [({literal(r, kind)}, {literal(r, "u8")}); 3]; '
               f't[to_usize(x % 3)] = ({narrow(r, kind)}, {narrow(r, "u8")});\n'
               f'    for (l, h) in t {{ mix(&mut a, l.word()); mix(&mut a, h.word()); }}')


def numbers(r, n):
    for _ in range(5):
        kind = r.choice(INTS)
        left, right = narrow(r, kind), narrow(r, kind)
        op = r.choice(['wrapping_add', 'wrapping_sub', 'wrapping_mul', 'saturating_add',
                       'saturating_sub', 'max', 'min'])
        shift = r.choice(['wrapping_shl', 'wrapping_shr', 'rotate_left', 'rotate_right'])
        count = r.choice(['count_ones', 'leading_zeros', 'trailing_zeros'])
        yield ([], f'let l: {kind} = {left}; let g: {kind} = {right};\n'
                   f'    mix(&mut a, l.{op}(g).word()); mix(&mut a, l.{shift}(to_u32(x % 200)).word());\n'
                   f'    mix(&mut a, (l / (g | 1).max(1)).word()); mix(&mut a, l.{count}().word());\n'
                   f'    mix(&mut a, match l.checked_{r.choice(["add", "sub", "mul"])}(g) '
                   f'{{ Some(v) => v.word(), None => 99 }});\n'
                   f'    mix(&mut a, (l < g).word()); mix(&mut a, ((l >> {r.randrange(7)}) == g).word());')


def floats(r, n):
    for kind in ('f32', 'f64', 'f64'):
        c = f'{r.randrange(1, 1000)}.{r.randrange(100)}{kind}'
        op = r.choice(['add', 'sub', 'mul', 'div'])
        yield ([], f'let p = div_{kind}(to_{kind}(x % 100000), 7.0); let q = {op}_{kind}(p, {c});\n'
                   f'    mix(&mut a, q.to_bits().word()); mix(&mut a, (q < p).word());\n'
                   f'    mix(&mut a, sub_{kind}(mul_{kind}(p, q), {c}).to_bits().word());')


def generics(r, n):
    k1, k2 = r.sample(SMALL, 2)
    head = [f'trait Weigh{n} {{ fn weigh(&self) -> u64; fn twice(&self) -> u64 {{ self.weigh().wrapping_mul(2) }} }}',
            f'impl Weigh{n} for {k1} {{ fn weigh(&self) -> u64 {{ (*self).word() }} }}',
            f'impl Weigh{n} for {k2} {{ fn weigh(&self) -> u64 {{ (*self).word().wrapping_add({literal(r, "u64")}) }} }}',
            f'fn total{n}<T: Weigh{n}, const N: usize>(all: &[T; N]) -> u64 '
            f'{{ let mut s = 0u64; for v in all {{ s = s.wrapping_mul(31).wrapping_add(v.twice()); }} s }}']
    yield (head, f'mix(&mut a, total{n}(&[{narrow(r, k1)}, {narrow(r, k1)}, {narrow(r, k1)}])); '
                 f'mix(&mut a, total{n}(&[{narrow(r, k2)}, {narrow(r, k2)}]));')
    yield (head, f'let l: {k1} = {narrow(r, k1)}; let g: {k2} = {narrow(r, k2)};\n'
                 f'    let all: [&dyn Weigh{n}; 2] = [&l, &g]; mix(&mut a, all[to_usize(x % 2)].twice());')


def closures(r, n):
    k = r.choice(SMALL)
    yield ([f'fn apply{n}<F: FnMut({k}) -> {k}>(f: &mut F, v: {k}) -> {k} {{ let w = f(v); f(w) }}'],
           f'let mut seen = {literal(r, k)}; let add = {narrow(r, k)};\n'
           f'    let out = apply{n}(&mut |v| {{ seen = seen.wrapping_add(v); v.wrapping_add(add) }}, {narrow(r, k)});\n'
           f'    mix(&mut a, out.word()); mix(&mut a, seen.word());')
    yield ([], f'let base = {narrow(r, k)}; let l = move |v: {k}| v ^ base; let g = move |v: {k}| v.wrapping_mul(base);\n'
               f'    let f: &dyn Fn({k}) -> {k} = if x % 2 == 0 {{ &l }} else {{ &g }};\n'
               f'    mix(&mut a, f({literal(r, k)}).word());')


def borrows(r, n):
    k = r.choice(SMALL)
    size = r.choice([4, 6, 8])
    head = [f"struct View{n}<'a> {{ part: &'a mut [{k}] }}",
            f"impl<'a> View{n}<'a> {{ fn bump(&mut self, by: {k}) {{ for v in self.part.iter_mut() "
            f'{{ *v = v.wrapping_add(by); }} }} }}',
            f"fn larger{n}<'a>(l: &'a {k}, g: &'a {k}) -> &'a {k} {{ if l > g {{ l }} else {{ g }} }}"]
    yield (head, f'let mut d = [{narrow(r, k)}; {size}]; d[1] = {narrow(r, k)};\n'
                 f'    let (l, g) = d.split_at_mut({r.randrange(1, size)});\n'
                 f'    let mut v = View{n} {{ part: l }}; v.bump({literal(r, k)}); let View{n} {{ part: _ }} = v;\n'
                 f'    let mut w = View{n} {{ part: g }}; w.bump({narrow(r, k)}); let View{n} {{ part: _ }} = w;\n'
                 f'    mix(&mut a, (*larger{n}(&d[0], &d[{size - 1}])).word()); for v in d {{ mix(&mut a, v.word()); }}')


def enums(r, n):
    k1, k2 = r.sample(SMALL, 2)
    head = [f'enum E{n} {{ One({k1}), Two {{ l: {k2}, g: u8 }}, No }}',
            f'#[inline(never)] fn pick{n}(t: u64) -> E{n} {{ match t % 3 {{ 0 => E{n}::One({narrow(r, k1, "t")}), '
            f'1 => E{n}::Two {{ l: {narrow(r, k2, "t")}, g: {narrow(r, "u8", "t")} }}, _ => E{n}::No }} }}',
            f'fn even{n}(t: u64) -> Result<u64, u8> {{ if t % 2 == 0 {{ Ok(t / 2) }} else {{ Err(to_u8(t)) }} }}',
            f'fn halves{n}(t: u64) -> Result<u64, u8> {{ let h = even{n}(t)?; even{n}(h) }}']
    yield (head, f'for t in [x, x / 3, x / 5] {{ match pick{n}(t) {{ E{n}::One(v) => mix(&mut a, v.word()), '
                 f'E{n}::Two {{ l, g }} => {{ mix(&mut a, l.word()); mix(&mut a, g.word()) }} E{n}::No => mix(&mut a, 3) }}\n'
                 f'    match halves{n}(t) {{ Ok(v) => mix(&mut a, v), Err(e) => mix(&mut a, e.word().wrapping_add(1000)) }} }}')


def collections(r, n):
    k = r.choice(SMALL)
    yield ([], f'let mut v: Vec<{k}> = Vec::new(); for i in 0..(x % 17).wrapping_add(3) {{ v.push({narrow(r, k, "i")}); }}\n'
               f'    v.sort(); v.reverse(); for (i, e) in v.iter().enumerate().filter(|p| p.0 % 2 == 0) '
               f'{{ mix(&mut a, i.word().wrapping_add((*e).word())); }}\n'
               f'    mix(&mut a, v.iter().map(|e| (*e).word() & 255).sum::<u64>());')
    yield ([], 'let mut s = String::new(); for i in 0..(x % 9) { s.push(char::from(b\'a\'.wrapping_add(to_u8(i % 26)))); }\n'
               '    s.push_str("xy"); mix(&mut a, s.len().word()); for b in s.bytes() { mix(&mut a, b.word()); }')


def pointers(r, n):
    k = r.choice(SMALL)
    size = r.choice([3, 4, 8])
    yield ([], f'let mut d = [{literal(r, k)}; {size}]; let p = d.as_mut_ptr();\n'
               f'    unsafe {{ p.write({narrow(r, k)}); p.add(1).write({narrow(r, k)}); '
               f'p.add({size - 1}).write(p.add(1).read().wrapping_add(p.read())); }}\n'
               f'    for v in d {{ mix(&mut a, v.word()); }}')


def threads(r, n):
    k = r.choice(SMALL)
    # join() gives a Result in Rust and the value in Rattle: joined() takes either.
    head = [f'trait Joined{n} {{ fn joined{n}(self) -> [{k}; 2]; }}',
            f'impl Joined{n} for [{k}; 2] {{ fn joined{n}(self) -> [{k}; 2] {{ self }} }}',
            f'impl Joined{n} for Result<[{k}; 2], Box<dyn std::any::Any + Send>> '
            f'{{ fn joined{n}(self) -> [{k}; 2] {{ self.unwrap() }} }}']
    yield (head, f'let l: {k} = {narrow(r, k)}; let h = std::thread::spawn(move || [l, l.wrapping_mul(3)]);\n'
                 f'    for v in h.join().joined{n}() {{ mix(&mut a, v.word()); }}')
    yield ([], 'let c = std::sync::Arc::new(std::sync::atomic::AtomicU64::new(x % 100));\n'
               '    let all: Vec<_> = (0..3u64).map(|i| { let c = c.clone(); std::thread::spawn(move || '
               '{ c.fetch_add(i, std::sync::atomic::Ordering::SeqCst); }) }).collect();\n'
               '    for h in all { let _ = h.join(); } mix(&mut a, c.load(std::sync::atomic::Ordering::SeqCst));')


def futures(r, n):
    k = r.choice(SMALL)
    head = [f'async fn inner{n}(v: {k}) -> {k} {{ v.wrapping_add({literal(r, k)}) }}',
            f'async fn outer{n}(v: {k}) -> u64 {{ let l = inner{n}(v).await; let g = inner{n}(l).await; '
            f'l.word().wrapping_mul(31).wrapping_add(g.word()) }}',
            f'struct Wake{n}; impl std::task::Wake for Wake{n} {{ fn wake(self: std::sync::Arc<Self>) {{}} }}',
            f'impl Drop for Wake{n} {{ fn drop(&mut self) {{}} }}']
    yield (head, f'let w = std::task::Waker::from(std::sync::Arc::new(Wake{n}));\n'
                 f'    let mut c = std::task::Context::from_waker(&w); let mut f = Box::pin(outer{n}({narrow(r, k)}));\n'
                 f'    if let std::task::Poll::Ready(v) = std::future::Future::poll(f.as_mut(), &mut c) {{ mix(&mut a, v); }}')


TOPICS = (small_stores, numbers, floats, generics, closures, borrows, enums, collections, pointers,
          threads, futures)


def cases(seed, topics=TOPICS):
    """The cases of one seed: name, items and blocks."""
    r = random.Random(seed)
    found = []
    for topic in topics:
        for n in range(CASES_PER_TOPIC):
            tag = len(found)
            made = list(topic(r, tag))
            items = []
            for head, _ in made:
                items += [item for item in head if item not in items]
            found.append({'name': f'{topic.__name__}-{n}', 'tag': tag, 'items': items,
                          'blocks': [body for _, body in made]})
    return found


def render(chosen):
    """The program of these cases."""
    text = []
    main = []
    for case in chosen:
        text += case['items']
        text.append(f'fn case{case["tag"]}(x: u64) -> u64 {{\n    let mut a = 0u64;')
        text += [f'    {{ {block} mix(&mut a, 1); }}' for block in case['blocks']]
        text.append('    a\n}')
        main.append(f'    println!("{case["name"]} {{}}", case{case["tag"]}(std::hint::black_box('
                    f'{0x0101 + case["tag"] * 0x9E3779}u64)));')
    program = prelude() + '\n'.join([*text, 'fn main() {', *main, '}', ''])
    check(program)
    return program


if __name__ == '__main__':
    print(render(cases(int(sys.argv[1]))), end='')
