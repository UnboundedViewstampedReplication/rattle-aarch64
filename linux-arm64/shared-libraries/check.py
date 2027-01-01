"""Two shared libraries found beside a Rattle program, after the whole application has moved."""
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from common import Kit, fail, must, run  # noqa: E402

ORIGIN = "$ORIGIN/../lib"


def shared(kit, out, name, *link):
    must([kit.cc, "-O2", "-Wall", "-fPIC", "-shared", HERE / f"{name}.c", f"-Wl,-soname,lib{name}.so",
          "-Wl,--enable-new-dtags", "-o", out / f"lib{name}.so", *link])


def application(kit, level, name, search):
    """bin/uses and lib/lib{one,two}.so in a new folder, with `search` as the program's path."""
    top = kit.work / name
    lib = top / "lib"
    bin_ = top / "bin"
    lib.mkdir(parents=True)
    bin_.mkdir()
    shared(kit, lib, "two")
    shared(kit, lib, "one", f"-L{lib}", "-ltwo", "-Wl,-rpath,$ORIGIN")
    link = [f"-L{lib}", "-lone", "-ltwo", "-pie", "-Wl,--enable-new-dtags", f"-Wl,-rpath,{search(lib)}"]
    built = kit.build(HERE / "uses.rt", level, f"uses_{name}", link)
    shutil.copy2(built, bin_ / "uses")
    return top


def dynamic(path):
    """The libraries that a file needs, and its search paths."""
    text = must(["readelf", "-dW", path])
    value = lambda line: line[line.index("[") + 1:line.rindex("]")]
    needed = [value(l) for l in text.splitlines() if "(NEEDED)" in l]
    paths = [(l.split("(")[1].split(")")[0], value(l)) for l in text.splitlines()
             if "(RUNPATH)" in l or "(RPATH)" in l]
    return needed, paths


def moved_run(top, elsewhere, program=None):
    return run([program or top / "bin/uses"], cwd=elsewhere, env={"LD_DEBUG": "libs"}, timeout=60)


def judge(top, result):
    """The first thing that is wrong with a run of the application at `top`, or None."""
    code, out, err = result
    lib = top / "lib"
    if code:
        said = [l for l in err.splitlines() if "error while loading" in l]
        return f"ended with {code}: {said[0] if said else err[-300:]}"
    wanted = ["one 1022 two 22", f"mapped {lib}/libone.so", f"mapped {lib}/libtwo.so"]
    got = out.splitlines()
    if got != wanted:
        return f"printed {got}, not {wanted}"
    # The loader's own account: every file that it tried for the two libraries.
    tried = [l.split("trying file=")[1].strip() for l in err.splitlines() if "trying file=" in l]
    ours = [Path(t) for t in tried if t.endswith(("/libone.so", "/libtwo.so"))]
    strayed = [str(t) for t in ours if t.resolve() != lib / t.name]
    if strayed or {t.name for t in ours} != {"libone.so", "libtwo.so"}:
        return f"the loader tried {[str(t) for t in ours]}"
    return None


def main():
    kit = Kit(__doc__)
    elsewhere = kit.work / "elsewhere"
    elsewhere.mkdir()
    # Libraries of the same names where the program is started must not be taken.
    for name in ("one", "two"):
        (elsewhere / f"lib{name}.so").write_bytes(b"not a library")
    for level in ("baseline", "O3"):
        built = application(kit, level, level, lambda lib: ORIGIN)
        needed, paths = dynamic(built / "bin/uses")
        if not {"libone.so", "libtwo.so"} <= set(needed) or paths != [("RUNPATH", ORIGIN)]:
            fail(f"{level}: the program needs {needed} and searches {paths}")
        needed, paths = dynamic(built / "lib/libone.so")
        if "libtwo.so" not in needed or paths != [("RUNPATH", "$ORIGIN")]:
            fail(f"{level}: libone.so needs {needed} and searches {paths}")
        top = kit.work / f"moved-{level}" / "a b"
        top.parent.mkdir()
        shutil.move(built, top)
        wrong = judge(top, moved_run(top, elsewhere))
        if wrong:
            fail(f"{level}: {wrong}")
        alias = elsewhere / f"alias-{level}"
        alias.symlink_to(top / "bin/uses")
        wrong = judge(top, moved_run(top, elsewhere, alias))
        if wrong:
            fail(f"{level}, through a link: {wrong}")
        print(f"{level}: moved, both libraries loaded from beside it, also through a symbolic link")

    # Negative controls.
    built = application(kit, "O3", "fixed", lambda lib: str(lib))
    top = kit.work / "moved-fixed"
    shutil.move(built, top)
    wrong = judge(top, moved_run(top, elsewhere))
    if not wrong or "libone.so: cannot open shared object file" not in wrong:
        fail(f"a path fixed when linking was not refused for its reason: {wrong}")
    print("control refused:", wrong)
    top = kit.work / "moved-O3" / "a b"
    (top / "lib/libtwo.so").rename(kit.work / "libtwo.aside")
    wrong = judge(top, moved_run(top, elsewhere))
    if not wrong or "libtwo.so" not in wrong:
        fail(f"a missing library was not refused for its reason: {wrong}")
    print("control refused:", wrong)
    print("PASS")


if __name__ == "__main__":
    main()
