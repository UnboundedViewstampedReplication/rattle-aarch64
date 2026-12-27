#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run guest.rs, and compare its answers and the files it leaves with values worked out here."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import statistics
import subprocess
import sys
import tempfile
import threading
import time

FOLDERS = "Ζωή/данные/データ 1"
NAMES = ["fișă nouă.txt", "Ελληνικά.txt", "한국어.txt", "עברית.txt", "A\u030angstro\u0308m.txt", "👩‍🔬🦀.txt",
         "ß.txt", "界" * 85]
MOVED = "переименован.txt"
FILE_BYTES, THREADS, ADDITIONS, KEYS, MIB, BLOCKS = 3_000_000, 8, 20_000, 100_000, 1 << 20, 200
PARTS = ["names", "file", "threads", "map", "memory", "sleep", "all"]
SLEEP = 50_000        # microseconds
WAIT = 600            # seconds for one run on a busy machine
SLACK = 60            # seconds for a sustained run to end after its time
SAMPLES = 60          # of the memory in use, at least a quarter of a second apart
HASH, M64 = 2_654_435_761, (1 << 64) - 1


def data(seed, length):
    return bytes([((at + seed) * HASH & 0xffffffff) >> 24 for at in range(length)])


def digest(data):
    found = 0xcbf29ce484222325
    for byte in data:
        found = (found ^ byte) * 0x100000001b3 & M64
    return found


def expected():
    """The lines of a run without its times, and the files it leaves."""
    big = data(0, FILE_BYTES)
    size = FILE_BYTES // THREADS
    parts = [big[n * size:(n + 1) * size] for n in range(THREADS)]
    names = [MOVED, *NAMES[1:]]
    entries = sum(digest(f"κλειδί {n}".encode()) * (n + 1) for n in range(KEYS)) & M64
    lines = [*(f"name {name}" for name in sorted(names)), f"file {FILE_BYTES} {digest(big):016x}",
             *(f"joined {n} {digest(part):016x}" for n, part in enumerate(parts)),
             f"total {ADDITIONS * sum(range(THREADS + 1))}",
             f"map {KEYS}", f"entries {entries:016x}", f"left {KEYS - len(range(0, KEYS, 3))}",
             f"memory {BLOCKS * MIB} {BLOCKS * MIB // 4096} {BLOCKS * MIB}"]
    files = {"файл.bin": big, **{f"часть {n}.bin": part for n, part in enumerate(parts)},
             **{f"{FOLDERS}/{name}": (NAMES[0] if name == MOVED else name).encode() for name in names}}
    return lines, {name.encode(): content for name, content in files.items()}


def contents(folder):
    """The files under a folder, opened again by this process. The names are bytes, as the system gives them."""
    root, found = os.fsencode(folder), {}
    for at, _, names in os.walk(root):
        for name in names:
            path = os.path.join(at, name)
            with open(path, "rb") as f:
                found[os.path.relpath(path, root)] = f.read()
    return found


def memory(pid):
    """The mebibytes that a process uses now, also those that the system compressed or swapped out."""
    if platform.system() == "Darwin":
        usage = (ctypes.c_uint64 * 128)()
        if ctypes.CDLL(None).proc_pid_rusage(pid, 2, usage):  # RUSAGE_INFO_V2
            return 0
        return usage[9] / MIB  # ri_phys_footprint
    try:
        status = Path(f"/proc/{pid}/status").read_text()
    except OSError:  # it has just ended
        return 0
    return sum(map(int, re.findall(r"^Vm(?:RSS|Swap):\s+(\d+) kB$", status, re.M))) / 1024


def run(command, seconds, every=None):
    """The output of a program, its seconds, those of processor time, its peak memory in MiB and samples of it."""
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        start = time.monotonic()
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=err)
        ended, late, samples = threading.Event(), threading.Event(), []

        def watch():
            while not ended.wait(every or 1):
                if time.monotonic() - start > seconds:
                    late.set()
                    child.kill()
                    return
                if every:
                    samples.append(memory(child.pid))
        watcher = threading.Thread(target=watch)
        watcher.start()
        try:
            _, status, used = os.wait4(child.pid, 0)
        finally:
            took = time.monotonic() - start
            ended.set()
            watcher.join()
        child.returncode = os.waitstatus_to_exitcode(status)
        out.seek(0)
        err.seek(0)
        output, problem = out.read(), err.read()
    busy = used.ru_utime + used.ru_stime
    if late.is_set():
        raise ValueError(f"no end after {seconds} seconds, with {busy:.1f} of processor time")
    if child.returncode or problem:
        raise ValueError(f"ended with status {child.returncode} and {problem[:500].decode(errors='replace')!r}")
    peak = used.ru_maxrss / (MIB if platform.system() == "Darwin" else 1024)
    return output.decode().splitlines(), took, busy, peak, [it for it in samples if it]


