"""Export a Rattle crate to C as a shared library.

    python3 -B linux-arm64/c-libraries/check.py --rattle RATTLE [--library DIR] [--container NAME]

The C compiler links `imports.o` into a shared object, and `rattle link` adds the Rattle code to it.
No proof is checked, and no theorem covers the file.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common

HERE = Path(__file__).resolve().parent
EXPORTS = {"name_length", "sum_squares"}
SONAME = "libsums.so.1"
def wanted():
    squares = lambda n: sum(i * i for i in range(n)) % 2**64
    return (f"squares {squares(10)} {squares(100000)}\n"
            f"names 4 3 5 0\nwrong on threads: 0\n")


def symbols(kit, path, table):
    """The global symbols that `path` defines and needs, from `readelf`'s table."""
    defined, needed, inside = set(), set(), False
    for line in kit.inside("readelf", "-W", "-s", path).splitlines():
        if line.startswith("Symbol table"):
            inside = f"'{table}'" in line
        words = line.split()
        if inside and len(words) >= 8 and words[4] == "GLOBAL":
            (needed if words[6] == "UND" else defined).add(words[7].split("@")[0])
    return defined, needed


def rules(kit, path):
    """No segment is both writable and executable, and no relocation writes into code."""
    for line in kit.inside("readelf", "-W", "-l", path).splitlines():
        words = line.split()
        if words and words[0] == "LOAD" and {"W", "E"} <= set("".join(words[6:-1])):
            common.fail(f"a segment of {path.name} is writable and executable: {line.strip()}")
    if "TEXTREL" in kit.inside("readelf", "-W", "-d", path):
        common.fail(f"{path.name} has text relocations")


def make(kit, level, folder):
    """The shared library, in a new folder."""
    out, step, objects = kit.objects(HERE / "sums.rt", level, "sums", folder=folder)
    for name in ("main.c", "loads.c"):
        (out / name).write_bytes((HERE / name).read_bytes())
    kit.send()
    kit.c_compile(["-shared", f"-Wl,-soname,{SONAME}", "-Wl,-z,nodelete", "imports.o",
                   "-o", "image.so"], out, out / "image.so")
    step("link", "--unproved", "--crate-name", "sums", "--output", SONAME, "--image", "image.so",
         *objects)
    kit.send()
    return out


def main():
    kit = common.Kit(__doc__, cross=True)
    for level in common.LEVELS:
        out, again = make(kit, level, f"{level}-first"), make(kit, level, f"{level}-second")
        for name in ("imports.o", SONAME):
            kit.inside("cmp", out / name, again / name)

        # The shared library: soname, no entry, exactly the two exports.
        head = kit.inside("readelf", "-W", "-h", out / SONAME)
        dynamic = kit.inside("readelf", "-W", "-d", out / SONAME)
        entry = next(line.split()[-1] for line in head.splitlines() if "Entry point" in line)
        if "DYN (Shared object file)" not in head or f"[{SONAME}]" not in dynamic or int(entry, 16):
            common.fail(f"{SONAME} isn't a shared object with that soname and no entry point")
        defined, _ = symbols(kit, out / SONAME, ".dynsym")
        if defined != EXPORTS:
            common.fail(f"{SONAME} exports {sorted(defined)}")
        rules(kit, out / SONAME)

        # A program linked against the shared library, and one that loads it.
        kit.c_compile(["-O2", "-pthread", "main.c", SONAME, "-Wl,-rpath,$ORIGIN", "-o", "against"],
                      out, out / "against")
        kit.c_compile(["-O2", "loads.c", "-ldl", "-o", "loads"], out, out / "loads")
        runs = (("./against",), wanted()), (
            ("./loads", f"./{SONAME}"),
            f"loaded {sum(i * i for i in range(100000))} 5\nNAMES exported: no\n")
        for command, expected in runs:
            code, got, err = kit.command(list(command), cwd=out, env={}, timeout=60)
            bad = common.differences(expected, got)
            if code or bad:
                common.fail(f"{level} {command[0]} ended with {code}: {bad}\n{err[:500]}")

        # Control: without the Rattle link the library doesn't work.
        for command in (("./loads", "./image.so"),):
            code, got, _ = kit.command(list(command), cwd=out, env={}, timeout=60)
            if code == 0 or "squares" in got or "loaded" in got:
                common.fail(f"{level}: {' '.join(command)} worked without the Rattle link")
            print(f"{level} control: {' '.join(command)} ended with {code}")
        print(f"{level}: the shared library is the same twice, both programs ran")
    print("PASS")


if __name__ == "__main__":
    main()
