# SPDX-License-Identifier: Apache-2.0
"""What the checks share: the kit, building a program, running tools, reading a Mach-O file."""

import os
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager, suppress
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import unproved  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


class Failed(Exception):
    pass


def need(condition, message):
    if not condition:
        raise Failed(message)


def run(*command, **options):
    """Run a command that has to succeed and return its standard output."""
    done = subprocess.run([str(c) for c in command], capture_output=True, text=True,
                          timeout=options.pop("timeout", 600), **options)
    need(done.returncode == 0, f"{command[0]} exited {done.returncode}: {done.stderr[-2000:]}")
    return done.stdout


def kit(given=None):
    """The installed Mac compiler: --kit, RATTLE_KIT, or the one `rattle-mac` on PATH belongs to."""
    given = given or os.environ.get("RATTLE_KIT")
    if not given:
        found = shutil.which("rattle-mac")
        need(found, "no kit: pass --kit PREFIX or set RATTLE_KIT")
        given = Path(found).resolve().parents[1]
    prefix = Path(given)
    need((prefix / "bin/rattle-mac").is_file(), f"{prefix} has no bin/rattle-mac")
    return prefix


def build(prefix, source, output, *flags):
    if "--prove" not in flags:
        flags = (*flags, *unproved.words(prefix))
    run(prefix / "bin/rattle-mac", source, *flags, "-o", output)
    return Path(output)


def end_children(parent):
    """Kill every process below `parent`, so none is left writing."""
    found = subprocess.run(["pgrep", "-P", str(parent)], capture_output=True, text=True).stdout
    for child in map(int, found.split()):
        with suppress(ProcessLookupError):
            os.kill(child, signal.SIGSTOP)
            end_children(child)
            os.kill(child, signal.SIGKILL)


def terminate(number, _frame):
    end_children(os.getpid())
    sys.exit(128 + number)


@contextmanager
def scratch():
    """A temporary folder, removed also when the check fails or gets SIGTERM. A proof puts gigabytes here."""
    main = threading.current_thread() is threading.main_thread()
    before = signal.signal(signal.SIGTERM, terminate) if main else None
    try:
        with tempfile.TemporaryDirectory(prefix="rattle-observe-") as folder:
            yield Path(folder)
    finally:
        if before is not None:
            signal.signal(signal.SIGTERM, before)


def host():
    version = run("sw_vers", "-productVersion").strip()
    build_number = run("sw_vers", "-buildVersion").strip()
    chip = run("sysctl", "-n", "machdep.cpu.brand_string").strip()
    return f"macOS {version} ({build_number}), {chip}"


def sections(path):
    """(segment, section, address, file offset, size, flags) of a thin 64-bit Mach-O file."""
    data = Path(path).read_bytes()
    need(data[:4] == b"\xcf\xfa\xed\xfe", f"{path}: not a thin 64-bit Mach-O file")
    found, at = [], 32
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        command, size = struct.unpack_from("<II", data, at)
        if command == 0x19:  # LC_SEGMENT_64
            initial = struct.unpack_from("<I", data, at + 60)[0]
            for i in range(struct.unpack_from("<I", data, at + 64)[0]):
                entry = at + 72 + 80 * i
                name, segment = struct.unpack_from("<16s16s", data, entry)
                address, length, offset = struct.unpack_from("<QQI", data, entry + 32)
                flags = struct.unpack_from("<I", data, entry + 64)[0]
                found.append((segment.rstrip(b"\0").decode(), name.rstrip(b"\0").decode(),
                              address, offset, length, flags, initial))
        at += size
    return data, found


def imports(path):
    """The names the file takes from other libraries."""
    return sorted(set(run("nm", "-u", "-j", path).split()))


def executable_segments(data):
    """(name, file offset, size) of each segment of the file that is mapped executable."""
    found, at = [], 32
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        command, size = struct.unpack_from("<II", data, at)
        if command == 0x19 and struct.unpack_from("<I", data, at + 60)[0] & 4:
            name = struct.unpack_from("<16s", data, at + 8)[0].rstrip(b"\0").decode()
            offset, length = struct.unpack_from("<QQ", data, at + 40)
            found.append((name, offset, length))
        at += size
    return found

