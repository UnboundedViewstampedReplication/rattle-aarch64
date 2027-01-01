# SPDX-License-Identifier: Apache-2.0
"""The names a built program takes from libSystem, resolved on this Mac: all present, all distinct."""

import re

import common

# The model of the gate, which says what a call of a name asks of the system.
MODEL = common.ROOT / "arm64-evidence/wc/src/SystemGate.antt"

# The calls that the Mac theorem of the thread model follows.
CALLS = common.ROOT / "rattle/compiler/backend/aarch64/proofs/refinement/macrun/specs/Trusted.antt"

# The libSystem names through which the shim or the gate asks macOS for each of them. A call that the
# model gets and this table lacks is refused. `report` is the runtime's `pwritev2` to descriptor 2.
SHIM = {"dup": ["fcntl"], "dup3": ["dup2", "dup3", "fcntl"], "fdatasync": ["fsync"], "report": ["writev"],
        **{f"fcntl_{command}": ["fcntl"] for command in ("dupfd", "dupfd_cloexec", "getfd", "setfd")},
        **{n: [n] for n in ("close", "dup2", "flock", "ftruncate", "lseek", "fchdir", "fchmod", "fsync",
                            "umask", "getpid", "getppid", "getuid", "geteuid", "getgid", "getegid",
                            "read", "write")}}

# Other names under which libSystem may have the same routine.
VARIANTS = ("_{}$NOCANCEL", "__{}", "__{}_nocancel")

# Resolves each name as dyld would and prints "name address", 0 for a name that is missing.
# "one=other" gives the first name the second one's address.
RESOLVE = r"""
#include <dlfcn.h>
#include <stdio.h>
#include <string.h>
int main(int argc, char **argv) {
    for (int i = 1; i < argc; i++) {
        char *other = strchr(argv[i], '=');
        const char *from = other ? other + 1 : argv[i];
        if (other)
            *other = 0;
        printf("%s %p\n", argv[i], dlsym(RTLD_DEFAULT, from + (from[0] == '_')));
    }
    return 0;
}
"""


def faults(resolver, names):
    """What is wrong with a list of guarded names: missing ones, and names that share an address."""
    at, missing = {}, []
    for line in common.run(resolver, *names).splitlines():
        name, address = line.rsplit(" ", 1)
        if address in ("0x0", "(nil)"):
            missing.append(name)
        else:
            at.setdefault(address, []).append(name)
    shared = sorted(tuple(sorted(group)) for group in at.values() if len(group) > 1)
    return missing, shared


def guarded(model=MODEL):
    """The symbols of the calls that the model of the gate names."""
    names = sorted({"_" + n for n in re.findall(r'\bname = "(\w+)"', model.read_text())})
    common.need(names, f"no name in {model}")
    return names


def calls(model=CALLS):
    """The calls that the thread model follows: its list, and those it knows by name."""
    text = model.read_text()
    listed = re.search(r"plain_calls = \[(.*?)\]", text, re.S)
    common.need(listed, f"no list of calls in {model}")
    return sorted(set(re.findall(r'\("(\w+)", \d+\)', listed[1])) | set(re.findall(r'same_name it\.name "(\w+)"', text)))


def targets(names):
    """The guarded symbols for the model's calls, and the calls that the table doesn't place."""
    unplaced = sorted(n for n in names if n not in SHIM)
    return sorted({"_" + t for n in names for t in SHIM.get(n, [])}), unplaced


def variants(resolver, guarded_names):
    """Each guarded name and each of its variants that exists here, and the guarded name it stands for."""
    wanted = {v.format(name[1:]): name for name in guarded_names for v in VARIANTS}
    present = dict(line.rsplit(" ", 1) for line in common.run(resolver, *wanted).splitlines())
    found = {v: name for v, name in wanted.items() if present[v] not in ("0x0", "(nil)")}
    return {**found, **{name: name for name in guarded_names}}


