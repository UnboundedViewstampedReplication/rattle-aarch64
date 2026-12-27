# SPDX-License-Identifier: Apache-2.0
"""The names a built program takes from libSystem, resolved on this Mac: all present, all distinct."""

import common

# Resolves each name as dyld would and prints "name address", 0 for a name that is missing.
RESOLVE = r"""
#include <dlfcn.h>
#include <stdio.h>
int main(int argc, char **argv) {
    for (int i = 1; i < argc; i++)
        printf("%s %p\n", argv[i], dlsym(RTLD_DEFAULT, argv[i] + (argv[i][0] == '_')));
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

        # Controls: libSystem gives memcpy and memmove one routine, and has no name like the second.
        missing, shared = faults(resolver, names + ["_memmove"])
        common.need(shared == [("_memcpy", "_memmove")], f"the alias was not refused: {shared}")
        print("control: adding _memmove is refused, it has the address of _memcpy")
        missing, shared = faults(resolver, names + ["_rattle_no_such_service"])
        common.need(missing == ["_rattle_no_such_service"], f"the absent name passed: {missing}")
        print("control: a name that nothing exports is reported missing")
