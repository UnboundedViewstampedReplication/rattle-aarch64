#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Race the tests of litmus.py on this machine, as compiled and with their order taken away.

    run.py OUT --host .../rattle-host     builds with Quick and O3 on an Apple Silicon Mac, and runs there
    run.py OUT --programs DIRECTORY       runs the ARM64 Linux programs that a Mac built

The Mac build leaves its Linux programs in OUT/linux. OUT gets results.json.
The weakened programs exist only while they run, for a quarter of the rounds.
"""

import argparse
from collections import Counter
import hashlib
import json
import lzma
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "macos"), str(HERE.parents[1] / "macos/bootstrap"), str(HERE.parent / "atomics")]
import litmus
from order import Code

WEAKENED = {"first": (0,), "second": (1,), "both": (0, 1)}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def said(*command):
    return subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True).stdout.strip()


def hardware():
    load = [round(it, 1) for it in os.getloadavg()]
    if platform.system() == "Darwin":
        cores = [int(said("sysctl", "-n", f"hw.perflevel{i}.logicalcpu")) for i in (0, 1)]
        return {"processor": said("sysctl", "-n", "machdep.cpu.brand_string"), "system": f"macOS {platform.mac_ver()[0]}",
                "cores": f"{cores[0]} performance, {cores[1]} efficiency", "load": load}
    facts = Path("/proc/cpuinfo").read_text()
    parts = Counter(zip(re.findall(r"CPU implementer\s*: (\w+)", facts), re.findall(r"CPU part\s*: (\w+)", facts)))
    model = re.search(r"Model name:\s*(.*)", said("lscpu"))
    return {"processor": model.group(1) if model else "unknown",
            "parts": {f"implementer {maker}, part {part}": count for (maker, part), count in sorted(parts.items())},
            "system": f"Linux {platform.release()}", "cores": str(os.cpu_count()), "load": load}


def build(options):
    """Gives (generator, Linux program, Mac program) for each generator."""
    from run import build as build_atomics  # The one of arm64-evidence/atomics.
    source = options.out / "litmus.rt"
    source.write_text(litmus.program())
    (options.out / "linux").mkdir(exist_ok=True)
    for mode in options.only:
        elf, mac = options.out / f"{mode}.elf", options.out / f"{mode}.mac"
        for old in (elf, mac):
            old.unlink(missing_ok=True)
        build_atomics(options, mode, source, elf, mac)
        (options.out / "linux" / f"{mode}.xz").write_bytes(lzma.compress(elf.read_bytes(), preset=9))
        yield mode, elf, mac


def unpack(options, work):
    for packed in sorted(options.programs.glob("*.xz")):
        elf = work / packed.stem
        elf.write_bytes(lzma.decompress(packed.read_bytes()))
        elf.chmod(0o755)
        yield packed.stem, elf, None


def weaken(code, changes, mac, output):
    """The program that runs here, with other words in the functions under test."""
    if mac is None:
        code.fixture(changes, output)
        return
    import validate
    starts = {name: at for name, at, _ in validate.symbols(code.path)}
    names = sorted({max((at, name) for name, at in starts.items() if at <= address)[1] for address in changes})
    offsets = validate.check(code.path, mac, names)
    data = bytearray(mac.read_bytes())
    for address, word in changes.items():
        name = max((at, name) for name, at in starts.items() if at <= address)[1]
        at = offsets[name] + address - starts[name]
        data[at:at + 4] = word.to_bytes(4, "little")
    output.write_bytes(data)
    output.chmod(0o755)
    subprocess.run(["codesign", "--force", "--sign", "-", output], check=True, stderr=subprocess.DEVNULL)


def add(total, more):
    """Joins the results of two runs."""
    for name, new in more.items():
        old = total.setdefault(name, {"pairs": 0, "interleavings": dict.fromkeys(new["interleavings"], 0), "witnesses": {}})
        old["pairs"] += new["pairs"]
        for code, count in new["interleavings"].items():
            old["interleavings"][code] += count
        for code, seen in new["witnesses"].items():
            old["witnesses"].setdefault(code, {"count": 0, "first": seen["first"]})["count"] += seen["count"]


def measure(options, mode, elf, mac, save):
    """Races the program until it has all repeats or no time is left. `save` gets the results after each repeat."""
    code, out = Code(elf), {"generator": mode, "linux": digest(elf)} | ({"mac": digest(mac)} if mac else {})
    tests = {name: {"in_order": [code.is_kept(name, side) for side in (0, 1)],
                    "code": [", ".join(code.instructions(name, side)) for side in (0, 1)]} for name in litmus.NAMES}
    with tempfile.TemporaryDirectory(dir=options.out) as folder:
        programs, altered = {"compiled": mac or elf}, {}
        for way, sides in WEAKENED.items():
            changes, altered[way] = {}, {}
            for name in litmus.NAMES:
                if name.endswith("plain"):
                    continue
                words = [code.weakened(name, side) for side in sides]
                altered[way][name] = sum(map(len, words))
                changes.update({at: word for part in words for at, word in part.items()})
            programs[way] = Path(folder) / way
            weaken(code, changes, mac, programs[way])
        found, end = {way: {} for way in programs}, time.monotonic() + 60 * options.minutes
        for repeat in range(options.repeats):
            for way, program in programs.items():
                seed = 1 + options.repeats * list(programs).index(way) + repeat
                rounds = options.rounds if way == "compiled" else options.rounds // 4
                run = subprocess.run([program, str(rounds), str(seed)], check=True, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, text=True, timeout=3000)
                seen = litmus.judge(run.stdout)
                for result in seen.values():
                    for witness in result["witnesses"].values():
                        witness["first"] = f"seed {seed}, round {witness.pop('first_round')}"
                add(found[way], seen)
            for name, test in tests.items():
                test |= found["compiled"][name]
                test["weakened"] = {way: {"words": altered[way][name], "pairs": found[way][name]["pairs"],
                                          "witnesses": found[way][name]["witnesses"]}
                                    for way in WEAKENED if name in altered[way]}
            out |= {"repeats": repeat + 1, "load_after": round(os.getloadavg()[0], 1), "tests": tests}
            save(out)
            if time.monotonic() > end:
                break
    return out


def count(result):
    return sum(it["count"] for it in result["witnesses"].values())


def judge(program):
    """Prints a table. Gives what is wrong, and the tests that show no reordering here even without their order."""
    wrong, blind = [], []
    print(f"\n{program['generator']}\n{'test':16} {'order':8} {'pairs':>11} {'witnesses':>10}   weakened: first, second, both")
    for name, test in program["tests"].items():
        is_kept = all(test["in_order"])
        weak = ", ".join(str(count(it)) for it in test["weakened"].values())
        print(f"{name:16} {'yes' if is_kept else 'no':8} {test['pairs']:11,} {count(test):10,}   {weak}")
        if is_kept and count(test):
            wrong.append(f"{name} has a witness that Arm forbids")
        if not is_kept and not name.endswith("plain"):
            wrong.append(f"{name} is not compiled in order")
        if not name.endswith("plain") and not any(map(count, test["weakened"].values())):
            blind.append(name)
    print("wrong: " + ("; ".join(wrong) or "nothing"))
    print("no reordering even without their order: " + (", ".join(blind) or "none"))
    return wrong, blind


def written(results):
    """JSON with one line for each test."""
    rest = {key: value for key, value in results.items() if key != "programs"}
    text = json.dumps(rest)[:-1] + ', "programs": ['
    for i, program in enumerate(results["programs"]):
        lines = ",\n  ".join(f"{json.dumps(name)}: {json.dumps(test)}" for name, test in program["tests"].items())
        rest = {key: value for key, value in program.items() if key != "tests"}
        text += ("," if i else "") + "\n " + json.dumps(rest)[:-1] + ', "tests": {\n  ' + lines + "}}"
    return text + "]}\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path)
    parser.add_argument("--host", type=Path)
    parser.add_argument("--programs", type=Path)
    parser.add_argument("--only", nargs="+", choices=("quick", "o3"), default=("quick", "o3"), help="for --host")
    parser.add_argument("--rounds", type=int, default=5_000, help="of 128 pairs each")
    parser.add_argument("--repeats", type=int, default=20)
    parser.add_argument("--minutes", type=float, default=30, help="after which a program gets no further repeat")
    options = parser.parse_args()
    if bool(options.programs) == bool(options.host):
        parser.error("give --host or --programs")
    options.out = options.out.resolve()
    options.out.mkdir(parents=True, exist_ok=True)
    results = {"hardware": hardware(), "rounds": options.rounds, "programs": []}
    print(json.dumps(results["hardware"]))
    if options.host:
        results["rattle-host"] = digest(options.host)
    is_wrong = False
    with tempfile.TemporaryDirectory(dir=options.out) as folder:
        for mode, elf, mac in unpack(options, Path(folder)) if options.programs else build(options):
            done = results["programs"]

            def save(program):
                results["programs"] = [*done, program]
                (options.out / "results.json").write_text(written(results))

            program = measure(options, mode, elf, mac, save)
            wrong, program["never_reordered"] = judge(program)
            is_wrong |= bool(wrong)
            save(program)
            sys.stdout.flush()
    return 1 if is_wrong else 0


if __name__ == "__main__":
    sys.exit(main())
