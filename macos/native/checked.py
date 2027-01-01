#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check a checked Quick build: a verdict, then the normal Quick code generator.

The kit is assembled as proved.py assembles it. The specialized copies of a generic
function are the same instructions as in a normal Quick build. An accepted build records
that it used the compiler's default flags, names what its coverage is and lists what got
less. A build that allows no fallback refuses a function that Quick declines. Foreign input
and a changed proof publish nothing. A first run proves the whole standard library.
"""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import boundary
import proved

COVERAGE = "mac_follows_quick applies to these Quick objects only if they have a HasQuickForm."
# Quick takes no variable above 1 MiB, so it leaves this function to the baseline generator.
DECLINED = ("#[unconfined]\nfn main() -> u8 {",
            "#[inline(never)]\nfn large() -> u8 {\n    let bytes = [0u8; 2097152];\n"
            "    bytes[5]\n}\n\n#[unconfined]\nfn main() -> u8 {\n    println!(\"{}\", large());")
# Two copies of one generic function that stays a function of its own.
GENERIC = ("#[unconfined]\nfn main() -> u8 {",
           "#[inline(never)]\nfn pick<T: Copy>(first: T, second: T, take_first: bool) -> T {\n"
           "    if take_first {\n        first\n    } else {\n        second\n    }\n}\n\n"
           "#[unconfined]\nfn main() -> u8 {\n"
           "    println!(\"{} {}\", pick(21u32, 0, true), pick(1u64, 2, false));")
FOREIGN = ("#[unconfined]\nfn main() -> u8 {",
           "unsafe extern \"C\" {\n    fn getpid() -> i32;\n}\n\n#[unconfined]\nfn main() -> u8 {\n"
           "    println!(\"{}\", unsafe { getpid() });")


def copies(image):
    """The instructions of every copy of `pick`, without addresses."""
    def tool(*args):
        return subprocess.run(["/usr/bin/xcrun", *args, image], capture_output=True, text=True,
                              check=True).stdout

    bodies = []
    for symbol in tool("llvm-nm", "--print-size").splitlines():
        if not symbol.endswith(" app::pick"):
            continue
        start, size = (int(word, 16) for word in symbol.split()[:2])
        text = tool("llvm-objdump", "-d", "--no-show-raw-insn", f"--start-address={start}",
                    f"--stop-address={start + size}")
        bodies.append([re.sub(r"0x[0-9a-f]+ <", "<", line.split(":", 1)[1].strip())
                       for line in text.splitlines() if re.match(r" *[0-9a-f]+:", line)])
    return sorted(bodies)


def policy(kit, work, cache):
    """The verdict's image against the image of a normal Quick build of the same sources."""
    project = work / "policy-project"
    shutil.copytree(proved.PROJECT, project)
    main_rt = project / "src/main.rt"
    main_rt.write_text(main_rt.read_text().replace(*GENERIC))
    script = (
        "import subprocess, sys; from pathlib import Path\n"
        "kit, work, source, cache = map(Path, sys.argv[1:])\n"
        "sys.path[:0] = [str(kit / 'share/rattle/host'), str(kit / 'share/rattle/macos')]\n"
        "import build, cross, proof_cache\n"
        "crates = build.roots(source)\n"
        "build.link_verdict(work, work / 'program', crates, {}, False, None, cache / 'v1', 'quick', False)\n"
        "args = [build.COMPILER, 'build', '--unproved', '--threads', '4', '--target', 'aarch64-linux',\n"
        "        '--library-crates', ','.join(n for n, _, _ in crates if n in cross.LIBRARY),\n"
        "        '--crate-name', crates[-1][0], '--output', work / 'normal.elf']\n"
        "args += [n + '=' + ','.join([str(p), *d]) for n, p, d in crates]\n"
        "subprocess.run(args, cwd=work, check=True)\n")
    (cache / "v1").mkdir(parents=True, mode=0o700, exist_ok=True)
    images = work / "policy"
    images.mkdir()
    subprocess.run([Path(sys.executable).resolve(), "-IB", "-c", script, kit, images,
                    project / "app.crates", cache], check=True, stdin=subprocess.DEVNULL,
                   env={"PATH": ""})
    checked, normal = copies(images / "image.elf"), copies(images / "normal.elf")
    if len(checked) != 2 or checked != normal:
        raise ValueError(f"the specialized copies differ: {checked} and {normal}")
    return len(checked)


