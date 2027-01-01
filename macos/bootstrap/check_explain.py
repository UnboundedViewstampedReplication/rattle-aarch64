#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the project explanation command in a kit, outside the checkout."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

from check_invalidation import fixture


def check(kit, base):
    src = base / "source"
    fixture(kit, src)
    main = src / "app/main.rt"
    main.write_text(main.read_text().replace("helper::choice()", "helper::choice() as u8"))
    helper = src / "first/src/lib.rt"
    before = helper.read_text()
    previous = None
    for case, code, number in (("initial", before, 4), ("same", before, 4),
                               ("comment", before + "// comment\n", 4),
                               ("body", before.replace("4", "8") + "// comment\n", 8),
                               ("signature", before.replace("4", "8").replace("u8", "u16")
                                + "// comment\n", 8)):
        helper.write_text(code)
        out = base / case
        record = out.with_suffix(".json")
        cmd = [kit / "bin/rattle-mac", "project", src / "app.crates", "--unproved",
               "--store", "../store", "--explain", record, "--jobs", "2", "-o", out]
        if previous:
            cmd.extend(["--since", previous])
        subprocess.run(cmd, check=True, timeout=300)
        result = subprocess.check_output([out], text=True, timeout=15)
        data = json.loads(record.read_text())
        rows = data["crates"]
        expected = "hit" if case == "same" else "miss"
        if (result != f"first {number}\n" or not data["linked"]
                or rows["sibling"]["reuse"] != ("miss" if not previous else "hit")
                or rows["helper"]["reuse"] != expected or rows["app"]["reuse"] != expected):
            raise ValueError(f"{case}: unexpected build or cache decisions")
        if previous and case != "same":
            if (rows["helper"]["first_changed_input"] != "src/link/src/lib.rt"
                    or rows["app"]["first_changed_input"] != "dependency/helper"):
                raise ValueError(f"{case}: missing input diagnosis")
        print(case, result.strip(), [rows[x]["reuse"] for x in ("helper", "sibling", "app")], flush=True)
        previous = record


def checked(kit, base):
    project = Path(__file__).resolve().parents[1] / "package/dev/test-example/app.crates"
    record = base / "proof.json"
    subprocess.run([kit / "bin/rattle-mac", "project", project, "--store", base / "proof-store",
                    "--explain", record, "-o", base / "program"], check=True, timeout=900)
    data = json.loads(record.read_text())
    rows = data["crates"]
    if (not data["program_verdict_started"] or not data["linked"]
            or rows["square"]["reuse"] != "miss"
            or rows["std"]["reuse"] != "hit" or "theorem" not in rows["app"]["steps"]):
        raise ValueError("expected a fresh square proof, packed std and a program verdict")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("kit", type=Path)
    parser.add_argument("--checked", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        action = checked if args.checked else check
        action(args.kit.resolve(strict=True), Path(work).resolve())
