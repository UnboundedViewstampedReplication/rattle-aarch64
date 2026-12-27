#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Write the matrix of atomic operations as Rattle or Rust programs.

    matrix.py OUT          one .rt file for each form of storage, and what it has to print
    matrix.py OUT --rust   the same programs for rustc
    matrix.py OUT --alone  the same, but no thread is ever started

Each function in a program performs one operation once. It writes and reads
plain words before and after it, so that a reader of the machine code can
see on which side of the operation they land. `main` runs each function on
the edge values of its type and prints a digest of all that it saw.
"""

import argparse
from pathlib import Path

import cells as C

LOAD = {"rlx": "Relaxed", "ra": "Acquire", "sc": "SeqCst"}
STORE = {"rlx": "Relaxed", "ra": "Release", "sc": "SeqCst"}
BOTH = {"rlx": "Relaxed", "ra": "AcqRel", "sc": "SeqCst"}


def as_word(t, value):
    return f"{value}.addr() as u64" if t == "ptr" else f"{value} as u64"


def operation(cell):
    """An expression for the operation on `it`, which gives a u64."""
    t, op, order = cell.type, cell.operation, cell.order
    if op == "load":
        return as_word(t, f"it.load({LOAD[order]})")
    if op == "store":
        return f"{{ it.store(a, {STORE[order]}); 99 }}"
    if op == "fetch_not":
        return f"it.fetch_not({BOTH[order]}) as u64"
    if op.startswith("compare_exchange"):
        call = f"it.{op}(a, b, {BOTH[order]}, {LOAD[order]})"
    elif op == "fetch_update":
        call = f"it.fetch_update({BOTH[order]}, {LOAD[order]}, |old| if old == a {{ None }} else {{ Some(b) }})"
    else:
        return as_word(t, f"it.{op}(a, {BOTH[order]})")
    old = as_word(t, "old")
    return (f"match {call} {{ Ok(old) => ({old}).wrapping_mul(2), "
            f"Err(old) => ({old}).wrapping_mul(2).wrapping_add(1) }}")


# The parameters that say where the atomic is, and how the function reaches it.
PLACES = {
    "pointer": ("place: *const {A}", "let it = unsafe {{ &*place }};"),
    "static": ("", "let it = &{S};"),
    "slice": ("all: &[{A}], at: usize", "let it = &all[at];"),
    "field": ("all: &Holder<{A}>", "let it = &all.it;"),
    "local": ("start: {T}", "let own = {N}::new(start); let it = &own; "
                            "SHOWN.store(it as *const {A} as usize, SeqCst);"),
    "private": ("start: {T}", "let own = {N}::new(start); let it = &own;"),
}
IN_FRAME = ("local", "private")


def names(t):
    return {"A": C.ATOMIC[t], "T": C.RUST[t], "S": t.upper(), "N": C.ATOMIC[t].split("<")[0]}


def function(cell):
    place, reach = (part.format(**names(cell.type)) for part in PLACES[cell.form])
    T = C.RUST[cell.type]
    parameters = ", ".join(filter(None, [place, f"a: {T}", f"b: {T}", "guard: *mut u64"]))
    last = ""
    if cell.form in IN_FRAME:
        # The final value leaves by a fifth guard.
        last = f"\n    unsafe {{ *guard.add(4) = {as_word(cell.type, 'it.load(SeqCst)')} }};"
    if cell.form == "local":
        last = "\n    SHOWN.store(1, SeqCst);" + last + "\n    SHOWN.store(0, SeqCst);"
    used = ["a", "b"] if cell.operation.startswith("compare") or cell.operation == "fetch_update" else ["a"]
    if cell.operation in ("load", "fetch_not"):
        used = []
    unused = "".join(f" let _ = {it};" for it in ("a", "b") if it not in used)
    return f"""#[inline(never)]