def conflicts(resolver, stands_for, extra=()):
    """Missing targets, and addresses that serve two different guarded names. Other names are ignored."""
    missing, shared = faults(resolver, [*stands_for, *extra])
    bad = [group for group in shared
           if len({stands_for.get(n.split("=")[0], n) for n in group}) > 1
           and any(n.split("=")[0] in stands_for for n in group)]
    return missing, bad


def check(arguments):
    prefix = common.kit(arguments.kit)
    with common.scratch() as folder:
        program = common.build(prefix, common.ROOT / "macos/hello.rt", folder / "hello")
        # dyld_stub_binder is the loader's own entry, not a C name, so dlsym cannot ask for it.
        names = [n for n in common.imports(program) if n != "dyld_stub_binder"]
        source = folder / "resolve.c"
        source.write_text(RESOLVE)
        resolver = folder / "resolve"
        common.run("xcrun", "clang", "-O1", "-Wall", source, "-o", resolver)

        missing, shared = faults(resolver, names)
        print("not resolved: dyld_stub_binder, which belongs to the loader")
        print(f"{len(names)} imported names, {len(missing)} missing, {len(shared)} shared addresses")
        common.need(not missing, f"missing: {missing}")
        common.need(not shared, f"one address under two names: {shared}")
        model = guarded()
        absent = sorted(set(model) - set(names))
        common.need(not absent, f"the model names a service that the program doesn't import: {absent}")
        print(f"named by the gate's model, imported and alone at their address: {', '.join(model)}")

        # Controls: libSystem gives memcpy and memmove one routine, and has no name like the second.
        missing, shared = faults(resolver, names + ["_memmove"])
        common.need(shared == [("_memcpy", "_memmove")], f"the alias was not refused: {shared}")
        print("control: adding _memmove is refused, it has the address of _memcpy")
        for name in model:
            missing, shared = faults(resolver, names + [f"_rattle_alias={name}"])
            common.need(shared == [(name, "_rattle_alias")], f"the alias was not refused: {shared}")
            print(f"control: a second name at the address of {name} is refused")
        missing, shared = faults(resolver, names + ["_rattle_no_such_service"])
        common.need(missing == ["_rattle_no_such_service"], f"the absent name passed: {missing}")
        print("control: a name that nothing exports is reported missing")

        # The calls of the thread model.
        followed = calls()
        symbols, unplaced = targets(followed)
        common.need(not unplaced, f"the model follows calls with no place in the table: {unplaced}")
        absent = sorted(set(symbols) - set(names))
        common.need(not absent, f"the program doesn't import: {absent}")
        stands_for = variants(resolver, symbols)
        missing, shared = conflicts(resolver, stands_for)
        common.need(not missing, f"missing: {missing}")
        common.need(not shared, f"one address serves two guarded names: {shared}")
        _, shared = faults(resolver, list(stands_for))
        print(f"{common.run('sysctl', '-n', 'machdep.cpu.brand_string').strip()}: the thread model follows "
              f"{len(followed)} calls through {len(symbols)} names of libSystem: {', '.join(symbols)}")
        print(f"{len(stands_for) - len(symbols)} other names of them exist, {len(shared)} groups at one "
              "address within one call's names, none across calls")
        _, shared = conflicts(resolver, stands_for, ["_fsync$NOCANCEL=_close"])
        common.need(shared, "an alias onto another guarded name passed")
        print("control: a variant of fsync at the address of close is refused")
        missing, _ = conflicts(resolver, {**stands_for, "_rattle_no_such_call": "_rattle_no_such_call"})
        common.need(missing == ["_rattle_no_such_call"], f"the absent target passed: {missing}")
        print("control: a guarded name that nothing exports is reported missing")
        _, unplaced = targets(followed + ["rattle_new_call"])
        common.need(unplaced == ["rattle_new_call"], "a new call of the model passed")
        print("control: a call that the model gets and the table lacks is refused")
