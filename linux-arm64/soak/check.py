#!/usr/bin/env python3
"""Builds soak.rt on AArch64 Linux, runs it, and samples its memory and descriptors. See README.md."""

import argparse
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIBRARIES = ["core", "os", "access", "heap", "global", "alloc", "std"]


def status(pid):
    """Resident memory in KiB now and at its peak, threads, and open descriptors."""
    try:
        fields = dict(line.split(":", 1) for line in Path(f"/proc/{pid}/status").read_text().splitlines())
        return (int(fields["VmRSS"].split()[0]), int(fields["VmHWM"].split()[0]),
                int(fields["Threads"]), len(os.listdir(f"/proc/{pid}/fd")))
    except (OSError, KeyError):
        return None


def soak(program, work, seconds, spoil, log):
    folder = Path(tempfile.mkdtemp(dir=work))
    with open(folder / "out.txt", "w+") as out:
        process = subprocess.Popen([str(program), str(seconds), str(spoil)], cwd=folder, stdout=out,
                                   stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        peak = descriptors = threads = 0
        samples = []
        start = reported = time.monotonic()
        while process.poll() is None:
            now = status(process.pid)
            if now:
                rss, high, running, open_files = now
                peak, threads, descriptors = max(peak, high), max(threads, running), max(descriptors, open_files)
                samples.append((time.monotonic() - start, rss, open_files))
            if log and time.monotonic() - reported >= 300 and now:
                reported = time.monotonic()
                log(f"at {reported - start:.0f} s: resident {now[0]} KiB, {now[3]} descriptors")
            if time.monotonic() - start > seconds + 300:
                process.kill()
                log and log("killed: still running 300 s after its time")
            time.sleep(1)
        out.seek(0)
        lines = out.read().strip().splitlines()
    return process.returncode, lines, peak, threads, descriptors, samples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rattle", required=True, type=Path)
    parser.add_argument("--library", type=Path, help="folder of the library's .rti files "
                        "(default: built/ beside the compiler)")
    parser.add_argument("--seconds", type=int, default=3600)
    args = parser.parse_args()
    if platform.machine() != "aarch64" or platform.system() != "Linux":
        sys.exit("this check needs AArch64 Linux")
    rattle = args.rattle.resolve()
    library = (args.library or rattle.parent / "built").resolve()
    work = Path(tempfile.mkdtemp(prefix="soak-"))
    command = [str(rattle), "build", "--unproved", "--crate-name", "soak", "--output", str(work / "soak"),
               "--library-crates", ",".join(LIBRARIES)]
    for crate in LIBRARIES:
        flat = library / f"{crate}.rti"
        command.append(f"{crate}={flat if flat.exists() else library / crate / (crate + '.rti')}")
    command.append(f"soak={HERE / 'soak.rt'},core,std")
    built = subprocess.run(command, capture_output=True, text=True, timeout=900)
    if built.returncode != 0:
        sys.exit(f"the build failed:\n{built.stdout[-3000:]}{built.stderr[-3000:]}")

    say = lambda line: print(line, flush=True)
    code, lines, _, _, _, _ = soak(work / "soak", work, 60, 5, None)
    caught = code == 1 and "first failure: round 5," in "\n".join(lines) and "socket" in lines[-1]
    say(f"control: the server spoils round 5's answers: {'refused' if caught else 'NOT CAUGHT'}; {lines[-1:]}")

    code, lines, peak, threads, descriptors, samples = soak(work / "soak", work, args.seconds, 0, say)
    for line in lines[-4:]:
        say(line)

    def middle(low, high):
        part = sorted(s[1] for s in samples if low * args.seconds <= s[0] < high * args.seconds)
        return part[len(part) // 2] if part else 0

    say(f"exit {code} after {samples[-1][0]:.0f} s; peak resident {peak} KiB; median resident {middle(0.1, 0.2)} KiB "
        f"in the second tenth and {middle(0.9, 1)} KiB in the last; at most {descriptors} descriptors "
        f"and {threads} threads")
    say(f"kernel {os.uname().release}, {os.sysconf('SC_PAGE_SIZE')}-byte pages, "
        f"{len(os.sched_getaffinity(0))} processors")
    failed = not caught or code != 0 or not lines or not lines[-1].startswith("done:")
    say("FAIL" if failed else "PASS")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
