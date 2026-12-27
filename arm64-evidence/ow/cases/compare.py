#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Linux byte, status and panic oracle for batches.rt using deterministic inputs."""
import argparse
import hashlib
import os
from pathlib import Path
import platform
import random
import resource
import signal
import subprocess

SEED = 20261227
PANIC = b"too many choices\n"


def compare(exe):
    calls = hashlib.sha256()
    def check(mode, args, data, expected, status=0, env=None, closed=False):
        result = subprocess.run([exe, mode, *args], input=data, capture_output=True,
                                env=env or {}, timeout=10,
                                preexec_fn=(lambda: os.close(1)) if closed else None)
        if result.returncode != status or result.stdout != expected:
            raise RuntimeError(f"{mode} n={len(args)} bytes={len(data)} exit={result.returncode} "
                               f"expected={status}, out={result.stdout[:48]} want={expected[:48]}, "
                               f"stderr={result.stderr[:120]}")
        if status == -signal.SIGILL:
            if not result.stderr.endswith(PANIC):
                raise RuntimeError(f"panic message missing: {result.stderr[:240]}")
        elif result.stderr:
            raise RuntimeError(f"unexpected stderr: {result.stderr[:240]}")
        for value in (mode, *args, *(env or {}).values(), data,
                      result.stdout, str(status).encode(), result.stderr):
            calls.update(len(value).to_bytes(8, 'little') + value)

    rng = random.Random(SEED)
    lengths = [0, 1, 2, 255, 256, 4095, 4096, 4097, 65535, 65536, 200000]
    lengths += [rng.randrange(16385) for _ in range(900 - len(lengths))]
    for n in lengths:
        data = rng.randbytes(n)
        # Stable partition by residue modulo four, with the last input first.
        buckets = [bytearray() for _ in range(4)]
        for x in reversed(data):
            buckets[x % 4].append(x)
        check(b'list', [], data, b''.join(buckets))
    print(f"PASS vectors inputs={len(lengths)} total_bytes={sum(lengths)} max={max(lengths)}")

    tests = [([], None), ([], b''), ([b''], b''), ([b'a', b'', b'b'], None),
             ([b'a b', b'\n'], b' '), ([b'\xff\xfe'], b'\x80'), ([b'='], b'a=b'),
             ([str(i).encode() for i in range(2000)], b'many'),
             ([b'x' * 100000], b'long'), ([b'env'], b'v' * 100000),
             ([bytes(range(1, 256))], bytes(range(255, 0, -1)))]
    for args, value in tests:
        values = args if value is None else [*args, value]
        check(b'echo', args, b'', b''.join(v + b'\x00' for v in values),
              env={} if value is None else {b'OW_VALUE': value})
    check(b'echo', [b'no fd'], b'', b'', status=1, closed=True)
    print(f"PASS arguments cases={len(tests) + 1} including closed output")
    for count in (0, 2, 3, 2000):
        check(b'pick', [b'item'] * count, b'', b'', -signal.SIGILL if count > 2 else 0)
    print("PASS pick cases=4 normal=2 panic=2 message=2 signal=SIGILL")
    print(f"observations_sha256={calls.hexdigest()}")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe', type=Path)
    path = parser.parse_args().exe.resolve(strict=True)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    print(f"kernel={platform.release()} arch={platform.machine()} "
          f"page_size={os.sysconf('SC_PAGE_SIZE')} seed={SEED}")
    print(f"binary_sha256={hashlib.sha256(path.read_bytes()).hexdigest()}")
    compare(path)
