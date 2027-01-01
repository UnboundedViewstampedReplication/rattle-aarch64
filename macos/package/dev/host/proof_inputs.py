# SPDX-License-Identifier: Apache-2.0
"""Read only StoredInputs in tracked contracts and theorems from the hosted CLI.

See compiler/cli/rattle/src/{inputs,proofs}.rt and encoding/src/compact.rt.
This identifies inputs for caching. The compiler still validates the proof.
"""
import re


def tracked(path, pins):
    """Return recorded input and missing rival names, relative to the proof cwd."""
    with path.open('rb') as stream:
        def invalid():
            raise ValueError(f"invalid or unsupported tracked inputs in {path.name}")

        # write_before stores the interface separately with a u64 length footer.
        size = stream.seek(0, 2)
        if size < 16:
            invalid()
        stream.seek(-8, 2)
        tail = int.from_bytes(stream.read(8), 'little')
        end = min(size - tail - 16, 16 * 1024 * 1024)  # footer and payload checksum
        stream.seek(0)

        def take(n):
            if stream.tell() + n > end:
                invalid()
            data = stream.read(n)
            if len(data) != n:
                invalid()
            return data

        def length():
            n = take(1)[0]
            if n == 255:
                n = int.from_bytes(take(4), 'little')
                if n < 255:
                    invalid()
            if n > 65536:
                invalid()
            return n

        def names(summed=True):
            result = set()
            for _ in range(length()):
                name = take(length()).decode('utf-8')
                if not name or '\0' in name:
                    invalid()
                result.add(name)
                if summed:
                    take(8)
            return result

        if not re.fullmatch(rb'rattle [0-9a-f]{16} proof\n', stream.readline(64)):
            invalid()
        take(int.from_bytes(take(8), 'little'))  # link versions
        if take(len(pins) + 1) != pins + b'\0':
            invalid()
        files = names()
        options = names()
        if not files or options != {path.stem}:
            invalid()  # --untracked or a different crate
        names()  # dependency interfaces by crate
        names()  # own interfaces by crate
        files.update(names())  # AnTT sources
        names()  # sidecar files by extension
        return files, names(summed=False)
