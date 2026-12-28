#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check what is reported about checked Quick builds.

An eligible program's report has two lines of its own: the MIR check, and what covers the
loaded program. A thread, a foreign object and another table layout each withhold that
cover, and a retried build is reported by its successful try.
It takes the kit and the two compilers that reported.py takes.
"""
import argparse
from pathlib import Path
import shutil
import sys
import tempfile

import boundary
import proved
import report
import reported

TABLE_SPACE = ("--table-space", str(128 << 20))
THEOREM = "mac_follows_quick"
CONDITION = " applies if these bytes have a HasQuickForm, which no driver proves"


def conditional(line):
    """Whether a line names the theorem with its condition, and claims no cover."""
    return THEOREM in line and CONDITION in line and "covered" not in line


def check(prefix, cache, retrying, without):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        cache = cache or work / "cache"
        cache.mkdir(mode=0o700, exist_ok=True)
        place = cache / "kit-work"
        shutil.rmtree(place, ignore_errors=True)
        place.mkdir()
        kit = proved.assemble(prefix, place)

        def build(name, source, *settings):
            record, program = reported.driven(kit, work / name, source, cache, "quick", *settings)
            if "transformed.mir" not in record["inputs"]:
                raise ValueError("the kit's compiler has no --transformed: build one from this source")
            if record["inputs"]["output"] != reported.digest(program):
                raise ValueError(f"{name}: the record names another executable")
            return record, program

        def said(record, program, objects=()):
            """The loaded program's line."""
            text = report.report(record, program, objects)
            return next(line for line in text if line.startswith("loaded program: "))

        def withheld(what, line, reason):
            if reason not in line or "not covered" not in line or THEOREM in line:
                raise ValueError(f"{what} was not withheld for {reason!r}: {line}")

        source = work / "eligible.rt"
        source.write_text(reported.UNUSED)
        hello, program = build("hello", source)
        text = report.report(hello, program)
        if not any(line.startswith("MIR check: passed") for line in text):
            raise ValueError(f"no line for the MIR check: {text}")
        eligible = said(hello, program)
        if not conditional(eligible) or conditional(eligible.replace(CONDITION, " covers this build")):
            raise ValueError(f"an eligible build: {eligible}")

        threads, program = build("threads", boundary.ROOT / "macos/hostcompare/threads.rt")
        withheld("a thread launch", said(threads, program), "it starts a thread")

        foreign, object_file = reported.mixed(kit, work, boundary.ROOT / "macos/hello.rt")
        boundary.run(foreign)
        withheld("a foreign object", said(hello, foreign, [object_file]), "foreign object")

        other, program = build("layout", source, *TABLE_SPACE)
        if other["inputs"]["image"] == hello["inputs"]["image"]:
            raise ValueError("the other table space made the same image")
        withheld("another table layout", said(other, program), "other layout or settings")

        retried = reported.retry(kit, work, cache, retrying, without, "quick")
        withheld("a retry that gave no MIR", said(retried, work / "retried/program"),
                 "gave no transformed MIR")

        print(f"PASS eligible: MIR check and loaded program reported apart; {eligible}\n"
              "not named for: a thread launch, a foreign object, "
              f"{' '.join(TABLE_SPACE)}\n"
              f"retried: try 2 is bound by its image {retried['inputs']['image'][:16]}, not try 1's; it "
              "gave no transformed MIR, so no theorem can be reported for it")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="an installed kit with the hosted compiler")
    for name, what in (("retrying", "fails its first try"), ("without", "never empties statics")):
        parser.add_argument(f"--{name}", type=Path, required=True,
                            help=f"the kit's compiler rebuilt so that it {what}")
    parser.add_argument("--cache", type=Path, help="keep library proofs in this folder")
    args = parser.parse_args()
    try:
        check(args.prefix.resolve(), args.cache and args.cache.resolve(),
              str(args.retrying.resolve(strict=True)), str(args.without.resolve(strict=True)))
    except (ValueError, OSError) as error:
        parser.exit(1, f"reported_quick: {error}\n")


if __name__ == "__main__":
    main()