def check(prefix, cache):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        cache = cache or work / "cache"
        cache.mkdir(parents=True, mode=0o700, exist_ok=True)
        # A kept cache holds its kit too: the library's records name the kit's files.
        shutil.rmtree(cache / "kit-work", ignore_errors=True)
        (cache / "kit-work").mkdir()
        kit = proved.assemble(prefix, cache / "kit-work")
        specialized = policy(kit, work, cache)

        def build(name, change=None, flags=()):
            project = work / f"{name}-project"
            shutil.copytree(proved.PROJECT, project)
            if change:
                file, old, new = change
                text = (project / file).read_text()
                if text.count(old) != 1:
                    raise ValueError("the control's text is gone")
                (project / file).write_text(text.replace(old, new))
            return subprocess.run(
                [Path(sys.executable).resolve(), "-IB", kit / "share/rattle/host/build.py",
                 project / "app.crates", "--prove", "--quick", *flags, "-o", work / name,
                 "--record", work / f"{name}.json"],
                capture_output=True, stdin=subprocess.DEVNULL,
                env={"PATH": "", "RATTLE_PROOF_CACHE": str(cache)})

        def accepted(name, *args, **kwargs):
            result = build(name, *args, **kwargs)
            if result.returncode:
                raise ValueError(f"{name}: {result.stderr.decode()[-3000:]}")
            record = json.loads((work / f"{name}.json").read_text())
            if record["compiled_by"] != "rattle-host verdict" or record["coverage"] != COVERAGE \
                    or COVERAGE.encode() not in result.stderr \
                    or record["inputs"]["image"] == record["inputs"]["verdict.mir"]:
                raise ValueError(f"{name}: unexpected report {record}")
            return record

        def refused(name, reason, *args, **kwargs):
            """The first line of the refusal that names its reason."""
            result = build(name, *args, **kwargs)
            if not result.returncode or (work / name).exists() or (work / f"{name}.json").exists():
                raise ValueError(f"{name} was published")
            text = result.stderr.decode(errors="replace")
            lines = text.splitlines()
            found = [i for i, line in enumerate(lines) if reason in line]
            if not found:
                raise ValueError(f"{name}: refused without naming {reason}:\n{text[-4000:]}")
            errors = [line for line in lines[:found[0] + 1] if line.startswith(("error", "rattle-mac"))]
            where = lines[found[0]].strip()
            return f"{errors[-1]} [{where}]" if errors and errors[-1] != where else where

        record = accepted("hello")
        if boundary.run(work / "hello").stdout != b"Hello from ARM64\n":
            raise ValueError("unexpected output")

        less = accepted("less", ("src/main.rt", *DECLINED))["fallbacks"]
        if not any("large" in line for line in less):
            raise ValueError(f"the declined function isn't named: {less}")
        fallback = refused("strict", "app::large", ("src/main.rt", *DECLINED), ["--no-fallback"])
        foreign = refused("foreign", "getpid", ("src/main.rt", *FOREIGN))
        changed = refused("changed", "Lib.antt", ("proofs/Lib.antt", "omega", "tt"))
        print(f"PASS {specialized} specialized copies equal a normal Quick build's; "
              f"Quick build of a verified program, {len(record['fallbacks'])} fallbacks; "
              f"report: {COVERAGE} A declined function was named, {len(less)} fallbacks\n"
              f"refused with --no-fallback: {fallback}\nrefused foreign input: {foreign}\n"
              f"refused changed proof: {changed}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="an installed kit with the hosted compiler")
    parser.add_argument("--cache", type=Path, help="keep library proofs in this folder")
    args = parser.parse_args()
    try:
        check(args.prefix.resolve(), args.cache and args.cache.resolve())
    except (ValueError, OSError) as error:
        parser.exit(1, f"checked: {error}\n")


if __name__ == "__main__":
    main()
