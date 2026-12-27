#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check one total Boolean contract with native AnTT. Optionally build and test it."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import translate

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "proofs"))
import install

FLAGS = ["--kernel", "new", "--show", translate.NAME]
ERRORS = (ValueError, OSError, subprocess.SubprocessError)


class Rejected(ValueError):
    """Both the finite model and the named kernel check rejected the contract."""


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def policy():
    paths = (Path(__file__), Path(translate.__file__), Path(install.__file__))
    return sha(encode([FLAGS, *(install.digest(path) for path in paths)]))


LOADED = policy()


def snapshot(path, checker):
    if path.suffix != ".rt" or path.is_symlink() or not path.is_file():
        raise ValueError("expected a regular .rt source")
    if checker.is_symlink() or not checker.is_file() or not os.access(checker, os.X_OK):
        raise ValueError("expected an executable antt-core file")
    with path.open("rb") as stream:
        source = stream.read(translate.MAX_BYTES + 1)
    if len(source) > translate.MAX_BYTES:
        raise ValueError("source exceeds Boolean subset size bound")
    if policy() != LOADED:
        raise ValueError("checking code changed, restart this process")
    return source, dict(source_sha256=sha(source), checker_sha256=install.digest(checker),
                        policy_sha256=LOADED)


def private(folder):
    folder.mkdir(mode=0o700, exist_ok=True)
    st = folder.stat()
    if (folder.is_symlink() or not folder.is_dir() or
            st.st_uid != os.getuid() or st.st_mode & 0o077):
        raise ValueError(f"expected a trusted private directory (mode 700): {folder}")


def store(path, payload):
    """Write a self-checksummed local record. Callers must trust its directory."""
    data = encode(dict(payload=payload, sha256=sha(encode(payload))))
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        pending = Path(tmp) / "pending"
        pending.write_bytes(data)
        pending.chmod(0o600)
        os.replace(pending, path)


def load(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise ValueError(f"invalid record: {path}")
    data = path.read_bytes()
    try:
        payload = json.loads(data)["payload"]
    except (ValueError, KeyError, TypeError, RecursionError) as error:
        raise ValueError(f"unreadable record: {path}") from error
    if not isinstance(payload, dict) or data != encode(dict(payload=payload, sha256=sha(encode(payload)))):
        raise ValueError(f"damaged record: {path}")
    return payload


def run(checker, term):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "contract.core.antt"
        path.write_bytes(term.encode())
        result = subprocess.run([checker.absolute(), *FLAGS, path], cwd=tmp,
                                stdin=subprocess.DEVNULL, capture_output=True,
                                timeout=60, encoding="utf-8")
        if path.read_bytes() != term.encode():
            raise ValueError("generated core input changed while checking")
        return [result.returncode, result.stdout, result.stderr]


def validate(run_result, contract, *, reject):
    if (not isinstance(run_result, list) or len(run_result) != 3 or
            type(run_result[0]) is not int or
            not all(isinstance(s, str) for s in run_result[1:])):
        raise ValueError("malformed checker output")
    status, stdout, stderr = run_result
    if stdout.splitlines()[:1] != ["kernel: new"]:
        raise ValueError(f"missing native kernel result\n{(stdout + stderr)[-500:]}")
    if reject:
        install.rejected(status, stdout + stderr, translate.NAME)
        return
    statement = f'"{translate.NAME}" : {contract.statement()}'
    tail = (re.escape(statement) + r"\n-- it rests on [1-9][0-9]* other items?; "
            r"items that took an answer from native code: 0; axioms: none\npassed\n?\Z")
    if (status != 0 or stderr or not re.search("^" + tail, stdout, re.M) or
            len(re.findall(r"^checked: [1-9][0-9]* items?$", stdout, re.M)) != 1 or
            not re.search(r"^computed = ", stdout, re.M)):
        raise ValueError(f"no clean proof of {statement}\n{(stdout + stderr)[-800:]}")


def test_build(prefix, output, source, contract, current):
    if output.exists() or output.is_symlink():
        raise ValueError(f"choose a new output file: {output}")
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        root = Path(tmp).resolve()
        harness, expected = contract.harness()
        files = {"library/lib.rt": source, "app/main.rt": harness.encode(),
                 "example.crates": b"logic library/lib.rt std\napp app/main.rt std logic\n"}
        for name, data in files.items():
            (root / name).parent.mkdir(exist_ok=True)
            (root / name).write_bytes(data)
        program = root / "program"
        build = HERE.parent / "bootstrap/build.py"
        subprocess.run([sys.executable, "-B", build, prefix, root / "example.crates",
                        "-o", program], check=True, stdout=sys.stderr,
                       stdin=subprocess.DEVNULL, timeout=1800)
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", program],
                       check=True, timeout=30)
        result = subprocess.run([program], capture_output=True,
                                stdin=subprocess.DEVNULL, timeout=30, check=True)
        if result.stdout != expected or result.stderr:
            raise ValueError(f"runtime output mismatch: {result.stdout!r} {result.stderr!r}")
        if any((root / name).read_bytes() != data for name, data in files.items()):
            raise ValueError("compiler input changed while building")
        digest = install.digest(program)
        current()
        os.link(program, output)
        return dict(macho_sha256=digest, output=str(output),
                    runtime_results=expected.decode().splitlines())


