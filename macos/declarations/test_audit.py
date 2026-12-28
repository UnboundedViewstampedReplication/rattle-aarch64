#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check darwin.tsv against the installed SDK, and that a change on either side is refused."""
import json
from pathlib import Path
import platform
import re
import shutil
import tempfile
import unittest

import audit

MAC = platform.system() == "Darwin"
SOCKLEN = """accept bind connect getpeername getsockname getsockopt msghdr.msg_flags msghdr.msg_namelen recvfrom sendto
    setsockopt socklen_t""".split() + ["struct msghdr"]

# A header of the SDK, what is replaced in a copy of it, and the rows that have to fail.
CHANGES = {
    "a constant": ("sys/errno.h", r"(#define\s+EAGAIN\s+)35", r"\g<1>36", ["EAGAIN"]),
    "a flag": ("sys/fcntl.h", r"(#define\s+O_NOFOLLOW\s+)0x00000100", r"\g<1>0x00000400", ["O_NOFOLLOW"]),
    "a constant that is gone": ("sys/socket.h", r"#define\s+SO_LINGER_SEC\b", "#define SO_OTHER", ["SO_LINGER_SEC"]),
    "the size of a field": ("sys/stat.h", r"\boff_t(\s+st_size;)", r"int\1", ["stat.st_size"]),
    "the sign of a field": ("sys/poll.h", r"\bshort(\s+revents;)", r"unsigned short\1", ["pollfd.revents"]),
    "the place of two fields": (
        "sys/fcntl.h", r"(short\s+l_)type(;.*\n\s*short\s+l_)whence", r"\1whence\2type", ["flock.l_type", "flock.l_whence"]),
    "a field that is gone": ("sys/ttycom.h", r"\bws_ypixel;", "ws_other;", ["winsize.ws_ypixel"]),
    "the length of a structure": ("sys/_types/_timeval.h", r"(tv_usec;)", r"\1 long more;", ["struct timeval"]),
    "a type that many calls have": (
        "sys/_types/_socklen_t.h", r"typedef\s+\w+\s+socklen_t;", "typedef unsigned long socklen_t;", SOCKLEN),
    "a result": ("unistd.h", r"\bpid_t(\s+getpid\(void\))", r"long\1", ["getpid", "lib.rt"]),
    "an argument": ("sys/unistd.h", r"(\bsymlinkat\(const char \*, )int", r"\1long", ["symlinkat"]),
    "a field that is a macro": ("sys/signal.h", r"(\(\*__sa_handler\)\()int", r"\1long", ["sigaction.sa_handler"]),
    "a macro": ("sys/wait.h", r"(#define\s+WEXITSTATUS\(x\).*)0x000000ff", r"\g<1>0x0000007f", ["WEXITSTATUS"]),
}


def altered(row):
    """Copies of a row, each wrong in one respect."""
    def but(declared):
        return row._replace(declared=declared)
    other = "long" if row.declared.endswith("int") else "int"
    if row.kind == "constant":
        return [but(f"{row.declared} + 1"), but(f"{row.declared} - 1")]
    if row.kind == "macro":
        return [but(f"!({row.declared})")]
    if row.kind == "field":
        offset, declared = re.fullmatch(r"at (\d+), (.+)", row.declared).groups()
        return [but(f"at {int(offset) + 1}, {declared}"), but(f"at {offset}, {'long' if declared == 'int' else 'int'}")]
    if row.kind == "type" and (size := re.fullmatch(r"(\d+) bytes, aligned to (\d+)", row.declared)):
        return [but(f"{int(size[1]) + 1} bytes, aligned to {size[2]}"), but(f"{size[1]} bytes, aligned to {2 * int(size[2])}")]
    if row.kind == "function" and row.name != "signal":
        result, arguments = re.fullmatch(r"(.*?)\((.*)\)", row.declared).groups()
        items = re.split(r", (?![^(]*\))", arguments)
        # Another type for the result and for each argument, and one argument more.
        lists = [[*items[:i], "struct other *", *items[i + 1:]] for i, item in enumerate(items) if item != "..."]
        if items[-1] not in ("...", "void"):
            lists.append([*items, "int"])
        return [but(f"struct other *({arguments})"), *(but(f"{result}({', '.join(new)})") for new in lists)]
    return [but(other)]


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="rattle declarations ")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()


