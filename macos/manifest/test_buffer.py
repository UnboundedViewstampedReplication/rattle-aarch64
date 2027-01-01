#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the installed manifest driver and inspect the Rust source it used."""
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile


def check(kit):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        source = shutil.copytree(Path(__file__).with_name("buffer"), work / "rust buffer")
        archive = work / "foreign code.zip"
        exe = work / "app"
        command = [kit / "bin/rattle-mac", "manifest", source / "app.crates", "--unproved",
                   "--emit-shims", archive, "-o"]
        built = subprocess.run([*command, exe], cwd=work, text=True, capture_output=True, timeout=300)
        assert built.returncode == 0, built.stderr
        output = subprocess.check_output([exe], cwd=work, text=True, timeout=30)
        assert output.splitlines() == ["size 5", "value 42", "drops 0", "drops 1"], output
        with zipfile.ZipFile(archive) as report:
            receipt = json.loads(report.read("trust.json"))
            code = report.read("app.rs").decode()
        assert receipt["proof"] == "none" and receipt["trust"] in built.stderr
        assert receipt["executable_sha256"] == sha256(exe.read_bytes()).hexdigest()
        assert receipt["rust_files"] == ["store"] and len(receipt["generated_symbols"]) == 5
        assert all(symbol in code and symbol in receipt["imports"] for symbol in receipt["generated_symbols"])
        assert "Box<::store::Buffer>" in code and "::core::mem::drop" in code

        rejected = work / "rejected"
        def refuse(reason):
            failure = subprocess.run([*command, rejected], cwd=work, capture_output=True, text=True, timeout=300)
            assert failure.returncode == 1 and reason in failure.stderr, failure.stderr
            assert not rejected.exists()

        before = archive.read_bytes()
        refuse("choose a new, distinct shim archive")
        assert archive.read_bytes() == before
        archive.unlink()
        main = source / "main.rt"
        main.write_text(main.read_text().replace("fn drops()", "fn bad(bytes: Vec<u8>);\n    fn drops()"))
        refuse("foreign code can't take or return this type")
        assert not archive.exists()
        print("PASS Rust buffer, one drop, shim receipt, no overwrite and unsupported Vec refusal")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
