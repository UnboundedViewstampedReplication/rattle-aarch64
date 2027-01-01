# SPDX-License-Identifier: Apache-2.0
"""The libSystem helpers that the runtime uses as if they ask the system for nothing."""

import ctypes
import struct

import common

RUNTIME = common.ROOT / "rattle/compiler/backend/aarch64/macos"
# The ways the runtime is compiled: a program, one that contains panics, and a library.
BUILDS = ((), ("-DRAT_CONTAIN",), ("-DRAT_LIBRARY", "-DRAT_CONTAIN"))

# Every name the runtime takes from libSystem is in one of these.
SILENT = """__error __memcpy_chk bzero memcmp memcpy memset pthread_setspecific
    stpcpy strcpy strlen strnlen""".split()
# They ask the system for something, or may: nothing is assumed about their silence.
ASKS = """accept bind calloc chdir clock_gettime close closedir connect dirfd dup2 dup3 faccessat
    fchdir fchmod fchmodat fcntl fdopendir flock fprintf free fstat fstatat fsync ftruncate futimens
    fwrite getcwd getentropy getpeername getpid getrlimit getsockname getsockopt ioctl kevent kqueue
    linkat listen lseek mach_vm_copy madvise malloc mkdirat mmap mprotect munmap nanosleep openat
    os_sync_wait_on_address os_sync_wait_on_address_with_timeout os_sync_wake_by_address_all
    os_sync_wake_by_address_any getpagesize pipe2 poll posix_spawn posix_spawnattr_destroy posix_spawnattr_init
    posix_spawnattr_setflags posix_spawnattr_setsigdefault posix_spawnattr_setsigmask pread preadv
    pselect pthread_attr_destroy pthread_attr_init pthread_attr_setdetachstate pthread_create
    pthread_key_create pthread_mutex_lock pthread_mutex_unlock pthread_sigmask pwrite pwritev read
    readdir readlinkat readv recvfrom recvmsg renameat renameatx_np rewinddir sched_yield sendmsg
    sendto setsockopt shutdown sigaction signal socket socketpair stat symlinkat sysconf
    sysctlbyname truncate umask unlinkat utimensat waitpid write writev""".split()
# They end the thread or the process.
ENDS = "_exit __stack_chk_fail abort exit pthread_exit".split()
# Data, or the loader's and the linker's own.
DATA = "__stack_chk_guard __stderrp _tlv_bootstrap _NSGetEnviron mach_task_self_".split()


def runtime_names(folder):
    names = set()
    for i, defines in enumerate(BUILDS):
        output = folder / f"shim{i}.o"
        common.run("xcrun", "clang", "-arch", "arm64", "-O1", *defines, "-c", RUNTIME / "shim.c",
                   "-o", output)
        # nm writes a C name with one more underscore. The runtime's own names are not libSystem's.
        names |= {n[1:] for n in common.imports(output)
                  if n.startswith("_") and not n.startswith(("_rat_", "section$"))}
    return names


def address(library, name):
    """Where the name resolves in this process, or None."""
    try:
        return ctypes.cast(getattr(library, name), ctypes.c_void_p).value
    except AttributeError:
        return None


def signed(value, bits):
    return value - (1 << bits) if value >> (bits - 1) else value


class Symbol(ctypes.Structure):
    _fields_ = [("file", ctypes.c_char_p), ("base", ctypes.c_void_p), ("name", ctypes.c_char_p),
                ("at", ctypes.c_void_p)]


def name_at(where):
    """The symbol that starts at this address, or None."""
    found = Symbol()
    ctypes.CDLL(None).dladdr(ctypes.c_void_p(where), ctypes.byref(found))
    return found.name.decode() if found.at == where else None


def stub_target(word, at):
    """Where a stub of the shared cache goes: adrp x17, add x17, ldr x16, braa x16."""
    page, add, load = word(at - 12), word(at - 8), word(at - 4)
    if (word(at), load, page & 0x9F00001F, add & 0xFFC003FF) != (
            0xD71F0A11, 0xF9400230, 0x90000011, 0x91000231):
        return None
    pages = signed((page >> 5 & 0x7FFFF) << 2 | page >> 29 & 3, 21)
    slot = ((at - 12) & ~0xFFF) + (pages << 12) + (add >> 10 & 0xFFF)
    return struct.unpack("<Q", ctypes.string_at(slot, 8))[0] & (1 << 47) - 1  # without its signature


