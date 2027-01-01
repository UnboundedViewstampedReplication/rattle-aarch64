#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Join a pinned public list of service labels to this tree's MIR and ABI tables."""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
RATTLE = HERE.parents[2] / "rattle"
RUNTIME = RATTLE / "compiler/backend/aarch64/runtime"
# SHA-256 of label, AArch64 call number and ABI mask in peer order, TAB-separated, LF.
PEER_ABI = "76cf1c8d302d17d2ff2df2c4c879154d4d2f290266c9fd61293bfa8002968470"
SPECIAL = {3: ("openat", "convert x2"), 5: ("pipe2", "convert x1"),
           7: ("fcntl_getfl", "convert successful result")}
VECTORS = "readv writev preadv pwritev preadv2 pwritev2 recvmsg sendmsg".split()
SOCKETS = "socket socketpair listen shutdown bind connect accept4 recvfrom sendto getsockname getpeername setsockopt getsockopt".split()
CONTROL = "pipe2 ppoll eventfd2 clock_gettime nanosleep clock_nanosleep getrandom getpid ioctl fcntl".split()


def group(name):
    if name in VECTORS:
        return "OW11"
    if name in SOCKETS:
        return "OW12"
    return "OW13" if name in CONTROL else "OW10"


def indexed(pattern, source):
    rows = {}
    for i, line in enumerate(source.splitlines(), 1):
        m = re.search(pattern, line)
        if m:
            name, *rest = m.groups()
            if name in rows:
                raise ValueError(f"duplicate {name}")
            rows[name] = (i, *rest)
    return rows


def inventory():
    names = (HERE / "peer-names.txt").read_text().splitlines()
    if len(set(names)) != 93 or len(names) != 93:
        raise ValueError("need exactly 93 distinct labels")
    spec = (RUNTIME / "specs/Calls.antt").read_bytes()
    regenerated = subprocess.check_output([sys.executable, "-IB", "tests/rows.py"], cwd=RUNTIME)
    if regenerated != spec:
        raise ValueError("runtime and checked-in AnTT rows disagree")
    routes = indexed(r'\("(\w+)", (\d+), (\d+), (\d+)\)', spec.decode())
    mir = indexed(r'\("(\w+)", Sysno\.(\w+), (\w+)\)',
                  (RATTLE / "logic/linux/calls/src/Calls.antt").read_text())
    normalized = []
    result = []
    for name in names:
        line, number, bits, form = routes[name]
        mir_line, syscall, policy = mir[name]
        f = int(form)
        if f > 1 and SPECIAL[f][0] != name:
            raise ValueError(f"unrecognized flag conversion on {name}")
        # The peer uses bit 6 for an answer with open flags. Our form 7 identifies it.
        mask = int(bits) | (64 if f == 7 else 0)
        normalized.append(f"{name}\t{number}\t{mask}\n")
        result.append((group(syscall), name, syscall, number, bits, form,
                       SPECIAL[f][1] if f > 1 else "vDSO or svc" if f else "svc",
                       mir_line, policy, line, "excluded" if f > 1 else "conditional"))
    digest = hashlib.sha256("".join(normalized).encode()).hexdigest()
    if digest != PEER_ABI:
        raise ValueError(f"public ABI comparison failed, got {digest}")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--header", action="store_true", help="generate the C probe's service list")
    parser.add_argument("--receipts", nargs=2, type=Path, help="the 4 KiB and 64 KiB runs")
    args = parser.parse_args()
    rows = inventory()
    if args.header:
        for _, name, call, nr, mask, *_ in rows:
            print(f"SERVICE({name}, {call}, {nr}, {mask})")
        return
    counts = {}
    binary = None
    for page, file in zip((4096, 65536), args.receipts or ()):
        data = file.read_text()
        current = {}
        for name, ok, err in re.findall(r"^case (\w+) ok=(\d+) error=(\d+)$", data, re.M):
            if name in current or not int(ok) or (not int(err) and name != "getpid"):
                raise ValueError(f"{file}: duplicate service or missing result on {name}")
            current[name] = (int(ok), int(err))
        total = sum(ok + err for ok, err in current.values())
        sha = re.search(r"^([0-9a-f]{64})  \./check$", data, re.M)
        if (set(current) != {r[1] for r in rows} or
                f"PASS services=93 requests={total} pages={page}" not in data.splitlines() or
                not sha or (page == 65536 and "OW_GUEST_EXIT=0" not in data.splitlines())):
            raise ValueError(f"{file}: incomplete probe run")
        if counts and (counts != current or binary != sha.group(1)):
            raise ValueError("the two kernels saw different builds or per-service outcomes")
        counts, binary = current, sha.group(1)
    print("group\tservice\tLinux\tnr\tu32_mask\tform\tABI\tMIR_line\tMIR_policy\truntime_line\ttheorem\ttest_ok\ttest_errno")
    for row in rows:
        print(*row, *counts.get(row[1], ("-", "-")), sep="\t")


if __name__ == "__main__":
    main()
