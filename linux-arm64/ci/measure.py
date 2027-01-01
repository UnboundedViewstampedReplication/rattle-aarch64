#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""measure.py OUT.json COMMAND...

Runs COMMAND and writes its wall time, peak memory, peak disk use and the machine to OUT.json, and the same
as one line to stdout. Linux. Exits with COMMAND's status.

Memory is the largest sum of the resident sets of COMMAND's processes, sampled twice a second: shared pages
count once for each process. Disk is the largest growth of the used space of the file system of the current
directory, so whatever else writes there counts too.
"""
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time


def resident(root):
    """The resident bytes of `root` and every process below it."""
    parent, size = {}, {}
    for folder in Path("/proc").glob("[0-9]*"):
        try:
            text = (folder / "status").read_text()
        except OSError:
            continue
        fields = dict(line.split(":\t", 1) for line in text.splitlines() if ":\t" in line)
        pid = int(folder.name)
        parent[pid] = int(fields["PPid"])
        size[pid] = int(fields.get("VmRSS", "0 kB").split()[0]) * 1024
    total = 0
    for pid in size:
        above = pid
        while above in parent and above != root:
            above = parent[above]
        if above == root:
            total += size[pid]
    return total


def used():
    disk = os.statvfs(".")
    return (disk.f_blocks - disk.f_bfree) * disk.f_frsize


def main():
    out, command = Path(sys.argv[1]), sys.argv[2:]
    before, start = used(), time.monotonic()
    process = subprocess.Popen(command)
    memory = disk = 0
    while True:
        memory, disk = max(memory, resident(process.pid)), max(disk, used() - before)
        try:
            process.wait(0.5)
            break
        except subprocess.TimeoutExpired:
            pass
    record = dict(command=command, exit=process.returncode, seconds=round(time.monotonic() - start, 1),
                  peak_memory_bytes=memory, peak_disk_bytes=max(disk, used() - before),
                  machine=dict(kernel=platform.release(), arch=platform.machine(), cpus=os.cpu_count(),
                               memory_bytes=os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"),
                               page_bytes=os.sysconf("SC_PAGE_SIZE"), host=platform.node()))
    out.write_text(json.dumps(record, indent=1) + "\n")
    print(f"measured: {record['seconds']} s, peak memory {memory >> 20} MiB, peak disk {record['peak_disk_bytes'] >> 20} MiB, "
          f"exit {process.returncode}", flush=True)
    return process.returncode if process.returncode >= 0 else 128 - process.returncode


if __name__ == "__main__":
    sys.exit(main())
