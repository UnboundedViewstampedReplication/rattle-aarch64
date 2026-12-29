#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check what is reported about checked O3 builds.

The kit is assembled as proved.py assembles it. An eligible program's record names the
checked MIR, the image and the writer of the try that succeeded. A program that starts
threads is excluded by name, and so is an executable that links a foreign C object, which
both run. No program is known to make O3 retry, so the retry takes two compilers with one line of
compiler/backend/aarch64/build/src/lib.rt replaced, both with the kit compiler's version
text. RETRYING fails its first try, as tests/o3_retries/injected.py does, and so gives up
emptying unused statics. WITHOUT gives that up before the first try. Each builds the program
from the start in its own copy of the kit, since one build of the compiler can't read another's
proof files. A first run proves the whole standard library.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import boundary
import proved
import report

THEOREM = "mac_fair_built_beside applies under premises that report.py names."
NAMED = "loaded program: " + report.THEOREMS["o3"]
FOREIGN = """#include <unistd.h>
__attribute__((constructor)) static void foreign(void) { write(2, "foreign\\n", 8); }
"""


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def mixed(kit, work, source):
    """A build beside the checked route: the program's O3 code and a C object, linked by Apple."""
    object_file = work / "foreign.o"
    (work / "foreign.c").write_text(FOREIGN)
    boundary.must("/usr/bin/xcrun", "clang", "-arch", "arm64", "-mmacosx-version-min=26.0",
                  "-c", work / "foreign.c", "-o", object_file)
    script = (
        "import subprocess, sys; from pathlib import Path\n"
        "kit, work, source = map(Path, sys.argv[1:4])\n"
        "sys.path[:0] = [str(kit / 'share/rattle/host'), str(kit / 'share/rattle/macos')]\n"
        "import build, cross\n"
        "crates = build.roots(source)\n"
        "args = [build.COMPILER, 'build', '--unproved', '-O3', '--whole-program', '--threads', '4',\n"
        "        '--target', 'aarch64-macos', '--library-crates',\n"
        "        ','.join(n for n, _, _ in crates if n in cross.LIBRARY),\n"
        "        '--crate-name', crates[-1][0], '--output', work / 'mixed.s']\n"
        "args += [n + '=' + ','.join([str(p), *d]) for n, p, d in crates]\n"
        "subprocess.run(args, cwd=work, check=True)\n")
    subprocess.run([Path(sys.executable).resolve(), "-IB", "-c", script, kit, work, source],
                   check=True, stdin=subprocess.DEVNULL)
    image = work / "mixed.s"
    text = image.read_text()
    image.write_text(f"// link: {object_file}\n{text}")
    boundary.must("/bin/sh", boundary.ROOT / "rattle/compiler/backend/aarch64/macos/link.sh",
                  image, work / "mixed")
    return work / "mixed", object_file


UNUSED = """static UNUSED: [u8; 64] = [7; 64];

#[unconfined]
fn main() -> u8 {
    println!("42");
    0
}
"""
# The checked build of a kit's driver, as `rattle-mac --prove` makes it.
DRIVER = """
import json, sys; from pathlib import Path
kit, work, source = map(Path, sys.argv[1:4])
level = sys.argv[4]
sys.path[:0] = [str(kit / 'share/rattle/host'), str(kit / 'share/rattle/macos')]
import build, proof, proof_cache
if len(sys.argv) > 5:
    proof.LEVELS[level] = tuple(sys.argv[5:])
record = build.link_verdict(work, work / 'program', build.roots(source), {}, False, None,
                            proof_cache.directory(), level, False)
print(json.dumps(record))
"""


def errors(stderr):
    """What the compiler said, not the command that failed."""
    said = stderr.decode()
    return said[said.find("\\nerror"):][:3000] if "\\nerror" in said else said[-3000:]


def driven(kit, folder, source, cache, level, *settings):
    """A checked build by a kit's driver: its record and its executable."""
    folder.mkdir()
    result = subprocess.run(
        [Path(sys.executable).resolve(), "-IB", "-c", DRIVER, kit, folder, source, level,
         *settings], capture_output=True, stdin=subprocess.DEVNULL,
        env={"PATH": "", "RATTLE_PROOF_CACHE": str(cache)})
    if result.returncode:
        raise ValueError(f"{folder.name}: {errors(result.stderr)}")
    return json.loads(result.stdout.decode().splitlines()[-1]), folder / "program"


def rebuilt(kit, cache, name, compiler):
    """A copy of the kit with another compiler, at a path that stays, so its proofs are reused."""
    place = cache / f"kit-{name}"
    shutil.rmtree(place, ignore_errors=True)
    shutil.copytree(kit, place, symlinks=True)
    shutil.copy(compiler, place / "bin/rattle-host")
    return place


