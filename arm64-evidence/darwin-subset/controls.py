#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Alter the map, a model or what a step asks for, one at a time, and see that the kernel refuses it.

usage: controls.py ANTT PEER    PEER is the checkout that fetch.sh makes, of which copies are altered

Each control checks all of this project, and with it the lemmas of samples.py for the samples that the Darwin model
decodes. ANTT_CACHE_DIR may name a cache with what is not altered. A control of A64 uses none.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from samples import HEAD, kind, lemma, rows

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
A64 = ROOT / "rattle/compiler/backend/aarch64/model/a64"
ASSEMBLER = ROOT / "rattle/build/mounts-proofs/a64_assembler"
SAMPLES = [row for row in rows() if kind(row) != "outside"]


def sample(*words):
    """The lemmas of the samples whose assembly starts with one of these."""
    return {"s_" + row[0].replace("-", "_") for row in SAMPLES if row[3].split()[0] in words}


# What is altered, the file, the text and what stands in its place, and lemmas that have to be refused. A file with no
# folder is of the Darwin model.
CONTROLS = [
    ("nothing", None, None, None, set()),
    ("map: movz to movk", "src/Map.antt", "some (MovZero ", "some (MovKeep ", {"same_word", "same_step"}),
    ("map: a pair's offset times 16", "src/Map.antt", "(pos (imm7 * 8))", "(pos (imm7 * 16))", {"pair_field", "offset_pair"}),
    ("encoder: another opcode for ldrb", "Encode", "0x39400000", "0x39c00000",
     {"darwin_round_trip", "exact", "same_word"}),
    ("encoder: the registers of stp exchanged", "Encode",
     "0xa9000000 + bits 7 imm7 * 2 ^ 15 + bits 5 rt2 * 2 ^ 10 + bits 5 rn * 2 ^ 5 + bits 5 rt1",
     "0xa9000000 + bits 7 imm7 * 2 ^ 15 + bits 5 rt1 * 2 ^ 10 + bits 5 rn * 2 ^ 5 + bits 5 rt2",
     {"darwin_round_trip", "exact", "same_word"}),
    ("decoder: another opcode for ldrb", "Decode", "eqb op10 0x0e5", "eqb op10 0x0e7",
     {"ldrb_word", "darwin_round_trip", "exact"} | sample("ldrb")),
    ("decoder: the registers of sub exchanged", "Decode", "(some (Insn.SubReg rd rn rm))", "(some (Insn.SubReg rd rm rn))",
     {"subReg_word", "darwin_round_trip", "exact"}),
    ("decoder: add of a shifted register taken for add", "Decode", "eqb op11 0x458 && eqb mid6 0", "eqb op11 0x458", {"exact"}),
    ("A64 encoder: movz with the opcode of movn", "assembler/src/specs/Encoding.antt",
     "encode_word (MovZero r n shift) = only_if (ltb n 65536 && ltb shift 4) (0xD2800000",
     "encode_word (MovZero r n shift) = only_if (ltb n 65536 && ltb shift 4) (0x92800000", {"a64_round_trip", "same_word"}),
    ("A64 decoder: the operands of add, sub and logic exchanged", "a64/src/Insn/Int.antt",
     "(cond (has w 10 6 0)\n        (some (Alu op (dest w) (first w) (second w)))",
     "(cond (has w 10 6 0)\n        (some (Alu op (dest w) (second w) (first w)))", {"a64_round_trip"}),
    ("flags: the carry of subs is a borrow", "Semantics", "let fl_c = leb b a in", "let fl_c = leb a b in", {"subs_flags"}),
    ("flags: overflow without the result's sign", "Semantics", " && not (beq fl_n a_neg) in", " in", {"subs_flags"}),
    ("flags: b.gt leaves out zero", "State", "eval_cond Cond.GT f = not f.z && beq f.n f.v", "eval_cond Cond.GT f = beq f.n f.v",
     {"same_condition"}),
    ("step: ldr scales by 4", "Semantics", "(bits 12 imm12 * 8) in\n    let val", "(bits 12 imm12 * 4) in\n    let val",
     {"same_step"}),
    ("step: ret goes to x29", "Semantics", "let target = read_gpr s.regs LR in", "let target = read_gpr s.regs 29 in",
     {"same_step"} | sample("ret")),
    ("side condition: no alignment of sp", "src/Steps.antt", "pub aligned : base ≡ 31 →", "pub aligned : base ≡ 32 →", {"same_step"}),
    ("side condition: an access past the end", "src/Steps.antt", "% 2 ^ 64 + size ≤ 2 ^ 64", "% 2 ^ 64 + size ≤ 2 ^ 64 + 1",
     {"within", "within_pair"}),
    ("side condition: ldp of one register", "src/Steps.antt", "(rt1 ≢ rt2) ×", "(rt1 ≢ rn) ×", {"same_step"}),
]


