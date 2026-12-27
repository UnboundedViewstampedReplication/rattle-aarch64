# SPDX-License-Identifier: Apache-2.0
"""Stateful updates. Set RATTLE_LIVE_IMAGE or RATTLE_LIVE_NATIVE for Rattle."""
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

HERE = Path(__file__).resolve().parent
CLI = [sys.executable, "-B", str(HERE / "live.py")]
CC = shutil.which("clang") or shutil.which("cc")
RUSTC = shutil.which("rustc")
MAC = (platform.system(), platform.machine()) == ("Darwin", "arm64")

# First executable uses an integer, second a record. Both know the other shape.
FIXTURE = r"""
#include <stdio.h>
#include <string.h>
#include <unistd.h>
int main(int argc, char **argv) {
    char input[100];
    int n = 0;
    if (argc < 2 || !fgets(input, sizeof input, stdin)) return 3;
    if (strcmp(input, "null\n") && sscanf(input, "%d", &n) != 1 &&
        sscanf(input, "{\"score\":%d}", &n) != 1) return 4;
    if (!strcmp(argv[1], "migrate")) {
        if (STYLE == 3 || (STYLE == 1 && n == 82)) return 5;
    } else if (!strcmp(argv[1], "win")) n += STYLE;
    else if (!strcmp(argv[1], "bad")) { puts("NaN"); return 0; }
    else if (!strcmp(argv[1], "slow")) sleep(5);
    else if (!strcmp(argv[1], "reject")) n = 82;
    else return 6;
    if (STYLE == 1) printf("%d\n", n);
    else printf("{\"score\":%d}\n", n);
    return 0;
}
"""

# Handwritten ARM64 probe of cross.py and the real Darwin syscall gate.
# It returns the JSON number stored in the read-only segment.
ASM = """\
// link: -Wl,-segaddr,__RRO,0x101000000 -Wl,-segprot,__RRO,r,r -Wl,-segaddr,__RTEXT,0x101004000 -Wl,-segprot,__RTEXT,rx,rx -Wl,-segaddr,__RDATA,0x101008000 -Wl,-segprot,__RDATA,rw,rw
.section __RRO,__const
.globl _rat_image
_rat_image: .ascii "42"
.section __RTEXT,__text,regular,pure_instructions
.p2align 2
mov x0, #1
adrp x1, _rat_image@PAGE
add x1, x1, _rat_image@PAGEOFF
mov x2, #2
mov x8, #64
mrs x16, TPIDRRO_EL0
and x16, x16, #0xfffffffffffffff8
adrp x17, _rat_key_offset@PAGE
ldr x17, [x17, _rat_key_offset@PAGEOFF]
ldr x16, [x16, x17]
str x0, [x16]
adr x17, L_done
str x17, [x16, #152]
b _rat_gate
L_done:
mov x8, #94
mrs x16, TPIDRRO_EL0
and x16, x16, #0xfffffffffffffff8
adrp x17, _rat_key_offset@PAGE
ldr x17, [x17, _rat_key_offset@PAGEOFF]
ldr x16, [x16, x17]
str xzr, [x16]
b _rat_gate
.section __RDATA,__data
.byte 0
.section __DATA,__const
.p2align 3
.globl _rat_entry
_rat_entry: .quad _rat_image + 16384
"""


class LiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)

    def cli(self, *args, status=0, timeout=30):
        result = subprocess.run([*CLI, *args], cwd=self.work, capture_output=True,
                                text=True, timeout=timeout)
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        events = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertTrue(events)
        if status:
            self.assertEqual(events[-1]["event"], "rejected")
        return events[-1]

    def state_after(self, update):
        self.assertNotIn("state", update)
        return self.cli("--session", update["session"], "status", "--show-state")["state"]

    def native(self, version, *options):
        if not CC:
            self.skipTest("C compiler unavailable")
        executable = self.work / "native program"
        subprocess.run([CC, f"-DSTYLE={version}", "-x", "c", "-", "-o", str(executable)],
                       input=FIXTURE, text=True, check=True, timeout=30)
        try:
            return self.cli(*options, "load", str(executable), status=1 if version == 3 else 0)
        finally:
            executable.unlink()

    def test_new_and_existing_files(self):
        self.cli("new", "game")
        path = self.work / "game/main.rt"
        self.assertIn("migrate", path.read_text())
        path.write_text("my program")
        self.cli("new", "game", status=1)
        self.assertEqual(path.read_text(), "my program")
        self.cli("status", status=1)

    def test_native_migrate_apply_and_undo(self):
        self.assertEqual(self.state_after(self.native(1)), 0)
        self.assertEqual(self.state_after(self.cli("send", "win")), 1)
        self.assertEqual(self.state_after(self.native(2)), {"score": 1})
        self.assertEqual(self.state_after(self.cli("send", "win")), {"score": 3})
        self.assertEqual(self.state_after(self.cli("undo")), 3)
        self.assertEqual(self.state_after(self.cli("send", "win")), 4)
        self.cli("undo", status=1)

    def test_rejections_keep_last_good_version(self):
        self.native(1)
        self.cli("send", "win")
        before = self.cli("status", "--show-state")
        self.native(3)
        (self.work / "bad.s").write_text("cannot link")
        self.cli("build", "bad.s", status=1)
        self.cli("send", "bad", status=1)
        self.cli("send", "unknown", status=1)
        self.cli("--timeout", "0.1", "send", "slow", status=1)
        self.assertEqual(self.cli("status", "--show-state"), before)
        self.native(2)
        self.cli("send", "reject")
        self.cli("undo", status=1)
        self.assertEqual(self.state_after(self.cli("send", "win")), {"score": 84})

    def test_trial_and_local_approval(self):
        self.native(1)
        self.cli("send", "win")
        a = self.native(2, "--editor", "alpha")["ticket"]
        b = self.native(1, "--editor", "beta")["ticket"]
        self.assertEqual(len(self.cli("pending")["proposals"]), 2)
        same = self.cli("--editor", "beta", "trial", b, "win")
        self.assertTrue(same["match"] and same["identical_input"])
        different = self.cli("trial", a, "win")
        self.assertTrue(different["identical_input"])
        self.assertFalse(different["match"])
        self.assertFalse(self.cli("trial", "--migrated", a, "win")["identical_input"])
        self.assertEqual(self.state_after(different), 1)
        self.cli("--editor", "beta", "trial", a, "win", status=1)
        self.cli("--editor", "alpha", "approve", a, status=1)
        self.cli("--editor", "alpha", "status", "--show-state", status=1)
        self.cli("reject", b)
        self.cli("approve", b, status=1)
        self.assertEqual(self.state_after(self.cli("approve", a)), {"score": 1})
        self.cli("approve", a, status=1)
        self.assertEqual(self.state_after(self.cli("undo")), 1)
        log = self.cli("trace")["events"]
        self.assertIn("declined", {e["event"] for e in log})
        self.assertIn("approved", {e["event"] for e in log})
        self.assertTrue(all("state" not in e and "words" not in e for e in log))
        mine = self.cli("--editor", "beta", "trace")
        self.assertNotIn(a, json.dumps(mine))
        self.assertIn(b, json.dumps(mine))
        self.assertEqual(self.cli("trace", "--after", str(log[-1]["sequence"]))["events"], [])

    def test_separate_sessions_and_stale_tickets(self):
        self.native(1)
        self.cli("fork", "other")
        other = ["--session", "other"]
        a = self.native(2, "--editor", "dev")["ticket"]
        b = self.native(2, *other, "--editor", "dev")["ticket"]
        self.cli(*other, "approve", a, status=1)
        self.cli("send", "win")
        self.cli("approve", a, status=1)
        self.assertEqual(self.state_after(self.cli(*other, "approve", b)), {"score": 0})
        self.assertEqual(self.state_after(self.cli(*other, "send", "win")), {"score": 2})
        self.assertEqual(self.state_after(self.cli("status")), 1)
        self.assertEqual(self.state_after(self.cli(*other, "undo")), 2)
        self.assertEqual(self.state_after(self.cli("status")), 1)
        self.assertTrue(all(e["session"] == "other" for e in self.cli(*other, "trace")["events"]))

    def test_editor_adapter_limits(self):
        import live
        db = self.work / ".rattle-live.sqlite"
        self.native(1)
        for command in ("approve", "send", "undo", "reject"):
            with self.assertRaises(ValueError):
                live.editor_request(db, "main", "editor", command)
        self.assertNotIn("state", live.editor_request(db, "main", "editor", "status"))

    def test_abrupt_exit_mid_transaction(self):
        self.native(1)
        self.native(2)
        self.cli("send", "win")
        before = self.cli("status", "--show-state")
        # Kill after undo deletes the active row, before the migration commits.
        code = ("import os,sys; sys.path.insert(0,sys.argv.pop(1)); import live; "
                "live.transition=lambda *args: os._exit(79); live.main()")
        proc = subprocess.run([sys.executable, "-B", "-c", code, str(HERE), "undo"],
                              cwd=self.work, timeout=10)
        self.assertEqual(proc.returncode, 79)
        self.assertEqual(self.cli("status", "--show-state"), before)
        self.assertEqual(self.state_after(self.cli("undo")), 2)

    @unittest.skipUnless(MAC, "the native assembly path requires Apple Silicon")
    def test_watch_builds_and_recovers(self):
        path = self.work / "test.s"
        path.write_text(ASM)
        log = self.work / "events"

        def wait_for(expected, after=0):
            deadline = time.monotonic() + 40
            while time.monotonic() < deadline:
                for line in log.read_bytes()[after:].splitlines(keepends=True):
                    if not line.endswith(b"\n"):
                        continue
                    last = json.loads(line)
                    if last["event"] == expected:
                        return last
                    if last["event"] == "rejected":
                        self.fail(last["error"])
                time.sleep(0.05)
            self.fail(log.read_text())

        with log.open("wb") as stream:
            watch = subprocess.Popen([*CLI, "watch", "--interval", "0.1", path.name],
                                     cwd=self.work, stdout=stream)
            try:
                self.assertEqual(self.state_after(wait_for("activated")), 42)
                previous = log.stat().st_size
                path.write_text("bad assembly")
                wait_for("rejected", previous)
                self.assertEqual(self.state_after(self.cli("status")), 42)
                previous = log.stat().st_size
                path.write_text(ASM.replace('"42"', '"63"'))
                self.assertEqual(self.state_after(wait_for("activated", previous)), 63)
                self.assertEqual(self.state_after(self.cli("undo")), 42)
            finally:
                watch.send_signal(signal.SIGINT)
                try:
                    self.assertEqual(watch.wait(timeout=10), 130)
                finally:
                    if watch.poll() is None:
                        watch.kill()
                        watch.wait()

    def evolution(self, install):
        self.cli("new", "game")
        path = self.work / "game/main.rt"
        original = path.read_text()
        revised = original.replace("u64 = 10;", "u64 = 20;").replace(
            'println!("{next}");', 'println!("[{next}]");')
        self.assertNotEqual(original, revised)
        self.assertEqual(self.state_after(install()), 0)
        self.assertEqual(self.state_after(self.cli("send", "win")), 10)
        self.cli("fork", "review")
        other = ["--session", "review"]
        path.write_text(revised)
        change = install(*other, "--editor", "writer")
        ticket = change["ticket"]
        self.assertEqual(self.state_after(change), 10)
        trial = self.cli(*other, "--editor", "writer", "trial", ticket, "win")
        self.assertTrue(trial["identical_input"])
        self.assertFalse(trial["match"])
        self.cli(*other, "--editor", "writer", "approve", ticket, status=1)
        self.assertEqual(self.state_after(self.cli(*other, "approve", ticket)), [10])
        self.assertEqual(self.state_after(self.cli(*other, "send", "win")), [30])
        self.assertEqual(self.state_after(self.cli("status")), 10)
        before = self.cli(*other, "status", "--show-state")
        code = ("import os,sys; sys.path.insert(0,sys.argv.pop(1)); import live; "
                "live.transition=lambda *args: os._exit(79); live.main()")
        failed_undo = subprocess.run([sys.executable, "-B", "-c", code, str(HERE),
                                      *other, "undo"], cwd=self.work, timeout=10)
        self.assertEqual(failed_undo.returncode, 79)
        self.assertEqual(self.cli(*other, "status", "--show-state"), before)
        self.assertEqual(self.state_after(self.cli(*other, "undo")), 30)
        self.assertEqual(self.state_after(self.cli(*other, "send", "win")), 40)
        self.assertEqual(self.state_after(self.cli("send", "lose")), 0)
        events = self.cli(*other, "trace")["events"]
        self.assertTrue({"staged", "trial", "approved", "undone"} <= {e["event"] for e in events})
        self.assertTrue(all("state" not in e and e["session"] == "review" for e in events))

    @unittest.skipUnless(RUSTC, "rustc unavailable")
    def test_scaffold_logic_with_rustc(self):
        def install(*options):
            src = (self.work / "game/main.rt").read_text().replace("#![dialect(Rust)]", "")
            src = src.replace("fn main()", "fn score()")
            src += "\nfn main() { std::process::exit(i32::from(score())); }\n"
            program = self.work / "score"
            subprocess.run([RUSTC, "--edition", "2021", "-", "-o", str(program)],
                           input=src, text=True, check=True, timeout=60)
            return self.cli(*options, "load", str(program))
        self.evolution(install)

    @unittest.skipUnless(MAC and (os.getenv("RATTLE_LIVE_IMAGE") or os.getenv("RATTLE_LIVE_NATIVE")),
                         "set RATTLE_LIVE_IMAGE or RATTLE_LIVE_NATIVE for an actual Rattle build")
    def test_rattle_project(self):
        target = (["--native", str(Path(os.environ["RATTLE_LIVE_NATIVE"]).resolve())]
                  if os.getenv("RATTLE_LIVE_NATIVE") else ["--image", os.environ["RATTLE_LIVE_IMAGE"]])
        self.evolution(lambda *opts: self.cli(*opts, "build", *target, "game/main.rt", timeout=660))
        before = self.cli("status", "--show-state")
        (self.work / "game/main.rt").write_text("fn broken(")
        self.cli("build", *target, "game/main.rt", timeout=660, status=1)
        self.assertEqual(self.cli("status", "--show-state"), before)

    @unittest.skipUnless(MAC and os.getenv("RATTLE_LIVE_NATIVE"),
                         "set RATTLE_LIVE_NATIVE for an actual Rattle build")
    def test_watch_rebuilds_included_text(self):
        native = str(Path(os.environ["RATTLE_LIVE_NATIVE"]).resolve())
        (self.work / "main.rt").write_text(
            'fn main() { println!("{}", include_str!("score.json")); }\n')
        text = self.work / "score.json"
        text.write_text("1")
        log = self.work / "events"
        with log.open("wb") as stream:
            watch = subprocess.Popen([*CLI, "watch", "--interval", "0.1", "--native", native,
                                      "main.rt"], cwd=self.work, stdout=stream)
            try:
                def activations(count):
                    deadline = time.monotonic() + 600
                    while time.monotonic() < deadline:
                        found = [json.loads(line) for line in log.read_bytes().split(b"\n")[:-1]]
                        self.assertNotIn("rejected", [e["event"] for e in found], found)
                        found = [e for e in found if e["event"] == "activated"]
                        if len(found) >= count:
                            return found[count - 1]
                        # An edit that the watcher overlooks leaves it with nothing to do.
                        if count > 1 and time.monotonic() > deadline - 540:
                            break
                        time.sleep(0.05)
                    self.fail(f"no activation {count}: {log.read_text()}")

                first = activations(1)
                self.assertEqual(self.state_after(first), 1)
                text.write_text("2")
                second = activations(2)
                self.assertNotEqual(second["source"], first["source"])
                self.assertEqual(self.state_after(self.cli("status")), 2)
            finally:
                watch.send_signal(signal.SIGINT)
                try:
                    watch.wait(timeout=10)
                finally:
                    if watch.poll() is None:
                        watch.kill()
                        watch.wait()


if __name__ == "__main__":
    unittest.main()
