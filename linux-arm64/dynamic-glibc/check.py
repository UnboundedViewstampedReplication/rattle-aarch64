"""A dynamic position-independent Rattle program with a local C library, under glibc."""
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from common import Kit, differences, fail  # noqa: E402

BODY = """\
argument 1: [one]
argument 2: [two words]
argument 3: []
GIVEN = Ok("a value")
ABSENT set: false
main thread: C counts 101 102, Rattle counts 8 9
thread 0: (101, 102, 8, 9)
thread 1: (101, 102, 8, 9)
thread 2: (101, 102, 8, 9)
C's own thread: 308
main thread after: C counts 103, Rattle counts 10
struct: 2.5 -42
qsort: [-3, 0, 2, 5, 9]
strlen: 11
"""
# Returning from main drops its locals. `exit` doesn't, and both run C's handlers.
AT_EXIT = "library: atexit handler ran\nlibrary: destructor ran\n"
WAYS = {
    "return": (0, BODY + "program: local of main dropped\n" + AT_EXIT),
    "exit": (23, BODY + AT_EXIT),
}


def behaves(kit, program):
    """The first thing that differs, or None."""
    for way, (status, wanted) in WAYS.items():
        code, out, err = kit.command([program, "one", "two words", ""], cwd="/",
                                     env={"GIVEN": "a value", "LEAVE": way}, timeout=60)
        if code != status or err:
            return f"leaving by {way}: ended with {code}, not {status}: {err[:500]}"
        wrong = differences(wanted, out)
        if wrong:
            return f"leaving by {way}: {wrong}"
    return None


def library(kit, out, source):
    out.mkdir()
    shutil.copyfile(source, out / "host.c")
    kit.c_compile(["-O2", "-Wall", "-fPIC", "-shared", "-pthread", "host.c", "-Wl,-soname,libhost.so",
                   "-o", "libhost.so"], out, out / "libhost.so")
    return [f"-L{out}", "-lhost", "-pthread", f"-Wl,-rpath,{out}", "-pie"]


# The program's loader and C library, as readelf names them.
GLIBC = ("program interpreter: /lib/ld-linux-aarch64.so.1]", "[libc.so.6]")


def misshaped(kit, program, libc):
    """Why the file isn't a position-independent executable for that loader with no writable code, or None."""
    text = kit.inside("readelf", "-hlWd", program)
    for part in ("DYN (Position-Independent", "[libhost.so]", *libc):
        if part not in text:
            return f"readelf shows no `{part}`"
    if any(line.split()[:1] == ["LOAD"] and "W" in line and " E " in line for line in text.splitlines()):
        return "a segment is writable and executable"
    return None


def shape(kit, program, libc=GLIBC):
    wrong = misshaped(kit, program, libc)
    if wrong:
        fail(f"{program.name}: {wrong}")


def check(kit, libc):
    """Both levels and the control; return the flags that link the library."""
    link = library(kit, kit.work / "lib", HERE / "host.c")
    for level in ("baseline", "O3"):
        program = kit.build(HERE / "hosted.rt", level, "hosted", link)
        shape(kit, program, libc)
        wrong = behaves(kit, program)
        if wrong:
            fail(f"{level}: {wrong}")
        print(f"{level}: dynamic PIE, {len(BODY.splitlines())} lines and both ways of leaving as expected")

    # Negative control: one counter for all threads in the library instead of one for each.
    text = (HERE / "host.c").read_text()
    old = "static __thread int counter = 100;"
    if text.count(old) != 1:
        fail("the control's line is gone")
    planted = kit.work / "planted.c"
    planted.write_text(text.replace(old, "static int counter = 100;"))
    program = kit.build(HERE / "hosted.rt", "O3", "planted", library(kit, kit.work / "planted", planted))
    wrong = behaves(kit, program)
    if not wrong or "thread 0" not in wrong:
        fail(f"the control was not refused for its reason: {wrong}")
    print("control refused:", wrong)
    return link


def main():
    check(Kit(__doc__, cross=True), GLIBC)
    print("PASS")


if __name__ == "__main__":
    main()
