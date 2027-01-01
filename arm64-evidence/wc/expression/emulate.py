#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run what the checked compiler gives for random expressions in an emulator, and compare with Python's integers.

usage: emulate.py ANTT PROJECT    PROJECT is the folder that check.sh prepares, with the modules of ../src

This is a test, beside the proofs: Unicorn (QEMU's ARM64 processor) shares nothing with the model that they are about.
The words come from AnTT, which computes `words` of Expression.antt. Needs `pip install unicorn==2.1.4`.
"""
from collections import Counter
import operator
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tempfile

import unicorn
from unicorn import arm64_const as a64

OPERATORS = {"plus": operator.add, "minus": operator.sub, "times": operator.mul, "and_bits": operator.and_,
             "or_bits": operator.or_, "xor_bits": operator.xor}
COMPARISONS = {"equal": operator.eq, "unequal": operator.ne, "less": operator.lt, "at_most": operator.le,
               "greater": operator.gt, "at_least": operator.ge}
CORNERS = [0, 1, 2, 65535, 65536, 2**32 - 1, 2**32, 2**48, 2**63 - 1, 2**63, 2**64 - 2, 2**64 - 1]
CODE, STACK, SIZE, LEAVE = 0x100000000, 0x16F000000, 0x10000, 0x200000000
X = [getattr(a64, f"UC_ARM64_REG_X{i}") for i in range(31)]
V = [getattr(a64, f"UC_ARM64_REG_Q{i}") for i in range(32)]


SAMPLES = """
from Darwin.Expression use
    Expression, NAMES, argument, binary, choose, constant, stack_slots, words
from Prim.Native.Nat use ℕ
from std.List use List, [], ◌∷◌

abbrev sample : Expression → ℕ × List ℕ
sample e = (stack_slots e, words e)

pub samples : List (ℕ × List ℕ)
samples = [ITEMS
  ]
"""


def number(rng):
    return rng.choice([rng.choice(CORNERS), rng.randrange(2**64), rng.randrange(2**16) << rng.choice([0, 16, 32, 48])])


def expression(rng, operators):
    """An expression with this many operators and choices, as nested tuples."""
    if operators == 0:
        return rng.randrange(8) if rng.random() < 0.7 else ("constant", number(rng))
    if rng.random() < 0.3:
        cuts = sorted(rng.randrange(operators) for _ in range(3))
        sizes = [high - low for low, high in zip([0, *cuts], [*cuts, operators - 1])]
        return "choose", rng.choice(list(COMPARISONS)), *(expression(rng, size) for size in sizes)
    left = rng.choice([0, rng.randrange(operators), operators // 2])
    return rng.choice(list(OPERATORS)), expression(rng, left), expression(rng, operators - 1 - left)


def full(rng, depth):
    """One with an operator at every place down to a depth, which needs the most temporaries."""
    if depth == 0:
        return rng.randrange(8)
    return rng.choice(list(OPERATORS)), full(rng, depth - 1), full(rng, depth - 1)


def nested(rng, depth, last):
    """Products on the left of each operator, so that each waits for all that follow."""
    product = ("times", rng.randrange(8), rng.randrange(8))
    return last if depth == 0 else (rng.choice(list(OPERATORS)), product, nested(rng, depth - 1, last))


def choice(rng, how, depth):
    """A choice whose comparison and arms each need this many temporaries or pushes."""
    parts = [nested(rng, depth, expression(rng, 1)) for _ in range(4)]
    return "choose", how, *parts


def has_choice(e):
    if isinstance(e, int) or e[0] == "constant":
        return False
    return e[0] == "choose" or has_choice(e[1]) or has_choice(e[2])


def antt_text(e):
    if isinstance(e, int):
        return f"argument {e}"
    if e[0] == "constant":
        return f"constant {e[1]}"
    if e[0] == "choose":
        return f"choose {e[1]} " + " ".join(f"({antt_text(part)})" for part in e[2:])
    return f"binary {e[0]} ({antt_text(e[1])}) ({antt_text(e[2])})"


def value(e, arguments, taken):
    """The expression's value. `taken` counts how each comparison came out."""
    if isinstance(e, int):
        return arguments[e]
    if e[0] == "constant":
        return e[1]
    if e[0] == "choose":
        holds = COMPARISONS[e[1]](value(e[2], arguments, taken), value(e[3], arguments, taken))
        taken[e[1], holds] += 1
        return value(e[4 if holds else 5], arguments, taken)
    return OPERATORS[e[0]](value(e[1], arguments, taken), value(e[2], arguments, taken)) % 2**64


def compiled(antt, project, expressions):
    """For each expression, the most values on the stack and the words."""
    items = "".join(f"\n    sample ({antt_text(e)})," for e in expressions)
    with tempfile.TemporaryDirectory(prefix="samples-", dir=project.parent) as folder:
        folder = Path(folder)
        shutil.copytree(project / "src", folder / "src")
        shutil.copy(project / "antt-project.json", folder)
        names = ", ".join([*OPERATORS, *COMPARISONS])
        (folder / "src/ExpressionSamples.antt").write_text(SAMPLES.replace("ITEMS", items).replace("NAMES", names))
        with open(folder / "src/Lib.antt", "a") as lib:
            lib.write("pub mod ExpressionSamples\n")
        run = subprocess.run([antt, "nf", "--step-limit", "2000000000", "src/ExpressionSamples.antt", "samples"],
                             cwd=folder, capture_output=True, text=True)
    if run.returncode != 0:
        raise SystemExit(run.stdout + run.stderr)
    found = [(int(slots), [int(word) for word in re.findall(r"\d+", words)])
             for slots, words in re.findall(r"\((\d+), ([^()]*)\)", run.stdout)]
    if len(found) != len(expressions):
        raise SystemExit(f"{len(found)} of {len(expressions)} expressions in AnTT's answer")
    return found


def call(words, arguments, rng):
    """X0 at the end and the most stack used, once all that has to be kept is found unchanged."""
    cpu = unicorn.Uc(unicorn.UC_ARCH_ARM64, unicorn.UC_MODE_ARM)
    cpu.mem_map(CODE, SIZE, unicorn.UC_PROT_READ | unicorn.UC_PROT_EXEC)
    cpu.mem_map(LEAVE, SIZE, unicorn.UC_PROT_READ | unicorn.UC_PROT_EXEC)
    cpu.mem_map(STACK, SIZE, unicorn.UC_PROT_READ | unicorn.UC_PROT_WRITE)
    cpu.mem_write(CODE, b"".join(word.to_bytes(4, "little") for word in words))
    cpu.reg_write(a64.UC_ARM64_REG_CPACR_EL1, 3 << 20)
    before = rng.randbytes(SIZE)
    cpu.mem_write(STACK, before)
    for i, register in enumerate(X):
        cpu.reg_write(register, arguments[i] if i < 8 else rng.randrange(2**64))
    for register in V:
        cpu.reg_write(register, rng.randrange(2**128))
    top = STACK + SIZE // 2
    cpu.reg_write(a64.UC_ARM64_REG_SP, top)
    cpu.reg_write(X[30], LEAVE)
    kept = [*X[17:], *V, a64.UC_ARM64_REG_SP]
    held = [cpu.reg_read(register) for register in kept]
    writes = []
    cpu.hook_add(unicorn.UC_HOOK_MEM_WRITE, lambda _cpu, _kind, at, size, _value, _data: writes.append((at, at + size)))
    cpu.emu_start(CODE, LEAVE, count=len(words))
    lowest = min((low for low, _ in writes), default=top)
    after = bytes(cpu.mem_read(STACK, SIZE))
    if cpu.reg_read(a64.UC_ARM64_REG_PC) != LEAVE:
        raise SystemExit("it did not return")
    if [cpu.reg_read(register) for register in kept] != held:
        raise SystemExit("a register that has to be kept changed")
    if any(high > top for _, high in writes):
        raise SystemExit("a write above the stack pointer")
    if after[:lowest - STACK] != before[:lowest - STACK] or after[SIZE // 2:] != before[SIZE // 2:]:
        raise SystemExit("memory outside the frame changed")
    return cpu.reg_read(X[0]), top - lowest


if __name__ == "__main__":
    antt, project = (Path(arg).resolve() for arg in sys.argv[1:3])
    rng = random.Random(10)
    expressions = [*range(8), *(("constant", n) for n in CORNERS), *(expression(rng, n % 40) for n in range(700)),
                   *(full(rng, depth) for depth in range(1, 10)),
                   *(nested(rng, depth, ("times", 0, 1)) for depth in range(1, 40)),
                   *(choice(rng, how, depth) for how in COMPARISONS for depth in range(12))]
    calls = most = pushing = 0
    taken = Counter()
    for e, (slots, words) in zip(expressions, compiled(antt, project, expressions)):
        most, pushing = max(most, slots), pushing + (slots > 0)
        for arguments in [[rng.choice(CORNERS) for _ in range(8)] for _ in range(10)] + \
                         [[rng.randrange(2**64) for _ in range(8)] for _ in range(10)]:
            result, used = call(words, arguments, rng)
            if result != value(e, arguments, taken):
                raise SystemExit(f"{antt_text(e)} of {arguments} is {result}")
            # A choice may go past the arm that pushes most.
            if used > 16 * slots or used < 16 * slots and not has_choice(e):
                raise SystemExit(f"{antt_text(e)} uses {used} bytes of stack, not 16 * {slots}")
            calls += 1
    arms = [taken[how, holds] for how in COMPARISONS for holds in (True, False)]
    if not all(arms):
        raise SystemExit(f"a comparison that always came out the same way: {taken}")
    print(f"PASS {len(expressions)} expressions, {calls} calls: as Python's integers, with registers and memory kept; "
          f"{pushing} may use the stack, up to {16 * most} bytes; each of the 6 comparisons held at least "
          f"{min(arms[::2])} times and failed at least {min(arms[1::2])} times; Unicorn {unicorn.__version__}")
