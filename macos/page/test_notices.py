#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Two editors, one changes a function and one its caller: who is told what.

  RATTLE_PREFIX=/path/to/rattle python3 -B macos/page/test_notices.py
"""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import serve  # noqa: E402

PREFIX = os.environ.get("RATTLE_PREFIX")
PROGRAM = """#![dialect(Rust)]
struct Item {
    count: u64,
}

fn price(item: &Item) -> u64 {
    item.count.saturating_mul(2)
}

fn total(count: u64) -> u64 {
    let item = Item { count };
    price(&item).saturating_add(1)
}

fn main() -> u8 {
    let mut line = String::new();
    std::io::stdin().read_line(&mut line).unwrap();
    let action = std::env::args().nth(1).unwrap();
    if action == "view" {
        let shown = total(3);
        println!("{{\\"elements\\":[{{\\"kind\\":\\"text\\",\\"text\\":\\"{shown}\\",\\"action\\":\\"\\"}}]}}");
    } else {
        println!("0");
    }
    0
}
"""


@unittest.skipUnless(PREFIX, "set RATTLE_PREFIX to a Rattle installation")
class Notices(unittest.TestCase):
    def test_function_and_caller(self):
        work = Path(tempfile.mkdtemp(prefix="rattle-notices-"))
        self.addCleanup(shutil.rmtree, work, True)
        (work / "project").mkdir()
        (work / "project/main.rt").write_text(PROGRAM)
        server = serve.start(work / "project/main.rt", work / "state.sqlite", PREFIX)
        self.addCleanup(serve.stop, server)
        app, editors = server.app, server.app.editors
        for _ in range(9000):
            if app.current() is not None:
                break
            app.stop.wait(0.1)
        copies = {n: Path(editors.add(n)["workspace"]) / "main.rt" for n in ("ada", "bo")}

        def build(name, *changes):
            text = PROGRAM
            for old, new in changes:
                self.assertIn(old, text)
                text = text.replace(old, new)
            copies[name].write_text(text)
            editors.build(name)

        def told(name):
            return [(n["from"], n["name"], n["change"], n["used_by"]) for n in editors.notices(name)]

        # bo works on the caller.
        build("bo", ("saturating_add(1)", "saturating_add(5)"))
        self.assertEqual((told("ada"), told("bo")), ([], []))

        build("ada", ("saturating_mul(2)", "saturating_mul(3)"))
        self.assertEqual(told("bo"), [("ada", "price", "body", ["total"])])
        self.assertNotIn("now", editors.notices("bo")[0])
        self.assertEqual(told("ada"), [])  # price does not use total

        build("ada", ("-> u64 {\n    item.count", "-> u64\n    requires { true }\n{\n    item.count"))
        self.assertEqual(told("bo"), [("ada", "price", "contract", ["total"])])
        self.assertIn("requires { true }", editors.notices("bo")[0]["now"])

        build("ada", ("fn price(item: &Item)", "fn price(item: &Item, extra: u64)"),
              ("price(&item)", "price(&item, 0)"))
        self.assertEqual([t for t in told("bo") if t[1] == "price"], [("ada", "price", "signature", ["total"])])
        self.assertIn("extra: u64", editors.notices("bo")[0]["now"])

        build("ada", ("    count: u64,\n}", "    count: u64,\n    bonus: u64,\n}"),
              ("Item { count }", "Item { count, bonus: 0 }"))
        self.assertIn(("ada", "Item", "type", ["total"]), told("bo"))

        # A draft that does not build stays private: bo still sees the last build.
        before = editors.notices("bo")
        copies["ada"].write_text(PROGRAM.replace("fn price(item: &Item)", "fn price(PRIVATE_DRAFT: oops)"))
        with self.assertRaises(ValueError):
            editors.build("ada")
        self.assertEqual(editors.notices("bo"), before)
        self.assertNotIn("PRIVATE_DRAFT", json.dumps(editors.notices("bo")))

        # A change of layout and comments is no change.
        build("ada", ("    item.count", "    // why\n        item.count"))
        self.assertEqual(told("bo"), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