def retry(kit, work, cache, retrying, without, level="o3"):
    """The record of a retried build names the MIR of the try that succeeded."""
    source = work / "unused.rt"
    source.write_text(UNUSED)
    records = {}
    for name, compiler in (("first", None), ("retried", retrying), ("without", without)):
        own = rebuilt(kit, cache, name, compiler) if compiler else kit
        record, program = driven(own, work / name, source, cache, level)
        records[name] = record
        if record["inputs"]["output"] != digest(program):
            raise ValueError(f"the {name} build names another executable: {record}")
        ran = boundary.run(program)
        if ran.returncode or ran.stdout != b"42\n":
            raise ValueError(f"the {name} build's program: {ran}")
    first, retried, never = (records[n] for n in ("first", "retried", "without"))
    lost = "the library isn't optimized" if level == "quick" else "unused statics keep their bytes"
    if (first["attempt"], retried["attempt"], never["attempt"]) != (1, 2, 1) \
            or lost not in retried["retries"][0]:
        raise ValueError(f"attempts and retries: {records}")
    if len({r["inputs"]["verdict.mir"] for r in records.values()}) != 1:
        raise ValueError(f"the builds didn't check the same MIR: {records}")
    # A retried Quick build leaves the library unoptimized and gives no transformed MIR.
    bound = "image" if level == "quick" else "transformed.mir"
    hashes = [r["inputs"][bound] for r in (first, retried, never)]
    if hashes[1] == hashes[0] or hashes[1] != hashes[2]:
        raise ValueError(f"not the {bound} of the try that succeeded: {hashes}")
    return retried


def check(prefix, cache, retrying, without):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        cache = cache or work / "cache"
        # A proof is reused only for a kit at the same path, so the kit is kept beside the cache.
        cache.mkdir(mode=0o700, exist_ok=True)
        place = cache / "kit-work"
        shutil.rmtree(place, ignore_errors=True)
        place.mkdir()
        kit = proved.assemble(prefix, place)

        def build(name, source, root):
            result = subprocess.run(
                [Path(sys.executable).resolve(), "-IB", kit / "share/rattle/host/build.py",
                 source, "--prove", "--o3", "-o", work / name, "--record", work / f"{name}.json"],
                capture_output=True, stdin=subprocess.DEVNULL,
                env={"PATH": "", "RATTLE_PROOF_CACHE": str(cache)})
            if result.returncode:
                raise ValueError(f"{name}: {result.stderr.decode()[-3000:]}")
            record = json.loads((work / f"{name}.json").read_text())
            expected = {"compiler": kit / "bin/rattle-host", "linker": kit / "bin/rattle-native",
                        "output": work / name, "source/app": root}
            if any(record["inputs"][key] != digest(path) for key, path in expected.items()) \
                    or record["coverage"] != THEOREM:
                raise ValueError(f"{name}: unexpected record {record}")
            if "transformed.mir" not in record["inputs"]:
                raise ValueError("the kit's compiler has no --transformed: build one from this source")
            return record

        hello = build("hello", proved.PROJECT / "app.crates", proved.PROJECT / "src/main.rt")
        lines = report.report(hello, work / "hello")
        if any(line.startswith("excluded") for line in lines) \
                or lines[-3:] != [NAMED, report.NAMED["o3"], report.TRUSTED_O3]:
            raise ValueError(f"an eligible build: {lines}")

        source = boundary.ROOT / "macos/hostcompare/threads.rt"
        threads = build("threads", source, source)
        result = subprocess.run([work / "threads"], capture_output=True, timeout=120)
        if result.returncode != 5 or b"sum 28" not in result.stdout:
            raise ValueError(f"the threaded program: {result}")
        said = report.report(threads, work / "threads")
        if not any(line.endswith("starts a thread") for line in said) \
                or not any(line.startswith("loaded program: not covered: it starts a thread")
                           for line in said):
            raise ValueError(f"no thread exclusion: {threads}")

        # Another O3 build of the same program, linked after one word of its image is changed.
        driven(kit, work / "other", proved.PROJECT / "app.crates", cache, "o3")
        image = work / "other/image.elf"
        words = bytearray(image.read_bytes())
        words[len(words) // 2 & ~3] ^= 1
        image.write_bytes(words)
        boundary.must(kit / "bin/rattle-native", "--image", image, "-o", work / "changed")
        said = report.report(hello, work / "changed")
        if said != ["excluded: no record's successful try wrote this executable",
                    "loaded program: not covered: no record's successful try wrote it"]:
            raise ValueError(f"a changed image: {said}")

        program, object_file = mixed(kit, work, boundary.ROOT / "macos/hello.rt")
        result = boundary.run(program)
        refused = report.report(hello, program, [object_file])
        if b"foreign" not in result.stderr or refused[:2] != [
                "excluded: foreign object foreign.o",
                "excluded: no record's successful try wrote this executable"] \
                or not refused[-1].startswith("loaded program: not covered: it links a foreign object"):
            raise ValueError(f"the mixed build: {result} {refused}")

        retried = retry(kit, work, cache, retrying, without)["inputs"]["transformed.mir"]

        print(f"PASS eligible hello: {len(hello['fallbacks'])} fallbacks, try {hello['attempt']}; "
              f"{THEOREM}\nexcluded: threads started by {threads['thread_starts']}; it ran\n"
              f"excluded: the mixed build with a foreign object ran and got no claim\n"
              f"excluded: another build's image with one word changed gets no claim\n"
              f"retried: try 2 wrote transformed MIR {retried[:16]}, which isn't try 1's and is "
              f"that of a build that never empties statics")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="an installed kit with the hosted compiler")
    for name, what in (("retrying", "fails its first try"), ("without", "never empties statics")):
        parser.add_argument(f"--{name}", type=Path, required=True,
                            help=f"the kit's compiler rebuilt so that it {what}")
    parser.add_argument("--cache", type=Path, help="keep library proofs in this folder")
    args = parser.parse_args()
    try:
        check(args.prefix.resolve(), args.cache and args.cache.resolve(),
              str(args.retrying.resolve(strict=True)), str(args.without.resolve(strict=True)))
    except (ValueError, OSError) as error:
        parser.exit(1, f"reported: {error}\n")


if __name__ == "__main__":
    main()
