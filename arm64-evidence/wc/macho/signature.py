#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The signature of a file that rattle-native wrote. No theorem reads any of its fields.

usage: signature.py FILE

Prints every field, and checks that the fields are all of the signature, that the fixed ones have
the values of `macos/native/link.h`, and that the page hashes are those of the file.
"""
from hashlib import sha256
from pathlib import Path
import struct
import sys

# Name, bytes, and the fixed value or None.
FIELDS = [
    ("SuperBlob magic", 4, 0xFADE0CC0), ("SuperBlob length", 4, None), ("blob count", 4, 1),
    ("slot of the blob", 4, 0), ("offset of the blob", 4, 20),
    ("CodeDirectory magic", 4, 0xFADE0C02), ("CodeDirectory length", 4, None),
    ("version", 4, 0x20400), ("flags", 4, 0x20002), ("hashOffset", 4, 104), ("identOffset", 4, 88),
    ("nSpecialSlots", 4, 0), ("nCodeSlots", 4, None), ("codeLimit", 4, None), ("hashSize", 1, 32),
    ("hashType", 1, 2), ("platform", 1, 0), ("pageSize", 1, 12), ("spare2", 4, 0),
    ("scatterOffset", 4, 0), ("teamOffset", 4, 0), ("spare3", 4, 0), ("codeLimit64", 8, 0),
    ("execSegBase", 8, 0), ("execSegLimit", 8, None), ("execSegFlags", 8, 1),
    ("identifier", 16, int.from_bytes(b"rattle-native\0\0\0", "big")),
]


def check(data):
    count = struct.unpack_from("<I", data, 16)[0]
    at, text, signature = 32, None, None
    for _ in range(count):
        kind, length = struct.unpack_from("<II", data, at)
        if kind == 0x19 and data[at + 8:at + 24].rstrip(b"\0") == b"__TEXT":
            text = struct.unpack_from("<Q", data, at + 48)[0]
        if kind == 0x1D:
            signature = struct.unpack_from("<II", data, at + 8)
        at += length
    start, size = signature
    if start + size != len(data):
        raise ValueError("the signature does not end the file")
    values, at = {}, start
    for name, width, fixed in FIELDS:
        values[name] = int.from_bytes(data[at:at + width], "big")
        print(f"{at - start:6} {width:3}  {name}: {values[name]:#x}")
        if fixed is not None and values[name] != fixed:
            raise ValueError(f"{name} is not {fixed:#x}")
        at += width
    pages = (start + 4095) // 4096
    print(f"{at - start:6} {32 * pages:3}  hashes: {pages} pages of 4096 bytes")
    expected = {
        "SuperBlob length": size, "CodeDirectory length": size - 20, "nCodeSlots": pages,
        "codeLimit": start, "execSegLimit": text,
    }
    for name, value in expected.items():
        if values[name] != value:
            raise ValueError(f"{name} is not {value:#x}")
    hashes = b"".join(sha256(data[i:min(i + 4096, start)]).digest() for i in range(0, start, 4096))
    if data[at:] != hashes:
        raise ValueError("the hashes are not those of the file, or bytes follow them")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    try:
        check(Path(sys.argv[1]).read_bytes())
    except ValueError as error:
        sys.exit(f"refused: {error}")
    print("the fields above are the whole signature")