def library(source, target, mounts):
    """Copy a library. Its mounts are relative to where it stood, so they become absolute, but for the ones given here."""
    shutil.copytree(source, target)
    path = target / "antt-project.json"
    project = json.loads(path.read_text())
    project["mounts"] = {name: str((source / at).resolve()) for name, at in project["mounts"].items()} | mounts
    path.write_text(json.dumps(project))


def control(antt, peer, name, file, old, new, expected):
    # The project's mounts are relative, so the copy stands beside it.
    with tempfile.TemporaryDirectory(prefix="darwin-subset-control-", dir=HERE.parent) as folder:
        folder = Path(folder)
        shutil.copytree(HERE / "src", folder / "src")
        shutil.copytree(peer / "arm64-model/antt", folder / "peer/arm64-model/antt")
        (folder / "peer/antt").symlink_to(ROOT / "antt")
        project = json.loads((HERE / "antt-project.json").read_text())
        project["mounts"]["Arm64"] = "peer/arm64-model/antt"
        ours = bool(file) and file.startswith(("a64/", "assembler/"))
        if ours:
            library(ASSEMBLER, folder / "assembler", {"Rattle.a64_assembler": "."})
            library(A64, folder / "a64", {"Rattle.a64_assembler": "../assembler"})
            project["mounts"] |= {"A64": "a64", "Rattle.a64_assembler": "assembler"}
        (folder / "antt-project.json").write_text(json.dumps(project))
        (folder / "src/Samples.antt").write_text(HEAD + "\n" + "\n".join(map(lemma, SAMPLES)))
        with (folder / "src/Lib.antt").open("a") as lib:
            lib.write("pub mod Samples\n")
        if file:
            path = folder / (file if "/" in file else f"peer/arm64-model/antt/Arm64/{file}.antt")
            text = path.read_text()
            if text.count(old) != 1:
                raise SystemExit(f"{name}: the text is {text.count(old)} times in {file}")
            path.write_text(text.replace(old, new))
        command = [antt, "check", *(["--no-cache"] if ours else []), "src"]
        run = subprocess.run(command, cwd=folder, capture_output=True, text=True, timeout=1200)
    out = run.stdout + run.stderr
    errors = re.findall(r"^src/\w+\.antt:\d+:\d+: (?!note|warning)\w+: (.*)$", out, re.M)
    refused = {name[1] or name[2] for name in (re.search(r"^in `(\w+)`|\(in `(\w+)`\)$", error) for error in errors) if name}
    for names in re.findall(r"^src/\w+\.antt:\d+:\d+: DependsOnUnadmitted: .*: ([^:]+)$", out, re.M):
        refused |= set(re.sub(r" \(via \w+\)", "", names).split(", "))
    good = run.returncode != 0 and expected <= refused if file else run.returncode == 0 and not refused
    lemmas = sorted(n for n in refused if not n.startswith("s_"))
    count = len(refused) - len(lemmas)
    told = ", ".join(lemmas + ([f"{count} samples"] if count else [])) or "nothing"
    return good, f"{name}: refused {told}" + ("" if good else f"\n{out[-3000:]}")


if __name__ == "__main__":
    antt, peer = (Path(arg).resolve() for arg in sys.argv[1:3])
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda row: control(antt, peer, *row), CONTROLS))
    for good, line in results:
        print("pass" if good else "FAIL", line)
    sys.exit(not all(good for good, _ in results))
