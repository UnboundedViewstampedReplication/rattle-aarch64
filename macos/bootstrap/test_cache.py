# SPDX-License-Identifier: Apache-2.0
"""Exercise the actual driver with a deterministic stand-in for the bootstrap compiler."""
from concurrent.futures import ThreadPoolExecutor
import errno
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import build
import cache

# The fixture executes in a separate process at each compiler step. It
# fingerprints the input bytes and simulates a valid assembly link header.
# No Rattle compilation, proof or Apple link takes place in these tests.
FIXTURE = r"""
import hashlib, os, signal, sys
from pathlib import Path
args = sys.argv
step = args[1]
name = args[args.index("--crate-name") + 1]
dst = Path(args[args.index("--output") + 1])
with open(os.environ["CACHE_TEST_TRACE"], "a") as f:
    f.write(name + " " + step + "\n")
digest = hashlib.sha256(Path(__file__).read_bytes())
digest.update((name + step).encode())
if step == "link":
    for word in args:
        if word.endswith(".object"):
            digest.update(Path(word).read_bytes())
    dst.write_text("// link:" + "".join(
        f" -Wl,-segaddr,{n},{a} -Wl,-segprot,{n},{p},{p}"
        for n, a, p in (("__RRO", "0x101000000", "r"), ("__RTEXT", "0x101004000", "rx"),
                        ("__RDATA", "0x101008000", "rw"))) + "\n// " + digest.hexdigest())
else:
    if step == "object" and os.environ.get("CACHE_TEST_CRASH"):
        dst.write_text("partial")
        os.kill(os.getpid(), signal.SIGKILL)
    for i, word in enumerate(args):
        if word in ("--interface", "--codegen-interface"):
            digest.update(Path(args[i+1]).read_bytes())
    for path in sorted(Path(args[-1]).parent.rglob("*")):
        if path.is_file():
            digest.update(str(path).encode() + path.read_bytes())
    dst.write_bytes(digest.digest())
"""


class CacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="baseline cache ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.prefix = self.root / "compiler"
        self.compiler = self.prefix / "bin/rattle-bootstrap"
        self.compiler.parent.mkdir(parents=True)
        self.compiler.write_text("#!/usr/bin/env python3\n" + FIXTURE)
        self.compiler.chmod(0o700)
        (self.prefix / "lib").mkdir()
        for name in build.LIB_FILES:
            (self.prefix / "lib" / name).write_text(name)
        self.project = self.root / "project"
        self.project.mkdir()
        self.src = self.project / "main.rt"
        self.src.write_text("first")
        self.directory = self.root / "my cache"
        self.trace = self.root / "trace"
        for context in (patch.dict(os.environ, CACHE_TEST_TRACE=str(self.trace)),
                        patch.object(build, "require_mac")):
            context.start()
            self.addCleanup(context.stop)

    def invoke(self, label, cached=True):
        output = self.root / label
        build.build(self.prefix, self.src, output, emit_asm=True,
                    cache_dir=self.directory if cached else None)
        return output.read_bytes()

    def calls(self):
        lines = self.trace.read_text().splitlines()
        self.trace.unlink()
        return lines

    def test_publish_from_another_volume(self):
        real_link = os.link
        def link(source, target):
            if self.directory in source.parents:
                raise OSError(errno.EXDEV, "different volume")
            self.assertEqual(source.parent.parent, target.parent)
            real_link(source, target)

        with patch.object(build.os, "link", link):
            first = self.invoke("initial")
            self.assertEqual(self.invoke("cached"), first)
            binary = self.directory / "program"
            binary.write_bytes(b"finished")
            binary.chmod(0o751)
            dest = self.root / "app"
            build.publish(binary, dest)
            self.assertEqual(dest.stat().st_mode & 0o777, 0o751)
            binary.write_bytes(b"replacement")
            with self.assertRaises(FileExistsError):
                build.publish(binary, dest)
            self.assertEqual(dest.read_bytes(), b"finished")
            with patch.object(build.shutil, "copy", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                build.publish(binary, self.root / "interrupted")
            self.assertFalse((self.root / "interrupted").exists())
        with patch.object(build.os, "link", side_effect=PermissionError(errno.EACCES, "denied")), \
                patch.object(build.shutil, "copy") as copy, self.assertRaises(PermissionError):
            build.publish(binary, self.root / "denied")
        copy.assert_not_called()

    def test_graph_incremental_matches_clean(self):
        self.src.unlink()
        self.src = self.project / "app.crates"
        self.src.write_text("seed seed/lib.rt std\nhelper helper/lib.rt std seed\n"
                            "other other/lib.rt std\napp app/main.rt std helper other\n")
        for name in ("seed", "helper", "other", "app"):
            folder = self.project / name
            folder.mkdir()
            (folder / ("main.rt" if name == "app" else "lib.rt")).write_text(name)
        data = self.project / "seed/nested/data.txt"
        data.parent.mkdir()
        data.write_text("before")
        first = self.invoke("initial")
        self.assertEqual(len(self.calls()), 13)
        self.assertEqual(first, self.invoke("cached"))
        self.assertEqual(self.calls(), ["app link"])
        old = data.stat()
        data.write_text("edited")
        os.utime(data, ns=(old.st_atime_ns, old.st_mtime_ns))
        changed = self.invoke("changed")
        self.assertNotEqual(first, changed)
        self.assertEqual(self.calls(), [f"{n} {k}" for n in ("seed", "helper", "app")
                                       for k in build.KINDS] + ["app link"])
        self.assertEqual(changed, self.invoke("clean", cached=False))
        self.calls()
        (self.project / "app/more.rs").touch()
        self.invoke("added")
        self.assertEqual(self.calls(), [f"app {k}" for k in build.KINDS] + ["app link"])

    def test_linked_crate_directory(self):
        self.src.unlink()
        self.src = self.project / "app.crates"
        self.src.write_text("dep active/lib.rt std\nother other/lib.rt std\napp app/main.rt dep other std\n")
        for name in ("before", "after", "other", "app"):
            folder = self.project / name
            folder.mkdir()
            (folder / ("main.rt" if name == "app" else "lib.rt")).write_text(name)
        link = self.project / "active"
        link.symlink_to("before", target_is_directory=True)
        first = self.invoke("initial")
        self.calls()
        link.unlink()
        link.symlink_to("after", target_is_directory=True)
        second = self.invoke("retargeted")
        self.assertNotEqual(first, second)
        self.assertEqual(self.calls(), [f"{n} {k}" for n in ("dep", "app")
                                       for k in build.KINDS] + ["app link"])
        self.assertEqual(second, self.invoke("clean", cached=False))
        link.unlink()
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "lib.rt").write_text("outside")
        link.symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "outside"):
            self.invoke("escape")

    def test_flags_compiler_library_and_corruption(self):
        first = self.invoke("one")
        self.calls()
        entry, = self.directory.glob("[0-9a-f]" * 64)
        entry.write_bytes(entry.read_bytes()[:-1])
        self.assertEqual(self.invoke("repaired"), first)
        self.assertEqual(len(self.calls()), 4)
        with patch.object(build, "LIBS", "core,os,access,global,alloc,heap,std"):
            self.invoke("flags")
            self.assertEqual(len(self.calls()), 4)
        with self.compiler.open("a") as f:
            f.write("\n# compiler revision\n")
        newer = self.invoke("compiler2")
        self.assertNotEqual(newer, first)
        self.assertEqual(len(self.calls()), 4)
        (self.prefix / "lib/std.object").write_bytes(b"other")
        self.assertNotEqual(newer, self.invoke("lib2"))
        self.assertEqual(len(self.calls()), 4)
        self.assertEqual([self.src], list(self.project.iterdir()))

    def test_interruption_and_recovery(self):
        with patch.dict(os.environ, CACHE_TEST_CRASH="1"), self.assertRaises(subprocess.CalledProcessError):
            self.invoke("crash")
        with patch.object(cache.os, "replace", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.invoke("interrupted")
        self.assertEqual(list(self.directory.glob("[0-9a-f]" * 64)), [])
        self.assertFalse((self.root / "crash").exists() or (self.root / "interrupted").exists())
        result = self.invoke("retry")
        self.calls()
        self.assertEqual(self.invoke("retry2"), result)
        self.assertEqual(self.calls(), ["app link"])

    def test_concurrent_publication(self):
        gate = threading.Barrier(2, timeout=30)
        restore = cache.Cache.restore
        seen = threading.local()

        def simultaneous(*args):
            result = restore(*args)
            if not getattr(seen, "started", False):
                seen.started = True
                gate.wait()
            return result

        with patch.object(cache.Cache, "restore", simultaneous), ThreadPoolExecutor(2) as pool:
            left, right = list(pool.map(self.invoke, ("left", "right"), timeout=60))
        self.assertEqual(left, right)
        self.assertEqual(sorted(self.calls()), sorted(
            ["app " + step for step in build.KINDS] + ["app link", "app link"]))
        self.assertEqual(self.invoke("third"), left)
        self.assertEqual(self.calls(), ["app link"])
        self.assertEqual(len(list(self.directory.glob("[0-9a-f]" * 64))), 1)

    def test_change_during_build_withholds_output(self):
        publish = cache.Cache.publish

        def edit(*args):
            self.src.write_text("second")
            publish(*args)

        with patch.object(cache.Cache, "publish", edit), self.assertRaisesRegex(ValueError, "changed"):
            self.invoke("stale")
        self.assertFalse((self.root / "stale").exists())
        self.assertEqual(self.invoke("retry"), self.invoke("clean", cached=False))

    def test_symlinks_and_nested_cache(self):
        with self.assertRaisesRegex(ValueError, "outside"):
            build.build(self.prefix, self.src, self.root / "bad", True, self.project / "cache")
        self.assertFalse((self.project / "cache").exists())
        marker = self.root / "keep"
        marker.write_text("original")
        alias = self.project / "alias"
        alias.symlink_to(marker)
        with self.assertRaisesRegex(ValueError, "symlink"):
            self.invoke("bad")
        alias.unlink()
        self.invoke("ok")
        entry, = self.directory.glob("[0-9a-f]" * 64)
        entry.unlink()
        entry.symlink_to(marker)
        with self.assertRaisesRegex(ValueError, "regular file"):
            self.invoke("bad")
        self.assertEqual(marker.read_text(), "original")


if __name__ == "__main__":
    unittest.main()
