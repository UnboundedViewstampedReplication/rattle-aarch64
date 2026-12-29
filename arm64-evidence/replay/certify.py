#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Writes a certificate for a bounded integer program, checks it and needs altered files refused.

  certify.py PREFIX SOURCE OUT

PREFIX is an installed kit with the hosted compiler, SOURCE one .rt file whose `main` takes nothing and
ends in `exit_group`, OUT a new folder. The exit byte comes from the program's MIR, run on its constants,
never from the built words. Then check.py, which knows nothing of the compiler, checks the certificate
against the ELF image that the signed Mac program was made of."""
import copy
import hashlib
import json
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "validate")]
import check  # noqa: E402
import validate  # noqa: E402


def certificate(elf, exit_byte, source):
    return {"elf_sha256": hashlib.sha256(elf).hexdigest(), "launch": check.launch(elf)[0],
            "exit_byte": exit_byte, "source_sha256": hashlib.sha256(source).hexdigest()}


def refusal(record, elf):
    try:
        check.check(record, elf)
    except check.Refused as reason:
        return str(reason)
    raise SystemExit("FAIL: an altered file was accepted")


def patched(elf, offset, value):
    return elf[:offset] + value + elf[offset + len(value):]


def controls(record, elf):
    """Each altered file or certificate, and why it is refused."""
    _, segments, functions, _ = check.launch(elf)
    start = functions["app::main"]
    code = next(s for s in segments if s[0] <= start < s[0] + s[1])
    at = code[2] + start - code[0]
    # `brk #0` in place of main's first word.
    changed = patched(elf, at, struct.pack("<I", 0xD4200000))
    rehashed = dict(record, elf_sha256=hashlib.sha256(changed).hexdigest())
    # main's first `movz` with one more in its immediate.
    words = ((i, struct.unpack_from("<I", elf, i)[0]) for i in range(at, at + 256, 4))
    constant, word = next((i, w) for i, w in words if w & 0x7F800000 == 0x52800000)
    other = patched(elf, constant, struct.pack("<I", word + (1 << 5)))
    renewed = dict(record, elf_sha256=hashlib.sha256(other).hexdigest())
    wrong = dict(record, exit_byte=record["exit_byte"] ^ 1)
    writable = copy.deepcopy(record)
    table, count = struct.unpack_from("<Q", elf, 32)[0], struct.unpack_from("<H", elf, 56)[0]
    header = next(h for h in range(table, table + 56 * count, 56)
                  if struct.unpack_from("<II", elf, h) == (1, 5))  # the loaded code
    open_code = patched(elf, header + 4, struct.pack("<I", 7))
    writable["elf_sha256"] = hashlib.sha256(open_code).hexdigest()
    return {"one word changed": refusal(record, changed),
            "one word changed, hash renewed": refusal(rehashed, changed),
            "one constant changed, hash renewed": refusal(renewed, other),
            "another exit byte": refusal(wrong, elf),
            "writable code": refusal(writable, open_code)}


def main():
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    prefix, source, out = (Path(a).resolve() for a in sys.argv[1:])
    out.mkdir()
    with tempfile.TemporaryDirectory(prefix="replay-") as folder:
        work = Path(folder).resolve()
        kit = validate.Kit(prefix, work)
        elf, _ = kit.build(source)
        expected = validate.evaluate(kit.mir("app", source), "app::main", [])
    record = certificate(elf, expected, source.read_bytes())
    (out / "program.elf").write_bytes(elf)
    (out / "certificate.json").write_text(json.dumps(record, indent=2) + "\n")
    done = subprocess.run([sys.executable, "-B", str(HERE / "check.py"), str(out / "certificate.json"),
                           str(out / "program.elf")], capture_output=True, text=True)
    print(done.stdout + done.stderr, end="")
    if done.returncode:
        raise SystemExit(1)
    for name, reason in controls(record, elf).items():
        print(f"refused, as it has to be: {name}: {reason}")


if __name__ == "__main__":
    main()
