# SPDX-License-Identifier: Apache-2.0
"""The 35 probes of wcygan/rattle's Darwin smoke matrix, each with a program that shows what it computes.

`source` is the probe as `rattle/scripts/arm64-selfhost-smoke.sh` has it at commit
02ea19c125823f1d4cf46880b03e409fd852e521. The peer's script only checks it. `show` is ours: the body of a `main`
that calls the probe's items with `n`, a number from the command line, so that no answer is known to the compiler.
"""
import hashlib
import json
from typing import NamedTuple

COMMIT = "02ea19c125823f1d4cf46880b03e409fd852e521"
# SHA-256 of each probe's name, whether it is accepted, and its source, taken from the peer's script. See `digest`.
PEER = "7792585129ce840dc47f36e525ece5b925416f96cdfdd4204705d18c2bf3cf1c"
# Sums stay in range for each of these. Outside the Rust dialect an unproved program may not overflow.
INPUTS = (0, 1, 2, 7, 1000)


class Probe(NamedTuple):
    name: str
    source: str
    show: str
    refusal: str = ""  # What the compiler says, if the peer expects a refusal.
    repair: tuple = ()  # Then, the edit that makes the probe a valid program.

    @property
    def has_main(self):
        return "fn main(" in self.source

    def program(self):
        """The probe's items as they are, after a repair if it needs one, and a `main` that prints."""
        text = self.source
        if self.repair:
            old, new = self.repair
            if text.count(old) != 1:
                raise ValueError(f"the repair of {self.name} doesn't match once")
            text = text.replace(old, new)
        call = ""
        if self.has_main:
            text, call = text.replace("fn main(", "fn probe_main("), "    probe_main();\n"
        return (f"{text}\n\n#[unconfined]\nfn main() {{\n"
                "    let n = std::env::args().nth(1).unwrap().parse::<u32>().unwrap();\n"
                f"{call}    {self.show}\n}}\n")


