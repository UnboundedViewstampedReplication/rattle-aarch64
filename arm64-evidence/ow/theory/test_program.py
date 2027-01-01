# SPDX-License-Identifier: Apache-2.0
"""Check the publication gate. No compiler invocation or new kernel result."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from program import check, image_digest

EVIDENCE = Path(__file__).resolve().parents[2]
CAT = "81762d7af15d17ed351fe603dfc459ba7087c1554862abc0bbe4d5d10b6ad5b3"
ENDED = "f7e3272bac375515100d9479a42294c883edd91de5d207e2ba08913bd2125946"


class Gate(unittest.TestCase):
    def test_receipts(self):
        for file, kernel, digest in (("cat-both", "new", CAT), ("cat-both", "proved", CAT),
                                     ("ended", "new", ENDED)):
            with self.subTest(file=file, kernel=kernel):
                log = (EVIDENCE / (file + ".txt")).read_text()
                check(log, kernel, digest)
                for bad in (log.replace(digest, "0" * 64), log.replace("axioms: none", "axioms: one"),
                            log.replace("refused: main", "no control"), log + log):
                    with self.assertRaises(ValueError):
                        check(bad, kernel, digest)

    def test_stubs_and_changes(self):
        with TemporaryDirectory() as out:
            directory = Path(out)
            data = b"example"
            digest = sha256(data).hexdigest()
            image = directory / "cat"
            image.write_bytes(data)
            summary = directory / "summary.txt"
            summary.write_text(f"stubs: 1\nsize: 7\n{digest}  cat\n")
            with self.assertRaisesRegex(ValueError, "overflow stubs"):
                image_digest(directory)
            summary.write_text(f"stubs: 0\nsize: 7\n{digest}  cat\n")
            self.assertEqual(image_digest(directory), digest)
            image.write_bytes(b"Example")
            with self.assertRaisesRegex(ValueError, "differs"):
                image_digest(directory)


if __name__ == "__main__":
    unittest.main()