def walk(entry, limit=20000):
    """Read every instruction reachable from `entry` in this process's own memory, following direct
    branches, calls and the stubs between libraries. A path ends at a trap and at libSystem's report
    of an overrun, which ends the process. Returns how many there are and what speaks against
    silence."""
    seen, work, faults = set(), [entry], []

    def word(at):
        return struct.unpack("<I", ctypes.string_at(at, 4))[0]

    while work:
        at = work.pop()
        if at in seen:
            continue
        if len(seen) >= limit:
            faults.append(("too long", at))
            break
        seen.add(at)
        w = word(at)
        onward = [at + 4]
        if w & 0xFF000000 == 0xD4000000:
            kind = w & 0xFFE0001F
            if kind != 0xD4200000:  # brk traps, and no path goes on from it
                faults.append(("request", at))
            onward = []
        elif w >> 16 == 0:  # udf
            onward = []
        elif w >> 26 in (0b000101, 0b100101):  # b, bl
            target = at + 4 * signed(w & 0x3FFFFFF, 26)
            if (name_at(target) or "").startswith("__chk_fail"):
                onward = []
            else:
                onward = [target] + (onward if w >> 31 else [])
        elif w & 0xFF000000 == 0x54000000 or w & 0x7E000000 == 0x34000000:  # b.cond, cbz, cbnz
            onward.append(at + 4 * signed(w >> 5 & 0x7FFFF, 19))
        elif w & 0x7E000000 == 0x36000000:  # tbz, tbnz
            onward.append(at + 4 * signed(w >> 5 & 0x3FFF, 14))
        elif w & 0xFFFFFC1F == 0xD65F0000 or w in (0xD65F0BFF, 0xD65F0FFF):  # ret
            onward = []
        elif w & 0xFE000000 == 0xD6000000:  # through a register
            target = stub_target(word, at)
            if target is None:  # where it goes is not in the code
                faults.append(("unaccounted branch", at))
            onward = [] if target is None else [target]
        work.extend(onward)
    return len(seen), faults


def aliases(found):
    at = {}
    for name, where in found.items():
        at.setdefault(where, []).append(name)
    return sorted(tuple(sorted(group)) for group in at.values() if len(group) > 1)


def look(library, name):
    """The address, the size of the region and the faults of one helper."""
    where = address(library, name)
    common.need(where is not None, f"{name} is not in this process")
    size, faults = walk(where)
    return where, size, [f"{what} at {at - where:+#x}" for what, at in faults]


PLANTED = r"""
.text
.globl _p_silent, _p_alias, _p_request, _p_through_call, _p_leaves
_p_silent:
_p_alias:
    add x0, x0, #1
    ret
_p_request:
    cbz x0, 1f
    mov x16, #20
    svc #0x80
1:  ret
_p_through_call:
    stp x29, x30, [sp, #-16]!
    bl _p_request
    ldp x29, x30, [sp], #16
    ret
_p_leaves:
    br x1
"""


def check(arguments):
    with common.scratch() as folder:
        names = runtime_names(folder)
        unclassed = sorted(names - set(SILENT) - set(ASKS) - set(ENDS) - set(DATA))
        common.need(not unclassed, f"the runtime takes names that are in no list: {unclassed}")
        silent = sorted(names & set(SILENT))
        print(f"{len(names)} names from libSystem in the runtime, {len(silent)} assumed silent")
        process = ctypes.CDLL(None)
        found, bad = {}, {}
        for name in silent:
            found[name], size, faults = look(process, name)
            print(f"  {name}: {size} instructions")
            for fault in faults:
                print(f"    {fault}")
            if faults:
                bad[name] = faults
        common.need(not aliases(found), f"one address under two names: {aliases(found)}")
        print(f"{len(silent) - len(bad)} of {len(silent)} read through with no request and no "
              f"unaccounted branch, no two at one address; {len(bad)} unresolved")

        # A real case: getpagesize fills a cache with sysctl, so it is not among the silent ones.
        faults = look(process, "getpagesize")[2]
        common.need(any(f.startswith("request") for f in faults), f"getpagesize passed: {faults}")
        print("control: getpagesize is refused, a path of it reaches a request")

        source, library = folder / "planted.s", folder / "planted.dylib"
        source.write_text(PLANTED)
        common.run("xcrun", "clang", "-arch", "arm64", "-dynamiclib", source, "-o", library)
        planted = ctypes.CDLL(str(library))
        common.need(not look(planted, "p_silent")[2], "the clean fixture was refused")
        for name, what in (("p_request", "request"), ("p_through_call", "request"),
                           ("p_leaves", "unaccounted branch")):
            faults = look(planted, name)[2]
            common.need(len(faults) == 1 and faults[0].startswith(what), f"{name}: {faults}")
            print(f"control: {name} is refused, {faults[0]}")
        shared = aliases({n: address(planted, n) for n in ("p_silent", "p_alias")})
        common.need(shared == [("p_alias", "p_silent")], f"the planted alias passed: {shared}")
        print("control: a planted second name of one helper is refused")
        common.need(not bad, f"not shown silent: {sorted(bad)}")
