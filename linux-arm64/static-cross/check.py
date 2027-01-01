"""Cross-build two programs on a Mac, check the files, and run them in an ARM64 Linux container."""
import argparse, struct, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from build import LEVELS, build  # noqa: E402

PROGRAMS = {
    "hello": "hello from a static program\n",
    "threads": "squares [0, 1, 4, 9, 16, 25, 36, 49]\ntotal 8000\n",
}
PT_LOAD, PT_INTERP, PT_GNU_STACK = 1, 3, 0x6474E551


def fail(message):
    print("FAIL:", message)
    sys.exit(1)


def shape(data):
    """Why the file is not a static ARM64 PIE with separate rights, or None."""
    if data[:6] != b"\x7fELF\x02\x01":
        return "not a 64-bit little-endian ELF file"
    kind, machine = struct.unpack_from("<HH", data, 16)
    if (kind, machine) != (3, 183):
        return f"type {kind} and machine {machine}, not a position-independent AArch64 executable"
    phoff, = struct.unpack_from("<Q", data, 32)
    size, count = struct.unpack_from("<HH", data, 54)
    heads = [struct.unpack_from("<II", data, phoff + i * size) for i in range(count)]
    if any(kind == PT_INTERP for kind, _ in heads):
        return "it asks for an interpreter"
    loads = [flags for kind, flags in heads if kind == PT_LOAD]
    if sorted(loads) != [4, 5, 6]:
        return f"loaded segments have rights {loads}, not one each of R, R+X and R+W"
    if [flags for kind, flags in heads if kind == PT_GNU_STACK] != [6]:
        return "the stack is not marked read and write alone"
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kit", type=Path, required=True)
    parser.add_argument("--container", required=True, help="a running ARM64 Linux container")
    args = parser.parse_args()

    def inside(*words, data=None):
        done = subprocess.run(["docker", "exec", "-i", args.container, *words], input=data,
                              capture_output=True, timeout=120)
        if done.returncode:
            fail(f"{words[0]} in the container ended with {done.returncode}: {done.stderr.decode()[:500]}")
        return done.stdout.decode()

    remote = inside("mktemp", "-d").strip()
    print(f"kernel {inside('uname', '-r').strip()}, {inside('getconf', 'PAGESIZE').strip()}-byte pages")
    with tempfile.TemporaryDirectory() as work:
        for level in LEVELS:
            for name, wanted in PROGRAMS.items():
                program = Path(work) / f"{name}-{level}"
                try:
                    build(args.kit, HERE / f"{name}.rt", program, level)
                except ValueError as error:
                    fail(f"{name}, {level}: {error}")
                data = program.read_bytes()
                wrong = shape(data)
                if wrong:
                    fail(f"{name}, {level}: {wrong}")
                there = f"{remote}/{program.name}"
                inside("sh", "-c", f"cat > {there} && chmod +x {there}", data=data)
                got = inside(there)
                if got != wanted:
                    fail(f"{name}, {level}: printed {got!r}")
                print(f"{name}, {level}: static ARM64 PIE, separate rights, ran in Linux as expected")

        # Negative control: the same file with a writable code segment.
        planted = bytearray(data)
        phoff, = struct.unpack_from("<Q", planted, 32)
        size, count = struct.unpack_from("<HH", planted, 54)
        for i in range(count):
            at = phoff + i * size
            if struct.unpack_from("<II", planted, at) == (PT_LOAD, 5):
                struct.pack_into("<I", planted, at + 4, 7)
        wrong = shape(bytes(planted))
        if not wrong or "rights" not in wrong:
            fail(f"the control was not refused for its reason: {wrong}")
        print("control refused:", wrong)
    print(f"left in the container: {remote}")
    print("PASS")


if __name__ == "__main__":
    main()