def split(lines, parts, took):
    """The answers and the times, which have to agree with each other and with this process's clock."""
    if not lines or lines.pop() != "done":
        raise ValueError("the output has no end")
    times = [it.split() for it in lines if it.startswith("time ")]
    if [it[1] for it in times] != parts:
        raise ValueError(f"times for {[it[1] for it in times]}")
    times = {name: int(value) for _, name, value in times}
    if sum(times[it] for it in parts[:-1]) > times["all"] or times["all"] > took * 1e6:
        raise ValueError(f"times that cannot be: {times} in {took:.6f} seconds")
    return [it for it in lines if not it.startswith("time ")], times


def once(program, folder, right):
    lines, files = right
    load = os.getloadavg()[0]
    output, took, busy, peak, _ = run([program, str(folder)], WAIT)
    answers, times = split(output, PARTS, took)
    if answers != lines:
        wrong = next((pair for pair in zip(answers, lines) if pair[0] != pair[1]), (len(answers), len(lines)))
        raise ValueError(f"answered {wrong[0]!r}, not {wrong[1]!r}")
    if times["sleep"] < SLEEP:
        raise ValueError(f"slept only {times['sleep']} microseconds")
    if peak < 2 * BLOCKS:
        raise ValueError(f"used only {peak:.0f} MiB of memory")
    found = contents(folder)
    if found != files:
        wrong = sorted(name.decode(errors="replace") for name in {*found, *files} if found.get(name) != files.get(name))
        raise ValueError(f"left other files or bytes: {wrong}")
    return {"load": [round(load, 1), round(os.getloadavg()[0], 1)], "seconds": round(took, 3),
            "processor_seconds": round(busy, 3),
            "milliseconds": {name: round(value / 1000, 1) for name, value in times.items()}, "peak_mib": round(peak)}


def grows(samples):
    """Whether the memory in use still rises after the first quarter of the time."""
    quarter = len(samples) // 4
    early, last = statistics.median(samples[quarter:2 * quarter]), statistics.median(samples[-quarter:])
    return last > 1.25 * early + 8


def sustained(program, folder, seconds):
    load = os.getloadavg()[0]
    output, took, busy, peak, samples = run([program, str(folder), str(seconds)], seconds + SLACK,
                                      max(0.25, seconds / SAMPLES))
    answers, times = split(output, ["all"], took)
    if times["all"] < seconds * 1_000_000:
        raise ValueError(f"stopped after {times['all']} microseconds")
    rounds = []
    for worker, line in enumerate(answers[:-1]):
        found = re.fullmatch(rf"rounds {worker} (\d+) (\d+)", line)
        if not found or not int(found[1]):
            raise ValueError(f"answered {line!r}")
        rounds.append(int(found[1]))
        right = sum((worker * 1_000_003 + n) * HASH % 2 ** 32 % 200_001 for n in range(rounds[-1]))
        if int(found[2]) != right:
            raise ValueError(f"worker {worker} says {found[2]} bytes, not {right}")
    if len(rounds) != THREADS:
        raise ValueError(f"{len(rounds)} workers instead of {THREADS}")
    found = re.fullmatch(r"descriptors (\d+) \1", answers[-1])
    if not found:
        raise ValueError(f"files stayed open: {answers[-1]!r}")
    if contents(folder):
        raise ValueError("left files")
    if len(samples) < 8:
        raise ValueError("too few samples of the memory in use")
    if grows(samples):
        raise ValueError(f"the memory in use grows: {[round(it) for it in samples]} MiB")
    return {"load": [round(load, 1), round(os.getloadavg()[0], 1)], "asked_seconds": seconds,
            "seconds": round(took, 3), "processor_seconds": round(busy, 3),
            "rounds": sum(rounds), "rounds_by_worker": rounds,
            "peak_mib": round(peak), "memory_mib": [round(it) for it in samples]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("programs", type=Path, nargs="+", help="trusted builds of guest.rs for this host")
    parser.add_argument("--runs", type=int, default=1, help="how often to run each program")
    parser.add_argument("--sustained", type=int, metavar="SECONDS",
                        help="repeat small rounds in one process for this long instead")
    parser.add_argument("--folder", type=Path, help="where to make the temporary files")
    args = parser.parse_args()
    if args.runs < 1 or args.sustained is not None and args.sustained < 10:
        parser.error("use at least one run, and at least 10 seconds")
    report = {"system": platform.system(), "machine": platform.machine(),
              "release": platform.mac_ver()[0] or platform.release(), "processors": os.cpu_count(),
              "sustained": args.sustained is not None, "programs": {}}
    right = None if args.sustained else expected()
    try:
        for program in args.programs:
            program = program.resolve(strict=True)
            runs = []
            for _ in range(args.runs):
                with tempfile.TemporaryDirectory(dir=args.folder) as folder:
                    runs.append(sustained(program, folder, args.sustained) if args.sustained
                                else once(program, folder, right))
            report["programs"][program.name] = {
                "sha256": hashlib.sha256(program.read_bytes()).hexdigest(), "runs": runs}
            print(f"{program.name}: {len(runs)} passed", file=sys.stderr, flush=True)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"workload: {program.name}: {error}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
