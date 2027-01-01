#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Give bundle.py everything that it must refuse, and see that no bundle and no run comes of it.

usage: refuse.py ANTT TREE [WORD ...]    TREE is the folder that ../contract/tree.sh prepares

A row passes if bundle.py ends with status 1, prints one line, REFUSED with the reason that is named here, leaves nothing
behind and changes nothing, and never starts the runner. Where a bundle was altered, whatever else can be made to fit is made
again with bundle.py's own functions, so that only the named reason is left. With WORDs, only the rows with one of them run."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import collections
import contextlib
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bundle
import rights

SOURCE = (HERE.parent / "cases/literal/literal.rt").read_text()
CLAUSE, BODY = "    ensures { result ≡ 42 }\n", "{\n    42\n}\n"
PEERS, STALE, RIGHTS, INVALID = "peer's", "stale", "rights", "invalid"
TEXT = 65536  # where the code lies in the file and in memory
PLACES = "AnTT refuses Certificate at is_the_generator's"
HEADERS = f"{PLACES}, starts_with_headers"


def replaced(text, *edits):
    for old, new in edits:
        if text.count(old) != 1: raise SystemExit(f"{old!r} is there {text.count(old)} times")
        text = text.replace(old, new)
    return text


def patched(data, at, new):
    changed = data[:at] + new + data[at + len(new):]
    if changed == data or len(changed) != len(data): raise SystemExit(f"the edit at {at} changes nothing")
    return changed


def contents(folder):
    """Everything below FOLDER, to see that nothing came or went."""
    return {str(path.relative_to(folder)): os.readlink(path) if path.is_symlink() else path.read_bytes() if path.is_file() else ""
            for path in sorted(folder.rglob("*"))}


def write_bundle(folder, files):
    (folder / "proof").mkdir(parents=True)
    for name, data in files.items(): (folder / name).write_bytes(data)


class Tool:
    def __init__(self, antt, tree, scratch):
        self.tree, self.scratch = tree, scratch
        self.env = dict(os.environ, ANTT=str(antt), BUNDLE_TREE=str(tree), JOBS="2")

    def __call__(self, *arguments, project="contract"):
        done = subprocess.run([sys.executable, "-IB", HERE / "bundle.py", "--project", project, *map(str, arguments)],
                              env=self.env, capture_output=True, text=True, timeout=1800)
        return done.returncode, done.stdout, done.stderr

    def runner(self, folder, status=42):
        """Stands for an ARM64 machine: writes down what it was given to run, and ends with STATUS."""
        path = folder / "runner"
        path.write_text(f'#!/bin/bash\nprintf "%s %s\\n" "$1" "$(sha256sum <"$1")" >>"{folder}/started"\nexit {status}\n')
        path.chmod(0o755)
        return path

    def accepts(self, name, said, *arguments, **more):
        code, out, err = self(*arguments, **more)
        if code or not out.startswith(f"PASS {said}") or out.count("\n") != 1 or err:
            raise SystemExit(f"FAIL {name}: {code}\n{out}{err}")
        print(f"PASS accepted, {name}: {out.split(',')[0][5:]}, {out.split(',')[1].strip()}", flush=True)

    def refuses(self, row):
        """A row is its class and name, the reason, and what prepares its folder and gives the arguments."""
        kind, name, reason, prepare = row
        folder = self.scratch / re.sub(r"\W+", "-", f"{kind} {name}")
        folder.mkdir()
        arguments = prepare(folder)
        if arguments[0] == "run": arguments += ["--runner", self.runner(folder)]
        before = contents(folder)
        code, out, err = self(*arguments)
        faults = [fault for fault, there in {
            f"status {code}": code != 1,
            "another reason": not (out.startswith("REFUSED ") and reason in out and out.count("\n") == 1),
            "PASS in the output": "PASS" in out + err,
            "something on stderr": err,
            "the folder changed": contents(folder) != before,
        }.items() if there]
        return kind, not faults, (f"PASS refused, {kind}, {name}: {out[8:].strip()}" if not faults else
                                  f"FAIL {kind}, {name}: {', '.join(faults)}\n{out}{err}")


