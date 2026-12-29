#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""WC13: 52 encoding cases, their hardware matrix and 15 mutations. See README.md.

    cases.py                    check the records and print the matrix
    cases.py probe              print the Rattle program that emits the 52 words
    cases.py mac OUT            on an Apple Silicon Mac: assemble and run, write OUT/{as,before,after}.txt
    cases.py antt BEFORE AFTER  print the AnTT module
"""
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "oracle"))
from hardware import stub  # noqa: E402  the WC12 landing pads

MASK = (1 << 64) - 1
# Operand sets (x0, x1, x2, x3, NZCV).
A = (0xAABBCCDDEEFF1234, 0x0123456789ABCDEF, 0x03050709111A1B1C, 0x11335577, 5)
MAX = (0x0123456789ABCDEF, MASK, 1, 2, 2)
ZERO = (MASK, 0, 1, MASK, 0)
MIN = (7, 1 << 63, 1, 9, 9)
HIGH = (3, MASK, 0x8000000000000001, 5, 15)

CASES = []


def case(name, asm, rust, inst, operands=A, mode="run"):
    CASES.append(dict(name=name, asm=asm, rust=rust, inst=inst, operands=operands, mode=mode))


def at(offset):
    return f"Address {{ base: X4, offset: {offset} }}"


def antt_at(offset):
    return f"(record {{ base = X4; offset = pos {offset} }})"


case("movz", "movz x0, #0x1234, lsl #16", "MovZero(X0, 0x1234, 1)", "MovZero X0 4660 1")
case("movz2", "movz x1, #0xffff, lsl #48", "MovZero(X1, 0xffff, 3)", "MovZero X1 65535 3", HIGH)
case("movk", "movk x0, #0xabcd, lsl #32", "MovKeep(X0, 0xabcd, 2)", "MovKeep X0 43981 2")
case("movk2", "movk x0, #0xffff", "MovKeep(X0, 0xffff, 0)", "MovKeep X0 65535 0", MAX)
for op, kind in (("add", "Add"), ("sub", "Sub")):
    case(op + "i", f"{op} x0, x1, #37", f"AluImm(AluOp::{kind}, X0, X1, 37, false)", f"AluImm {kind} X0 X1 37 false")
case("addi2", "add x3, x1, #4095", "AluImm(AluOp::Add, X3, X1, 4095, false)", "AluImm Add X3 X1 4095 false", MAX)
case("subi2", "sub x0, x1, #4095", "AluImm(AluOp::Sub, X0, X1, 4095, false)", "AluImm Sub X0 X1 4095 false", ZERO)


def three(name, op, kind, d, n, m, operands=A, family="Alu"):
    rust = f"{family}({family}Op::{kind}, X{d}, X{n}, X{m})"
    # The model reads `mul` as what it is in the architecture, `madd` with the zero register.
    inst = f"MulAdd X{d} X{n} X{m} Zr" if family == "Mul" else f"{family} {kind} X{d} X{n} X{m}"
    case(name, f"{op} x{d}, x{n}, x{m}", rust, inst, operands)


three("add", "add", "Add", 0, 1, 2)
three("add2", "add", "Add", 3, 2, 1, MAX)
three("sub", "sub", "Sub", 0, 1, 2)
three("sub2", "sub", "Sub", 1, 1, 2, ZERO)
three("subs", "subs", "SubFlags", 0, 1, 2)
three("subs2", "subs", "SubFlags", 0, 1, 2, MIN)
three("mul", "mul", "Multiply", 0, 1, 2, family="Mul")
three("mul2", "mul", "Multiply", 2, 1, 1, MAX, "Mul")
three("and", "and", "And", 0, 1, 2)
three("and2", "and", "And", 3, 1, 2, HIGH)
three("orr", "orr", "Or", 0, 1, 2)
three("orr2", "orr", "Or", 3, 1, 2, HIGH)
three("eor", "eor", "Xor", 0, 1, 2)
three("eor2", "eor", "Xor", 1, 1, 1, HIGH)


def memory(name, asm, rust, inst, offset, operands=A):
    case(name, asm, rust.format(at(offset)), inst.format(antt_at(offset)), operands)


memory("ldr", "ldr x0, [x4, #8]", "Load(Width::Bits64, X0, {})", "Load Bits64 X0 {}", 8)
memory("ldr2", "ldr x3, [x4, #24]", "Load(Width::Bits64, X3, {})", "Load Bits64 X3 {}", 24, MAX)
memory("str", "str x0, [x4, #8]", "Store(Width::Bits64, {}, X0)", "Store Bits64 {} X0", 8)
memory("str2", "str x1, [x4]", "Store(Width::Bits64, {}, X1)", "Store Bits64 {} X1", 0, MAX)
memory("ldrb", "ldrb w0, [x4, #3]", "Load(Width::Bits8, X0, {})", "Load Bits8 X0 {}", 3)
memory("ldrb2", "ldrb w1, [x4, #31]", "Load(Width::Bits8, X1, {})", "Load Bits8 X1 {}", 31, MAX)
memory("strb", "strb w0, [x4, #3]", "Store(Width::Bits8, {}, X0)", "Store Bits8 {} X0", 3)
memory("strb2", "strb w2, [x4]", "Store(Width::Bits8, {}, X2)", "Store Bits8 {} X2", 0, HIGH)
memory("stp", "stp x0, x1, [x4, #16]", "StorePair(PairMode::Offset, X0, X1, {})", "StorePair Offset X0 X1 {}", 16)
memory("stp2", "stp x2, x3, [x4]", "StorePair(PairMode::Offset, X2, X3, {})", "StorePair Offset X2 X3 {}", 0, HIGH)
memory("ldp", "ldp x0, x1, [x4, #16]", "LoadPair(PairMode::Offset, X0, X1, {})", "LoadPair Offset X0 X1 {}", 16)
memory("ldp2", "ldp x2, x3, [x4]", "LoadPair(PairMode::Offset, X2, X3, {})", "LoadPair Offset X2 X3 {}", 0, MAX)


def relative(name, asm, op, inst, operands=A):
    distance = 12 if "TARGET" in asm else 0xFFFFFFFD
    case(name, asm, f"Relative(RelativeOp::{op}, {distance})", f"Relative {inst} {distance}", operands)


relative("adrp", "adrp x0, #-12288", "LoadPage(X0)", "(LoadPage X0)")
relative("b", "b TARGET", "Branch", "Branch")
relative("beq", "b.eq TARGET", "BranchIf(Condition::Equal)", "(BranchIf Equal)", A[:4] + (4,))
relative("beq2", "b.eq TARGET", "BranchIf(Condition::Equal)", "(BranchIf Equal)", ZERO)
relative("cbz", "cbz x1, TARGET", "BranchIfZero(X1)", "(BranchIfZero X1)")
relative("cbz2", "cbz x1, TARGET", "BranchIfZero(X1)", "(BranchIfZero X1)", ZERO)
relative("cbnz", "cbnz x1, TARGET", "BranchIfNonzero(X1)", "(BranchIfNonzero X1)")
relative("cbnz2", "cbnz x1, TARGET", "BranchIfNonzero(X1)", "(BranchIfNonzero X1)", ZERO)
relative("bl", "bl TARGET", "BranchLink", "BranchLink")
case("blr", "blr x5", "CallIndirect(X5)", "CallIndirect X5")
case("ret", "ret", "Ret", "Ret")
case("nop", "nop", "Nop", "Nop")
# The five kinds of instruction that the hardware sample has no vector for that runs on.
memory("prfm", "prfm pldl1keep, [x4, #8]", "Prefetch({})", "Prefetch {}", 8)
memory("prfm2", "prfm pldl1keep, [x4, #32760]", "Prefetch({})", "Prefetch {}", 32760, MAX)
case("udf", "udf #0", "Undefined", "Undefined", mode="trap")
case("brk", "brk #0", "Breakpoint", "Breakpoint", mode="trap")
case("svc", "svc #0", "Syscall", "Syscall", mode="svc")
case("svcn", "svc #65535", "SyscallNamed(65535)", "SyscallNamed 65535", mode="svc")
NAMES = [c["name"] for c in CASES]

# Each mutation: what is changed, the column that must fail and the cases in it. Nothing else may change.
# Encoder ones replace text that is once in assembler/src/encode.rt, the others once in the model.
ENCODER = {
    "movz-hw": ("0xD280_0000 + (shift as u32) * (1 << 21)", "0xD280_0000 + (shift as u32) * (1 << 22)",
                "movz movz2"),
    "movk-imm16": ("0xF280_0000 + (shift as u32 % 4) * (1 << 21) + (n as u32) * 32",
                   "0xF280_0000 + (shift as u32 % 4) * (1 << 21) + (n as u32) * 64", "movk movk2"),
    "add-imm12": ("opcode + (if shifted { 0x40_0000 } else { 0 }) + (k as u32) * 1024",
                  "opcode + (if shifted { 0x40_0000 } else { 0 }) + (k as u32) * 2048", "addi addi2 subi subi2"),
    "mul-rn-rm": ("Mul(op, d, n, m) => Some(mul_opcode(op) + fields(reg_field(d), reg_field(n), reg_field(m))),",
                  "Mul(op, d, n, m) => Some(mul_opcode(op) + fields(reg_field(d), reg_field(m), reg_field(n))),",
                  "mul"),
    "alu-rd-rn": ("Alu(op, d, n, m) => Some(alu_opcode(op) + fields(reg_field(d), reg_field(n), reg_field(m))),",
                  "Alu(op, d, n, m) => Some(alu_opcode(op) + fields(reg_field(n), reg_field(d), reg_field(m))),",
                  "add add2 sub subs subs2 and and2 orr orr2 eor"),
    "offset-imm12": ("Some(scaled_opcode + field * 1024", "Some(scaled_opcode + field * 2048",
                     "ldr ldr2 str ldrb ldrb2 strb"),
    "pair-imm7": ("opcode + field * 32768", "opcode + field * 65536", "stp ldp"),
    "pair-rt2": ("field * 32768 + t2 * 1024", "field * 32768 + t2 * 2048", "stp stp2 ldp ldp2"),
    "branch-condition": ("0x5400_0000 + branch_field(19, d) * 32 + condition_code(c)",
                         "0x5400_0000 + branch_field(19, d) * 32 + inverse(condition_code(c))", "beq beq2"),
    "branch-imm19": ("0xB400_0000 + branch_field(19, d) * 32", "0xB400_0000 + branch_field(19, d) * 64",
                     "cbz cbz2"),
    "prefetch-imm12": ("0xF980_0000 + field * 1024", "0xF980_0000 + field * 2048", "prfm prfm2"),
    "svc-imm16": ("0xD400_0001 + u32::from(n) * 32", "0xD400_0001 + u32::from(n) * 16", "svcn"),
}
MODEL = {
    "link": ("Insn/Branch.antt", "link_of s = wrap (s.pc + 4)", "link_of s = wrap (s.pc + 8)", "bl blr"),
    "cbz-sense": ("Insn/Branch.antt", "branch_if (eqb (read_zr r s) 0) d s",
                  "branch_if (cond (eqb (read_zr r s) 0) false true) d s", "cbz cbz2"),
    "prefetch-pc": ("Insn/Mem.antt", "exec (Prefetch _) s = some (stepped (advance s))",
                    "exec (Prefetch _) s = some (stepped s)", "prfm prfm2"),
}


def probe():
    lines = "".join(f'    emit("{c["name"]}", Instruction::{c["rust"]});\n' for c in CASES)
    head = (HERE.parent / "oracle/encode.rt").read_text().split("#[unconfined]")[0]
    head = re.sub(r"use a64_assembler::\{[^}]*\};\nuse a64_assembler::Register::\{[^}]*\};",
                  "use a64_assembler::{Address, AluOp, Assembler, Condition, Instruction, MulOp, PairMode, "
                  "RelativeOp, Width};\nuse a64_assembler::Register::{X0, X1, X2, X3, X4, X5};", head)
    return head + "#[unconfined]\nfn main() {\n" + lines + "}\n"


DRIVER = r"""
#include <inttypes.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
struct pair { uint64_t before[13], after[13]; };
static volatile sig_atomic_t signalled;
static volatile uint64_t signalled_at;
static void handler(int number, siginfo_t *info, void *context) {
    ucontext_t *u = context;
    (void)info;
    signalled = number;
    signalled_at = u->uc_mcontext->__ss.__pc;
    u->uc_mcontext->__ss.__pc += 4;
}
static void dump(const char *name, int event, const uint64_t *state) {
    printf("%s %d", name, event);
    for (int i = 0; i < 13; ++i) printf(" %" PRIu64, state[i]);
    putchar('\n');
}
static void probe(const char *name, void (*run)(struct pair *), uint64_t x0, uint64_t x1, uint64_t x2,
                  uint64_t x3, uint64_t flags) {
    struct pair p = {.before = {0, x0, x1, x2, x3, 0, 0, 0, flags,
        0x8877665544332211, 0x0123456789abcdef, 0xfedcba9876543210, 0x89abcdef76543210}};
    memcpy(p.after + 9, p.before + 9, 32);
    signalled = 0;
    run(&p);
    int event = signalled == 0 ? 0 : signalled == SIGTRAP ? 3 : signalled == SIGILL ? 4 : 9;
    if (signalled) p.after[0] = signalled_at;
    dump(name, 0, p.before);
    dump(name, event, p.after);
}
"""


def mac(out):
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise SystemExit("arm64 macOS required")
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "test.s").write_text(".text\n" + "".join(stub(c["name"], c["asm"]) for c in CASES))
        decl = "".join(f'extern void test_{n}(struct pair *); extern const uint32_t word_{n};\n' for n in NAMES)
        body = ["struct sigaction a = {.sa_sigaction = handler, .sa_flags = SA_SIGINFO};",
                "if (sigaction(SIGILL, &a, 0) || sigaction(SIGTRAP, &a, 0)) return 1;"]
        body += [f'fprintf(stderr, "{n} %08x\\n", word_{n});' for n in NAMES]
        for c in CASES:
            if c["mode"] != "svc":
                values = ", ".join(f"{v}ULL" for v in c["operands"])
                body.append(f'probe("{c["name"]}", test_{c["name"]}, {values});')
        (work / "test.c").write_text(DRIVER + decl + "int main(void) {\n" + "\n".join(body) + "\nreturn 0; }\n")
        subprocess.run(["xcrun", "clang", "-arch", "arm64", "-O2", "-Wall", "-Werror", "-mmacosx-version-min=26.0",
                        work / "test.c", work / "test.s", "-o", work / "probe"], check=True)
        done = subprocess.run([work / "probe"], capture_output=True, text=True, check=True)
    rows = done.stdout.splitlines(keepends=True)
    (out / "as.txt").write_text(done.stderr)
    (out / "before.txt").write_text("".join(rows[0::2]))
    (out / "after.txt").write_text("".join(rows[1::2]))
    print("ran", len(rows) // 2, "of", len(CASES), "cases on macOS", platform.mac_ver()[0])


def words(path):
    rows = [line.split() for line in path.read_text().splitlines()]
    if [row[0] for row in rows] != NAMES:
        raise SystemExit(f"{path}: not the {len(CASES)} cases in order")
    return {name: int(word, 16) for name, word in rows}


def states(path):
    result = {}
    for line in path.read_text().splitlines():
        name, event, *fields = line.split()
        if len(fields) != 13 or name in result:
            raise SystemExit(f"{path}: malformed row {name}")
        result[name] = (int(event), [int(f) for f in fields])
    if list(result) != [c["name"] for c in CASES if c["mode"] != "svc"]:
        raise SystemExit(f"{path}: not the cases that run")
    return result


PREAMBLE = """-- SPDX-License-Identifier: Apache-2.0
-- Generated by cases.py. A row: what the word decodes to, then the event (0 goes on, 1 `svc #0`,
-- 100 + n `svc #n`, 3 `brk`, 4 `udf`), PC, x0..x5, x30, NZCV and four memory words at the old x4.
from A64.State use
    State, Outcome, blank, breakpoint, load_bytes, named, nzcv_number, nzcv_of, stepped, store_bytes,
    syscall, trapped, undefined, faulted
