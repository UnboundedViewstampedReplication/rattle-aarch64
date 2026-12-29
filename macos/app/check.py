#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Pack lines.rt as an app and run it from a folder outside the checkout.

usage: check.py --kit PREFIX

The app is started twice: its executable from a terminal, and the bundle by macOS with `open`, both with
input and output in files. Then one byte of a copy is changed, in the program, the icon and the version, and
each copy's signature has to be refused. """
import argparse
from pathlib import Path
import platform
import plistlib
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib

HERE = Path(__file__).resolve().parent
GIVEN = "alpha\nbravo\ncharlie\n"
EXPECTED = "1: alpha\n2: bravo\n3: charlie\n"


def need(condition, message):
    if not condition:
        sys.exit(f"check: {message}")


def png(path, side=1024):
    """A square image of two colours."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    light, dark = b"\xf2\xe9\xd8", b"\x1f\x3a\x5f"
    half = side // 2
    rows = b"".join(b"\0" + (light if y < half else dark) * half + (dark if y < half else light) * half
                    for y in range(side))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", side, side, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def oldest(data):
    """The oldest macOS that a Mach-O file states, from its LC_BUILD_VERSION."""
    at = 32
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        command, size = struct.unpack_from("<II", data, at)
        if command == 0x32:
            version, = struct.unpack_from("<I", data, at + 12)
            return f"{version >> 16}.{version >> 8 & 255}"
        at += size
    sys.exit("check: the program states no version of macOS")


def verify(app):
    return subprocess.run(["/usr/bin/codesign", "--verify", "--strict", app],
                          capture_output=True, text=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--kit", type=Path, required=True)
    kit = parser.parse_args().kit.resolve(strict=True)
    need(platform.system() == "Darwin" and platform.machine() == "arm64", "runs on an ARM64 Mac")
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder).resolve()
        need(not work.is_relative_to(HERE.parents[1]), "the temporary folder is inside the checkout")
        png(work / "icon.png")
        app = work / "Line Numbers.app"
        command = [sys.executable, "-I", "-B", HERE / "pack.py", HERE / "lines.rt", "--kit", kit,
                   "--id", "org.rattle.lines", "--version", "1.2.3", "--icon", work / "icon.png", "-o", app]
        subprocess.run(command, check=True, cwd=work)

        program = app / "Contents/MacOS/Line Numbers"
        info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
        need((info["CFBundleIdentifier"], info["CFBundleShortVersionString"], info["CFBundleExecutable"])
             == ("org.rattle.lines", "1.2.3", "Line Numbers"), "the app's properties differ")
        need((app / "Contents/Resources/icon.icns").read_bytes()[:4] == b"icns", "the app has no icon")
        head = program.read_bytes()[:8]
        need(head == struct.pack("<II", 0xFEEDFACF, 0x0100000C), "the program isn't an ARM64 Mach-O file")
        need(oldest(program.read_bytes()) == info["LSMinimumSystemVersion"],
             "the app and its program state different oldest versions of macOS")
        signed = subprocess.run(["/usr/bin/codesign", "-dv", app], capture_output=True, text=True).stderr
        need("Signature=adhoc" in signed and "Identifier=org.rattle.lines" in signed, "not signed ad hoc")
        need(verify(app).returncode == 0, "the signature doesn't verify")
        print("app: identifier, version, icon, ARM64 program and ad hoc signature")

        ran = subprocess.run([program], input=GIVEN, capture_output=True, text=True, cwd="/", env={},
                             timeout=30)
        need((ran.returncode, ran.stdout, ran.stderr) == (3, EXPECTED, ""),
             f"the program gave {ran.returncode} and {ran.stdout!r}")
        print("terminal: three lines in, three numbered lines out, status 3")

        (work / "in").write_text(GIVEN)
        # `open -W` fails when the program has ended before it can wait, so the output is waited for instead.
        subprocess.run(["/usr/bin/open", "-g", "-n", "--stdin", work / "in", "--stdout", work / "out",
                        "--stderr", work / "err", app], check=True, cwd="/", timeout=60)
        until = time.monotonic() + 30
        while time.monotonic() < until and not ((work / "out").exists() and (work / "out").read_text() == EXPECTED):
            time.sleep(0.2)
        need((work / "out").read_text() == EXPECTED and (work / "err").read_text() == "",
             f"started by macOS, it wrote {(work / 'out').read_text()!r}")
        print("macOS: the bundle started with `open` wrote the same lines")

        for part in ("Contents/MacOS/Line Numbers", "Contents/Resources/icon.icns", "Contents/Info.plist"):
            copy = work / part.rsplit("/", 1)[1].replace(" ", "-") / app.name
            shutil.copytree(app, copy)
            data = bytearray((copy / part).read_bytes())
            at = data.index(b"1.2.3") + 4 if part.endswith("plist") else len(data) // 2
            if part.startswith("Contents/MacOS"):
                at = data.index(b": ")
            data[at] ^= 1
            (copy / part).write_bytes(data)
            said = verify(copy)
            need(said.returncode != 0, f"a changed {part} was accepted")
            print(f"refused: one changed byte of {part}: {said.stderr.strip().splitlines()[0].split(': ', 1)[1]}")


if __name__ == "__main__":
    main()
