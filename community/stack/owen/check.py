#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the five output writes of Owen's slots test at ec9fd4e, not a trace."""
import argparse
import struct
import sys
from pathlib import Path


def expectations():
    marker = 0x0123456789ABCDEF
    for index in (23, 24):
        row = tuple(marker if i == index else 0xCAFEFEED00000000 + i
                    for i in range(1, 49))
        yield f"Local {index} (x29-{72 + 8 * index}), marker and 47 guards", row
    yield "Parameters (x29-256, x29-264)", (marker, 0xFEDCBA9876543210)
    pair = (0x1111111111111111, 0x2222222222222222)
    yield "Stack pair (sp+16384, sp+16376)", pair
    yield "Frame pair (x29-2040, x29-2048)", pair


def summary(data):
    layout = struct.Struct("<102Q")
    if len(data) != layout.size:
        raise ValueError(f"expected {layout.size} bytes, got {len(data)}")
    words = layout.unpack(data)
    lines = []
    offset = 0
    for name, row in expectations():
        for i, wanted in enumerate(row):
            actual = words[offset + i]
            if actual != wanted:
                raise ValueError(f"{name}, word {i + 1} (byte {8 * (offset + i)}): "
                                 f"expected {wanted:016x}, got {actual:016x}")
        offset += len(row)
        lines.append(f"{name}: {len(row)}/{len(row)}")
    lines.append(f"Output: {offset}/{len(words)} words matched ({len(data)} bytes)")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("words", type=Path)
    try:
        print(summary(parser.parse_args().words.read_bytes()))
    except (OSError, ValueError) as error:
        sys.exit(f"FAIL: {error}")
