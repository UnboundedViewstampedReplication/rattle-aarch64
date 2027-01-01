#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check common observations once per case. Keep LDAPR outside the compiler model."""
import json
import re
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
    generator = HERE / "windows.py" if (work / "public").exists() else TOOLS / "gen_lemmas.py"
    subprocess.run([sys.executable, "-B", generator, vectors, project,
                    "--unfold", work / "unfold.json", "--only", "@" + str(ids)], check=True)
    records = b2.read_tsv(project / "manifest.tsv")
    if ({row[0] for row in records} != identifiers or len(records) != len(identifiers)
            or any(row[5] != "lemma" for row in records)):
        raise ValueError(f"{name} must have one exact comparison per input")
    if name in ("rcpc", "extra"):
        # Separate projects for operations outside the compiler model. Keep every observed word
        # and expected state as generated, changing just the step under test.
        helper = project / "src/Common.antt"
        text = helper.read_text()
        marker = "from A64.Step use access_of, decode, run_word"
        if text.count(marker) != 1 or text.count("(run_word word ") != 1:
            raise ValueError("unexpected template")
        mod = name.capitalize()
        (project / f"src/{mod}.antt").write_bytes((HERE / f"{name}.antt").read_bytes())
        lib = project / "src/Lib.antt"
        lib.write_text(lib.read_text().replace("pub mod Common", f"pub mod {mod}\npub mod Common"))
        text = text.replace(marker, f"from A64.Step use access_of, decode\nfrom B2Vectors.{mod} use {name}_word")
        helper.write_text(text.replace("(run_word word ", f"({name}_word word "))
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
    extra = {key for key, row in native.items() if re.search(r"\b[sd](?:[89]|1[0-5])\b", row[3])}
    if (work / "public").exists():
        if len(extra) != 18 or extra & rcpc:
            raise ValueError("unexpected reserved-register cases")
        check(work, "extra", extra, work / "m-native/tsv")
    elif extra:
        raise ValueError("unexpected reserved register in the independent workload")
    check(work, "direct", native.keys() - rcpc - extra, work / "m-native/tsv")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
