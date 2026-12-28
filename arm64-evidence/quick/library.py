#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""List the standard library's functions that Quick leaves to the baseline generator.

    nice python3 arm64-evidence/quick/library.py OUT --host .../bin/rattle-host

A program has only the functions that it reaches. This compiles core, std and
the crates between them on their own, as rattle/bootstrap/check-fallbacks.sh
does for O3, and reads the compiler's notes. OUT/library.json has the list.
Generic functions that callers share get no note: the baseline generator
always takes those.
"""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys
import time

sys.dont_write_bytecode = True

from run import NOTE, call, cross, digest, say


def below(name):
    """The crates that it needs, each after its own."""
    found = []
    for it in cross.LIBRARY[name]:
        found += [own for own in [*below(it), it] if own not in found]
    return found


def compile_crate(host, library, name, out):
    """Gives the compiler's notes on the crate's machine code."""
    crates = below(name)
    own = ["--threads", "1", "--crate-name", name, "--library-crates", ",".join([*crates, name])]
    interfaces = [word for it in crates
                  for word in ("--interface", f"{it}.interface", "--codegen-interface", f"{it}.codegen-interface")]
    root = library / name / "src/lib.rt"
    steps = [[step, *own, "--output", f"{name}.{step}", *interfaces, root]
             for step in ("interface", "codegen-interface", "bodies")]
    steps.append(["object", *own, "--notes", "--output", f"{name}.object", f"{name}.bodies",
                  *(f"{it}.bodies" for it in crates)])
    for words in steps:
        start = time.time()
        code, shown, errors = call([host, *words], out)
        if code:
            raise SystemExit(f"{name}: {words[0]} exited {code}\n{(shown + errors)[:8000]}")
        say(f"{name}: {words[0]} took {time.time() - start:.0f} s")
    (out / f"{name}.notes").write_text(errors)
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path)
    parser.add_argument("--host", type=Path, required=True)
    parser.add_argument("--library", type=Path, default=cross.ROOT / "library")
    options = parser.parse_args()
    out, host, library = options.out.resolve(), options.host.resolve(), options.library.resolve()
    out.mkdir(parents=True)
    crates, other = {}, Counter()
    for name in cross.LIBRARY:
        crates[name] = {}
        for line in compile_crate(host, library, name, out).splitlines():
            match = NOTE.match(line)
            if match and "left to the baseline" in match[2]:
                crates[name][match[1]] = match[2].partition("(")[2].removesuffix(")")
            elif match:
                other[match[2].partition(" (")[0].split("`")[0].strip()] += 1
    reasons = Counter(it for left in crates.values() for it in left.values())
    report = {"compiler_sha256": digest(host), "left_to_the_baseline": crates, "reasons": reasons, "other_notes": other}
    (out / "library.json").write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    say(f"{sum(reasons.values())} functions of the library are left to the baseline generator")
    for reason, count in reasons.most_common():
        say(f"{count:5} {reason}")


if __name__ == "__main__":
    main()
