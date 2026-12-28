"""Writes a Rattle program and a C file from one seed: each signature is defined in both languages,
C calls Rattle's and Rattle calls C's, and every result is compared with one that C computes without
a call. See README.md."""

import random
import re

# Name in Rattle, name in C.
SCALARS = [("u8", "uint8_t"), ("i8", "int8_t"), ("u16", "uint16_t"), ("i16", "int16_t"),
           ("u32", "uint32_t"), ("i32", "int32_t"), ("u64", "uint64_t"), ("i64", "int64_t"),
           ("u128", "unsigned __int128"), ("i128", "__int128"), ("f32", "float"), ("f64", "double"),
           ("bool", "_Bool")]
C_NAME = dict(SCALARS)


class Struct:
    def __init__(self, name, fields):
        self.name, self.fields = name, fields  # fields: (type, count or None)


class Signature:
    def __init__(self, index, params, result):
        self.index, self.params, self.result = index, params, result
        self.by_pointer = index % 3 == 1


def make(seed, count):
    rng = random.Random(seed)
    structs = []

    def scalar():
        return rng.choice(SCALARS)[0]

    def struct():
        kind = rng.randrange(6)
        if kind == 0:    # up to four of one float type, which go in vector registers
            fields = [(rng.choice(["f32", "f64"]), None)] * rng.randint(1, 4)
        elif kind == 1:  # the same as an array
            fields = [(rng.choice(["f32", "f64"]), rng.randint(1, 5))]
        elif kind == 2:  # at most 16 bytes of integers
            fields = [(rng.choice(["u8", "i16", "u32", "i64"]), None) for _ in range(rng.randint(1, 2))]
        elif kind == 3:  # bytes, around the 16 where passing changes
            fields = [("u8", rng.randint(1, 40))]
        elif kind == 4 and structs:
            fields = [(rng.choice(structs), None), (scalar(), None)]
        else:
            fields = [(scalar(), None) for _ in range(rng.randint(1, 5))]
        structs.append(Struct(f"S{len(structs)}", fields))
        return structs[-1]

    def value():
        return struct() if rng.random() < 0.3 else scalar()

    signatures = [Signature(0, ["u32", "u32"], "u64")]  # the one that --plant exchanges
    for index in range(1, count):
        length = rng.choice([0, 1, 2, 3, 4, 6, 8, 9, 10, 12, 16])
        if rng.random() < 0.2:  # one class alone, past its eight registers
            kind = rng.choice(["u64", "f64", "f32", "i128", "u8"])
            params = [kind] * rng.randint(9, 14)
        else:
            params = [value() for _ in range(length)]
        signatures.append(Signature(index, params, value()))
    return structs, signatures


def leaves(kind, path):
    """The scalars of a value of `kind` at `path`, each with its path."""
    if isinstance(kind, str):
        yield path, kind
        return
    for number, (inner, count) in enumerate(kind.fields):
        if count is None:
            yield from leaves(inner, f"{path}.f{number}")
        else:
            for i in range(count):
                yield from leaves(inner, f"{path}.f{number}[{i}]")


