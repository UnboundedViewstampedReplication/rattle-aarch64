#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check common observations once per case. Keep LDAPR outside the compiler model."""
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
TOOLS = Path("rattle/compiler/backend/aarch64/model/tests/vectors").resolve()
sys.path.insert(0, str(TOOLS))
import b2
from summarize import describe, load


def check(work, name, identifiers, vectors):
    project = work / name
    ids = work / (name + ".ids")
    ids.write_text("\n".join(sorted(identifiers)) + "\n")
    subprocess.run([sys.executable, "-B", TOOLS / "gen_lemmas.py", vectors, project,
                    "--unfold", work / "unfold.json", "--only", "@" + str(ids)], check=True)
    records = b2.read_tsv(project / "manifest.tsv")
    if len(records) != len(identifiers) or any(row[5] != "lemma" for row in records):
        raise ValueError(f"{name} must have one exact comparison per input")
    if name == "rcpc":
        # Separate project for unsupported LDAPR. Keep every observed word
        # and expected state as generated, changing just the step under test.
        helper = project / "src/Common.antt"
        text = helper.read_text()
        marker = "from A64.Step use access_of, decode, run_word"
        if text.count(marker) != 1 or text.count("(run_word word ") != 1:
            raise ValueError("unexpected template")
        (project / "src/Rcpc.antt").write_bytes((HERE / "rcpc.antt").read_bytes())
        lib = project / "src/Lib.antt"
        lib.write_text(lib.read_text().replace("pub mod Common", "pub mod Rcpc\npub mod Common"))
        text = text.replace(marker, "from A64.Step use access_of, decode\nfrom B2Vectors.Rcpc use rcpc_word")
        helper.write_text(text.replace("(run_word word ", "(rcpc_word word "))
    env = dict(os.environ, ANTT_CACHE_DIR=str(project / "cache"))
    subprocess.run([os.environ.get("ANTT", "antt"), "check", "src"], cwd=project, env=env, check=True)
    print(f"PASS {name} comparisons={len(records)}", flush=True)


def main(work):
    native = load(work / "m-native/tsv")
    emulated = load(work / "m-qemu/tsv")
    describe(native, emulated)
    if native != emulated or len(native) != 6458 or any(r[9] != "ok" for r in native.values()):
        raise ValueError("expected 6458 identical successful hardware and emulated observations")
    rcpc = {key for key, row in native.items() if row[3].startswith("ldapr")}
    if len(rcpc) != 64:
        raise ValueError("expected four LDAPR widths with sixteen inputs each")
    names = b2.unfoldable_names(TOOLS.parent.parent / "a64")
    (work / "unfold.json").write_text(json.dumps({"*": names}))
    check(work, "rcpc", rcpc, work / "m-native/tsv")
    check(work, "direct", native.keys() - rcpc, work / "m-native/tsv")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
