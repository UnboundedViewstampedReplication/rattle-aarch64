#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Wrap a Rattle program in a signed ARM64 app bundle.

usage: pack.py SOURCE --kit PREFIX --id IDENTIFIER --version VERSION --icon PNG -o NAME.app

SOURCE is one .rt file or a .crates manifest, built with the kit's rattle-mac. PNG is a square image of
at least 1024 pixels a side. The signature is ad hoc: it makes a change visible and says nothing about who
made the app. """
import argparse
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import unproved  # noqa: E402


def run(*command):
    done = subprocess.run([str(part) for part in command], capture_output=True, text=True,
                          stdin=subprocess.DEVNULL)
    if done.returncode:
        raise ValueError(f"{Path(command[0]).name} failed:\n{done.stdout}{done.stderr}")
    return done.stdout


def icns(png, out, work):
    """The icon file that iconutil makes of the image at its standard sizes."""
    size = run("/usr/bin/sips", "-g", "pixelWidth", "-g", "pixelHeight", png)
    width, height = (int(n) for n in re.findall(r"pixel(?:Width|Height): (\d+)", size))
    if width != height or width < 1024:
        raise ValueError("the icon must be a square image of at least 1024 pixels a side")
    images = work / "icon.iconset"
    images.mkdir()
    for points in (16, 32, 128, 256, 512):
        for scale, suffix in ((1, ""), (2, "@2x")):
            side = points * scale
            run("/usr/bin/sips", "-s", "format", "png", "-z", side, side, png,
                "--out", images / f"icon_{points}x{points}{suffix}.png")
    run("/usr/bin/iconutil", "-c", "icns", images, "-o", out)


def pack(source, kit, identifier, version, icon, app):
    name = app.stem
    if app.suffix != ".app" or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]*", name):
        raise ValueError("the output is NAME.app, with letters, digits, spaces, `_` or `-` in NAME")
    if not re.fullmatch(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+", identifier):
        raise ValueError("the identifier has the form com.example.program")
    if not re.fullmatch(r"\d+(\.\d+){0,2}", version):
        raise ValueError("the version is one to three numbers with dots between them")
    if app.exists():
        raise ValueError(f"{app} exists already")
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        contents = work / app.name / "Contents"
        (contents / "MacOS").mkdir(parents=True)
        (contents / "Resources").mkdir()
        run(kit / "bin/rattle-mac", source, *unproved.words(kit), "-o", contents / "MacOS" / name)
        icns(icon, contents / "Resources/icon.icns", work)
        with (contents / "Info.plist").open("wb") as out:
            plistlib.dump({"CFBundleExecutable": name, "CFBundleIdentifier": identifier,
                           "CFBundleName": name, "CFBundlePackageType": "APPL",
                           "CFBundleShortVersionString": version, "CFBundleVersion": version,
                           "CFBundleIconFile": "icon", "LSMinimumSystemVersion": "26.0",
                           "LSBackgroundOnly": True}, out)
        run("/usr/bin/codesign", "--force", "--sign", "-", "--identifier", identifier,
            work / app.name)
        run("/usr/bin/codesign", "--verify", "--strict", work / app.name)
        shutil.copytree(work / app.name, app)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", type=Path)
    parser.add_argument("--kit", type=Path, required=True)
    parser.add_argument("--id", required=True, dest="identifier")
    parser.add_argument("--version", required=True)
    parser.add_argument("--icon", type=Path, required=True)
    parser.add_argument("-o", type=Path, required=True, dest="app")
    args = parser.parse_args()
    try:
        pack(args.source.resolve(strict=True), args.kit.resolve(strict=True), args.identifier,
             args.version, args.icon.resolve(strict=True), args.app.resolve())
    except (ValueError, OSError) as error:
        sys.exit(f"pack: {error}")
    print(args.app)


if __name__ == "__main__":
    main()
