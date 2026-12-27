"""Write the original 35 hardware recordings from the local AArch64 sample."""

import sys
from pathlib import Path


# The order is part of the recording. Keep the original untagged cases.
SELECTION = {
    "integer": (0, 16, 48, 64, 80, 127, 143, 378, 394, 441, 457, 898, 1730,
                1745, 1760, 1775, 1805, 1820, 1850, 1865, 1895, 1910),
    "control": (2, 62, 248, 429, 551),
    "memory": (965, 1010, 1055, 1280, 1325, 1370, 1460, 1505),
}


def recordings(sample):
    for group, numbers in SELECTION.items():
        path = sample / f"{group}.tsv"
        rows = {}
        for line in path.read_bytes().splitlines():
            if not line or line.startswith(b"#"):
                continue
            fields = line.split(b"\t")
            key = fields[0].decode("ascii")
            if key in rows or len(fields) != 11:
                raise ValueError(f"{path}: duplicate or malformed row {key}")
            # The recorder emits the first ten fields, without the sample note.
            rows[key] = b"\t".join(fields[:10]) + b"\n"
        for number in numbers:
            yield rows[f"{group}-{number:05d}"]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: replay35.py SAMPLE_DIR")
    sys.stdout.buffer.write(b"".join(recordings(Path(sys.argv[1]))))
