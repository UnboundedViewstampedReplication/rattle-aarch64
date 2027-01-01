#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Prove the decision function of `checked/` against its specification, make static and dynamic libraries for
macOS and Linux from the bodies of the sources that were proved, and run one table of inputs through
each from C. On a Mac, with an installed kit whose `rattle-host` proves and compiles:

  python3 macos/library/test_decide.py ~/rattle-kit -o out

On ARM64 Linux, with a compiler that has `link --relocatable` and the folder that the Mac run wrote:

  python3 macos/library/test_decide.py --linux RATTLE out
"""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import cross
ROOM = "size > capacity - used {"
WRONG = "size > capacity {"


def run(*command, **options):
    return subprocess.run([str(word) for word in command], capture_output=True, text=True, timeout=7200,
                          **options)


def require(what, holds, seen):
    if not holds:
        sys.exit(f"FAIL {what}: status {seen.returncode}\n{seen.stdout}{seen.stderr}")
    print(f"PASS {what}", flush=True)


def made_from(compiler, sources, out):
    """The bodies of the sources, and their SHA-256 and MIR."""
    done = run(sys.executable, "-B", HERE / "from_bodies.py", compiler, "bodies", sources / "policy.crates",
               "-o", out)
    require(f"the bodies of {sources.name}", done.returncode == 0, done)
    done = run(compiler, "mir", "--target", "aarch64-linux", "--library-crates", "core", "--crate-name",
               "policy", "--output", out / "policy.mir", "--interface", out / "core.interface",
               "--codegen-interface", out / "core.rtc", sources / "policy.rt")
    require(f"the MIR of {sources.name}", done.returncode == 0, done)
    return hashlib.sha256((out / "policy.rtb").read_bytes()).hexdigest(), (out / "policy.mir").read_bytes()


def planted(work, name):
    sources = work / name
    shutil.copytree(HERE / "checked", sources)
    text = (sources / "policy.rt").read_text()
    if text.count(ROOM) != 1:
        sys.exit("FAIL nothing to plant")
    (sources / "policy.rt").write_text(text.replace(ROOM, WRONG))
    return sources


def linux_libraries(compiler, made, headers, out):
    """A static and a shared library of the bodies in `made`, and the table from C through each."""
    out.mkdir(exist_ok=True)
    obj, archive, library = out / "rattle_exports.o", out / "librattle_exports.a", out / "librattle_exports.so"
    done = run(sys.executable, "-B", HERE / "from_bodies.py", compiler, "relocatable", made, "-o", obj)
    require(f"{out.name}: the relocatable object", done.returncode == 0, done)
    done = run("ar", "rcs", archive, obj)
    require(f"{out.name}: its archive", done.returncode == 0, done)
    done = run(sys.executable, "-B", HERE / "from_bodies.py", compiler, "shared", made, "-o", library)
    require(f"{out.name}: the shared library", done.returncode == 0, done)
    tables = {}
    for kind, inputs in (("archive", [archive]), ("shared library", [library, f"-Wl,-rpath,{out}"])):
        host = out / f"table-{kind.split()[0]}"
        done = run("cc", "-Wall", "-Werror", "-pthread", HERE / "tests/table.c", f"-I{headers}", *inputs,
                   "-o", host)
        require(f"C links the {out.name} {kind}", done.returncode == 0, done)
        tables[kind] = run(host)
    return tables


def linux(compiler, work):
    """The other two formats, from the same sources: their MIR has to be the proved one."""
    out = work / "linux"
    out.mkdir()
    digest, mir = made_from(compiler, work / "specified", out / "bodies")
    proved = (work / "specified-report/mir/policy.mir").read_bytes()
    seen = subprocess.CompletedProcess([], 1, "", "")
    # The first line names the compiler that wrote the file.
    require("the MIR here is the one that was proved, but for the compiler's name",
            mir.partition(b"\n")[2] == proved.partition(b"\n")[2], seen)
    print(f"SHA-256 of policy.rtb: {digest}")
    headers = work / "specified-out"
    for kind, table in linux_libraries(compiler, out / "bodies", headers, out / "proved").items():
        require(f"Linux {kind}: {table.stdout.strip()}", table.returncode == 0, table)
    made_from(compiler, planted(out, "wrong"), out / "wrong-bodies")
    for kind, table in linux_libraries(compiler, out / "wrong-bodies", headers, out / "planted").items():
        require(f"control: the Linux {kind} of the wrong function misses rows", table.returncode == 1, table)


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--linux":
        return linux(Path(sys.argv[2]).resolve(strict=True), Path(sys.argv[3]).resolve(strict=True))
    if len(sys.argv) != 4 or sys.argv[2] != "-o":
        sys.exit(__doc__)
    kit, work = Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[3]).absolute()
    compiler = kit / "bin/rattle-host"
    work.mkdir()

    def prove(sources):
        report = work / f"{sources.name}-report"
        done = run(sys.executable, "-B", HERE / "verify.py", kit, sources / "policy.crates", "-o", report)
        return done, report

    def libraries(name, sources):
        """The two Mac libraries from the bodies of `sources`, whose text the compiler doesn't see again."""
        made = work / f"{name}-bodies"
        digest, mir = made_from(compiler, sources, made)
        aside = sources.with_name(sources.name + "-aside")
        sources.rename(aside)
        assembly = work / f"{name}.s"
        done = run(sys.executable, "-B", HERE / "from_bodies.py", compiler, "image", made, "-o", assembly)
        require(f"{name}: compiled from the bodies with the sources moved away", done.returncode == 0, done)
        aside.rename(sources)
        out = work / f"{name}-out"
        done = run(sys.executable, "-B", HERE / "build.py", "--assembly", assembly, "--dylib",
                   sources / "policy.crates", "-o", out)
        require(f"{name}: the two libraries", done.returncode == 0, done)
        flags = (out / "link-flags").read_text().split()
        tables = {}
        for kind, inputs in (("archive", [out / "librattle_exports.a", *flags]),
                             ("dylib", [out / "librattle_exports.dylib", f"-Wl,-rpath,{out}"])):
            host = work / f"{name}-{kind}"
            linked = run("/usr/bin/xcrun", "clang", "-Wall", "-Werror", HERE / "tests/table.c",
                         f"-I{out}", *inputs, "-o", host)
            require(f"C links the {name} {kind}", linked.returncode == 0, linked)
            tables[kind] = run(host)
        return digest, mir, tables

    sources = work / "specified"
    shutil.copytree(HERE / "checked", sources)
    proof, report = prove(sources)
    print("Proof of the source:")
    require("the function meets its specification", proof.returncode == 0, proof)
    proved = (report / "mir/policy.mir").read_bytes()
    digest, mir, tables = libraries("specified", sources)
    require("the bodies have the MIR that was proved", mir == proved, proof)
    print(f"SHA-256 of policy.rtb: {digest}")
    print("Table from C, which the proof says nothing of:")
    for kind, table in tables.items():
        require(f"{kind}: {table.stdout.strip()}", table.returncode == 0, table)

    wrong = planted(work, "wrong")
    other, mir = made_from(compiler, wrong, work / "changed-bodies")
    require(f"control: one operation changed after the proof gives another MIR and SHA-256, {other[:16]}",
            mir != proved and other != digest, proof)

    proof, _ = prove(wrong)
    print("Proof of the planted source:")
    require("the wrong function is refused", proof.returncode == 2, proof)
    print("Table from C of the planted source:")
    _, _, tables = libraries("wrong", wrong)
    for kind, table in tables.items():
        require(f"{kind} of the wrong function misses rows", table.returncode == 1, table)


if __name__ == "__main__":
    main()