def check(path, checker, cache=None, prefix=None, output=None):
    if (prefix is None) != (output is None):
        raise ValueError("supply both --prefix and -o to build")
    source, inputs = snapshot(path, checker)
    contract = translate.Parser(source).parse()
    install.native(checker)

    def current():
        if snapshot(path, checker) != (source, inputs):
            raise ValueError("inputs changed during checking")

    positive = contract.core()
    for bits, actual, wanted in contract.table():
        if actual != wanted:
            validate(run(checker, positive), contract, reject=True)
            current()
            values = ", ".join(f"{n}={str(b).lower()}" for n, b in zip(contract.args, bits))
            raise Rejected(f"{translate.NAME} TypeMismatch for {values}, "
                           f"returned {str(actual).lower()}, expected {str(wanted).lower()}")

    negative = contract.control(source).core()
    key = dict(**inputs, core_sha256=sha(positive.encode()),
               control_sha256=sha(negative.encode()))
    receipt = None
    if cache is not None:
        private(cache)
        receipt = cache / (sha(encode(key)) + ".json")
    reused = receipt is not None and (receipt.exists() or receipt.is_symlink())
    if reused:
        record = load(receipt)
        if record.get("key") != key:
            raise ValueError("receipt does not match these inputs")
    else:
        record = dict(key=key, accepted=run(checker, positive))
    validate(record.get("accepted"), contract, reject=False)
    if not reused:
        record["control"] = run(checker, negative)
    validate(record.get("control"), contract, reject=True)
    current()
    if receipt is not None and not reused:
        store(receipt, record)
    report = dict(**key, function=contract.name, statement=contract.statement(),
                  kernel="new", control="TypeMismatch", receipt_reused=reused,
                  rattle_verdict=False, macho_proved=False)
    if prefix is not None:
        report.update(test_build(prefix, output, source, contract, current))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--checker", type=Path, required=True)
    parser.add_argument("--cache", type=Path, help="trusted private receipt directory")
    parser.add_argument("--prefix", type=Path, help="native bootstrap prefix")
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args()
    try:
        report = check(args.source, args.checker, args.cache, args.prefix, args.output)
        print(json.dumps(report, sort_keys=True, ensure_ascii=False))
    except Rejected as error:
        parser.exit(1, f"rejected: {error}\n")
    except ERRORS as error:
        parser.exit(2, f"check failed: {error}\n")


if __name__ == "__main__":
    main()