PROBES = (
    Probe("one", "fn main() {}", 'println!("{n}");'),
    Probe("const_u8", "const X: u8 = 1 + 2;", 'println!("{}", X as u32 + n);'),
    Probe("const_chain_u8", "const X: u8 = 1; const Z: u8 = X; fn f() -> u8 { Z }",
          'println!("{}", f() as u32 + n);'),
    Probe("const_chain_bool", "const X: bool = true; const Z: bool = X; fn f() -> bool { Z }",
          'println!("{} {}", f(), f() == (n == 0));'),
    Probe("const_add_u8", "const X: u8 = 1; const Y: u8 = 2; const Z: u8 = X + Y; fn f() -> u8 { Z }",
          'println!("{}", f() as u32 + n);'),
    Probe("const_sub_u8", "const X: u8 = 3; const Y: u8 = 1; const Z: u8 = X - Y; fn f() -> u8 { Z }",
          'println!("{}", f() as u32 + n);'),
    Probe("const_add_u32", "const X: u32 = 10; const Y: u32 = 20; const Z: u32 = X + Y; fn f() -> u32 { Z }",
          'println!("{}", f() + n);'),
    Probe("const_fn_lit", "const fn g() -> u8 { 1 } const Z: u8 = g(); fn f() -> u8 { Z }",
          'println!("{} {}", f() as u32 + n, g());'),
    Probe("const_fn_cap", "const X: u8 = 1; const fn g() -> u8 { X } const Z: u8 = g(); fn f() -> u8 { Z }",
          'println!("{} {}", f() as u32 + n, g());'),
    Probe("const_array_idx", "const X: [u8; 2] = [1, 2]; const Z: u8 = X[0]; fn f() -> u8 { Z }",
          'println!("{} {}", f() as u32 + n, X[(n % 2) as usize]);'),
    Probe("v1", "fn f(x: i32) -> i32 { x + 1 }", 'println!("{} {}", f(n as i32), f(-(n as i32)));'),
    Probe("sg", "struct S<T> { x: T }",
          'let S { x } = S { x: n }; let S { x: y } = S { x: n == 0 }; println!("{x} {y}");'),
    Probe("two_empty", "fn a() {}\nfn b() {}", 'a(); b(); println!("{n}");'),
    Probe("valid_rt", "fn f(x: i32) -> i32 { x + 1 }\nfn main() { let _ = f(1); }",
          'println!("{}", f(n as i32));'),
    Probe("len_60", "fn f(x: i32) -> i32 { x + 1 }\nfn main() { let _y = f(1); }  ",
          'println!("{}", f(n as i32));'),
    Probe("fs_destr", "struct S { x: u32 }\nfn f(s: S) -> u32 { let S { x } = s; x }",
          'println!("{}", f(S { x: n }));'),
    Probe("fs_ref", "struct S { x: u32 }\nfn f(s: &S) -> u32 { s.x }",
          'let s = S { x: n }; let seen = f(&s); let S { x } = s; println!("{seen} {x}");'),
    Probe("fs_bool", "struct S { x: bool }\nfn f(s: S) -> bool { let S { x } = s; x }",
          'println!("{} {}", f(S { x: n == 0 }), f(S { x: n != 0 }));'),
    Probe("fab_i32", "fn f(a: i32, b: i32) -> i32 { b }",
          'println!("{} {}", f(-7, n as i32), f(n as i32, -7));'),
    Probe("fab_bool", "fn f(a: bool, b: i32) -> i32 { b }",
          'println!("{} {}", f(n == 0, n as i32), f(n != 0, -7));'),
    Probe("fab_ret_a", "fn f(a: bool, b: i32) -> bool { a }",
          'println!("{} {}", f(n == 0, n as i32), f(n != 0, -7));'),
    Probe("p3_c_u8", "fn f(a: bool, b: i32, c: u8) -> u8 { c }",
          'println!("{} {}", f(n == 0, n as i32, (n % 256) as u8), f(n != 0, -7, 255));'),
    Probe("p3_c_bool", "fn f(a: bool, b: i32, c: bool) -> bool { c }",
          'println!("{} {}", f(true, n as i32, n == 0), f(false, -7, n != 0));'),
    Probe("call_1_u32", "fn g(x: u32) -> u32 { x }\nfn f() -> u32 { g(1) }",
          'println!("{} {}", f() + n, g(n));'),
    Probe("call_2_ok", "fn g(a: bool, b: i32) -> i32 { b }\nfn f() -> i32 { g(true, 1) }",
          'println!("{} {}", f(), g(n == 0, n as i32));'),
    Probe("call_2_bad", "fn g(a: bool, b: i32) -> i32 { b }\nfn f() -> i32 { g(1, true) }",
          'println!("{} {}", f(), g(n == 0, n as i32));',
          "error: expected `bool`, found", ("g(1, true)", "g(true, 1)")),
    Probe("tyerr", "fn foo() -> i32 { true }", 'println!("{}", foo() + n as i32);',
          "error: expected `i32`, found `bool`", ("true", "1")),
    Probe("three_fns", "fn a() -> i32 { 1 }\nfn b(x: i32) -> i32 { a() + x }\nfn main() { let _ = b(2); }",
          'println!("{} {}", a(), b(n as i32));'),
    Probe("app_rt", """struct Pair { left: u32, right: u32 }
enum Flag { On, Off }
const BASE: u32 = 10;
fn sum_pair(p: Pair) -> u32 {
    let Pair { left, right } = p;
    left + right
}
fn step(flag: Flag, x: u32) -> u32 {
    let y = match flag {
        Flag::On => x,
        Flag::Off => BASE,
    };
    let p = Pair { left: x, right: y };
    sum_pair(p)
}
fn main() {
    let _ = step(Flag::On, 5);
}""", 'println!("{} {}", step(Flag::On, n), step(Flag::Off, n));'),
    Probe("non_exhaustive_match",
          "pub enum E { A, B, C } pub fn bad(e: E) -> u32 { match e { E::A => 1, E::B => 2 } }",
          'println!("{} {} {}", bad(E::A) + n, bad(E::B), bad(E::C));',
          "error: this `match` doesn't cover `E::C`", ("E::B => 2 }", "E::B => 2, E::C => 3 }")),
    Probe("mut_reborrow", "pub fn bump(c: &mut u32) { *c = *c + 1; } pub fn run() -> u32 "
          "{ let mut c: u32 = 0; let r = &mut c; bump(r); *r }",
          'let mut c = n; bump(&mut c); bump(&mut c); println!("{} {c}", run());'),
    Probe("into_inner", "pub struct Wrapper<T> { pub inner: T } impl<T> Wrapper<T> "
          "{ pub fn into_inner(self) -> T { self.inner } } pub fn test_w() -> u32 "
          "{ let w = Wrapper { inner: 42u32 }; w.into_inner() }",
          'println!("{} {} {}", test_w(), Wrapper { inner: n }.into_inner(), '
          'Wrapper { inner: n == 0 }.into_inner());'),
    Probe("match_line", "pub struct Pt { pub x: u32, pub y: u32 } pub struct Line { pub a: Pt, pub b: Pt } "
          "pub fn match_line(l: Line) -> u32 { match l { Line { a: Pt { x: 0, y }, b: Pt { x: 0, y: y2 } } "
          "=> y + y2, Line { a: Pt { x, y: _ }, b: _ } => x, } }",
          "let line = |x, y| Line { a: Pt { x, y: 5 }, b: Pt { x: y, y: 9 } };\n"
          '    println!("{} {} {}", match_line(line(0, 0)), match_line(line(n, 0)), match_line(line(n, 1)));',
          "error: a value that can't be dropped is lost here", ("b: _ }", "b: Pt { x: _, y: _ } }")),
    Probe("rec_const_fn", "const fn fact(n: u64) -> u64 { if n <= 1 { 1 } else { n * fact(n - 1) } } "
          "const F5: u64 = fact(5);", 'println!("{F5} {}", fact((n % 21) as u64));'),
    Probe("double_ref_liveness", "fn take_ref(x: &&i32) -> bool { true } fn main() "
          "{ let v: i32 = 1; let a = &v; let b = take_ref(&(&v)); let _ = (a, b); }",
          'let v = n as i32; let a = &v; let b = take_ref(&(&v)); println!("{a} {b}");'),
)


def digest(rows):
    """Of (name, whether it is accepted, source) for each probe."""
    return hashlib.sha256(json.dumps([list(row) for row in rows]).encode()).hexdigest()
