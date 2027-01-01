# SPDX-License-Identifier: Apache-2.0
"""Bundle the Pi checks as source. Usage: python3 -B community/flags/pack.py pi4.tar.gz"""
import argparse
import gzip
import hashlib
import io
from pathlib import Path
import tarfile

ROOT = Path(__file__).resolve().parents[2]
ARM = "rattle/compiler/backend/aarch64"
FILES = (
    "LICENSE",
    "NOTICE",
    "community/flags/pair.py",
    "community/flags/pi4.sh",
    "community/flags/va.sh",
    "rattle/NOTICE",
    f"{ARM}/baseline/tests/lowering/lowering_model.py",
    f"{ARM}/model/tests/litmus/litmus.c",
    f"{ARM}/model/tests/litmus/shapes.py",
)


def bundle():
    buffer = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buffer, mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode="w", format=tarfile.USTAR_FORMAT) as archive:
            for name in FILES:
                source = ROOT / name
                if source.resolve() != source or not source.is_file():
                    raise SystemExit(f"Expected a regular source file at {source}")
                data = source.read_bytes()
                entry = tarfile.TarInfo(name)
                entry.size = len(data)
                entry.mode = 0o644
                archive.addfile(entry, io.BytesIO(data))
    return buffer.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new .tar.gz file")
    output = parser.parse_args().output
    try:
        data = bundle()
        with output.open("xb") as stream:
            stream.write(data)
    except OSError as error:
        parser.error(str(error))
    print(f"{hashlib.sha256(data).hexdigest()}  {output}")


if __name__ == "__main__":
    main()