def forger(theory, log):
    """Bundles in which all fits together, as if AnTT had accepted what they hold."""
    class Work(bundle.Work):
        def certify(self, _): return log

    def forge(source, program):
        real, bundle.Work = bundle.Work, Work
        try:
            return bundle.bundle_of(theory, source.encode(), program)[0]
        finally:
            bundle.Work = real
    return forge


def rows(good, old, forge, version):
    source, program = good["source.rt"].decode(), good["program"]

    def built(text):
        """A build of TEXT."""
        def prepare(folder):
            data = text if isinstance(text, bytes) else text.encode()
            (folder / "input.rt").write_bytes(data)
            return ["build", folder / "input.rt", "-o", folder / "bundle"]
        return prepare

    def altered(changes={}, files=good, after=None):
        """A run of a bundle with other bytes in some files."""
        def prepare(folder):
            write_bundle(folder / "bundle", {**files, **changes})
            if after: after(folder / "bundle")
            return ["run", folder / "bundle"]
        return prepare

    def forged(changed): return altered(files=forge(source, changed))

    def said(files, **more):
        return json.dumps({**json.loads(files["report.json"]), **more}, indent=2).encode() + b"\n"

    contract = lambda text: replaced(source, ("ensures { result ≡ 42 }", text))
    main = lambda body: replaced(source, ("42\n}", body + "\n}"))

    # ## The 14 end-to-end refusals of arm64/tests/negative.py, in its order

    other = replaced(source, ("42 }", "43 }"), (BODY, "{\n    43\n}\n"))

    def requested(folder):
        write_bundle(folder / "bundle", good)
        (folder / "input.rt").write_text(other)
        return ["check", folder / "bundle", "--source", folder / "input.rt"]

    def occupied(folder):
        write_bundle(folder / "bundle", good)
        (folder / "input.rt").write_text(other)
        return ["build", folder / "input.rt", "-o", folder / "bundle"]
    move = the_move(program)
    yield PEERS, "wrong contract", "AnTT refuses Certificate at meets_contract", built(contract("ensures { result ≡ 43 }"))
    yield PEERS, "contract in comment", "main has no `ensures`", built(contract("// ensures { result ≡ 42 }"))
    yield (PEERS, "contract on helper", "main has no `ensures`",
           built(replaced(source, (CLAUSE, "")) + f"\n#[total]\nfn other() -> u8\n{CLAUSE}{BODY}"))
    yield (PEERS, "extra contract", "only one plain `ensures` is understood",
           built(contract("requires { true }\n    ensures { result ≡ 42 }")))
    yield PEERS, "no contract", "main has no `ensures`", built(replaced(source, (CLAUSE, "")))
    yield PEERS, "non-byte result", "AnTT refuses Certificate at meets_contract", built(contract("ensures { result ≡ 256 }"))
    yield (PEERS, "no downgrade", "AnTT refuses Certificate at",
           built(main("let mut a = 0u8; while a < 250u8 { a = a + 1u8; } a - 208u8")))
    yield PEERS, "requested source", "the bundle is about another source", requested
    yield PEERS, "overwrite", "the output is there already", occupied
    yield PEERS, "ELF entry", HEADERS, altered({"program": patched(program, 24, bytes([program[24] ^ 4]))})
    yield (PEERS, "MOV 42 to 43", PLACES,
           altered({"program": patched(program, program.index(move, TEXT),
                                       struct.pack("<I", struct.unpack("<I", move)[0] + (1 << 5)))}))
    yield (PEERS, "source body", "AnTT refuses Certificate at",
           altered({"source.rt": replaced(source, (BODY, "{\n    43\n}\n")).encode()}))
    yield (PEERS, "proof", "noncanonical proof/Lowered.antt",
           altered({"proof/Lowered.antt": replaced(good["proof/Lowered.antt"].decode(), ("; entry = ", "; entry = 0 + ")).encode()}))
    yield PEERS, "report", "noncanonical report.json", altered({"report.json": said(good, status=43)})

    # ## Stale versions

    stale = "stale version"
    yield STALE, "a false claim that an older theory accepted", stale, altered(files=old)
    yield (STALE, "the same bundle with this version in its report", "AnTT refuses Certificate at meets_contract",
           altered({"report.json": said(old, version=version)}, old))
    yield (STALE, "the same bundle, all made again for this version", "AnTT refuses Certificate at meets_contract",
           altered(files=forge(old["source.rt"].decode(), old["program"])))
    yield (STALE, "a good bundle that names an older version", stale,
           altered({"report.json": said(good, version=json.loads(old["report.json"])["version"])}))
    yield STALE, "a version cut short", "report.json names no version", altered({"report.json": said(good, version=version[:-1])})
    yield STALE, "a version in a list", "report.json names no version", altered({"report.json": said(good, version=[version])})
    yield (STALE, "an older log in a bundle of this version", "noncanonical check.log",
           altered({"check.log": old["check.log"]}))

    # ## Images with bad rights. The seven program headers begin at byte 64: the third is the code's, the fourth the
    # variables', and the sixth the stack's.

    flags = lambda header, value: patched(program, 64 + 56 * header + 4, struct.pack("<I", value))
    entry = lambda address: patched(program, 24, struct.pack("<Q", address))
    yield RIGHTS, "code that can be written", HEADERS, forged(flags(2, 7))
    yield RIGHTS, "code that can't be run", HEADERS, forged(flags(2, 4))
    yield RIGHTS, "variables that can be run", HEADERS, forged(flags(3, 7))
    yield RIGHTS, "constants that can be written", HEADERS, forged(flags(1, 6))
    yield RIGHTS, "a stack that can be run", HEADERS, forged(flags(5, 7))
    yield RIGHTS, "an entry in the variables", HEADERS, forged(entry(2 * TEXT))
    yield RIGHTS, "an entry in the headers", HEADERS, forged(entry(0))
    yield RIGHTS, "an entry between two instructions", HEADERS, forged(entry(TEXT + 2))
    for name, words, verdict in rights.cases():
        # Zeros, which are no instruction, stand after the words. One case has a word that no file can hold.
        if verdict.startswith("refused") and max(words, default=0) < 1 << 32:
            yield (RIGHTS, f"{name} at the entry ({verdict[8:]})", PLACES,
                   forged(patched(program, TEXT, struct.pack(f"<{len(words)}I", *words) + bytes(16))))

    # ## Invalid input

    front = "the front end refuses the source"
    yield INVALID, "an empty source", "the source is empty", built("")
    yield INVALID, "a source that isn't UTF-8", "the source isn't UTF-8", built(source.encode() + b"// \xff\n")
    yield INVALID, "a source that is too long", "input.rt has more than 65536 bytes", built(source + "//" + " " * 65536)
    yield INVALID, "a source with a brace too few", front, built(source.rstrip().rstrip("}"))
    yield INVALID, "a source without main", front, built(replaced(source, ("fn main", "fn start")))
    yield INVALID, "a main with a parameter", front, built(replaced(source, ("main()", "main(n: u8)")))
    yield INVALID, "a main with another result type", front, built(replaced(source, ("-> u8", "-> u16")))
    yield INVALID, "a clause that isn't understood", front, built(contract("ensures { result ≡ 42 ⊎ result ≡ 7 }"))
    yield INVALID, "a clause that names no number", "isn't `result ≡` and a number", built(contract("ensures { result < 43 }"))
    yield INVALID, "no promise to end", "main isn't `#[total]`", built(replaced(source, ("#[total]\n", "")))
    yield INVALID, "a mark on the whole crate", front, built("#![total]\n" + source)
    yield INVALID, "a sum that overflows", "AnTT refuses Certificate at", built(main("let x = 255u8; x + 43u8"))

    def link(name, to):
        def after(folder):
            (folder / name).rename(folder.parent / "kept")
            (folder / name).symlink_to(to)
        return after

    def pipe(folder):
        (folder / "program").unlink()
        os.mkfifo(folder / "program")

    garbage = b"".join(hashlib.sha256(bytes([i % 256, i // 256])).digest() for i in range(len(program) // 32))
    yield INVALID, "an empty program", "isn't an ELF file for 64-bit ARM", altered({"program": b""})
    yield INVALID, "a program cut in its headers", "the program is cut short", altered({"program": program[:300]})
    yield INVALID, "a program cut in its code", "the length of the generator's file", altered({"program": program[:70000]})
    yield INVALID, "a program with more at its end", "the length of the generator's file", altered({"program": program + bytes(8)})
    yield INVALID, "a program of random bytes", "isn't an ELF file for 64-bit ARM", altered({"program": garbage})
    yield (INVALID, "a program for another processor", "isn't an ELF file for 64-bit ARM",
           altered({"program": patched(program, 18, struct.pack("<H", 62))}))
    yield (INVALID, "a program with fewer segments", "2 loadable segments, not three",
           altered({"program": patched(program, 64 + 56 * 3, struct.pack("<I", 0))}))
    yield (INVALID, "random bytes in place of the code", PLACES,
           forged(patched(program, TEXT, garbage[:TEXT])))
    yield INVALID, "a report that isn't JSON", "report.json names no version", altered({"report.json": b"PASS\n"})
    yield INVALID, "a report in many brackets", "report.json names no version", altered({"report.json": b"[" * 60000})
    yield INVALID, "a report without a version", "report.json names no version", altered({"report.json": b"{}\n"})
    yield (INVALID, "a report with one more field", "noncanonical report.json",
           altered({"report.json": said(good, verdict="accepted")}))
    yield INVALID, "no proof", "no proof", altered(after=lambda folder: shutil.rmtree(folder / "proof"))
    yield (INVALID, "a proof with one module less", "no proof/Hints.antt",
           altered(after=lambda folder: (folder / "proof/Hints.antt").unlink()))
    yield (INVALID, "a proof with one module more", "also 'proof/Row.antt'",
           altered({"proof/Row.antt": b"axiom is_in_report : status \xe2\x89\xa1 43\n"}))
    yield INVALID, "a program that is a link", "program can't be read as a plain file", altered(after=link("program", "../kept"))
    yield INVALID, "a program that is a pipe", "program isn't a plain file", altered(after=pipe)
    yield INVALID, "a bundle that isn't there", "the bundle isn't a folder", lambda folder: ["run", folder / "bundle"]


def the_move(program):
    """The one instruction of main that makes its result, `mov` of 42 to a register."""
    code = struct.unpack_from("<16384I", program, TEXT)
    found = [word for word in code if word & 0x7fffffe0 == 0x52800000 | 42 << 5]
    if len(found) != 1: raise SystemExit(f"{len(found)} moves of 42")
    return struct.pack("<I", found[0])


def main(antt, tree, words):
    older = tree / "rattle/older"
    if older.exists(): shutil.rmtree(older)
    shutil.copytree(tree / "rattle/contract", older)
    # A mistake that an older theory could have had: it reads the digits of a clause to base nine, so that 46 is 42.
    path = older / "src/Contract.antt"
    path.write_text(replaced(path.read_text(), ("digits_from (10 * so_far", "digits_from (9 * so_far")))
    with tempfile.TemporaryDirectory(prefix="refuse-", dir=tree) as name:
        scratch = Path(name)
        tool = Tool(antt, tree, scratch)
        good, old = scratch / "good", scratch / "old"
        (scratch / "good.rt").write_text(SOURCE)
        (scratch / "old.rt").write_text(replaced(SOURCE, ("≡ 42", "≡ 46")))
        print("== What must pass", flush=True)
        tool.accepts("a build", "built good, status 42", "build", scratch / "good.rt", "-o", good)
        whole = contents(good)
        tool.accepts("its check", "checked good, status 42", "check", good, "--source", scratch / "good.rt")
        runs = scratch / "runs"
        runs.mkdir()
        tool.accepts("its run", "ran good, status 42", "run", good, "--runner", tool.runner(runs))
        started = (runs / "started").read_text().splitlines()
        place, digest = started[0].split()[:2]
        if len(started) != 1 or digest != hashlib.sha256(whole["program"]).hexdigest() or str(good) in place:
            raise SystemExit(f"FAIL the runner was given {started}")
        print("PASS the runner was started once, with a private copy of the checked bytes", flush=True)
        # The file is read once. A program that takes its place while the check runs is not the one that starts.
        swapped, swaps = scratch / "swapped", scratch / "swaps"
        shutil.copytree(good, swapped)
        swaps.mkdir()
        other = whole["program"]
        move = the_move(other)
        other = patched(other, other.index(move, TEXT), struct.pack("<I", struct.unpack("<I", move)[0] + (1 << 5)))
        works = lambda: set((tree / "rattle").glob("bundle-*"))
        before = works()
        command = [sys.executable, "-IB", HERE / "bundle.py", "run", swapped, "--runner", tool.runner(swaps)]
        with subprocess.Popen(command, env=tool.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as running:
            # The check's own folder appears after the bundle has been read.
            while not works() - before:
                if running.poll() is not None: raise SystemExit("FAIL the run ended before its check began")
                time.sleep(0.05)
            (swapped / "program").write_bytes(other)
            out, err = running.communicate(timeout=1800)
        started = (swaps / "started").read_text().split() if (swaps / "started").exists() else []
        if running.returncode or not out.startswith("PASS ran swapped, status 42") or err:
            raise SystemExit(f"FAIL a program swapped during the check\n{out}{err}")
        if len(started) < 2 or started[1] != hashlib.sha256(whole["program"]).hexdigest():
            raise SystemExit(f"FAIL the runner was given {started}, not the checked bytes")
        print("PASS the program was swapped during the check, and the checked bytes were started", flush=True)
        # The older theory takes the false claim, as a stale bundle has to show.
        tool.accepts("the older theory's build of a false claim", "built old, status 42", "build", scratch / "old.rt", "-o", old,
                     project="older")
        tool.accepts("the older theory's check of it", "checked old, status 42", "check", old, project="older")

        read = lambda folder: {name: (folder / name).read_bytes() for name in bundle.FILES}
        theory = bundle.Theory(antt, tree, "contract")
        forge = forger(theory, read(good)["check.log"].decode().splitlines()[2:])
        if forge(SOURCE, None) != read(good): raise SystemExit("FAIL what is made to fit isn't what the tool makes")
        print("== What must be refused", flush=True)
        table = [row for row in rows(read(good), read(old), forge, theory.version)
                 if not words or any(word in " ".join(row[:2]) for word in words)]
        with ThreadPoolExecutor(3) as pool:
            counts, bad = collections.Counter(), 0
            for kind, passed, line in pool.map(tool.refuses, table):
                print(line, flush=True)
                counts[kind] += passed
                bad += not passed
        # A program that ends with another status than the proved one is refused too, after its one run.
        code, out, _ = tool("run", good, "--runner", tool.runner(runs, 41))
        if (code, out) != (1, "REFUSED the program ended with 41, not 42\n"): raise SystemExit(f"FAIL a wrong status\n{out}")
        print("PASS refused, a run that ends with another status")
        if contents(good) != whole: raise SystemExit("FAIL the good bundle changed")
        left = [*scratch.glob(".*"), *(tree / "rattle").glob("bundle-*")]
        if left: raise SystemExit(f"FAIL left behind: {left}")
    shutil.rmtree(older)
    print(f"refused: {counts[PEERS]} of the peer's end-to-end cases, {counts[STALE]} stale versions, {counts[RIGHTS]} images with "
          f"bad rights, {counts[INVALID]} invalid inputs")
    if not words and counts[PEERS] != 14: raise SystemExit("FAIL not 14 end-to-end cases")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3:])
