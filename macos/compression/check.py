#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check native zlib programs built by Rattle against a pinned zlib and pinned streams."""
import argparse
import ctypes
import hashlib
import io
import json
from pathlib import Path
import platform
import re
import struct
import subprocess
import sys
import tarfile
import tempfile
import zlib

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import macho

# The line for zlib in rattle/examples/zlib/benchmark/sources.txt.
VERSION = "1.4"
URL = f"https://github.com/madler/zlib/releases/download/v{VERSION}/zlib-{VERSION}.tar.gz"
SHA256 = "02dd159783677a749c04adbdd02b55b8a2bcc7e054f51b76b549199a916ad584"
UNITS = "adler32 crc32 deflate inffast inflate inftrees trees zutil"

LEVELS = range(11)       # of compress
ZLIB_LEVELS = range(10)  # of zlib
STRATEGIES = range(5)
DONE, INVALID = 0, 2     # examples/zlib/cli/src/lib.rt
REFUSED = b"\xff" * 4    # examples/zlib/reference/src/main.rt
FINISH, STREAM_END = 4, 1


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Numbers:
    """The same numbers on every host and Python version."""
    def __init__(self, seed):
        self.state = seed

    def below(self, n):
        self.state = (self.state * 6364136223846793005 + 1442695040888963407) % 2**64
        return (self.state >> 32) * n >> 32

    def choice(self, items):
        return items[self.below(len(items))]

    def noise(self, size):
        return bytes(self.below(256) for _ in range(size))


def inputs(archive):
    """Name each input. The last four are real files from the pinned archive."""
    numbers = Numbers(1)
    before, fibonacci = b"a", b"ab"
    while len(fibonacci) < 1 << 18:
        before, fibonacci = fibonacci, fibonacci + before
    window = numbers.noise(32768)
    rows = (struct.pack("<IHHd", i, i % 7, numbers.below(50), i / 8) for i in range(20000))
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        member = {name: tar.extractfile(f"zlib-{VERSION}/{name}").read()
                  for name in ("deflate.c", "ChangeLog", "zlib.3.pdf")}
    return {
        "empty": b"",
        "one-byte": b"a",
        "hello": b"hello world" * 1000,
        "zeros": bytes(1 << 20),
        "noise": numbers.noise(300000),
        "stored-edge": numbers.noise(65536),
        "far-matches": window + window + b"x" + window,
        "fibonacci": fibonacci,
        "records": b"".join(rows),
        "c-source": member["deflate.c"],
        "english": member["ChangeLog"],
        "pdf": member["zlib.3.pdf"],
        "tar": zlib.decompress(archive, 31),
    }


class Stream(ctypes.Structure):
    """z_stream in zlib.h."""
    _fields_ = [("next_in", ctypes.c_void_p), ("avail_in", ctypes.c_uint), ("total_in", ctypes.c_ulong),
                ("next_out", ctypes.c_void_p), ("avail_out", ctypes.c_uint), ("total_out", ctypes.c_ulong),
                ("msg", ctypes.c_char_p), ("state", ctypes.c_void_p), ("zalloc", ctypes.c_void_p),
                ("zfree", ctypes.c_void_p), ("opaque", ctypes.c_void_p), ("data_type", ctypes.c_int),
                ("adler", ctypes.c_ulong), ("reserved", ctypes.c_ulong)]