class Writer:
    """The expressions of one of the two languages."""

    def __init__(self, rust, rng):
        self.rust, self.rng = rust, rng

    def cast(self, expression, kind):
        return f"(({expression}) as {kind})" if self.rust else f"(({C_NAME[kind]})({expression}))"

    def mul(self, a, b):
        return f"{a}.wrapping_mul({b})" if self.rust else f"({a} * {b})"

    def add(self, a, b):
        return f"{a}.wrapping_add({b})" if self.rust else f"({a} + {b})"

    def number(self, value):
        return f"{value:#x}u64" if self.rust else f"UINT64_C({value:#x})"

    def scalar(self, kind, word):
        """A value of `kind` made of the 64 bits of `word`."""
        if kind == "bool":
            return f"(({word}) & 1 == 1)" if self.rust else f"(_Bool)(({word}) & 1)"
        if kind in ("f32", "f64"):
            low = self.cast(f"({word}) & 0xffff", kind)
            return f"({low} / 4.0)" if self.rust else f"({low} / {'4.0f' if kind == 'f32' else '4.0'})"
        if kind in ("u128", "i128"):
            if self.rust:
                wide = f"((({word}) as u128) << 64 | (({word}) ^ 0x5a5a_5a5a_5a5a_5a5a) as u128)"
                return wide if kind == "u128" else f"{wide}.cast_signed()"
            return f"(({C_NAME[kind]})(((unsigned __int128)({word}) << 64) | (({word}) ^ UINT64_C(0x5a5a5a5a5a5a5a5a))))"
        if not self.rust:
            return self.cast(word, kind)
        # "n as T" needs that the number fits, so mask first and reinterpret for a signed type.
        width = kind[1:]
        value = f"({word})" if width == "64" else f"((({word}) & {(1 << int(width)) - 1:#x}) as u{width})"
        return value if kind[0] == "u" else f"{value}.cast_signed()"

    def bits(self, kind, expression):
        """The 64-bit words to fold into the digest."""
        if kind == "bool":
            return [f"({expression} as u64)" if self.rust else f"(uint64_t)({expression})"]
        if kind == "f32":
            return [f"({expression}.to_bits() as u64)" if self.rust else f"(uint64_t)bits32({expression})"]
        if kind == "f64":
            return [f"{expression}.to_bits()" if self.rust else f"bits64({expression})"]
        if kind in ("u128", "i128"):
            if self.rust:
                value = expression if kind == "u128" else f"{expression}.cast_unsigned()"
                return [f"(({value} & 0xffff_ffff_ffff_ffffu128) as u64)", f"(({value} >> 64) as u64)"]
            return [f"(uint64_t)({expression})", f"(uint64_t)((unsigned __int128)({expression}) >> 64)"]
        if not self.rust:
            return [f"(uint64_t)({expression})"]
        if kind == "i64":
            return [f"{expression}.cast_unsigned()"]
        if kind[0] == "i":
            return [f"({expression} as i64).cast_unsigned()"]
        return [f"({expression} as u64)"]


