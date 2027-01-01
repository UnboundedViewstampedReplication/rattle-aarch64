#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Render small pictures with the ray tracer demo, and compare them with those of an independent build."""
import argparse
import ctypes
import hashlib
import json
from pathlib import Path
import platform
import struct
import subprocess
import sys
import tempfile
import time

PICTURES = Path(__file__).with_name("pictures.json")
# The renderer, the scene, the size and the rounds, as threads may run in another order each time.
# The plain renderer tries all 6,251 shapes of the town for each ray.
CASES = (("fast", "town", 16, 9, 5), ("fast", "stairs", 16, 9, 5), ("plain", "stairs", 16, 9, 5),
         ("fast", "town", 64, 36, 5), ("fast", "stairs", 64, 36, 5), ("plain", "town", 16, 9, 1))
# The sizes that measure.py takes.
FULL = (("fast", "town", 480, 270, 1), ("fast", "stairs", 640, 360, 1))
WIDE = 64 * 36   # pixels enough that several threads are seen at once
WAIT = 900       # seconds for one picture


def count_threads(pid):
    """How many threads a process has now, or 0 if it has ended."""
    if platform.system() == "Linux":
        try:
            return len(list(Path(f"/proc/{pid}/task").iterdir()))
        except OSError:
            return 0
    # proc_taskinfo in sys/proc_info.h: six 64-bit numbers, then twelve of 32 bits.
    info = ctypes.create_string_buffer(96)
    size = ctypes.CDLL(None).proc_pidinfo(pid, 4, ctypes.c_uint64(0), info, 96)
    return struct.unpack("<6Q12i", info.raw)[15] if size == 96 else 0


def run(name, command, stdin=subprocess.DEVNULL, wait=WAIT):
    """What a program writes, and the most threads seen at once."""
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as errors:
        child = subprocess.Popen(command, stdin=stdin, stdout=out, stderr=errors)
        most, end = 0, time.monotonic() + wait
        try:
            while child.poll() is None:
                if time.monotonic() > end:
                    raise ValueError(f"{name}: no end in {wait} seconds")
                most = max(most, count_threads(child.pid))
                time.sleep(0.0002)
        finally:
            child.kill()
            child.wait()
        out.seek(0)
        errors.seek(0)
        written, said = out.read(), errors.read()
    if child.returncode or said:
        raise ValueError(f"{name}: exit status {child.returncode}, {said[:500]!r}")
    return written, most


def digest(data):
    return hashlib.sha256(data).hexdigest()


def check_size(name, picture, width, height):
    header = f"P6 {width} {height} 255\n".encode()
    if not picture.startswith(header):
        raise ValueError(f"{name}: wrong header {picture[:20]!r}")
    if len(picture) != len(header) + 3 * width * height:
        raise ValueError(f"{name}: {len(picture) - len(header)} bytes of pixels, not {3 * width * height}")


def check(program, wanted, cases=CASES, wait=WAIT):
    """Compare each picture with the wanted digest. Without any, only require that the rounds agree."""
    found = {}
    for kind, scene, width, height, rounds in cases:
        name = f"{kind} {scene} {width}x{height}"
        digests, most = set(), 0
        for _ in range(rounds):
            picture, seen = run(name, [program, kind, scene, str(width), str(height)], wait=wait)
            check_size(name, picture, width, height)
            digests.add(digest(picture))
            most = max(most, seen)
        if len(digests) != 1:
            raise ValueError(f"{name}: {len(digests)} different pictures in {rounds} rounds")
        if wanted is not None and digests != {wanted[name]}:
            raise ValueError(f"{name}: other pixels than the independent build's")
        if kind == "plain" and most > 1:
            raise ValueError(f"{name}: {most} threads, and the plain renderer starts none")
        # One waits, so a third says that two render at once.
        if kind == "fast" and width * height >= WIDE and most < 3:
            raise ValueError(f"{name}: never more than {most} threads at once")
        found[name] = {"bytes": len(picture), "sha256": digests.pop(), "rounds": rounds, "most_threads": most}
        print(f"PASS {name}, {width * height} pixels, most threads at once {most}", file=sys.stderr, flush=True)
    return found


def check_desk(program, wanted, claim=None):
    """The desk's scene file and picture, and that an independent `claim` gives that picture for that file."""
    size = ("desk", "16", "9")
    scene, _ = run("save desk", [program, "save", *size])
    if digest(scene) != wanted["scene"]:
        raise ValueError("desk: another scene, so its picture cannot be compared")
    picture, most = run("fast desk", [program, "fast", *size])
    check_size("fast desk", picture, 16, 9)
    if digest(picture) != wanted["picture"]:
        raise ValueError("fast desk: other pixels than the recorded ones")
    if claim is not None:
        with tempfile.TemporaryFile() as f:
            f.write(scene)
            f.seek(0)
            other, _ = run("claim", [claim], f)
        if other != picture:
            raise ValueError("fast desk: other pixels than the independent build's")
    print(f"PASS fast desk 16x9, most threads at once {most}", file=sys.stderr, flush=True)
    return {"bytes": len(picture), "sha256": digest(picture), "scene_sha256": digest(scene), "rounds": 1,
            "most_threads": most, "same_from_claim": claim is not None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("program", type=Path, help="the demo")
    parser.add_argument("--desk", action="store_true", help="also a scene of 5.2 million shapes, which takes 1 GB")
    parser.add_argument("--full", action="store_true", help="also the two large pictures that measure.py takes")
    parser.add_argument("--claim", type=Path, help="with --desk, the claim of reference.py, to render the same scene")
    parser.add_argument("--record", action="store_true",
                        help="write the digests of all but the desk to pictures.json, from a trusted independent build")
    args = parser.parse_args()
    if args.claim and not args.desk or args.record and args.desk:
        parser.error("--claim needs --desk, and --record goes without it")
    try:
        program = args.program.resolve(strict=True)
        claim = args.claim and args.claim.resolve(strict=True)
        wanted = json.loads(PICTURES.read_text())
        found = check(program, None if args.record else wanted["pictures"], CASES + (FULL if args.full else ()))
        if args.desk:
            found["fast desk 16x9"] = check_desk(program, wanted["desk"], claim)
        if args.record:
            wanted["pictures"].update({name: it["sha256"] for name, it in found.items()})
            PICTURES.write_text(json.dumps(wanted, indent=2) + "\n")
    except (ValueError, KeyError, OSError) as error:
        parser.exit(1, f"ray tracer check: {error}\n")
    print(json.dumps(found, indent=2))


if __name__ == "__main__":
    main()
