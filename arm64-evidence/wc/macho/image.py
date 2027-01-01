#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Tie the files in the proofs to real ones.

usage: image.py linked FILE     FILE, from link.sh, is the file that Answer.antt writes
       image.py rattle FILE     FILE, rattle-emit of the driver 0.3.2, begins as RattleHeader.antt says
       image.py run             on Apple Silicon: run the file of Answer.antt and the changed ones of AnswerChanges.antt

All bytes come from the checked modules. A changed file gets a new signature, since macOS would refuse it for the old
one, whatever else is wrong with it.
"""
from pathlib import Path
import hashlib
import platform
import re
import struct
import subprocess
import sys
import tempfile

SOURCES = Path(__file__).resolve().parent.parent / "src"
RATTLE_EMIT = "0da3b3fe13f55710dad493995a49068f0d3e9275ce24d031757b5b41936ede0b"
# What the model says of the three files that its loader takes: the constant 43, a `ret` alone, which leaves the 1 of
# `argc` in x0, and a word that is no instruction.
STATUS = {"another_constant": 43, "next_entry": 1, "other_word_order": None}


def numbers(text):
    return bytes(int(n, 16) for n in re.findall(r"0x([0-9A-F]{2})\b", text))


def listed(module, name):
    found = re.findall(rf"^{name} = \[([^\]]*)\]$", (SOURCES / module).read_text(), re.M)
    if len(found) != 1:
        raise SystemExit(f"{module} has {len(found)} lists {name}")
    return numbers(found[0])


def linked():
    zeros, = re.findall(r"^linked = front \+\+ \(replicate (\d+) 0 \+\+ tail\)$", (SOURCES / "Answer.antt").read_text(), re.M)
    return listed("Answer.antt", "front") + bytes(int(zeros)) + listed("Answer.antt", "tail")


def changes():
    text = (SOURCES / "AnswerChanges.antt").read_text()
    found = re.findall(r"^(\w+) =\s+patch (\d+)\s+\[([^\]]*)\]\s+linked$", text, re.M)
    if len(found) != text.count("List ℕ\n") - 1:
        raise SystemExit("a change in AnswerChanges.antt was not read")
    return {name: (int(offset), numbers(new)) for name, offset, new in found}


def signed(image, original):
    """Put the hashes of the image's pages in its ad hoc signature, which stays where the original has it."""
    start = original.rindex(bytes.fromhex("fade0cc0"))
    _, _, count, kind, inner = struct.unpack_from(">5I", original, start)
    directory = start + inner
    magic, _, _, _, hashes, _, _, slots, limit = struct.unpack_from(">9I", original, directory)
    size, algorithm, _, shift = original[directory + 36:directory + 40]
    if (count, kind, magic, size, algorithm, limit) != (1, 0, 0xFADE0C02, 32, 2, start):
        raise SystemExit("an unexpected signature")
    image = bytearray(image)
    for slot in range(slots):
        page = bytes(image[slot << shift:min((slot + 1) << shift, limit)])
        at = directory + hashes + size * slot
        image[at:at + size] = hashlib.sha256(page).digest()
    return bytes(image)


def outcome(folder, name, image):
    path = folder / name
    path.write_bytes(image)
    path.chmod(0o755)
    try:
        run = subprocess.run([path], capture_output=True, timeout=60)
    except OSError as error:
        return f"not started, error {error.errno}", None
    if run.returncode < 0:
        return f"ended by signal {-run.returncode}", None
    return f"status {run.returncode}", run.returncode


def run():
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise SystemExit("arm64 macOS required")
    chip = subprocess.check_output(["sysctl", "-n", "machdep.cpu.brand_string"], text=True).strip()
    print(f"{chip}, macOS {platform.mac_ver()[0]}")
    for name in ("Answer.antt", "AnswerChanges.antt"):
        print(hashlib.sha256((SOURCES / name).read_bytes()).hexdigest(), f" src/{name}")
    original = linked()
    if signed(original, original) != original:
        raise SystemExit("the signature is not the linker's")
    good = True
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        told, status = outcome(folder, "answer", original)
        good &= status == 42
        print("PASS" if status == 42 else "FAIL", f"answer {hashlib.sha256(original).hexdigest()}: {told}")
        subprocess.run(["codesign", "--verify", "--strict", folder / "answer"], check=True)
        for name, (offset, new) in changes().items():
            image = signed(original[:offset] + new + original[offset + len(new):], original)
            told, status = outcome(folder, name, image)
            right = status == STATUS[name] if name in STATUS else status != 42
            good &= right
            print("PASS" if right else "FAIL", f"{name}: {told}")
    raise SystemExit(not good)


def main():
    if sys.argv[1:] == ["run"]:
        run()
    if len(sys.argv) != 3 or sys.argv[1] not in ("linked", "rattle"):
        raise SystemExit(__doc__)
    data = Path(sys.argv[2]).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if sys.argv[1] == "linked":
        if data != linked():
            raise SystemExit("not the file of Answer.antt")
        print(f"PASS linked {len(data)} bytes {digest}")
    else:
        header = listed("RattleHeader.antt", "header")
        size, = re.findall(r"^file_size = (\d+)$", (SOURCES / "RattleHeader.antt").read_text(), re.M)
        commands, = struct.unpack_from("<I", data, 20)
        if digest != RATTLE_EMIT or len(data) != int(size) or data[:32 + commands] != header:
            raise SystemExit("not the file of RattleHeader.antt")
        print(f"PASS rattle {len(data)} bytes, {len(header)} of them the header {digest}")


if __name__ == "__main__":
    main()