class Table(Case):
    def test_rows(self):
        rows = audit.read()
        self.assertEqual(sum(r.kind == "call" for r in rows), 90)
        lines = audit.TABLE.read_text().splitlines()
        for wrong in ([*lines, lines[1]], [*lines, "constant\tEPERM\t1"], ["kind\tname", *lines[1:]],
                      [*lines, "number\tX\t1\t-\t-"], [*lines, "constant\tX\t1\tno\t-"]):
            path = self.work / "wrong.tsv"
            path.write_text("\n".join(wrong) + "\n")
            with self.assertRaises(ValueError):
                audit.read(path)

    @unittest.skipUnless(platform.system() == "Linux", "needs Linux")
    def test_linux(self):
        rows = audit.read()
        count, failed = audit.linux(rows)
        self.assertEqual(failed, {})
        self.assertGreater(count, 100)
        wrong = [w for r in rows if r.linux == "same" for w in altered(r)[:1]]
        self.assertEqual(len(audit.linux(wrong)[1]), count)


@unittest.skipUnless(MAC, "needs the macOS SDK")
class Audit(Case):
    @classmethod
    def setUpClass(cls):
        cls.sdk = audit.installed()
        cls.rows = audit.read()
        cls.includes = audit.headers()
        cls.uses = audit.used(cls.sdk)

    def failing(self, sdk, rows=None, extra=None):
        """The names of the rows that fail, and lib.rt for its declarations."""
        failed = audit.failures(sdk, rows or self.rows, self.includes, extra=audit.identity() if extra is None else extra)
        names = {f"{audit.TABLE.name}:{r.line}": r.name for r in self.rows}
        return sorted({names.get(where) or where.split(":")[0] for where in failed})

    def test_sdk(self):
        self.assertEqual(audit.failures(self.sdk, self.rows, self.includes, extra=audit.identity()), {})
        self.assertEqual(audit.gaps(self.rows, self.uses, self.sdk), [])
        report = "\n".join(audit.unchecked(self.rows, self.uses, self.sdk))
        for part in ("st_flags", "ioctl", "setsockopt", "EPROCLIM", "PTHREAD_MUTEX_INITIALIZER"):
            self.assertIn(part, report)

    def test_every_row_can_fail(self):
        """Each row is altered in each of its parts, one copy of the table for each alteration."""
        rows = [r for r in self.rows if r.kind not in ("call", "unchecked") and audit.available(r, self.sdk)]
        copies = [altered(r) for r in rows]
        self.assertTrue(all(copies))
        total = 0
        for i in range(max(map(len, copies))):
            wrong = [c[i] for c in copies if i < len(c)]
            total += len(wrong)
            self.assertEqual(self.failing(self.sdk, wrong, ""), sorted(r.name for r in wrong))
        print(f"{total} alterations of {len(rows)} rows refused")

    def test_changed_sdk(self):
        """Clang reads a changed copy in place of one header. Only the rows about it fail."""
        include = Path(self.sdk.root) / "usr/include"
        for what, (header, old, new, expected) in CHANGES.items():
            with self.subTest(what):
                text, count = re.subn(old, new, (include / header).read_text(errors="surrogateescape"))
                self.assertGreater(count, 0)
                copy, overlay = self.work / "changed.h", self.work / "overlay.yaml"
                copy.write_text(text, errors="surrogateescape")
                overlay.write_text(json.dumps({"version": 0, "roots": [
                    {"name": str(include / header), "type": "file", "external-contents": str(copy)}]}))
                changed = self.sdk._replace(compiler=(*self.sdk.compiler, "-ivfsoverlay", str(overlay)))
                self.assertEqual(self.failing(changed), sorted(expected))

    def test_changed_identity(self):
        path = self.work / "lib.rt"
        path.write_text(audit.IDENTITY.read_text().replace("fn getgid() -> u32", "fn getgid() -> u64"))
        self.assertEqual(self.failing(self.sdk, extra=audit.identity(path)), ["lib.rt"])

    def test_missing_row(self):
        for name in ("56 openat", "struct stat", "stat.st_size", "EAGAIN", "openat", "errno", "WEXITSTATUS", "DIR",
                     "OS_CLOCK_MACH_ABSOLUTE_TIME", "sigaction.sa_handler", "__darwin_mcontext64.__ss"):
            with self.subTest(name):
                found = audit.gaps([r for r in self.rows if r.name != name], self.uses, self.sdk)
                self.assertEqual(found, ["call 56 has no row"] if name == "56 openat" else [f"{name} is used and has no row"])

    def test_changed_layer(self):
        """The table has to follow the sources: new uses, new calls and calls that are gone."""
        library = next(r.declared for r in self.rows if r.name == "library")
        cases = {
            "a function": ("shim.c", "case 124: sched_yield();", "case 124: usleep(1);",
                           ["call 124 uses usleep", "usleep is used and has no row", "sched_yield has a row and is not used"]),
            "a field": ("fs.h", "s.st_blksize", "s.st_flags", ["stat.st_flags is used and has no row"]),
            "a field in an initializer": ("net.h", "struct msghdr msg = {0};", "struct msghdr msg = {.msg_control = NULL};",
                                          ["msghdr.msg_control is used and has no row"]),
            "a constant": ("fs.h", "O_NOFOLLOW", "O_NOFOLLOW_ANY",
                           ["O_NOFOLLOW_ANY is used and has no row", "O_NOFOLLOW has a row and is not used"]),
            "a new call": ("shim.c", "case 124:", "case 81: sync(); r = 0; break;\n    case 124:",
                           ["call 81 has no row", "sync is used and has no row"]),
            "a call that is gone": ("fs.h", "case 88: return rat_times(x);", "case 88: return -38;", ["call 88 uses -"]),
            "an error that is passed on": ("linux-error.h", "        return -errno;\n    case EAGAIN: return -11;",
                                           "    case EAGAIN: return -errno;",
                                           ["EAGAIN goes to the program as it is and is not marked same"]),
            "a library's start": ("library.h", "pthread_once(&once, start_library);", "start_library();",
                                  [f"call library uses {library.replace(' pthread_once', '')}",
                                   "pthread_once has a row and is not used"]),
            "a library's assembly": ("library.s", "bl _rat_adopt_frame", "bl _rat_adopt_frame\n    bl _sync",
                                     [f"call library uses {library} sync", "sync is used and has no row"]),
            "a library that contains panics": (
                "contain.h", "memcmp(text, ", "strncmp(text, ",
                ["call 287 uses fcntl memcpy pwritev strncmp writev", "call 64 uses memcpy strncmp write",
                 "memcmp has a row and is not used", "strncmp is used and has no row"]),
            "a field in a library": ("contain.h", "->uc_mcontext->__ss;", "->uc_mcontext->__ns;",
                                     ["__darwin_mcontext64.__ns is used and has no row",
                                      "__darwin_mcontext64.__ss has a row and is not used"]),
        }
        for what, (name, old, new, expected) in cases.items():
            with self.subTest(what):
                runtime = self.work / what
                shutil.copytree(audit.RUNTIME, runtime)
                text = (runtime / name).read_text()
                self.assertIn(old, text)
                (runtime / name).write_text(text.replace(old, new))
                found = audit.gaps(self.rows, audit.used(self.sdk, runtime), self.sdk)
                self.assertEqual(sorted(found), sorted(expected))
        with (self.work / "a function" / "shim.c").open("a") as shim:
            shim.write("#ifdef RAT_OTHER\n#endif\n")
        with self.assertRaisesRegex(ValueError, "RAT_OTHER"):
            audit.used(self.sdk, self.work / "a function")


if __name__ == "__main__":
    unittest.main()