fn {cell.name}({parameters}) -> u64 {{
    {reach}{unused}
    unsafe {{ *guard = 6 }};
    let early = unsafe {{ *guard.add(1) }};
    let result = {operation(cell)};
    let late = unsafe {{ *guard.add(2) }};
    unsafe {{ *guard.add(3) = result }};{last}
    early.wrapping_mul(3).wrapping_add(late)
}}
"""


def literal(t, value):
    if t == "bool":
        return "true" if value else "false"
    if t == "ptr":
        return f"std::ptr::without_provenance_mut({value})"
    if value == -2 ** (C.WIDTHS[t] - 1):
        return f"{t}::MIN"
    return str(value)


def driver(form, t):
    """Runs every function of one type in one form on the same inputs."""
    n = names(t)
    A, T, N, S = n["A"], n["T"], n["N"], n["S"]
    neighbors = [literal(t, C.edges(t)[1]), literal(t, C.edges(t)[1])]
    place, setup, call, final = {
        "pointer": (f"*const {A}", f"let it = {N}::new(start);", "&it, ", "it.load(SeqCst)"),
        "static": ("", f"{S}.store(start, SeqCst);", "", f"{S}.load(SeqCst)"),
        "slice": (f"&[{A}], usize", f"let all = [{N}::new({neighbors[0]}), {N}::new(start), {N}::new({neighbors[1]})];",
                  "&all, black_box(1), ", "all[1].load(SeqCst)"),
        "field": (f"&Holder<{A}>", f"let all = Holder {{ first: 1, it: {N}::new(start), last: 1 }};",
                  "&all, ", "all.it.load(SeqCst)"),
        "local": (T, "", "start, ", None),
        "private": (T, "", "start, ", None),
    }[form]
    kinds = ", ".join(filter(None, [place, T, T, "*mut u64"]))
    last = as_word(t, final) if final else "guard[4]"
    more = {"slice": f", ({neighbors[0]} == all[0].load(SeqCst)) as u64, ({neighbors[1]} == all[2].load(SeqCst)) as u64",
            "field": ", all.first as u64, all.last as u64"}.get(form, "")
    rows = ",\n        ".join(f"({literal(t, s)}, {literal(t, a)}, {literal(t, b)})" for s, a, b in C.inputs(t))
    guards = ", ".join(map(str, (*C.GUARDS, 17)))
    return f"""fn drive_{t}(name: &str, cell: fn({kinds}) -> u64) {{
    let inputs: [({T}, {T}, {T}); {len(C.inputs(t))}] = [
        {rows},
    ];
    let mut digest: u64 = 0;
    for (start, a, b) in inputs {{
        let mut guard: [u64; 5] = [{guards}];
        GUARD.store(guard.as_mut_ptr() as usize, SeqCst);
        {setup}
        let returned = cell({call}a, b, guard.as_mut_ptr());
        for value in [returned, guard[0], guard[3], {last}{more}] {{
            digest = digest.wrapping_mul(31).wrapping_add(value);
        }}
    }}
    println!("{{name}} {{digest}}");
}}
"""


def program(form, is_rust=False, is_alone=False):
    all_cells = C.cells(form)
    text = ["// SPDX-License-Identifier: Apache-2.0", f"// Written by matrix.py: atomics in the form `{form}`."]
    text.append("#![allow(unused, clippy::all)]" if is_rust else "#![dialect(Rust)]")
    text.append("""
use std::hint::black_box;
use std::sync::atomic::Ordering::{AcqRel, Acquire, Relaxed, Release, SeqCst};
use std::sync::atomic::*;
""")
    text.append("/// Any thread may find the plain words here, so a compiler can't take them for private.\n"
                "static GUARD: AtomicUsize = AtomicUsize::new(0);\n")
    if form == "local":
        text.append("/// Any thread may read the address here, and use the atomic until it is 0 or 1.\n"
                    "static SHOWN: AtomicUsize = AtomicUsize::new(0);\n")
    if form == "field":
        text.append("#[repr(C)]\nstruct Holder<A> {\n    first: u8,\n    it: A,\n    last: u8,\n}\n")
    if form == "static":
        for t in C.WIDTHS:
            n = names(t)
            start = "std::ptr::null_mut()" if t == "ptr" else literal(t, 0)
            text.append(f"static {n['S']}: {n['A']} = {n['N']}::new({start});")
        text.append("")
    text += map(function, all_cells)
    text += (driver(form, t) for t in C.WIDTHS)
    runs = "\n".join(f'    drive_{c.type}("{c.name}", {c.name});' for c in all_cells)
    # Otherwise a compiler can see that nobody reads the addresses.
    shown = "    black_box(&GUARD);\n" + ("    black_box(&SHOWN);\n" if form == "local" else "")
    text.append(f"fn run() {{\n{shown}{runs}\n}}\n")
    # In a program that starts no thread, O3 may turn atomics into plain accesses.
    text.append("fn main() {\n    run();\n}" if is_alone else
                "fn main() {\n    std::thread::scope(|scope| {\n        scope.spawn(|| run());\n    });\n}")
    return "\n".join(text) + "\n"


def output(form):
    return "".join(f"{c.name} {C.expected(c)}\n" for c in C.cells(form))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path)
    parser.add_argument("--rust", action="store_true")
    parser.add_argument("--alone", action="store_true")
    options = parser.parse_args()
    options.out.mkdir(parents=True, exist_ok=True)
    for form in C.FORMS:
        path = options.out / (form + (".rs" if options.rust else ".rt"))
        path.write_text(program(form, options.rust, options.alone))
        path.with_suffix(".expected").write_text(output(form))
    print(f"{sum(len(C.cells(f)) for f in C.FORMS)} functions in {len(C.FORMS)} programs")


if __name__ == "__main__":
    main()