from A64.Step use decode, run_word
from Prim.Native.Nat use ℕ, ◌+◌
from Rattle.a64_assembler.specs.Instructions use NAMES
from RattleIntegers.Integer use negsuc, pos
from native.Bool use eqb
from native.List use get_or
from std.Bool use cond, false, true
from std.List use List, [], ◌∷◌
from std.Option use Option, some, none
from std.Path use refl, ◌≡◌

abbrev pub start : (pc x0 x1 x2 x3 x4 x5 x30 flags m0 m1 m2 m3 : ℕ) → State
start pc x0 x1 x2 x3 x4 x5 x30 flags m0 m1 m2 m3 =
    let s : State = record blank {
      pc = pc;
      nzcv = nzcv_of flags;
      x = λ i. cond (eqb i 30) x30 (get_or [ x0, x1, x2, x3, x4, x5 ] i 0);
    } in
    let a = store_bytes 8 x4 m0 s in
    let b = store_bytes 8 (x4 + 8) m1 a in
    let c = store_bytes 8 (x4 + 16) m2 b in
    store_bytes 8 (x4 + 24) m3 c

abbrev pub fields : (event p : ℕ) → State → List ℕ
fields event p s =
    [ event, s.pc, s.x 0, s.x 1, s.x 2, s.x 3, s.x 4, s.x 5, s.x 30, nzcv_number s.nzcv,
      load_bytes 8 p s, load_bytes 8 (p + 8) s, load_bytes 8 (p + 16) s, load_bytes 8 (p + 24) s ]

