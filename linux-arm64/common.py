"""Builds a Rattle program for ARM64 Linux, with C code linked in, for the checks here.

On an ARM64 Linux machine everything runs there. On a Mac, a compiler that runs on the Mac and
writes Linux code does the Rattle steps, and a Linux container does the C compiler's work and
runs the programs. The compiler's steps are run by hand, so that a check can choose the level and the
system's linker. No proof is checked by these builds.
"""
import argparse, atexit, io, os, platform, subprocess, sys, tarfile, tempfile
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
    def __init__(self, description, cross=False):
        parser = argparse.ArgumentParser(description=description)
        parser.add_argument("--rattle", required=True, help="the compiler, which writes ARM64 Linux code")
        parser.add_argument("--library", help="folder of the built library crates "
                            "(default: built/ or ../bazel-bin/library beside the compiler; "
                            "`source` builds what a check needs of them)")
        parser.add_argument("--cc", default="gcc")
        parser.add_argument("--keep", help="keep the built files in this new folder")
        if cross:
            parser.add_argument("--container", help="on a Mac: a running ARM64 Linux container with "
                                "gcc, glibc and readelf, where C is compiled and programs run")
        args = parser.parse_args()
        self.container = getattr(args, "container", None)
        if self.container:
            if platform.system() != "Darwin" or platform.machine() != "arm64":
                fail("--container is for cross-building on an Apple Silicon Mac")
        elif platform.system() != "Linux" or platform.machine() != "aarch64":
            fail("this check runs on ARM64 Linux" + (", or on a Mac with --container" if cross else ""))
        self.rattle = Path(args.rattle).resolve()
        self.cc = args.cc
        here = self.rattle.parent
        sources = here / "library"
        if self.container or not sources.is_dir():
            sources = Path(__file__).resolve().parent.parent / "rattle/library"
        self.sources = sources
        if args.keep:
            self.work = Path(args.keep).resolve()
            self.work.mkdir()
            self._temporary = None
        else:
            self._temporary = tempfile.TemporaryDirectory()
            self.work = Path(self._temporary.name).resolve()
        if self.container:
            self.remote = str(self.work)
            self.remote = self.inside("mktemp", "-d").strip()
            atexit.register(lambda: print(f"left in the container: {self.remote}"))
            self.built = self.library_from_source()
        elif args.library == "source":
            self.built = self.library_from_source()
        else:
            found = [Path(args.library)] if args.library else [here / "built", here.parent / "bazel-bin/library"]
            self.built = next((f.resolve() for f in found if f.is_dir()), None)
            if self.built is None:
                fail("no built library; give --library")
        version = here / "VERSION"
        compiler = version.read_text().strip() if version.is_file() else str(self.rattle.name)
        cc = self.inside(self.cc, "--version").splitlines()[0]
        # getconf knows no version of a libc that isn't glibc.
        kernel, pages, libc = self.inside(
            "sh", "-c", "uname -r; getconf PAGESIZE; getconf GNU_LIBC_VERSION 2>/dev/null || echo not glibc").splitlines()
        print(f"kernel {kernel}, {pages}-byte pages, {libc}, {cc}")
        if self.container:
            print(f"cross-built on macOS {platform.mac_ver()[0]} by {compiler}, run in a Linux container")
        else:
            print(f"compiler {compiler}")

    def library_from_source(self):
        """What the levels here need of each library crate, for Linux."""
        out = self.work / "built"
        out.mkdir()
        for i, crate in enumerate(CRATES):
            below = []
            for dep in CRATES[:i]:
                below += ["--interface", out / f"{dep}.rti", "--codegen-interface", out / f"{dep}.rtc"]
            for step, kind in (("interface", "rti"), ("codegen-interface", "rtc"), ("bodies", "rtb")):
                must([self.rattle, step, "--library-crates", ",".join(CRATES), "--target", "aarch64-linux",
                      "--crate-name", crate, *below, "--output", out / f"{crate}.{kind}",
                      self.sources / crate / "src/lib.rt"])
            # The object that the dev level links.
            must([self.rattle, "object", "--library-crates", ",".join(CRATES), "--target", "aarch64-linux",
                  "--crate-name", crate, *below, "--output", out / f"{crate}.rto", out / f"{crate}.rtb",
                  *(out / f"{dep}.rtb" for dep in CRATES[:i])])
        return out

    # Where C is compiled and programs run: here, or in the container.

    def there(self, value):
        """A word of a command, with this machine's work folder named as the container's."""
        return str(value).replace(str(self.work), self.remote) if self.container else str(value)

    def command(self, args, cwd=None, env=None, timeout=600):
        if not self.container:
            return run(args, cwd=cwd, env=env, timeout=timeout)
        line = ["docker", "exec"]
        if cwd:
            line += ["-w", self.there(cwd)]
        line += [self.container, "timeout", str(timeout)]
        if env is not None:
            line += ["env", "-i", *(f"{k}={v}" for k, v in env.items())]
        return run([*line, *map(self.there, args)], timeout=timeout + 30)

    def inside(self, *args, cwd=None):
        code, out, err = self.command(args, cwd=cwd)
        if code:
            fail(f"{args[0]} ended with {code}\n{(out + err)[:2000]}")
        return out

    def send(self):
        """Copy the work folder's new files to the container."""
        if not self.container:
            return
        packed = io.BytesIO()
        with tarfile.open(fileobj=packed, mode="w") as archive:
            archive.add(self.work, arcname=".",
                        filter=lambda m: None if m.name.startswith("./built") else m)
        done = subprocess.run(["docker", "exec", "-i", self.container, "tar", "-C", self.remote, "-xf", "-"],
                              input=packed.getvalue(), capture_output=True)
        if done.returncode:
            fail("could not copy to the container: " + done.stderr.decode()[:500])

    def c_compile(self, args, cwd, made):
        """Run the C compiler, and have its output `made` on this machine too."""
        self.send()
        self.inside(self.cc, *args, cwd=cwd)
        if self.container:
            done = subprocess.run(["docker", "exec", self.container, "cat", self.there(made)],
                                  capture_output=True, check=True)
            made.write_bytes(done.stdout)
            made.chmod(0o755)

    def lib(self, crate, kind):
        for path in (self.built / f"{crate}.{kind}", self.built / crate / f"{crate}.{kind}"):
            if path.is_file():
                return path
        fail(f"no {crate}.{kind} under the built library")

    def objects(self, source, level, name, folder=None):
        """Compile the crate `name` with its root `source` and write `imports.o` for it, in a new
        folder of the work folder. Return the folder, a function that runs a step of the compiler
        there, and the objects that `link` takes."""
        out = self.work / (folder or f"{name}-{level}")
        out.mkdir()
        target = ["--target", "aarch64-linux"] if self.container else []
        step = lambda what, *args: must(
            [self.rattle, what, "--library-crates", ",".join(CRATES), *target, *args], cwd=out)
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
        return out, step, objects

    def build(self, source, level, name, link=()):
        """Compile the crate `name` with its root `source` and link it into a
        dynamic glibc program, with `link` given to the C compiler."""
        out, step, objects = self.objects(source, level, name)
        self.c_compile(["imports.o", *link, "-o", "image"], out, out / "image")
        step("link", "--unproved", "--crate-name", name, "--output", name, "--image", "image", *objects)
        self.send()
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
