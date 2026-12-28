# SPDX-License-Identifier: Apache-2.0
"""Empty reads and receives take nothing that Linux would keep, on sockets and files."""

import os
import shutil
import subprocess
from pathlib import Path

import common

HERE = common.ROOT / "macos/observe"
RUNTIME = common.ROOT / "rattle/compiler/backend/aarch64/macos"

# The answer of the empty call, and for a socket or a file what is read next.
QUEUED = {"udp_recv": "second"}  # a receive takes its datagram, however small the buffer is
EXPECTED = {}
for call in ("recv", "peek", "read", "shared_read", "readv_none", "readv_empty"):
    name = f"udp_{call}"
    EXPECTED[f"{name}_queued"] = ("0", QUEUED.get(name, "first"))
    EXPECTED[f"{name}_idle"] = ("0", "second")
for call in ("read", "peek", "readv"):
    EXPECTED[f"tcp_{call}_queued"] = ("0", "firstsecond")
    EXPECTED[f"tcp_{call}_idle"] = ("0", "second")
EXPECTED.update({
    "owned_file": ("0", None), "shared_file": ("0", None),
    "owned_file_vectored": ("0", "contents"), "directory": ("IsADirectory", None),
    # Linux's EBADF, for which the library names no kind.
    "write_only": ("Uncategorized", None), "write_only_shared": ("Uncategorized", None),
})


def program(prefix, runtime, folder, source="empty.rt"):
    """The program linked by a driver that carries the Mac runtime of the folder `runtime`."""
    (folder / "bin").mkdir(parents=True)
    shutil.copy2(prefix / "bin/rattle-bootstrap", folder / "bin")
    os.symlink(prefix / "lib", folder / "lib")
    common.run("sh", common.ROOT / "macos/native/build.sh", folder,
               env={**os.environ, "RATTLE_RUNTIME": str(runtime)})
    built = folder / Path(source).stem
    common.run(folder / "bin/rattle-native", HERE / source, "-o", built)
    return built


def results(built, folder):
    folder.mkdir()
    done = subprocess.run([built], cwd=folder, capture_output=True, text=True, timeout=60)
    common.need(done.returncode == 0, f"the program ended with {done.returncode}: {done.stderr}")
    found, last = {}, None
    for line in done.stdout.splitlines():
        if line.startswith("  then "):
            found[last] = (found[last][0], line[len("  then "):])
        else:
            last, answer = line.split()
            found[last] = (answer, None)
    return found


def wrong(found):
    return [f"{name}: {found.get(name)}, not {expected}"
            for name, expected in EXPECTED.items() if found.get(name) != expected]


def check(arguments):
    prefix = common.kit(arguments.kit)
    with common.scratch() as folder:
        found = results(program(prefix, RUNTIME, folder / "kit"), folder / "run")
        for name, (answer, after) in found.items():
            print(f"{name}: {answer}" + (f", then {after}" if after else ""))
        faults = wrong(found)
        common.need(not faults, "; ".join(faults))
        print(f"{len(EXPECTED)} empty calls as expected")

        planted = folder / "runtime"
        shutil.copytree(RUNTIME, planted)
        for header, test in (("io.h", "rat_is_socket(fd)"),
                             ("signals.h", "!getsockopt(fd, SOL_SOCKET, SO_TYPE, &type, &size)")):
            text = (planted / header).read_text()
            changed = text.replace(f"&& {test}) return 0;", "&& 0) return 0;")
            common.need(changed != text, f"nothing to plant in {header}")
            (planted / header).write_text(changed)
        faults = wrong(results(program(prefix, planted, folder / "planted"), folder / "again"))
        names = sorted(fault.split(":")[0] for fault in faults)
        common.need(names == ["udp_read_queued", "udp_readv_empty_queued",
                              "udp_shared_read_queued"],
                    f"the planted runtime was not refused as expected: {faults}")
        print("control: without the socket case, Darwin takes the waiting datagram in "
              + ", ".join(names))
