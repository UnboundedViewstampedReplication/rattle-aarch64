# SPDX-License-Identifier: Apache-2.0
"""Which generator compiled each function of an optimized Mac program, and why one didn't."""

import re

import common
import hosted

NOTE = re.compile(r"note: `(.+)` is left to the baseline generator \((.+)\)$")
OTHER = re.compile(r"note: `(.+)` (.+) \((.+)\)$")


def selection(generator, elf, said):
    """[(name, generator, reason)] for each linked function, from the compiler's notes."""
    left, rest = {}, {}
    for line in said.splitlines():
        if match := NOTE.match(line):
            left[match[1]] = match[2]
        elif match := OTHER.match(line):
            rest[match[1]] = f"{match[2]}: {match[3]}"
    names = [name for name, _, _ in hosted.functions(elf)]
    unlinked = sorted(set(left) - set(names))
    return [(name, "baseline" if name in left else generator, left.get(name) or rest.get(name, ""))
            for name in names], unlinked


def check(arguments):
    prefix = common.kit(arguments.kit)
    source = common.ROOT / "macos/observe/explain.rt"
    expected = {"quick": {"app::small": "quick", "app::wide": "baseline"},
                "O3": {"app::small": "O3", "app::wide": "O3"}}
    with common.scratch() as folder:
        outputs = []
        for generator in ("quick", "O3"):
            elf, assembly = folder / f"{generator}.elf", folder / f"{generator}.s"
            said = hosted.build(prefix, source, elf, generator, "linux", notes=True)
            hosted.build(prefix, source, assembly, generator, "macos")
            program = hosted.link(assembly, folder / generator)
            hosted.same_code(elf, program)
            outputs.append(common.run(program))

            rows, unlinked = selection(generator, elf, said)
            chosen = {name: by for name, by, _ in rows}
            counts = {by: sum(row[1] == by for row in rows) for by in (generator, "baseline")}
            print(f"{generator}: {len(rows)} linked functions, {counts[generator]} by "
                  f"{generator}, {counts['baseline']} left to the baseline")
            for name, by, reason in rows:
                if reason or name in expected[generator]:
                    print(f"  {by:8} {name}" + (f"  ({reason})" if reason else ""))
            got = {name: chosen.get(name) for name in expected[generator]}
            common.need(got == expected[generator], f"{generator} chose {got}")
            common.need(not unlinked, f"noted, but not linked: {unlinked}")

            # Control: a note on a function that isn't linked must not pass.
            false = said + "note: `app::absent` is left to the baseline generator (none)\n"
            refused = selection(generator, elf, false)[1]
            common.need(refused == ["app::absent"], f"the false note gave {refused}")
            print("  control: a note on app::absent, which isn't linked, is refused")
        common.need(outputs[0] == outputs[1], f"the programs differ: {outputs}")
