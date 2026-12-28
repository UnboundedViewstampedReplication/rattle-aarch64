"""Builds a Rattle program on ARM64 Linux, with C code linked in, for the checks here.

The compiler's steps are run by hand, so that a check can choose the level and the
system's linker. No proof is checked by these builds.
"""
import argparse, os, platform, shutil, subprocess, sys, tempfile
from pathlib import Path

CRATES = ("core", "os", "access", "heap", "global", "alloc", "std")
LEVELS = ("baseline", "dev", "O3")


def fail(message):
    print("FAIL:", message)
    sys.exit(1)


def run(args, *, cwd=None, env=None, timeout=600):
    done = subprocess.run([str(a) for a in args], cwd=cwd, env=env, timeout=timeout,
                          capture_output=True)
    return done.returncode, done.stdout.decode(errors="replace"), done.stderr.decode(errors="replace")


def must(args, **kw):
    code, out, err = run(args, **kw)
    if code:
        fail(f"{' '.join(map(str, args[:2]))} ended with {code}\n{(out + err)[:2000]}")
    return out


class Kit:
    def __init__(self, description):
        parser = argparse.ArgumentParser(description=description)
        parser.add_argument("--rattle", required=True, help="the compiler, built for ARM64 Linux")
        parser.add_argument("--library", help="folder of the built library crates "
                            "(default: built/ or ../bazel-bin/library beside the compiler)")
        parser.add_argument("--cc", default="gcc")
        parser.add_argument("--keep", help="keep the built files in this new folder")
        args = parser.parse_args()
        if platform.system() != "Linux" or platform.machine() != "aarch64":
            fail("this check runs on ARM64 Linux")
        self.rattle = Path(args.rattle).resolve()
        self.cc = args.cc
        here = self.rattle.parent
        found = [Path(args.library)] if args.library else [here / "built", here.parent / "bazel-bin/library"]
        self.built = next((f.resolve() for f in found if f.is_dir()), None)
        if self.built is None:
            fail("no built library; give --library")
        sources = here / "library"
        if not sources.is_dir():
            sources = Path(__file__).resolve().parent.parent / "rattle/library"
        self.sources = sources
        if args.keep:
            self.work = Path(args.keep).resolve()
            self.work.mkdir()
            self._temporary = None
        else:
            self._temporary = tempfile.TemporaryDirectory()
            self.work = Path(self._temporary.name)
        version = here / "VERSION"
        compiler = version.read_text().strip() if version.is_file() else str(self.rattle.name)
        cc = must([self.cc, "--version"]).splitlines()[0]
        libc = " ".join(os.confstr("CS_GNU_LIBC_VERSION").split())
        print(f"kernel {platform.release()}, {os.sysconf('SC_PAGE_SIZE')}-byte pages, {libc}, {cc}")
        print(f"compiler {compiler}")

    def lib(self, crate, kind):
        for path in (self.built / f"{crate}.{kind}", self.built / crate / f"{crate}.{kind}"):
            if path.is_file():
                return path
        fail(f"no {crate}.{kind} under the built library")

    def build(self, source, level, name, link=()):
        """Compile the crate `name` with its root `source` and link it into a
        dynamic glibc program, with `link` given to the C compiler."""
        out = self.work / f"{name}-{level}"
        out.mkdir()
        step = lambda what, *args: must([self.rattle, what, "--library-crates", ",".join(CRATES), *args], cwd=out)
        below = []
        for crate in CRATES:
            below += ["--interface", self.lib(crate, "rti"), "--codegen-interface", self.lib(crate, "rtc")]
        own = ["--crate-name", name, *below]
        for what in ("interface", "codegen-interface", "bodies"):
            step(what, *own, "--output", f"{name}.{what}", source)
        if level == "baseline":
            objects = []
            for i, crate in enumerate((*CRATES, name)):
                deps = []
                for dep in CRATES[:i]:
                    deps += ["--interface", self.lib(dep, "rti"), "--codegen-interface", self.lib(dep, "rtc")]
                root = source if crate == name else self.sources / crate / "src/lib.rt"
                objects.append(out / f"{crate}.rto")
                step("object", "--crate-name", crate, "--baseline", *deps, "--output", objects[-1], root)
        else:
            exports = [self.lib(c, "rtb") for c in CRATES]
            if level == "O3":
                step("object", *own, "-O3", "--whole-program", "--no-fallback", "--output",
                     f"{name}.rto", f"{name}.bodies", *exports)
                objects = [out / f"{name}.rto"]
            else:
                step("object", *own, "--output", f"{name}.rto", f"{name}.bodies", *exports)
                objects = [*(self.lib(c, "rto") for c in CRATES), out / f"{name}.rto"]
        step("imports", "--crate-name", name, "--output", "imports.o", *objects)
        must([self.cc, "imports.o", *link, "-o", "image"], cwd=out)
        step("link", "--unproved", "--crate-name", name, "--output", name, "--image", "image", *objects)
        return out / name


def differences(wanted, got):
    """The first line that differs, or None."""
    a, b = wanted.splitlines(), got.splitlines()
    for i in range(max(len(a), len(b))):
        x = a[i] if i < len(a) else "(nothing)"
        y = b[i] if i < len(b) else "(nothing)"
        if x != y:
            return f"line {i + 1}: wanted `{x}`, got `{y}`"
    return None
