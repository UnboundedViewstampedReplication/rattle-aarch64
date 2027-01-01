#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the hardware samples of the A64 model through the Darwin model, in AnTT.

usage: samples.py ANTT [--write]    --write replaces samples.tsv, and without it the file has to be as computed

Each sample is one instruction that an ARM64 processor ran, with the state before and after. The Darwin model has to
decode its word and, if it does, give the state that the processor gave. The kernel evaluates both by `refl`. Where the
processor and the Darwin model differ, the lemma says what the Darwin model does instead.
"""
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kernel import admit
from subset import ROWS, constructor

HERE = Path(__file__).resolve().parent
SAMPLE = HERE / "../../rattle/compiler/backend/aarch64/model/tests/vectors/sample"
SP = 0x300000001080


def rows():
    for path in sorted(SAMPLE.resolve().glob("*.tsv")):
        for line in path.read_text().splitlines():
            if line and not line.startswith("#"):
                yield line.split("\t")


def state(text, before=None):
    regs = dict(before or {"sp": SP, "nzcv": 0})
    for item in text.split():
        name, value = item.split("=")
        regs[name] = int(value, 16)
    return regs


def number(data):
    """The number that the 256 bytes of a memory window make, low byte first."""
    assert len(data) == 512, len(data)
    return int.from_bytes(bytes.fromhex(data), "little")


def window(text):
    """The address of the memory window before the instruction, and its number."""
    if text == "-":
        return 0x300000001000, 0
    address, data = text.split(":")
    return int(address, 16), number(data)


HEAD = """from Arm64.Base use slice, u32
from Arm64.Decode use decode
from DarwinSubset.Observe use after, observe, runs_on, start
from std.Bool use true
from std.List use [], ◌∷◌
from std.Option use none, some
from std.Path use refl, ◌≡◌
"""


def kind(row):
    """What the kernel has to confirm of a sample.

    `outside`: no instruction. `agrees`: the processor's state. `goes on`: a next state where the processor faulted.
    `keeps the tag`: the processor's state, but that `ret` leaves the top byte of its target in `pc`.
    """
    if constructor(int(row[4], 16)) is None:
        return "outside"
    if row[9] == "ok" and row[10] == "tagged":
        assert constructor(int(row[4], 16)) == "Ret"
        return "keeps the tag"
    # A branch that faults has jumped already: the fault is that of the next fetch.
    jumped = row[0].startswith("control")
    return "agrees" if row[9] == "ok" or jumped else "goes on"


def lemma(row):
    name, word = "s_" + row[0].replace("-", "_"), f"0x{row[4]}"
    if kind(row) == "outside":
        return f"{name} : decode {word} ≡ none\nunfolding decode slice u32\n{name} = refl\n"
    before = state(row[5])
    end = state(row[7], before)
    if kind(row) == "keeps the tag":
        assert end["pc"] == end["x30"] % 2 ** 56
        end["pc"] = end["x30"]
    base, memory = window(row[6])
    changed = memory if row[8] == "-" else number(row[8])
    xs = lambda s: "[ " + ", ".join(str(s.get(f"x{i}", 0)) for i in range(31)) + " ]"
    start = f"(start {xs(before)} {before['sp']} {before['pc']} {before['nzcv']} {base} {memory})"
    if kind(row) == "goes on":
        return f"{name} : runs_on {word} {start} ≡ true\nunfolding runs_on\n{name} = refl\n"
    after = f"some (after {xs(end)} {end['sp']} {end['pc']} {end['nzcv']} {changed})"
    return f"{name} : observe {word} {base} {start} ≡ {after}\nunfolding observe\n{name} = refl\n"


def main():
    samples = list(rows())
    admit(sys.argv[1], HEAD, list(map(lemma, samples)))
    counts = Counter(map(kind, samples))
    text = "id\tword\tassembly\tdarwin\tresult\n" + "".join(
        f"{row[0]}\t{row[4]}\t{row[3]}\t{constructor(int(row[4], 16)) or '-'}\t{kind(row)}\n" for row in samples)
    path = HERE / "samples.tsv"
    if "--write" in sys.argv:
        path.write_text(text)
    elif path.read_text() != text:
        raise SystemExit("samples.tsv is not as computed")
    known = {constructor(int(row[4], 16)) for row in samples} - {None}
    print(f"{len(samples)} samples: {counts['agrees']} give the processor's state, {counts['goes on']} go on where the "
          f"processor faulted, {counts['keeps the tag']} keep an address tag that the processor drops, {counts['outside']} have no instruction in the Darwin model")
    print(f"{len(known)} of {len(ROWS)} constructors have a sample; without one: "
          f"{', '.join(r[0] for r in ROWS if r[0] not in known) or 'none'}")


if __name__ == "__main__":
    main()