class Zlib:
    """The pinned release, built from source. Python's own zlib is another build or version."""
    def __init__(self, archive, work):
        if digest(archive) != SHA256:
            raise ValueError(f"expected {URL} with SHA-256 {SHA256}")
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
            for member in tar:
                path = Path(member.name)
                if member.isfile() and len(path.parts) == 2 and path.suffix in (".c", ".h"):
                    (work / path.name).write_bytes(tar.extractfile(member).read())
        library = work / "libpinned.so"
        subprocess.run(["cc", "-O2", "-fPIC", "-shared", "-o", library,
                        *(work / f"{unit}.c" for unit in UNITS.split())], check=True, timeout=300)
        self.lib = ctypes.CDLL(str(library))
        self.lib.zlibVersion.restype = ctypes.c_char_p
        if self.lib.zlibVersion() != VERSION.encode():
            raise ValueError("the wrong zlib was loaded")
        self.target = ctypes.create_string_buffer(1 << 22)

    def code(self, kind, data, room, *options):
        if room > len(self.target):
            self.target = ctypes.create_string_buffer(room)
        source = ctypes.create_string_buffer(data, len(data) + 1)
        stream = Stream(next_in=ctypes.addressof(source), avail_in=len(data),
                        next_out=ctypes.addressof(self.target), avail_out=room)
        size = ctypes.c_int(ctypes.sizeof(stream))
        if getattr(self.lib, kind + "Init2_")(ctypes.byref(stream), *options, VERSION.encode(), size):
            raise ValueError(f"{kind}Init2 failed")
        status = getattr(self.lib, kind)(ctypes.byref(stream), FINISH)
        getattr(self.lib, kind + "End")(ctypes.byref(stream))
        return status, ctypes.string_at(self.target, stream.total_out), stream.total_in

    def compress(self, data, level, bits=15, strategy=0):
        status, out, _ = self.code("deflate", data, len(data) + len(data) // 8 + 1024, level, 8, bits, 8, strategy)
        if status != STREAM_END:
            raise ValueError("the pinned zlib failed to compress")
        return out

    def prefix(self, stream, room, bits=15):
        """The output and the count of bytes read, or None if the input doesn't start with a stream."""
        status, out, used = self.code("inflate", stream, room, bits)
        return (out, used) if status == STREAM_END else None

    def decompress(self, stream, room):
        """The output if the input is exactly one stream, which is what the Rattle programs accept."""
        found = self.prefix(stream, room)
        return found[0] if found and found[1] == len(stream) else None


def system_decompress(stream):
    decoder = zlib.decompressobj()
    try:
        out = decoder.decompress(stream) + decoder.flush()
    except zlib.error:
        return None
    return out if decoder.eof and not decoder.unused_data else None


def damaged(pinned, data, numbers):
    """A small stream with up to three flipped bits. Its checksum fits, so the damage itself decides."""
    start = numbers.below(len(data))
    piece = data[start:start + numbers.choice((0, 1, 5, 40, 300, 2000))]
    raw = bytearray(pinned.compress(piece, numbers.below(10), -15, numbers.choice(STRATEGIES)))
    for _ in range(numbers.below(4)):
        raw[numbers.below(min(len(raw), numbers.choice((3, 20, 80, 2000))))] ^= 1 << numbers.below(8)
    found = pinned.prefix(bytes(raw), 1 << 22, -15)
    out, used = found if found else (piece, len(raw))
    return b"\x78\x9c" + bytes(raw[:used]) + struct.pack(">I", zlib.adler32(out))


def broken(stream):
    """Name each corrupt form of a valid stream."""
    yield "wrong checksum", stream[:-1] + bytes([stream[-1] ^ 1])
    yield "missing last byte", stream[:-1]
    yield "extra byte", stream + b"x"
    yield "wrong method", b"\x77\x09" + stream[2:]
    yield "large window", b"\x88\x1c" + stream[2:]
    yield "wrong header check", b"\x78\x9d" + stream[2:]
    yield "preset dictionary", b"\x78\x20" + stream[2:]


class Check:
    def __init__(self, programs, pinned):
        self.programs = programs
        self.pinned = pinned
        self.counts = {}

    def count(self, name, n=1):
        self.counts[name] = self.counts.get(name, 0) + n

    def run(self, program, data, *words):
        done = subprocess.run([self.programs[program], *map(str, words)], input=data,
                              capture_output=True, check=False, timeout=3600)
        if done.stderr:
            raise ValueError(f"{program} wrote to stderr: {done.stderr[:500]!r}")
        return done.returncode, done.stdout

    def expect(self, what, found, wanted):
        if found != wanted:
            raise ValueError(f"{what}: disagreement")

    def refused(self, what, stream):
        self.expect(what, self.run("decompress", stream), (INVALID, b""))

    def forward(self, data, name, level):
        """Compress natively, twice, and decode with three other decoders."""
        what = f"{name} at level {level}"
        status, stream = self.run("compress", data, level)
        self.expect(what, status, DONE)
        self.expect(what + ", second run", self.run("compress", data, level), (DONE, stream))
        self.expect(what + ", pinned zlib", self.pinned.decompress(stream, len(data) + 1), data)
        self.expect(what + ", Python's zlib", system_decompress(stream), data)
        self.expect(what + ", native decoder", self.run("decompress", stream), (DONE, data))
        if level in ZLIB_LEVELS:
            self.expect(what + ", header", stream[:2], self.pinned.compress(b"x", level)[:2])
        for kind, bad in broken(stream):
            self.expect(f"{what}, {kind}, pinned zlib", self.pinned.decompress(bad, len(data) + 1), None)
            self.refused(f"{what}, {kind}", bad)
            self.count("corrupt forms refused")
        self.count("native streams")
        return stream

    def backward(self, data, name):
        """Decode the pinned zlib's streams natively, and refuse them with a wrong checksum."""
        options = [(level, 15, 0) for level in ZLIB_LEVELS]
        options += [(6, 15, strategy) for strategy in STRATEGIES[1:]]
        options += [(6, bits, 0) for bits in range(9, 15)]
        for option in options:
            stream = self.pinned.compress(data, *option)
            what = f"pinned zlib's {name} at level, window and strategy {option}"
            self.expect(what, self.run("decompress", stream), (DONE, data))
            self.refused(what + " with a wrong checksum", stream[:-1] + bytes([stream[-1] ^ 1]))
            self.count("pinned zlib streams decoded")

    def agree(self, what, stream, answer):
        """Accept a stream exactly when the pinned zlib does, with the same output."""
        self.expect(what, self.run("decompress", stream), (INVALID, b"") if answer is None else (DONE, answer))
        self.count("altered streams accepted by both" if answer is not None else "altered streams refused by both")

    def short(self):
        """Every prefix and every single flipped bit of a short stream. The bits that pad the last byte are free."""
        stream = self.pinned.compress(b"hello hello hello, world", 6)
        for end in range(len(stream)):
            self.refused(f"prefix of {end} bytes", stream[:end])
            self.count("prefixes refused")
        for bit in range(8 * len(stream)):
            bad = bytearray(stream)
            bad[bit // 8] ^= 1 << bit % 8
            self.agree(f"flipped bit {bit}", bytes(bad), self.pinned.decompress(bytes(bad), 1 << 20))

    def damage(self, data, cases, batch):
        """Agree with the pinned zlib on damaged streams, accepted ones included."""
        numbers = Numbers(2)
        streams = [damaged(self.pinned, data, numbers) for _ in range(max(cases, batch))]
        answers = [self.pinned.decompress(stream, 1 << 22) for stream in streams]
        for i, (stream, answer) in enumerate(zip(streams[:cases], answers)):
            self.agree(f"damaged stream {i}", stream, answer)
        if "reference" in self.programs:
            self.batch("damaged streams, reference decoder", streams[:batch], answers[:batch])

    def batch(self, what, streams, answers):
        framed = b"".join(struct.pack("<I", len(s)) + s for s in streams)
        wanted = b"".join(REFUSED if a is None else struct.pack("<I", len(a)) + a for a in answers)
        self.expect(what, self.run("reference", framed), (DONE, wanted))
        self.count("streams through the reference decoder", len(streams))


def compare(found, manifest):
    """Compare streams with the ones that another build gave, byte for byte by digest."""
    for key in ("zlib_sha256", "inputs"):
        if found[key] != manifest[key]:
            raise ValueError(f"the manifest has another {key}")
    if found["streams"].keys() != manifest["streams"].keys():
        raise ValueError("the manifest has other inputs")
    for name, rows in manifest["streams"].items():
        if len(rows) != len(LEVELS):
            raise ValueError(f"the manifest lacks a level of {name}")
        for level, (mine, pinned) in enumerate(zip(found["streams"][name], rows)):
            if mine != pinned:
                raise ValueError(f"{name} at level {level}: {mine} differs from the pinned stream {pinned}")
    return sum(map(len, manifest["streams"].values()))


def host():
    return f"{platform.system()} {platform.machine()}"


def check(programs, archive, manifest, cases, batch):
    for name, path in programs.items():
        if host() == "Darwin arm64":
            macho.layout(path, 2)
    with tempfile.TemporaryDirectory() as tmp:
        pinned = Zlib(archive, Path(tmp))
        table = inputs(archive)
        run = Check(programs, pinned)
        streams = {}
        for name, data in table.items():
            made = [run.forward(data, name, level) for level in LEVELS]
            streams[name] = [[len(s), digest(s)] for s in made]
            run.backward(data, name)
            if "reference" in programs:
                run.batch(f"{name}, reference decoder", made, [data] * len(made))
            print("PASS", name, "sizes", *(len(s) for s in made), flush=True)
        run.short()
        run.damage(table["tar"], cases, batch)
    found = {"zlib_sha256": SHA256,
             "inputs": {name: [len(data), digest(data)] for name, data in table.items()},
             "streams": streams}
    if manifest is not None:
        run.count("streams equal to the pinned ones", compare(found, manifest))
    return found, run.counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compress", type=Path, required=True, help="examples/zlib/compress")
    parser.add_argument("--decompress", type=Path, required=True, help="examples/zlib/decompress")
    parser.add_argument("--reference", type=Path, help="examples/zlib/reference, the slow decoder")
    parser.add_argument("--zlib", type=Path, required=True, metavar="ARCHIVE", help=f"a local copy of {URL}")
    parser.add_argument("--streams", type=Path, default=HERE / "streams.json", help="pinned streams")
    parser.add_argument("--record", action="store_true", help="write --streams, a new file, instead of comparing")
    parser.add_argument("--damaged", type=int, default=2000, help="damaged streams for decompress")
    parser.add_argument("--batch", type=int, default=20000, help="damaged streams for reference")
    parser.add_argument("-o", "--output", type=Path, help="new file for the results")
    args = parser.parse_args()
    try:
        for path in (args.output, args.streams if args.record else None):
            if path is not None and path.exists():
                raise ValueError(f"{path} exists already")
        programs = {name: path.resolve(strict=True) for name in ("compress", "decompress", "reference")
                    if (path := getattr(args, name))}
        manifest = None if args.record else json.loads(args.streams.read_text())
        found, counts = check(programs, args.zlib.read_bytes(), manifest, args.damaged, args.batch)
        report = {"host": host(), "macos": platform.mac_ver()[0], "proved": False,
                  "programs": {name: digest(path.read_bytes()) for name, path in programs.items()},
                  "python_zlib": zlib.ZLIB_RUNTIME_VERSION, "counts": counts}
        if args.record:
            text = json.dumps({"recorded_on": report["host"], **found}, indent=1)
            # One line for each stream.
            args.streams.write_text(re.sub(r"\[\s+(\d+),\s+(\"\w+\")\s+\]", r"[\1, \2]", text) + "\n")
        if args.output:
            args.output.write_text(json.dumps(report, indent=2) + "\n")
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"compression: {error}\n")
    for name, n in counts.items():
        print(f"{n:6} {name}")


if __name__ == "__main__":
    main()
