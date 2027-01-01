# SPDX-License-Identifier: Apache-2.0
"""Two threads with 32-bit and 64-bit accesses to one word: what the ordered forms never give."""

import common

ROUNDS = 1000000


def check(arguments):
    with common.scratch() as folder:
        common.run("xcrun", "clang", "-arch", "arm64", "-O2", "-Wall",
                   common.ROOT / "macos/observe/widths.c", "-o", folder / "widths")
        output = common.run(folder / "widths", ROUNDS, timeout=1800)
    print(f"{'kind':8}{'order':10}{'writer':>7}{'reader':>7} {'half':5}{'attempts':>9}"
          f"{'seen':>9}{'forbidden':>10}")
    rows = []
    for line in output.splitlines():
        kind, order, writer, reader, half, attempts, seen, forbidden = line.split()
        print(f"{kind:8}{order:10}{writer:>7}{reader:>7} {half:5}{attempts:>9}{seen:>9}{forbidden:>10}")
        rows.append((kind, order, int(seen), int(forbidden)))
    common.need(len(rows) == 42, f"{len(rows)} of 42 cases ran")
    bad = [row for row in rows if row[1] == "ordered" and row[3]]
    common.need(not bad, f"an ordered case gave the forbidden outcome: {bad}")
    common.need(all(seen for _, _, seen, _ in rows), "in a case, the two threads never met")
    for kind in ("message", "buffer", "within", "add"):
        shown = sum(row[3] for row in rows if row[0] == kind and row[1] != "ordered")
        print(f"controls of {kind}: the forbidden outcome {shown} times")
        # These two have to show that the harness can see what the ordered forms forbid.
        common.need(shown or kind not in ("buffer", "add"),
                    f"no control of {kind} showed it, so this run says nothing about {kind}")
