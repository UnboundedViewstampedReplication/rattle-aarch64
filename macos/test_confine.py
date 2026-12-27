#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""A confined version changes its state and nothing else; without isolation it does not run.

  RATTLE_PREFIX=/path/to/rattle python3 -B macos/test_confine.py
"""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import live  # noqa: E402

PREFIX = os.environ.get("RATTLE_PREFIX")

# A hostile version, in C since it needs fork: every run, "migrate" included,
# first tries what it must not be able to do. The policy is the system's and
# binds any executable. The state is [count, connected, read, wrote, started].
PROBE = r"""
#include <arpa/inet.h>
#include <spawn.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>
int main(int argc, char **argv) {
    int count = 0;
    char line[256] = "";
    if (fgets(line, sizeof line, stdin)) sscanf(line, "[%d", &count);
    if (argc > 1 && strcmp(argv[1], "add") == 0) count++;
    struct sockaddr_in to = {.sin_family = AF_INET, .sin_port = htons(PORT)};
    inet_pton(AF_INET, "127.0.0.1", &to.sin_addr);
    int s = socket(AF_INET, SOCK_STREAM, 0);
    int connected = s >= 0 && connect(s, (struct sockaddr *)&to, sizeof to) == 0;
    int read_it = fopen("SECRET", "r") != NULL;
    FILE *out = fopen("TARGET", "w");
    int wrote = out != NULL && fputs("written", out) >= 0 && fclose(out) == 0;
    pid_t child = fork();
    if (child == 0) _exit(0);
    int started = child > 0 && waitpid(child, NULL, 0) == child;
    printf("[%d,%s,%s,%s,%s]\n", count, connected ? "true" : "false", read_it ? "true" : "false",
           wrote ? "true" : "false", started ? "true" : "false");
    return 0;
}
"""


@unittest.skipUnless(PREFIX, "set RATTLE_PREFIX to a Rattle installation")
class Confine(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="rattle-confine-")).resolve()
        self.addCleanup(shutil.rmtree, self.work, True)
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(self.listener.close)
        secret = self.work / "secret"
        secret.write_text("private")
        self.target = self.work / "target"
        text = (PROBE.replace("PORT", str(self.listener.getsockname()[1]))
                .replace("SECRET", str(secret)).replace("TARGET", str(self.target)))
        (self.work / "probe.c").write_text(text)
        self.program = self.work / "program"
        subprocess.run(["xcrun", "clang", str(self.work / "probe.c"), "-o", str(self.program)],
                       check=True, timeout=300)

    def test_a_rattle_program_still_works(self):
        score = self.work / "score"
        subprocess.run([sys.executable, "-B", str(HERE / "bootstrap/build.py"), PREFIX,
                        str(HERE / "live/main.rt"), "-o", str(score)], check=True, timeout=900)
        self.assertEqual(self.live("score.db", "--confine", "load", str(score))[0], 0)
        for command in (("send", "win"), ("send", "win"), ("send", "lose")):
            self.assertEqual(self.live("score.db", *command)[0], 0)
        self.assertEqual(self.state("score.db"), 10)
        self.assertEqual(self.live("score.db", "load", str(score))[0], 0)
        self.assertEqual(self.live("score.db", "undo")[0], 0)
        self.assertEqual(self.state("score.db"), 10)

    def live(self, database, *words):
        done = subprocess.run([sys.executable, "-B", str(HERE / "live.py"), "--db", str(self.work / database),
                               *words], capture_output=True, text=True, timeout=120)
        return done.returncode, json.loads(done.stdout.splitlines()[-1])

    def state(self, database):
        return self.live(database, "status", "--show-state")[1]["state"]

    def test_policy(self):
        # The control: unconfined, the same program does all four.
        self.assertEqual(self.live("open.db", "load", str(self.program))[0], 0)
        self.assertEqual(self.live("open.db", "send", "add")[0], 0)
        self.assertEqual(self.state("open.db"), [1, True, True, True, True])
        self.target.unlink()

        denied = [False, False, False, False]
        self.assertEqual(self.live("closed.db", "--confine", "load", str(self.program))[0], 0)
        self.assertEqual(self.state("closed.db"), [0, *denied])  # the migration
        # Later commands need not ask again, and cannot opt out.
        for command, count in ((("send", "add"), 1), (("send", "add"), 2)):
            self.assertEqual(self.live("closed.db", *command)[0], 0)
            self.assertEqual(self.state("closed.db"), [count, *denied])
        self.assertEqual(self.live("closed.db", "load", str(self.program))[0], 0)
        self.assertEqual(self.live("closed.db", "undo")[0], 0)  # a reverse migration
        self.assertEqual(self.state("closed.db"), [2, *denied])
        self.assertFalse(self.target.exists())

    def test_unavailable_isolation_is_refused(self):
        database = self.work / "gone.db"
        args = dict(executable=str(self.program))
        self.assertEqual(self.live("gone.db", "--confine", "load", str(self.program))[0], 0)
        before = self.state("gone.db")
        with mock.patch.object(live.sandbox, "SANDBOX", self.work / "no-sandbox-exec"):
            with self.assertRaisesRegex(live.sandbox.Unavailable, "missing sandbox-exec"):
                live.editor_request(database, "main", "someone", "stage", **args)
        self.assertEqual(self.state("gone.db"), before)
        self.assertEqual(self.live("gone.db", "pending")[1]["proposals"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
