# SPDX-License-Identifier: Apache-2.0
"""A program that runs out of stack dies by SIGTRAP at the `brk #0` of the runtime's `_overflow`."""

import resource
import signal
import struct
import subprocess

import common

LIBRARIES = ("core", "os", "access", "heap", "global", "alloc", "std")
BRK = 0xD4200000
STACK_BYTES = 1 << 20

DEEP = """#[unconfined]
fn down(n: u64) -> u64 {
    let mut kept = [n; 64];
    if n == 0 {
        return 0;
    }
    kept[(n % 64) as usize] = down(n.wrapping_sub(1));
    kept[0].wrapping_add(kept[63])
}

#[unconfined]
fn main() -> u8 {
    println!("{}", down(DEPTH));
    0
}
"""

# A division by zero is another `brk #0`, which the check must not take for the overflow.
DIVIDE = """#[unconfined]
fn main() -> u8 {
    let mut zero = 1u64;
    while zero > 0 {
        zero -= 1;
    }
    println!("{}", 100u64 / zero);
    0
}
"""

# Loaded into the child: says where the trap was, then lets it happen again with no handler.
REPORT = r"""
#include <mach-o/dyld.h>
#include <mach-o/loader.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/ucontext.h>
#include <unistd.h>
static void trapped(int number, siginfo_t *info, void *context) {
    char line[64];
    uint64_t pc = ((ucontext_t *)context)->uc_mcontext->__ss.__pc;
    uint32_t image = 0;
    while (_dyld_get_image_header(image)->filetype != MH_EXECUTE)
        image++;
    int n = snprintf(line, sizeof line, "trap %#llx\n", pc - _dyld_get_image_vmaddr_slide(image));
    write(2, line, n);
    signal(number, SIG_DFL);
}
__attribute__((constructor)) static void watch(void) {
    static char stack[1 << 16];
    stack_t alternate = {.ss_sp = stack, .ss_size = sizeof stack};
    struct sigaction action = {.sa_sigaction = trapped, .sa_flags = SA_SIGINFO | SA_ONSTACK};
    sigaltstack(&alternate, 0);
    sigaction(SIGTRAP, &action, 0);
}
"""


def symbol(elf, wanted):
    """The offset of a function from the start of the executable segment of a linked ELF file."""
    data = elf.read_bytes()
    table, headers = struct.unpack_from("<QQ", data, 32)
    size, count = struct.unpack_from("<HH", data, 54)
    loads = [struct.unpack_from("<IIQQ", data, table + size * i) for i in range(count)]
    start = next(address for kind, flags, _, address in loads if kind == 1 and flags & 1)
    size, count = struct.unpack_from("<HH", data, 58)
    sections = [struct.unpack_from("<IIQQQQII", data, headers + size * i) for i in range(count)]
    for _, kind, _, _, offset, length, link, _ in sections:
        if kind != 2:
            continue
        names = sections[link][4]
        for at in range(offset, offset + length, 24):
            name, _, _, _, value, _ = struct.unpack_from("<IBBHQQ", data, at)
            if data[names + name:data.index(b"\0", names + name)] == wanted.encode():
                return value - start
    raise common.Failed(f"{elf.name} has no symbol {wanted}")


def program(prefix, folder, name, text):
    """Build one source file twice over: the Mac program, and the linked image with its symbols."""
    work = folder / name
    work.mkdir()
    (work / "main.rt").write_text(text)
    built = common.build(prefix, work / "main.rt", work / name)
    compiler, lib = prefix / "bin/rattle-bootstrap", prefix / "lib"
    shared = ["--library-crates", ",".join(LIBRARIES), "--crate-name", "app"]
    interfaces = [word for crate in ("core", "std") for word in
                  ("--interface", lib / f"{crate}.interface",
                   "--codegen-interface", lib / f"{crate}.codegen-interface")]
    common.run(compiler, "object", *shared, "--output", "app.object", "--baseline",
               *interfaces, "main.rt", cwd=work)
    common.run(compiler, "link", *shared, "--output", "app.elf", "--unproved",
               *(lib / f"{crate}.object" for crate in LIBRARIES), "app.object", cwd=work)
    return built, work / "app.elf"


def run_bounded(built, library):
    def limit():
        resource.setrlimit(resource.RLIMIT_STACK, (STACK_BYTES, STACK_BYTES))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    done = subprocess.run([built], capture_output=True, text=True, timeout=60, preexec_fn=limit,
                          env={"DYLD_INSERT_LIBRARIES": str(library)})
    traps = [int(line.split()[1], 16) for line in done.stderr.splitlines()
             if line.startswith("trap ")]
    return done.returncode, traps


def at_overflow(built, elf, code, traps):
    """Whether the one trap of a run was at the `brk #0` that the linker names `_overflow`."""
    data, sections = common.sections(built)
    address, offset, length = next((a, o, n) for segment, name, a, o, n, *_ in sections
                                   if (segment, name) == ("__RTEXT", "__text"))
    overflow = symbol(elf, "_overflow")
    common.need(struct.unpack_from("<I", data, offset + overflow)[0] == BRK,
                f"_overflow of {built.name} is not brk #0")
    others = sum(struct.unpack_from("<I", data, offset + at)[0] == BRK
                 for at in range(0, length, 4) if at != overflow)
    return code == -signal.SIGTRAP and traps == [address + overflow], others


def check(arguments):
    prefix = common.kit(arguments.kit)
    with common.scratch() as folder:
        source = folder / "report.c"
        source.write_text(REPORT)
        library = folder / "report.dylib"
        common.run("xcrun", "clang", "-dynamiclib", "-O1", "-Wall", source, "-o", library)

        built, elf = program(prefix, folder, "deep", DEEP.replace("DEPTH", "100000000"))
        code, traps = run_bounded(built, library)
        found, others = at_overflow(built, elf, code, traps)
        common.need(found, f"status {code}, traps at {[hex(t) for t in traps]}")
        print(f"a stack of {STACK_BYTES} bytes runs out: SIGTRAP at {traps[0]:#x}, "
              f"which is _overflow, not one of the {others} other brk #0")

        built, _ = program(prefix, folder, "shallow", DEEP.replace("DEPTH", "100"))
        code, traps = run_bounded(built, library)
        common.need(code == 0 and not traps, f"the healthy run ended with {code}, {traps}")
        print("control: the same program 100 calls deep ends with status 0 and no trap")

        built, elf = program(prefix, folder, "divide", DIVIDE)
        code, traps = run_bounded(built, library)
        found, _ = at_overflow(built, elf, code, traps)
        common.need(code == -signal.SIGTRAP and len(traps) == 1,
                    f"the division ended with {code}, {traps}")
        common.need(not found, "a division by zero passed for a stack overflow")
        print(f"control: a division by zero also raises SIGTRAP, at {traps[0]:#x}, and is refused")