def emit(seed, count, plant):
    structs, signatures = make(seed, count)
    keys = random.Random(seed ^ 0x9E3779B9)
    constants = {}
    for s in signatures:
        for p, kind in enumerate(s.params):
            for leaf, (path, _) in enumerate(leaves(kind, f"p{p}")):
                constants[s.index, path] = (keys.getrandbits(64), keys.getrandbits(64) | 1)

    rattle, c = Writer(True, keys), Writer(False, keys)

    def type_name(kind, w):
        if isinstance(kind, str):
            return kind if w.rust else C_NAME[kind]
        return kind.name

    def build(w, kind, path, value_of):
        """A value of `kind`, with `value_of(path, scalar)` for each scalar."""
        if isinstance(kind, str):
            return value_of(path, kind)
        parts = []
        for number, (inner, repeat) in enumerate(kind.fields):
            if repeat is None:
                text = build(w, inner, f"{path}.f{number}", value_of)
            else:
                items = ", ".join(build(w, inner, f"{path}.f{number}[{i}]", value_of) for i in range(repeat))
                text = f"[{items}]" if w.rust else f"{{{items}}}"
            parts.append(f"f{number}: {text}" if w.rust else f".f{number} = {text}")
        body = ", ".join(parts)
        return f"{kind.name} {{ {body} }}" if w.rust else f"(({kind.name}){{{body}}})"

    def argument_word(w, s, path):
        key, step = constants[s.index, path]
        return f"({w.number(key)} ^ {w.mul('t', w.number(step))})"

    def fold(w, words):
        lines = [f"    {'let mut d: u64' if w.rust else 'uint64_t d'} = {w.number(0xcbf29ce484222325)};"]
        lines += [f"    d = {w.mul(f'(d ^ {word})', w.number(0x100000001b3))};" for word in words]
        return lines

    def result_of(w, s):
        number = [0]

        def value_of(path, kind):
            number[0] += 1
            shift = (number[0] * 7) % 63 + 1
            word = f"((d >> {shift}) | (d << {64 - shift}))"
            return w.scalar(kind, word)

        return build(w, s.result, "r", value_of)

    def digest_of(w, kind, name):
        return [word for path, scalar in leaves(kind, name) for word in w.bits(scalar, path)]

    rs = ["// Written by gen.py.", "#![allow(unused)]", "", "use std::thread;", ""]
    cs = ["/* Written by gen.py. */", "#include <pthread.h>", "#include <stdint.h>", "#include <stdio.h>",
          "#include <string.h>", "",
          "static uint32_t bits32(float x) { uint32_t b; memcpy(&b, &x, 4); return b; }",
          "static uint64_t bits64(double x) { uint64_t b; memcpy(&b, &x, 8); return b; }", ""]
    for st in structs:
        rs += ["#[repr(C)]", "#[derive(Clone, Copy)]", f"pub struct {st.name} {{"]
        cs.append("typedef struct {")
        for number, (inner, repeat) in enumerate(st.fields):
            rust_type = type_name(inner, rattle)
            rs.append(f"    f{number}: {rust_type}," if repeat is None else f"    f{number}: [{rust_type}; {repeat}],")
            cs.append(f"    {type_name(inner, c)} f{number}" + ("" if repeat is None else f"[{repeat}]") + ";")
        rs.append("}")
        cs.append(f"}} {st.name};")

    imports, exports, calls, checks, registrations = [], [], [], [], []
    for s in signatures:
        i = s.index
        names = [f"p{p}" for p in range(len(s.params))]
        rust_params = ", ".join(f"{n}: {type_name(k, rattle)}" for n, k in zip(names, s.params))
        c_names = list(names)
        if plant == i:  # C takes the first two the other way round
            c_names[0], c_names[1] = c_names[1], c_names[0]
        c_params = ", ".join(f"{type_name(k, c)} {n}" for n, k in zip(c_names, s.params)) or "void"
        c_types = ", ".join(type_name(k, c) for k in s.params) or "void"
        rust_types = ", ".join(type_name(k, rattle) for k in s.params)
        r_result, c_result = type_name(s.result, rattle), type_name(s.result, c)
        words = [w for n, k in zip(names, s.params) for w in digest_of(c, k, n)]
        rust_words = [w for n, k in zip(names, s.params) for w in digest_of(rattle, k, n)]
        values_c = [build(c, k, f"p{p}", lambda path, kind: c.scalar(kind, argument_word(c, s, path)))
                    for p, k in enumerate(s.params)]
        values_r = [build(rattle, k, f"p{p}", lambda path, kind: rattle.scalar(kind, argument_word(rattle, s, path)))
                    for p, k in enumerate(s.params)]
        returned_c = digest_of(c, s.result, "r")
        returned_r = digest_of(rattle, s.result, "r")

        # C's function, which Rattle calls.
        cs += [f"{c_result} c_{i}({c_params}) {{"] + fold(c, words) + [f"    return {result_of(c, s)};", "}"]
        # What it has to give, computed in C with no call.
        cs.append(f"uint64_t o_{i}(uint64_t t) {{")
        cs += [f"    {type_name(k, c)} {n} = {v};" for n, k, v in zip(names, s.params, values_c)]
        cs += fold(c, words) + [f"    {c_result} r = {result_of(c, s)};"]
        cs += ["    uint64_t e = UINT64_C(0xcbf29ce484222325);"]
        cs += [f"    e = (e ^ {word}) * UINT64_C(0x100000001b3);" for word in returned_c]
        cs += ["    return e;", "}"]
        imports.append(f"    safe fn o_{i}(t: u64) -> u64;")
        imports.append(f"    safe fn c_{i}({rust_params}) -> {r_result};")
        if s.by_pointer:
            cs.append(f"{c_result} (*g_{i}(void))({c_types}) {{ return c_{i}; }}")
            imports.append(f'    safe fn g_{i}() -> extern "C" fn({rust_types}) -> {r_result};')

        arguments = ", ".join(names)
        calls.append(f"fn call_{i}(t: u64) -> bool {{")
        calls += [f"    let {n} = {v};" for n, v in zip(names, values_r)]
        calls.append(f"    let r = {f'(g_{i}())' if s.by_pointer else f'c_{i}'}({arguments});")
        calls += ["    let mut e: u64 = 0xcbf29ce484222325u64;"]
        calls += [f"    e = (e ^ {word}).wrapping_mul(0x100000001b3u64);" for word in returned_r]
        calls += [f"    e == o_{i}(t)", "}"]

        # Rattle's function, which C calls.
        exports += ["#[unsafe(no_mangle)]", f'pub extern "C" fn r_{i}({rust_params}) -> {r_result} {{']
        exports += fold(rattle, rust_words) + [f"    {result_of(rattle, s)}", "}"]
        called = f"p_{i}" if s.by_pointer else f"r_{i}"
        # The prototype is as C takes it, so that --plant exchanges this direction too.
        order = list(range(len(names)))
        if plant == i:
            order[0], order[1] = 1, 0
        if s.by_pointer:
            cs.append(f"static {c_result} (*p_{i})({c_types});")
            cs.append(f"void set_{i}({c_result} (*f)({c_types})) {{ p_{i} = f; }}")
            imports.append(f'    safe fn set_{i}(f: extern "C" fn({rust_types}) -> {r_result});')
            registrations.append(f"    set_{i}(r_{i});")
        else:
            cs.append(f"{c_result} r_{i}({c_types});")
        cs.append(f"static int check_{i}(uint64_t t) {{")
        cs += [f"    {type_name(k, c)} {n} = {v};" for n, k, v in zip(names, s.params, values_c)]
        cs.append(f"    {c_result} r = {called}({', '.join(names[j] for j in order)});")
        cs += ["    uint64_t e = UINT64_C(0xcbf29ce484222325);"]
        cs += [f"    e = (e ^ {word}) * UINT64_C(0x100000001b3);" for word in returned_c]
        cs += [f"    return e == o_{i}(t);", "}"]
        checks.append(f"check_{i}")

    cs += ["", "static int (*const checks[])(uint64_t) = {" + ", ".join(checks) + "};",
           f"#define SIGNATURES {count}",
           "static uint64_t rounds_of_c;",
           "struct work { uint64_t thread, calls, wrong; };",
           "static void *run(void *p) {",
           "    struct work *w = p;",
           "    for (uint64_t round = 0; round < rounds_of_c; round++)",
           "        for (int i = 0; i < SIGNATURES; i++) {",
           "            w->calls++;",
           "            if (!checks[i](round * 4 + w->thread) && w->wrong++ == 0)",
           '                fprintf(stderr, "mismatch: C calls Rattle, signature %d, thread %llu\\n", i,',
           "                        (unsigned long long)w->thread);",
           "        }",
           "    return 0;",
           "}",
           "/* Four threads of C's own call every export. Returns the wrong results, and counts the calls. */",
           "uint64_t from_c(uint64_t rounds, uint64_t *calls) {",
           "    pthread_t threads[4];",
           "    struct work work[4];",
           "    uint64_t wrong = 0;",
           "    rounds_of_c = rounds;",
           "    for (int t = 0; t < 4; t++) {",
           "        work[t] = (struct work){t, 0, 0};",
           "        if (pthread_create(&threads[t], 0, run, &work[t])) return 1;",
           "    }",
           "    for (int t = 0; t < 4; t++) {",
           "        pthread_join(threads[t], 0);",
           "        wrong += work[t].wrong;",
           "        *calls += work[t].calls;",
           "    }",
           "    return wrong;",
           "}"]

    imports.append("    safe fn from_c(rounds: u64, calls: &mut u64) -> u64;")
    rs += ['unsafe extern "C" {'] + imports + ["}", ""] + exports + calls
    rs += ["fn call_all(thread: u64, rounds: u64) -> u64 {", "    let mut wrong = 0u64;",
           "    let mut round = 0u64;", "    while round < rounds {", "        let t = round * 4 + thread;"]
    for s in signatures:
        rs += [f"        if !call_{s.index}(t) {{", "            if wrong == 0 {",
               f'                println!("mismatch: Rattle calls C, signature {s.index}, thread {{thread}}");',
               "            }", "            wrong += 1;", "        }"]
    rs += ["        round += 1;", "    }", "    wrong", "}", "",
           "fn main() -> u8 {"] + registrations
    rs += ["    let rounds = std::env::args().nth(1).map_or(1, |a| a.parse::<u64>().unwrap_or(1));",
           "    let threads = ["] + [f"        thread::spawn(move || call_all({t}, rounds))," for t in range(4)]
    rs += ["    ];", "    let mut into_c = 0u64;", "    for thread in threads {", "        into_c += thread.join();",
           "    }", "    let mut back = 0u64;", "    let into_rattle = from_c(rounds, &mut back);",
           f'    println!("Rattle calls C: {{}} calls, {{into_c}} wrong", rounds * {4 * count});',
           '    println!("C calls Rattle: {back} calls, {into_rattle} wrong");',
           "    if into_c + into_rattle == 0 { 0 } else { 1 }", "}"]
    program = "\n".join(rs) + "\n"
    narrowing_is_masked(program)
    return program, "\n".join(cs) + "\n"


def narrowing_is_masked(program):
    """Fails on a cast to fewer than 64 bits that has no mask before it. See README.md."""
    for cast in re.finditer(r" as ([ui](?:8|16|32))\b", program):
        kind = cast[1]
        mask = f"& {(1 << int(kind[1:])) - 1:#x}) as {kind}"
        if kind[0] == "i" or not program[:cast.end()].endswith(mask):
            raise ValueError(f"an undefined cast: {program[cast.start() - 60:cast.end()]!r}")
