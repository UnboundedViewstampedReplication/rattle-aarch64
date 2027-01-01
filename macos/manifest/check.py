#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Checks of manifest_build.py on copies of the example, each with what has to be refused.

    check.py KIT {manifest|shims|callbacks|collisions}
"""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import manifest_build as build

EXAMPLE = build.HERE / "example"
OUTPUT = ["c 22", "back 21", "owned 5", "slice 6", "text 5", "narrow 198", "volume 3", "dropped 5"]
LEVELS = ("baseline", "o3", "o3-whole")


class Copy:
    """A copy of the example that one check edits and builds."""

    def __init__(self, kit, work):
        self.kit, self.work, self.count = kit, work, 0
        self.root = Path(shutil.copytree(EXAMPLE, work / "project"))

    def edit(self, name, old, new):
        path = self.root / name
        text = path.read_text()
        if text.count(old) != 1:
            raise ValueError(f"{name} doesn't have {old!r} once")
        path.write_text(text.replace(old, new))

    def build(self, level="baseline"):
        """Runs the command as a user does, so a refusal has all that the tools printed."""
        self.count += 1
        out = self.work / f"program{self.count}"
        result = subprocess.run([sys.executable, "-B", build.HERE / "manifest_build.py", self.kit,
                                 self.root / "project.toml", "-o", out, "--level", level],
                                capture_output=True, text=True, timeout=3600)
        if result.returncode:
            raise ValueError(result.stderr)
        return out

    def output(self, level="baseline"):
        program = self.build(level)
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", program], check=True)
        result = subprocess.run([program], capture_output=True, text=True, timeout=60)
        if result.returncode:
            raise ValueError(f"the program exited {result.returncode}: {result.stderr[-500:]}")
        return result.stdout.splitlines()

    def expect(self, wanted, what, level="baseline"):
        got = self.output(level)
        if got != wanted:
            raise ValueError(f"{what}: {got}, not {wanted}")
        print(f"PASS {what} ({level})", flush=True)

    def refused(self, reason, what, level="baseline"):
        before = set(self.work.iterdir())
        try:
            self.build(level)
        except ValueError as error:
            if reason not in str(error):
                raise ValueError(f"{what}: refused for another reason: {str(error)[-3000:]}") from None
            if set(self.work.iterdir()) != before:
                raise ValueError(f"{what}: refused and still left a file")
            print(f"REFUSED {what} ({level}): {reason}", flush=True)
            return
        raise ValueError(f"{what}: should be refused")


def changed(line, old, new):
    return [new if x == old else x for x in line]


def manifest(copy):
    """C, a Rust file, a Cargo package and a Rattle crate; features and edits reach the output."""
    copy.expect(OUTPUT, "one manifest drives all four")
    copy.edit("project.toml", 'path = "greeting"\n', 'path = "greeting"\nfeatures = ["loud"]\n')
    copy.expect(changed(OUTPUT, "volume 3", "volume 11"), "the selected feature reaches the output")
    copy.edit("greeting/src/lib.rs", "11 } else", "12 } else")
    copy.expect(changed(OUTPUT, "volume 3", "volume 12"), "a changed dependency reaches the output")
    copy.edit("project.toml", '["loud"]', '["quiet"]')
    copy.refused("does not have", "a feature that the package lacks")


def shims(copy):
    """A slice, a text and an owned value that is borrowed and dropped, through generated shims."""
    copy.expect(OUTPUT, "slice 6, text 5, borrowed 5, dropped once")
    copy.edit("app.rt", "fn length(text: &str) -> usize;", "fn length(text: &str) -> u32;")
    copy.refused("mismatched types", "a result type that the Rust function doesn't have")
    copy.edit("app.rt", "fn length(text: &str) -> u32;", "fn length(text: &str) -> usize;")
    copy.edit("app.rt", "fn total(values: &[u32]) -> u32;", "fn total(values: &[u64]) -> u32;")
    copy.refused("mismatched types", "a slice of another type")


def callbacks(copy):
    """Only C refers to the export `rat_twice`."""
    for level in LEVELS:
        copy.expect(OUTPUT, "C called the export back", level)
    copy.edit("app.rt", '''#[unsafe(no_mangle)]
pub extern "C" fn rat_twice(x: u32) -> u32 {
    x.wrapping_mul(2)
}

''', "")
    for level in LEVELS:
        copy.refused("_rat_twice", "a callback without a definition", level)


def collisions(copy):
    """An export, or a C or Rust function, with a name that the Darwin runtime takes from libSystem."""
    copy.edit("app.rt", "fn main() {", '''#[unsafe(export_name = "write")]
pub extern "C" fn shadow(x: u32) -> u32 {
    x
}

fn main() {''')
    for level in ("baseline", "o3"):
        copy.refused(build.RUNTIME_EXPORTS, "an export named write", level)
    copy.edit("app.rt", 'export_name = "write"', 'export_name = "rat_other"')
    for level in ("baseline", "o3"):
        copy.expect(OUTPUT, "unrelated exports, one of them called from C", level)
    for name, old, new in (
            ("helper.c", "uint32_t c_mix", "int getppid(void) { return 3; }\n\nuint32_t c_mix"),
            ("local.rs", "pub struct Counted",
             '#[unsafe(no_mangle)]\npub extern "C" fn getppid() -> i32 {\n    3\n}\n\npub struct Counted')):
        copy.edit(name, old, new)
        copy.refused("getppid: " + build.RUNTIME_FOREIGN, f"a function named getppid in {name}")
        copy.edit(name, new, old)


CHECKS = {f.__name__: f for f in (manifest, shims, callbacks, collisions)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    parser.add_argument("check", choices=CHECKS)
    args = parser.parse_args()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            CHECKS[args.check](Copy(args.kit.resolve(strict=True), Path(tmp).resolve()))
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"check: {error}\n")


if __name__ == "__main__":
    main()
