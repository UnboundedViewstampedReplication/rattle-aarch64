#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""How many single-bit changes of the checked ranges check.py notices.

  mutate.py KIT CONTAINER THERE [--sample N --seed S] [--record FILE]

Each range that check.py calls `checked` in app.rt's baseline program gets every single-bit change of
every word, or N of them picked with seed S, each in a private copy. A change is
  rejected    when the check finds other paths, or a rule of the code broken;
  unknown     when the check can't read the changed code;
  equivalent  when it is accepted and no path reads the word, or it only moves the assumed stack check;
  same        when it is accepted and run.c gets the same answers from the changed function;
  miss        when it is accepted and the changed function answers otherwise, or stops.
`same` and `miss` are both misses that no rule explains; only `miss` is shown to matter. CONTAINER is a
running ARM64 Linux container with gcc, THERE a new folder in it.
"""
import argparse
import collections
import copy
import random
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check  # noqa: E402
import validate  # noqa: E402
from build import build  # noqa: E402

BROKEN = ("ret ", "the stack pointer", "a call to ", "a load or store outside", "control leaves", "a load from a slot")


class Read(check.Linked):
    """The code, noting which words the check reads."""

    def word(self, address):
        self.seen.add(address)
        return super().word(address)

    def calls_from(self, name):
        # This looks at every word, so what it reads says nothing about the paths.
        seen, self.seen = self.seen, set()
        found = super().calls_from(name)
        self.seen = seen
        return found


def changed(code, address, word):
    other = copy.copy(code)
    at = code.at(address)
    other.data = code.data[:at] + word.to_bytes(4, "little") + code.data[at + 4:]
    return other


def probe_constant(code, address, bit):
    """Whether this is a bit of the number in `sub x9, x29, #n` or `add x9, sp, #n` before a stack check."""
    end = code.base + code.size
    return 10 <= bit <= 21 and any(
        at + 4 < end and code.word(at) == 0xEB1B013F and code.stack_check(at)
        for at in (address + 4, address + 8)) and code.word(address) & 31 == 9


def judged(code, functions, name, address, bit, seen):
    """(class, reason) of the change of one bit, or None for a run to decide."""
    status, detail = check.one(changed(code, address, code.word(address) ^ 1 << bit), functions, name)
    if status == "differs":
        return "rejected", "other paths"
    if status == "not supported":
        return ("rejected", "a rule of the code") if detail.startswith(BROKEN) else ("unknown", "not read")
    if address not in seen:
        return "equivalent", "no path reads the word"
    if probe_constant(code, address, bit):
        return "equivalent", "the assumed stack check"
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("kit", type=Path)
    parser.add_argument("container")
    parser.add_argument("there")
    parser.add_argument("--sample", type=int)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--record", type=Path, help="write one line for each accepted change to this file")
    args = parser.parse_args()
    prefix, source = args.kit.resolve(), HERE / "app.rt"
    with tempfile.TemporaryDirectory(prefix="mutate-") as folder:
        work = Path(folder).resolve()
        functions = validate.Kit(prefix, work).mir("app", source).functions
        build(prefix, source, work / "program", "baseline")
        code = check.Linked((work / "program").read_bytes())
        by_name = {f["name"]: f for f in functions.values()}
        good = [r[3] for r in check.inventory(code, functions, "app") if r[4] == "checked"]
        changes = [(name, a, bit) for name in good
                   for a in range(code.starts[name][0], sum(code.starts[name]), 4) for bit in range(32)]
        total = len(changes)
        if args.sample:
            changes = sorted(random.Random(args.seed).sample(changes, args.sample))
        seen = {}
        for name in good:
            reader = copy.copy(code)
            reader.__class__, reader.seen = Read, set()
            if check.one(reader, functions, name)[0] != "checked":
                raise SystemExit(f"{name} is not checked a second time")
            seen[name] = reader.seen

        tally, accepted, run, lines = collections.Counter(), [], [], []
        for name, address, bit in changes:
            found = judged(code, functions, name, address, bit, seen[name])
            if found:
                tally[found] += 1
                if found[0] == "equivalent":
                    accepted.append((name, address, bit, *found))
                continue
            widths, result = validate.Mir(functions).signature(by_name[name])
            widths = [w for w in widths if w]
            # A function without a result, or with arguments of several widths, run.c can't compare.
            if not result or len(set(widths)) > 1:
                tally["same", "not run: no answer to compare"] += 1
                accepted.append((name, address, bit, "same", "not run"))
                continue
            run.append((name, address, bit, f"{code.starts[name][0]:x} {address:x} {code.word(address) ^ 1 << bit:x} "
                        f"{len(widths)} {widths[0] if widths else 64} {result}"))

        def docker(*words, data=None):
            done = subprocess.run(["docker", "exec", "-i", args.container, *words], input=data, capture_output=True)
            if done.returncode:
                sys.exit(f"FAIL: {words[0]} in the container: {done.stderr.decode()[-2000:]}")
            return done.stdout.decode()

        # run.c's own controls: app::mix as it is must answer `same`, with `or` for its `eor` otherwise.
        start, size = code.starts["app::mix"]
        eor = next(a for a in range(start, start + size, 4) if code.word(a) & 0xFF200000 == 0xCA000000)
        controls = [f"{start:x} {eor:x} {w:x} 2 64 64" for w in (code.word(eor), code.word(eor) ^ 3 << 29)]

        docker("mkdir", args.there)
        for name, data in (("run.c", (HERE / "run.c").read_bytes()), ("program", (work / "program").read_bytes())):
            docker("sh", "-c", f"cat > {args.there}/{name}", data=data)
        docker("gcc", "-O1", "-Wall", "-o", f"{args.there}/run", f"{args.there}/run.c")
        answers = docker(f"{args.there}/run", f"{args.there}/program",
                         data="".join(line + "\n" for line in controls + [r[3] for r in run]).encode()).splitlines()
        if answers[0] != "same" or not answers[1].startswith("differs"):
            sys.exit(f"FAIL: run.c's controls answer {answers[:2]}")
        print(f"control, unchanged word: same; control, eor made orr: {answers[1]}")
        answers = answers[2:]
        if len(answers) != len(run):
            sys.exit(f"FAIL: {len(answers)} answers for {len(run)} changes")
        for (name, address, bit, _), answer in zip(run, answers):
            kind = "miss" if answer.startswith("differs") else "same"
            why = {"same": "run", "cannot": "not run: the function doesn't run alone"}
            tally[kind, why.get(answer, "answers otherwise")] += 1
            accepted.append((name, address, bit, kind, answer))

    print(f"{len(good)} checked ranges, {total} single-bit changes, {len(changes)} tried"
          + (f" (seed {args.seed})" if args.sample else " (all)"))
    for kind in ("rejected", "unknown", "equivalent", "same", "miss"):
        mine = {why: n for (k, why), n in tally.items() if k == kind}
        print(f"  {kind}: {sum(mine.values())} " + ", ".join(f"({why}: {n})" for why, n in sorted(mine.items())))
    # One small reproducer for each function and kind of word that is missed.
    shown = {}
    for name, address, bit, kind, answer in sorted(accepted):
        if kind == "miss":
            word = code.word(address)
            shown.setdefault((word >> 22, bit), (name, address - code.starts[name][0], word, bit, answer))
    for name, offset, word, bit, answer in sorted(shown.values()):
        print(f"  miss: {name}+{offset}: word {word:#010x}, bit {bit}: {answer}")
    if args.record:
        args.record.write_text("function\toffset\tword\tbit\tclass\tdetail\n" + "".join(
            f"{n}\t{a - code.starts[n][0]}\t{code.word(a):#010x}\t{b}\t{k}\t{d}\n" for n, a, b, k, d in sorted(accepted)))


if __name__ == "__main__":
    main()
