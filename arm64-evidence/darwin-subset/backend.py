#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare the Darwin model with the encoders of the backend that it is for, and write backend.tsv.

usage: backend.py ANTT PEER [--write]    PEER is the checkout that fetch.sh makes. Without --write, backend.tsv has
                                         to be as computed

Each encoder of `encode.rt` holds its instruction's word with the registers and numbers left 0. The word is one of a
constructor, or the kernel confirms that the Darwin model does not decode it. An encoder counts as called if the sources of
`arm64_baseline` name an assembler method that names it. That is a search of the text, not of what runs.
"""
from collections import Counter
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kernel import admit
from subset import ROWS, constructor

HERE = Path(__file__).resolve().parent
# What the model has nothing for. The order is that of the first match.
GAPS = [
    ("writes flags", r"subs_imm|cmp_imm|adds_reg|fcmp_[sd]"),
    ("reads and writes flags", r"adcs_reg|sbcs_reg"),
    ("reads flags", r"csel|cset"),
    ("float or vector", r"\w+_(q|s|d|v16b|v2d|v8b|b16|b8|s_w|w_s|x_d|d_x|s_x|w_d|x_s|d_w|d_s|s_d)"),
    ("ordered or exclusive", r"(ldar|stlr|ldaxr|stlxr)(_w|h|b)?|dmb_ish"),
    ("width", r"(ldr|str)32|(ldrh|strh)16|ldrs[bhw](64)?|[us]xt[bh]|(clz|rbit|rev|rev16)_w"),
    ("addressing", r"stp_pre|ldp_post"),
    ("64-bit integer", r"movn|msub|[us]div|(lsl|lsr|asr)_reg|[us]mulh|clz|rbit|rev|rev16"),
    ("control", r"svc|brk|br|yield"),
]
HEAD = """from Arm64.Base use slice, u32
from Arm64.Decode use decode
from std.Option use none
from std.Path use refl, ◌≡◌
"""


def functions(path):
    parts = re.split(r"\n\s*(?:pub )?fn (\w+)", path.read_text())
    return dict(zip(parts[1::2], parts[2::2]))


def reached(start, calls):
    seen, todo = set(), set(start)
    while todo:
        name = todo.pop()
        seen.add(name)
        todo |= calls(name) - seen
    return seen


def encoders(peer):
    """Each encoder, its word, and whether the backend names it."""
    backend = peer / "rattle/compiler/backend"
    encode = functions(backend / "arm64/src/encode.rt")
    methods = functions(backend / "arm64/src/asm.rt")
    lower = "\n".join(p.read_text() for p in sorted((backend / "codegen/arm64_baseline/src").glob("*.rt")))
    names = lambda text: {name for name in re.findall(r"\b(enc_\w+)\(", text) if name in encode}
    used = reached({m for m in methods if re.search(rf"\.{m}\(", lower)},
                   lambda m: {c for c in re.findall(r"self\s*\.(\w+)\(", methods[m]) if c in methods})
    called = reached({e for m in used for e in names(methods[m])} | names(lower), lambda e: names(encode[e]))
    words = {}
    for name, body in encode.items():
        if not name.startswith("enc_"):
            continue
        found = re.search(r"0x([0-9a-f]{4}_[0-9a-f]{4})\b", body)
        words[name] = int(found[1].replace("_", ""), 16) if found else min(names(body))
    for name, word in words.items():
        # `cmp` is the encoder of `subs` with the zero register, and `ret` takes a register, which is x30 for a return.
        word = words[word] | 31 if isinstance(word, str) else word
        yield name[4:], word | 30 << 5 if name == "enc_ret" else word, name in called


def main():
    lines, missing = [], []
    for name, word, called in encoders(Path(sys.argv[2]).resolve()):
        has = constructor(word)
        gap = "-" if has else next((gap for gap, names in GAPS if re.fullmatch(names, name)), None)
        if gap is None:
            raise SystemExit(f"{name} is in no group")
        lines.append((name, f"{word:08x}", has or "-", gap, "yes" if called else "no"))
        if not has:
            missing.append(f"{name} : decode 0x{word:08x} ≡ none\nunfolding decode slice u32\n{name} = refl\n")
    admit(sys.argv[1], HEAD, missing)
    text = "encoder\tword\tdarwin\tgap\tcalled\n" + "".join("\t".join(line) + "\n" for line in lines)
    path = HERE / "backend.tsv"
    if "--write" in sys.argv:
        path.write_text(text)
    elif path.read_text() != text:
        raise SystemExit("backend.tsv is not as computed")
    known = {line[2] for line in lines}
    print(f"{len(lines)} encoders of the backend: {len(lines) - len(missing)} are of the Darwin model, {len(missing)} are not")
    for gap, count in Counter(line[3] for line in lines if line[2] == "-").most_common():
        print(f"  {gap}: {count}, {sum(line[3] == gap and line[4] == 'yes' for line in lines)} of them called")
    print(f"constructors with no encoder in the backend: {', '.join(row[0] for row in ROWS if row[0] not in known)}")


if __name__ == "__main__":
    main()