abbrev pub observed : (p : ℕ) → Outcome → Option (List ℕ)
observed p (stepped s) = some (fields 0 p s)
observed p (trapped syscall s) = some (fields 1 p s)
observed p (trapped (named n) s) = some (fields (100 + n) p s)
observed p (trapped breakpoint s) = some (fields 3 p s)
observed p (trapped undefined s) = some (fields 4 p s)
observed _ (faulted _) = none
"""
INSTRUCTION_NAMES = ("Add, Address, Alu, AluImm, AluOp, And, BitfieldExtract, Branch, BranchIf, BranchIfNonzero, "
                     "BranchIfZero, BranchLink, Breakpoint, CallIndirect, Equal, Instruction, Load, LoadPage, "
                     "LoadPair, MovKeep, MovZero, MulAdd, Zr, Nop, Offset, Or, Prefetch, Ret, Relative, Store, "
                     "StorePair, Sub, SubFlags, Syscall, SyscallNamed, Undefined, Xor, Bits8, Bits64, "
                     "X0, X1, X2, X3, X4, X5")


def antt(before, after):
    first, then, encoded = states(before), states(after), words(before.with_name("as.txt"))
    imports = INSTRUCTION_NAMES.replace("BitfieldExtract, ", "")
    print(PREAMBLE.replace("NAMES", imports))
    for c in CASES:
        name, word = c["name"], encoded[c["name"]]
        print(f"pub decode_{name} : decode {word} ≡ some ({c['inst']})\n"
              f"unfolding A64.Insn.Atomic.first\ndecode_{name} = refl\n")
        if c["mode"] == "svc":
            # Not run: the expected state is written here, `svc` moves PC and nothing else.
            x0, x1, x2, x3, flags = c["operands"]
            start = [4096, x0, x1, x2, x3, 8192, 0, 0, flags, 1, 2, 3, 4]
            event = 1 if c["asm"] == "svc #0" else 100 + int(c["asm"].split("#")[1])
            end = [event, 4100] + start[1:]
        else:
            start = first[name][1]
            event, fields = then[name]
            end = [event] + fields
        print(f"pub run_{name} :\n    observed {start[5]} (run_word {word} (start {' '.join(map(str, start))}))\n"
              f"    ≡ some [ {', '.join(map(str, end))} ]\n"
              f"unfolding A64.Base.load A64.Base.stored A64.Insn.Atomic.first\nrun_{name} = refl\n")


def rejected(path):
    """The cases that an AnTT receipt rejects."""
    said = path.read_text()
    counts = re.search(r"(\d+) declaration\(s\) admitted, (\d+) rejected, 0 with holes", said)
    if not counts:
        raise SystemExit(f"{path}: no result line")
    bad = set(re.findall(r"in \S*?(?:decode|run)_([a-z0-9]+)\b", said))
    if bool(int(counts[2])) != bool(bad) or not bad <= set(NAMES):
        raise SystemExit(f"{path}: {counts[2]} rejected, named {sorted(bad)}")
    return bad


def matrix(records, ours=None, receipt=None):
    """Case to (our word, the word of `as`, the run, AnTT)."""
    ours, assembled = words(ours or records / "words.txt"), words(records / "as.txt")
    states(records / "before.txt")
    ran, bad = states(records / "after.txt"), rejected(receipt or records / "antt.txt")
    return {c["name"]: (ours[c["name"]], assembled[c["name"]],
                        "not run" if c["mode"] == "svc" else {0: "ran", 3: "SIGTRAP", 4: "SIGILL"}[ran[c["name"]][0]],
                        "rejected" if c["name"] in bad else "proved") for c in CASES}


def check(records):
    if len(CASES) != 52 or len(set(NAMES)) != 52 or len(ENCODER) + len(MODEL) != 15:
        raise SystemExit("FAIL: expected 52 cases and 15 mutations")
    base = matrix(records)
    print(f"{'case':6} {'assembly':28} {'ours':8} {'Apple as':8} {'M2 Max':8} AnTT")
    for c in CASES:
        ours, apple, run, proof = base[c["name"]]
        print(f"{c['name']:6} {c['asm']:28} {ours:08x} {apple:08x} {run:8} {proof}")
    wrong = [n for n, (ours, apple, _, proof) in base.items() if ours != apple or proof != "proved"]
    if wrong:
        raise SystemExit(f"FAIL: {wrong}")
    for name, spec in [*ENCODER.items(), *MODEL.items()]:
        expected = set(spec[-1].split())
        if name in ENCODER:
            column, other = "ours", matrix(records, ours=records / f"mutants/{name}.txt")
        else:
            column, other = "AnTT", matrix(records, receipt=records / f"mutants/{name}.txt")
        changed = {(n, i) for n in NAMES for i in range(4) if base[n][i] != other[n][i]}
        wanted = {(n, 0 if column == "ours" else 3) for n in expected}
        if changed != wanted:
            raise SystemExit(f"FAIL: mutation {name}: changed {sorted(changed)}, named {sorted(wanted)}")
        print(f"mutation {name}: fails in column {column} at {' '.join(sorted(expected))}, nothing else changes")
    print("PASS 52 cases, 15 mutations")


if __name__ == "__main__":
    command = sys.argv[1:2]
    if not command:
        check(HERE / "records")
    elif command == ["probe"]:
        print(probe(), end="")
    elif command == ["mac"]:
        mac(Path(sys.argv[2]))
    elif command == ["antt"]:
        antt(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        raise SystemExit(__doc__)
