#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run guest.rs, compare each byte with values worked out here, and count its writes.

  python3 -B macos/printing/check.py PROGRAM... > report.json

The programs are trusted builds of guest.rs for this machine, which is a Mac or Linux. insert.c on a
Mac and trace.c on Linux record the writes. They need a C compiler, or --recorder with a built one.
"""
import argparse
from decimal import Context, Decimal, ROUND_HALF_UP
import errno
import functools
import hashlib
import json
import os
from pathlib import Path
import platform
import resource
import signal
import struct
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
MAC = platform.system() == "Darwin"
WAIT = 600             # seconds for one run on a busy machine
LINE, BLOCK = 1024, 8192  # the buffers of standard output and of a BufWriter
LONGEST = 400          # no single number in a row has more characters
ROWS = {"print": 10_000, "locked": 10_000, "joined": 10_000, "buffered": 10_000, "small": 10_000,
        "whole": 10_000, "file": 10_000, "unbuffered": 1_000}
FILES = ("file", "unbuffered", "limited")
FEW = 40               # rows of the runs whose writes are all cut short
SHORT, INTERRUPT = 7, 3
LIMIT = 30_000         # bytes that a file may have in one run
RECORDS = 1 << 20

HEADER, RECORD = struct.Struct("<3Q"), struct.Struct("<iiQq")


# ---- The right bytes

M64 = (1 << 64) - 1
DOUBLES = [0.0, -0.0, 1.0, 0.1, -2.5, 0.125, 1e15, 1e16, 123456789012345680.0, 1e21, 1e-7,
           sys.float_info.max, sys.float_info.min, 5e-324, float("inf"), float("nan")]
FIRST = [(0, 0), (M64, M64), (0x8080_8000_8000_0000, 0), (0x7fff_ffff_7fff_7f7f, M64)]


@functools.cache
def random(place):
    z = (place + 1) * 0x9e37_79b9_7f4a_7c15 & M64
    z = (z ^ z >> 30) * 0xbf58_476d_1ce4_e5b9 & M64
    z = (z ^ z >> 27) * 0x94d0_49bb_1331_11eb & M64
    return z ^ z >> 31


def unsigned(n, bits):
    return n & (1 << bits) - 1


def signed(n, bits):
    n = unsigned(n, bits)
    return n - (1 << bits) if n >> bits - 1 else n


def special(x):
    if x != x:
        return "NaN"
    return {float("inf"): "inf", float("-inf"): "-inf"}.get(x)


def as_single(x):
    try:
        return struct.unpack("<f", struct.pack("<f", float(x)))[0]
    except OverflowError:
        return float("inf")


def digits(x, single=False):
    """The sign, the fewest digits that give this number back, and the exponent of the first.

    Of two that are equally near, Rust takes the one further from zero, and Python the even one."""
    if x == 0:
        return "-" if str(x) == "-0.0" else "", "0", 0
    read = as_single if single else float
    for places in range(1, 18):
        shown = Context(prec=places, rounding=ROUND_HALF_UP).create_decimal(Decimal(abs(x)))
        if read(shown) == abs(x):
            break
    _, number, power = shown.as_tuple()
    return "-" if x < 0 else "", "".join(map(str, number)).rstrip("0"), power + len(number) - 1


def scientific(x, single=False):
    if special(x):
        return special(x)
    sign, number, power = digits(x, single)
    return f"{sign}{number[0]}{'.' if number[1:] else ''}{number[1:]}e{power}"


def plain(x):
    if special(x):
        return special(x)
    sign, number, power = digits(x)
    if power < 0:
        return f"{sign}0.{'0' * (-power - 1)}{number}"
    whole = number[:power + 1].ljust(power + 1, "0")
    return sign + whole + ("." + number[power + 1:] if number[power + 1:] else "")


def debug(x):
    if special(x):
        return special(x)
    if x and not 1e-5 <= abs(x) < 1e16:
        return scientific(x)
    return plain(x) + ("" if "." in plain(x) else ".0")


@functools.cache
def row(index):
    bits, more = FIRST[index] if index < len(FIRST) else (random(2 * index), random(2 * index + 1))
    wide = bits << 64 | more
    single, = struct.unpack("<f", struct.pack("<I", unsigned(bits, 32)))
    double, = struct.unpack("<d", struct.pack("<Q", more))
    ratio = DOUBLES[index] if index < len(DOUBLES) else (signed(more, 64) >> 20) / 1024
    fixed = lambda places: special(ratio) or f"{ratio:.{places}f}"
    return (" ".join(map(str, (index, *(kind(bits, size) for size in (8, 16, 32, 64) for kind in (unsigned, signed)),
                               wide, signed(wide, 128))))
            + f" {bits:x} 0x{unsigned(more, 32):08X} {unsigned(more, 16):o} {unsigned(more, 16):016b}"
            + f" [{signed(bits, 16):>8}] [{unsigned(bits, 8):<6}] [{signed(more, 16):^9}] {signed(more, 32):+}"
            + f" {scientific(single, True)} {scientific(double)} {plain(ratio)} {debug(ratio)}"
            + f" {fixed(3)} [{fixed(2):>12}]\n").encode()


# ---- Running a program

def compiled(folder):
    """The library that a Mac program loads first, or the program that runs a Linux one."""
    output = Path(folder) / ("insert.dylib" if MAC else "trace")
    command = (["xcrun", "clang", "-arch", "arm64", "-dynamiclib", "insert.c"] if MAC else ["cc", "trace.c"])
    subprocess.run([*command, "-O1", "-Wall", "-Werror", "-o", output], cwd=HERE, check=True)
    return output


class Recorder:
    def __init__(self, library, folder):
        self.library, self.folder = library, Path(folder)

    def start(self, command, short=0, interrupt=0, **options):
        """The process, and a function that gives what was recorded after its end."""
        path = self.folder / "records"
        path.unlink(missing_ok=True)
        with path.open("wb") as f:
            f.truncate(HEADER.size + RECORDS * RECORD.size)
        environment = dict(os.environ)
        if MAC:
            environment.update(DYLD_INSERT_LIBRARIES=str(self.library), RAT_RECORD=str(path))
            environment.update({"RAT_SHORT": str(short)} if short else {})
            environment.update({"RAT_INTERRUPT": str(interrupt)} if interrupt else {})
        else:
            command = [self.library, path, str(short), str(interrupt), *command]
        child = subprocess.Popen([str(it) for it in command], env=environment, **options)
        return child, lambda: self.read(path)

    @staticmethod
    def read(path):
        with path.open("rb") as f:
            writes, calls, probe = HEADER.unpack(f.read(HEADER.size))
            data = f.read(writes * RECORD.size)
        if MAC and probe != 1000:
            raise ValueError(f"the kernel counted {probe} of 1000 known system calls")
        return [dict(zip(("fd", "error", "asked", "taken"), it)) for it in RECORD.iter_unpack(data)], calls


def need(condition, message):
    if not condition:
        raise ValueError(message)


def differ(found, right):
    at = next((i for i, pair in enumerate(zip(found, right)) if pair[0] != pair[1]), min(len(found), len(right)))
    return (f"{len(found)} bytes instead of {len(right)}, and from byte {at} on "
            f"{found[at:at + 40]!r} instead of {right[at:at + 40]!r}")


class Check:
    def __init__(self, program, recorder, folder):
        self.program, self.recorder, self.folder = program, recorder, Path(folder)

    def rows(self, count):
        return [row(index) for index in range(count)]

    def right(self, way, count):
        if way == "joined":
            return b"".join(b"%d " % random(index) for index in range(count))
        return b"".join(self.rows(count))

    def run(self, way, count, short=0, interrupt=0):
        """Run one way to its end. Gives the writes that carried its bytes, and all system calls."""
        file = self.folder / "file"
        child, recorded = self.recorder.start([self.program, way, count, file], short, interrupt,
                                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                              stderr=subprocess.PIPE)
        output, problem = finish(child)
        need(child.returncode == 0 and not problem, f"ended with status {child.returncode} and {problem[:300]!r}")
        writes, calls = recorded()
        if way in FILES:
            need(not output, f"printed {output[:40]!r}")
            output = file.read_bytes()
            file.unlink()
        else:
            need(all(it["fd"] == 1 for it in writes), "wrote somewhere else")
        right = self.right(way, count)
        need(output == right, differ(output, right))
        need(sum(it["taken"] for it in writes if it["taken"] > 0) == len(right), "bytes came without a recorded write")
        need(calls >= len(writes) - (interrupt and sum(it["taken"] < 0 for it in writes)),
             f"{calls} system calls with {len(writes)} writes")
        return writes, calls

    # Each scenario gives what it saw, for the report.

    def counts(self):
        """What reaches the system at once. Nothing is cut short here."""
        found = {}
        for way, count in ROWS.items():
            try:
                writes, calls = self.run(way, count)
                sizes = [it["taken"] for it in writes]
                need(all(it["taken"] == it["asked"] for it in writes), "the system took only part of a write")
                self.sizes(way, count, sizes)
            except ValueError as error:
                raise ValueError(f"{way}: {error}") from None
            found[way] = {"rows": count, "bytes": sum(sizes), "writes": len(sizes), "system_calls": calls}
        return found

    def sizes(self, way, count, sizes):
        total = sum(sizes)
        if way in ("print", "locked"):
            ends, at = set(), 0
            for size in sizes:
                at += size
                ends.add(at)
            at, extra = 0, 0
            for line in self.rows(count):
                at += len(line)
                need(at in ends, f"the line that ends at byte {at} came with a later one")
                extra += len(line) // (LINE - LONGEST) if len(line) > LINE else 0
            need(len(sizes) <= count + extra, f"{len(sizes)} writes for {count} lines")
        elif way == "joined":
            need(all(LINE - 21 < size <= LINE for size in sizes[:-1]), f"writes of {sorted(set(sizes))} bytes")
        elif way == "file":
            need(all(BLOCK - LONGEST < size <= BLOCK for size in sizes[:-1]), f"writes of {sorted(set(sizes))} bytes")
        elif way == "buffered":
            # Standard output keeps the start of a line, so a full buffer may take two writes.
            need(max(sizes) <= BLOCK and len(sizes) <= 2 * (total // (BLOCK - LONGEST) + 1),
                 f"{len(sizes)} writes of up to {max(sizes)} bytes")
        elif way == "whole":
            need(len(sizes) == 1, f"{len(sizes)} writes for one")

    def steps(self):
        """What has arrived each time the program stops. This needs no recorder."""
        lines = b"".join(b"%d\n" % it for it in range(100000000, 100000819))
        digits = b"".join(b"%d" % it for it in range(1000000000, 1000000102))
        right = [b"", b"12 34\n", b"5\n6\n", b"7", b"", b"8\n", b"", digits + b"1234", b"1\n", b"",
                 lines + b"3\n", b"4\n", b"", b"0.5\n", b"", b"1234\n123456789\n", b"12\n"]
        child = subprocess.Popen([self.program, "steps", "0"], bufsize=0, stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        with child:
            try:
                os.set_blocking(child.stdout.fileno(), False)
                for step, expected in enumerate(right, 1):
                    said = b""
                    while not said.endswith(b"@\n"):
                        said += (piece := child.stderr.read(1))
                        need(piece, f"step {step}: ended after {said!r}")
                    arrived = child.stdout.read(1 << 16) or b""
                    need(arrived == expected, f"step {step}: {differ(arrived, expected)}")
                    need(said == (b"9@\n" if step == 5 else b"@\n"), f"step {step}: said {said!r}")
                    child.stdin.write(b"\n")
                need(child.wait(WAIT) == 0, f"ended with status {child.returncode}")
                last = child.stdout.read(1 << 16)
                need(last == b"99", f"printed {last!r} at its end")
            finally:
                child.kill()
        done = subprocess.run([self.program, "leaving", "0"], stdin=subprocess.DEVNULL, capture_output=True, timeout=WAIT)
        need((done.returncode, done.stdout, done.stderr) == (3, b"42", b""), f"process::exit gave {done}")
        return len(right)

    def short(self):
        """No write takes more than a few bytes, and every third one is interrupted."""
        found = {}
        for way in ROWS:
            try:
                writes, _ = self.run(way, FEW, SHORT, INTERRUPT)
            except ValueError as error:
                raise ValueError(f"{way}: {error}") from None
            for number, it in enumerate(writes, 1):
                right = (-1, errno.EINTR) if number % INTERRUPT == 0 else (min(it["asked"], SHORT), 0)
                need((it["taken"], it["error"]) == right, f"{way}: write {number} was recorded as {it}")
            found[way] = {"writes": len(writes), "interrupted": len(writes) // INTERRUPT,
                          "part": sum(0 < it["taken"] < it["asked"] for it in writes)}
        return found

    def insisting(self):
        """A pipe that doesn't wait, with a slow reader, takes parts of writes and refuses others."""
        count = 2_000
        inside, outside = os.pipe()
        os.set_blocking(outside, False)
        child, recorded = self.recorder.start([self.program, "insisting", count], stdin=subprocess.DEVNULL,
                                              stdout=outside, stderr=subprocess.PIPE)
        os.close(outside)
        output = bytearray()
        with open(inside, "rb", buffering=0) as f:
            while piece := f.read(5_000):
                output += piece
                time.sleep(0.001)
        _, problem = finish(child)
        need(child.returncode == 0 and not problem, f"ended with status {child.returncode} and {problem[:300]!r}")
        right = self.right("print", count)
        need(output == right, differ(bytes(output), right))
        writes, _ = recorded()
        part = sum(0 < it["taken"] < it["asked"] for it in writes)
        refused = sum(it["error"] == errno.EAGAIN for it in writes)
        need(part and refused, f"the pipe took {part} writes in part and refused {refused}, so this shows nothing")
        return {"writes": len(writes), "part": part, "refused": refused}

    def limited(self):
        """The system stops the file at its limit, within a write."""
        def prepare():
            resource.setrlimit(resource.RLIMIT_FSIZE, (LIMIT, LIMIT))
            signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
        file = self.folder / "file"
        # The recorder's own file is larger, but it is only mapped.
        child, recorded = self.recorder.start([self.program, "limited", 1_000, file], stdin=subprocess.DEVNULL,
                                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, preexec_fn=prepare)
        _, said = finish(child)
        accepted = pending = 0  # the rows that went into the buffer before the write that failed
        for line in self.rows(1_000):
            if pending + len(line) > BLOCK:
                if accepted > LIMIT:
                    break
                pending = 0
            accepted, pending = accepted + len(line), pending + len(line)
        right = f"FileTooLarge Some({errno.EFBIG}) {accepted - LIMIT}\n".encode()
        need((child.returncode, said) == (0, right), f"ended with status {child.returncode} and {said!r}, not {right!r}")
        found = file.read_bytes()
        file.unlink()
        right = self.right("file", 1_000)[:LIMIT]
        need(found == right, differ(found, right))
        writes = [it for it in recorded()[0] if it["fd"] != 2]
        part, refused = writes[-2:]
        need(0 < part["taken"] < part["asked"] and refused["error"] == errno.EFBIG
             and refused["asked"] == part["asked"] - part["taken"], f"the last writes were {writes[-2:]}")
        return {"writes": len(writes), "part": 1, "refused": 1}

    def closed(self):
        """The reader goes away. A program that looks at the error reports it, and a print ends the program."""
        found = {}
        for way in ("failing", "print"):
            child, recorded = self.recorder.start([self.program, way, 10_000], stdin=subprocess.DEVNULL,
                                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            begin = child.stdout.read(10_000)
            child.stdout.close()
            said = child.stderr.read()
            child.stderr.close()
            child.wait(WAIT)
            right = self.right("print", 100)[:10_000]
            need(begin == right, f"{way}: {differ(begin, right)}")
            if way == "failing":
                need(child.returncode == 0 and said.startswith(f"BrokenPipe Some({errno.EPIPE}) ".encode()),
                     f"{way}: ended with status {child.returncode} and {said!r}")
            else:
                need(child.returncode not in (0, -signal.SIGPIPE)
                     and b"failed printing to stdout: Broken pipe" in said,  # Rattle leaves out "(os error 32)"
                     f"{way}: ended with status {child.returncode} and {said!r}")
            refused = [it for it in recorded()[0] if it["error"] == errno.EPIPE]
            need(refused, f"{way}: no write was refused")
            found[way] = child.returncode
        return found


SCENARIOS = ("counts", "steps", "short", "insisting", "limited", "closed")


def finish(child):
    try:
        return child.communicate(timeout=WAIT)
    except subprocess.TimeoutExpired:
        child.kill()
        child.communicate()
        raise ValueError(f"no end after {WAIT} seconds") from None


def check(program, recorder, folder, scenarios=SCENARIOS):
    found = {}
    for name in scenarios:
        try:
            found[name] = getattr(Check(program, recorder, folder), name)()
        except ValueError as error:
            raise ValueError(f"{name}: {error}") from None
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("programs", type=Path, nargs="+", help="trusted builds of guest.rs for this machine")
    parser.add_argument("--recorder", type=Path, help="built insert.c on a Mac, or trace.c on Linux")
    args = parser.parse_args()
    report = {"system": platform.system(), "machine": platform.machine(),
              "release": platform.mac_ver()[0] or platform.release(), "programs": {}}
    failed = False
    with tempfile.TemporaryDirectory() as folder:
        recorder = Recorder(args.recorder.resolve(strict=True) if args.recorder else compiled(folder), folder)
        for program in args.programs:
            program = program.resolve(strict=True)
            entry = {"sha256": hashlib.sha256(program.read_bytes()).hexdigest()}
            try:
                entry.update(check(program, recorder, folder))
                print(f"{program.name}: passed", file=sys.stderr, flush=True)
            except (ValueError, OSError, subprocess.SubprocessError) as error:
                failed, entry["failed"] = True, str(error)
                print(f"{program.name}: {error}", file=sys.stderr, flush=True)
            report["programs"][program.name] = entry
    print(json.dumps(report, indent=1))
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
