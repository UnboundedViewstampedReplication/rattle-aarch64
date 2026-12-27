#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Controls for the mode check. A stand-in takes the place of the compiler."""
import collections
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import mixed
import modes


class StandIn:
    """Refuses what the rules refuse, for the last reason that holds, unless `change` says otherwise."""
    threads = 2

    def __init__(self, work, change=None):
        self.work, self.change = work, change

    def call(self, step, crate, output, *args):
        args = list(args)
        level = "+".join(it for it, flag in (("o3", "-O3"), ("baseline", "--baseline")) if flag in args) or "quick"
        on = tuple(name for name, flags in modes.SWITCHES.items() if flags[0] in args)
        why = modes.reasons(step, level, on)
        found = why[-1] if why else f"can't read {modes.MISSING}"
        said = "failed\n" if not why and "incremental" in on else ""
        result = subprocess.CompletedProcess(args, 1, said, f"error: {found}\n")
        if self.change:
            self.change((step, level, set(on) - {"unproved"}), output, result)
        return result


class Controls(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()

    def routes(self, change=None):
        shutil.rmtree(self.root / "routes", ignore_errors=True)
        return modes.routes(StandIn(self.root, change), dict.fromkeys(modes.STEPS, ["input"]), 4)

    def test_every_combination_is_tried_once(self):
        refused, approved = self.routes()
        self.assertEqual(sum(refused.values()) + len(approved), 4096)
        self.assertEqual(collections.Counter(it[0] for it in approved),
                         {"build": 25, "object": 11, "link": 2, "verdict": 26})
        self.assertEqual(len({modes.title(*it) for it in approved}), len(approved))

    def test_a_wrong_answer_is_noticed(self):
        invalid, valid = ("object", "quick", {"whole-program"}), ("build", "o3", {"whole-program"})

        def change(target, act):
            return lambda it, output, result: act(output, result) if it == target else None

        def succeed(output, result):
            result.returncode = 0

        def leave(output, result):
            output.write_text("half a program")

        def leave_beside(output, result):
            output.with_name("output.axioms").write_text("")

        def blame(output, result):
            result.stderr = "error: something else\n"

        def crash(output, result):
            result.returncode = -11

        for target in (invalid, valid):
            for act, reason in ((succeed, "should be refused"), (leave, "refused and left"), (crash, "exited -11"),
                                (leave_beside, "refused and left"), (blame, "should say one of|didn't reach")):
                with self.subTest(target=target, act=act.__name__), self.assertRaisesRegex(ValueError, reason):
                    self.routes(change(target, act))

    def test_notes(self):
        reason = "lowering: it takes or passes too many words in a call"
        said = (f"note: `kernels::many` is left to the baseline generator ({reason})\n"
                f"note: `core::num::f` is left to the baseline generator ({reason})\n"
                "note: `kernels::sum` stays shared in `app::main` (the MIR optimizer: no copy)\n")
        self.assertEqual(modes.left_to_baseline(said), {"kernels::many": reason})

    def test_generators_are_told_apart(self):
        elf, other = self.root / "elf", modes.FRAME[4:] + modes.FRAME[:4]
        elf.write_bytes(modes.FRAME + other)
        rows = [("kernels::sum", 0, 8, 8), ("kernels::many", 0, 8, 0), ("kernels::generic", 0, 8, 8),
                ("kernels::generic", 0, 8, 0), ("core::sort", 0, 8, 0)]
        said = "note: `kernels::many` is left to the baseline generator (a reason)\n"
        with mock.patch.object(modes.validate, "_functions", lambda data: iter(rows)), \
                mock.patch.dict(modes.LEFT, {"o3": ({"many"}, {"many"}), "quick-fuel": (set(), {"many", "sum"})}):
            self.assertEqual(modes.baseline_code(elf, "kernels"),
                             {"sum": [False], "many": [True], "generic": [False, True]})
            found = modes.check_generators("program", elf, "kernels", ("sum", "many"), "o3", said)
            self.assertEqual(found, {"generator": "o3", "notes": {"kernels::many": "a reason"},
                                     "baseline_code": ["many"], "generic_copies": {"baseline": 1, "other": 1}})
            for names, kind, notes, reason in (
                    (("sum", "sort"), "o3", said, "lacks {'sort'}"),
                    (("sum", "many"), "o3", "", "has other notes"),
                    (("sum", "many", "generic"), "o3", said, r"code for \['generic', 'many'\]"),
                    (("sum", "many"), "quick-fuel", "", r"code for \['many'\]")):
                with self.subTest(names=names, kind=kind), self.assertRaisesRegex(ValueError, reason):
                    modes.check_generators("program", elf, "kernels", names, kind, notes)

    def test_item_ids(self):
        """`mixed.py` recorded the compiler's own number for a function that had no body."""
        said = json.loads((modes.EXAMPLE.parent / "mixed-results.json").read_text())["refused"]
        self.assertIn(f"{modes.item_id('helper', 'fold'):x}", said["right-without-helper-bodies"])

    def test_dependencies_come_first(self):
        self.assertEqual(modes.below("app"), [*mixed.cross.LIBRARY, "kernels"])

    @unittest.skipUnless(shutil.which("rustc"), "needs rustc")
    def test_reference(self):
        sources = {it: modes.EXAMPLE / (it + ".rs") for it in ("kernels", "app")}
        plain, fast = (modes.observe(modes.reference(self.root, sources, level), mixed.SEEDS) for level in (0, 3))
        self.assertEqual(plain, fast)
        for name in modes.KERNELS:
            self.assertGreater(len({seen[name] for seen in fast.values()}), 5, name)

    @unittest.skipUnless(shutil.which("rustc"), "needs rustc")
    def test_the_proved_program_checks_each_answer(self):
        cases = modes.answers(self.root)
        self.assertEqual({it[0] for it in cases}, set(modes.PROVED))
        steps = modes.CONTRACT.sub("", (modes.EXAMPLE / "steps.rt").read_text())

        def status(cases):
            source = self.root / "main.rs"
            text = modes.proved_main(cases).replace("fn main() -> u8", "fn answer() -> u8")
            source.write_text(f"mod steps {{\n{steps}}}\n{text}fn main() {{ std::process::exit(answer() as i32) }}\n")
            subprocess.run(["rustc", "--edition=2024", source, "-o", self.root / "main"], check=True)
            return subprocess.run([self.root / "main"]).returncode

        self.assertEqual(status(cases), 0)
        name, x, value = cases[20]
        self.assertEqual(status([*cases[:20], (name, x, value ^ 1), *cases[21:]]), 21)


@unittest.skipUnless({"RATTLE_HOSTED", "RATTLE_HOSTED_LIBRARY", "RATTLE_HOSTED_LOGIC"} <= os.environ.keys(),
                     "set RATTLE_HOSTED, RATTLE_HOSTED_LIBRARY and RATTLE_HOSTED_LOGIC")
class Native(unittest.TestCase):
    def test_modes(self):
        with tempfile.TemporaryDirectory() as work:
            modes.check(*(Path(os.environ["RATTLE_HOSTED" + it]) for it in ("", "_LIBRARY", "_LOGIC")),
                        Path(work).resolve() / "modes", 2)


if __name__ == "__main__":
    unittest.main()
