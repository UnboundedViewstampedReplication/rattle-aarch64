#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a project that has a dialect `.rs` root and a `.rt` dependency."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HELPER = "pub fn twice(x: u32) -> u32 { x.wrapping_mul(2) }\n"
APP = 'fn main() { println!("{}", helper::twice(21)); }\n'
MANIFEST = "helper helper.rt\napp app.rs helper std\n"

# The changed file, its new text and what the refusal has to say.
REFUSALS = {
    "undeclared dependency": ("app.crates", "helper helper.rt\napp app.rs std\n",
                              ("app.rs:1", "`helper`", "crate app")),
    "dependency out of order": ("app.crates", "app app.rs helper std\nhelper helper.rt\n",
                                ("app.crates:1", "out-of-order dependency")),
    "missing name in the dependency": ("app.rs", APP.replace("twice", "thrice"),
                                       ("nothing named `thrice`", "app.rs:1", "crate app")),
    "Rattle contract in the dialect": ("app.rs", "#[total]\nfn zero() -> u32 ensures { result ≡ 0 } "
                                       "{ 0 }\n" + APP, ("app.rs:2", "crate app")),
    "dialect attribute in a .rs root": ("app.rs", "#![dialect(Rust)]\n" + APP,
                                        ("already picks its dialect", "crate app")),
}


def check(command):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        files = {"app.crates": MANIFEST, "helper.rt": HELPER, "app.rs": APP}
        for name, text in files.items():
            (work / name).write_text(text)

        def build(output):
            return subprocess.run([*command, work / "app.crates", "-o", work / output],
                                  capture_output=True, text=True, stdin=subprocess.DEVNULL)

        result = build("app")
        if result.returncode:
            raise ValueError(f"the project did not build\n{result.stderr[-2048:]}")
        said = subprocess.run([work / "app"], capture_output=True, text=True, check=True).stdout
        if said != "42\n":
            raise ValueError(f"expected 42, got {said!r}")
        print("PASS .rs root with a .rt dependency built from a manifest and printed 42", flush=True)
        for label, (name, text, reasons) in REFUSALS.items():
            (work / name).write_text(text)
            result = build("refused")
            (work / name).write_text(files[name])
            if result.returncode != 1 or os.path.lexists(work / "refused") \
                    or not all(reason in result.stderr for reason in reasons):
                raise ValueError(f"{label}: status {result.returncode}\n{result.stderr[-2048:]}")
            first = next(line for line in result.stderr.splitlines()
                         if line.startswith(("error:", "build:")))
            print(f"PASS {label} refused, no program: {first.replace(str(work) + '/', '')}",
                  flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="an installed native kit")
    prefix = parser.parse_args().prefix.resolve(strict=True)
    build = Path(__file__).resolve().parents[1] / "bootstrap/build.py"
    check([sys.executable, "-B", build, prefix])
