#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The controls of compare.py, each on a fresh copy of a real inventory. See README.md."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from compare import listed
from export import digest

HERE = Path(__file__).resolve().parent


def compare(*words):
    done = subprocess.run([sys.executable, "-B", str(HERE / "compare.py"), *map(str, words)],
                          capture_output=True, text=True, timeout=900)
    return done.returncode, done.stdout + done.stderr


def expect(label, result, code, text):
    good = result[0] == code and text in result[1]
    print(f"{'PASS' if good else 'FAIL'} {label}: {result[1].strip().splitlines()[-1]}")
    return good


def flip(path, at):
    data = bytearray(path.read_bytes())
    data[at] ^= 1
    path.write_bytes(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("--tree", type=Path, required=True, help="the rattle/ folder it was made from")
    args = parser.parse_args()
    original = args.inventory.resolve()
    pin = digest(original / "manifest.json")
    manifest = json.loads((original / "manifest.json").read_text())
    commit, crate = manifest["commit"], manifest["crates"][-1]
    good = True
    with tempfile.TemporaryDirectory(prefix="mir-controls-") as work:
        def copy(name):
            return Path(shutil.copytree(original, Path(work) / name))

        good &= expect("the inventory as made", compare("verify", original, "--pin", pin, "--commit", commit), 0,
                       "verified")
        bad = copy("byte")
        flip(bad / "mir" / f"{crate['name']}.mir", -20)
        good &= expect("one byte of one MIR file changed", compare("verify", bad, "--pin", pin), 1,
                       f"changed file: {crate['name']}.mir")
        bad = copy("missing")
        (bad / "mir" / f"{crate['name']}.mir").rename(Path(work) / "taken-out")
        good &= expect("one file missing", compare("verify", bad, "--pin", pin), 1,
                       f"missing file: {crate['name']}.mir")
        other = copy("commit")
        changed = dict(manifest, commit="0" * 40)
        (other / "manifest.json").write_text(json.dumps(changed))
        good &= expect("another commit's inventory", compare("verify", other, "--pin", digest(other / "manifest.json"),
                                                             "--commit", commit), 1, f"not {commit[:9]}")
        good &= expect("an inventory under the first one's pin", compare("verify", other, "--pin", pin), 1,
                       "isn't the pinned one")
        bad = copy("function")
        core = next(c for c in manifest["crates"] if c["name"] == "core")
        _, name, _, at, length = listed(bad / "mir" / "core.mir")[2]
        flip(bad / "mir" / "core.mir", at + length - 1)
        core = dict(core, mir=digest(bad / "mir" / "core.mir"))
        repinned = dict(manifest, crates=[core if c["name"] == "core" else c for c in manifest["crates"]])
        (bad / "manifest.json").write_text(json.dumps(repinned))
        good &= expect("one function changed and pinned anew",
                       compare("compare", original, bad, "--pin-first", pin, "--pin-second",
                               digest(bad / "manifest.json")), 1, "1 differences")
        good &= expect("that function named",
                       compare("compare", original, bad, "--pin-first", pin, "--pin-second",
                               digest(bad / "manifest.json")), 1, f"first: function {name}\n")
        source = next(iter(sorted(crate["sources"])))
        tree = Path(work) / "tree"
        for path in (p for c in manifest["crates"] for p in c["sources"]):
            target = tree / path
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(args.tree / path, target)
        good &= expect("the sources as made", compare("verify", original, "--pin", pin, "--tree", tree), 0, "verified")
        flip(tree / source, 0)
        good &= expect("one source file changed", compare("verify", original, "--pin", pin, "--tree", tree), 1,
                       f"changed input of crate {crate['name']}: {source}")
    print("PASS" if good else "FAIL")
    sys.exit(0 if good else 1)


if __name__ == "__main__":
    main()
