#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Give the rustc comparison a program for each of its answers."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

SHARED = "pub fn total(words: &[String]) -> usize { words.iter().map(String::len).sum() }\n"
# Name, program, exit status of the comparison, what it says and what it prints.
CASES = (
    ("same", """\
mod shared;
use std::io::Read;
fn main() {
    let words: Vec<String> = std::env::args().skip(1).collect();
    let mut input = String::new();
    std::io::stdin().read_to_string(&mut input).unwrap();
    std::fs::write("here.txt", &input).unwrap();
    println!("{} {}", shared::total(&words), std::fs::read_to_string("here.txt").unwrap());
    std::process::exit(7);
}
""", 0, "same 8 bytes of output and status 7", b"5 input\n"),
    ("different", 'fn main() { println!("{}", std::process::id()); }\n',
     1, "mismatch, rustc vs Rattle: stdout differs", b""),
    ("rustc refuses", "#[total]\nfn answer() -> u8 { 42 }\n"
     'fn main() { println!("{}", answer()); }\n',
     2, "rustc refused the source", b""),
    ("Rattle refuses", "union U { a: u32 }\nfn main() { let _u = U { a: 1 }; }\n",
     3, "Rattle refused a source that rustc accepts", b""),
)


def check(prefix, installed=False):
    tool = Path(__file__).resolve().parent / "differential.py"
    cmd = ([prefix / "bin/rattle-mac", "compare-rust", "--unproved"] if installed
           else [sys.executable, "-B", tool, prefix])
    failed = []
    for label, program, status, said, printed in CASES:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "main.rs").write_text(program)
            (work / "shared.rs").write_text(SHARED)
            result = subprocess.run(
                [*cmd, work / "main.rs", "--", "ab", "cde"],
                input=b"input", capture_output=True)
            report = result.stderr.decode("utf-8", "replace")
            if installed:
                required = ["Rattle ARM64 ", "baseline, unproved", "rustc ", "edition 2024"]
                if status == 1:
                    required.append("stdout differs at byte ")
                if status == 3:
                    required.extend(["unsupported construct", "union"])
                for text in required:
                    if text not in report:
                        raise AssertionError((label, text, report))
            left = sorted(path.name for path in work.iterdir())
        if (result.returncode, result.stdout) != (status, printed) or said not in report \
                or left != ["main.rs", "shared.rs"]:
            failed.append(label)
            print(f"FAIL {label}: status {result.returncode}, {result.stdout[:200]!r}\n"
                  f"{report[-2048:]}", flush=True)
        else:
            print(f"PASS {label}: status {status}, {said}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="an installed native kit")
    parser.add_argument("--installed", action="store_true", help="use the kit launcher")
    opts = parser.parse_args()
    sys.exit(check(opts.prefix.resolve(strict=True), opts.installed))
