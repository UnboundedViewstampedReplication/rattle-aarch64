#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a diamond of crates one at a time and four at a time, with the kit's real compiler."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent

# Stands in for the compiler: it notes when each step ran and leaves the work to the real one.
RECORD = """#!{python}
import json, subprocess, sys, time
name = sys.argv[sys.argv.index("--crate-name") + 1]
start = time.time()
status = subprocess.call([{compiler!r}, *sys.argv[1:]])
with open({log!r}, "a") as log:
    log.write(json.dumps([name, sys.argv[1], start, time.time()]) + "\\n")
sys.exit(status)
"""

SOURCES = {
    "diamond.crates": "base base.rt std\nleft left.rt std base\nright right.rt std base\n"
                      "app app.rt std left right\n",
    "base.rt": "pub fn one() -> u32 { 1 }\n",
    "left.rt": "pub fn value() -> u32 { base::one().wrapping_add(20) }\n",
    "right.rt": "pub fn value() -> u32 { base::one().wrapping_add(19) }\n",
    "app.rt": 'fn main() { println!("{}", left::value().wrapping_add(right::value())); }\n',
}


def build(prefix, work, label, jobs):
    """Returns the result, the program's path and when each crate's compiler ran."""
    folder = work / label
    log = folder / "steps.jsonl"
    (folder / "kit/bin").mkdir(parents=True)
    wrapper = folder / "kit/bin/rattle-bootstrap"
    wrapper.write_text(RECORD.format(python=sys.executable, log=str(log),
                                     compiler=str(prefix / "bin/rattle-bootstrap")))
    wrapper.chmod(0o700)
    (folder / "kit/bin/rattle-native").symlink_to(prefix / "bin/rattle-native")
    (folder / "kit/lib").symlink_to(prefix / "lib")
    result = subprocess.run([sys.executable, "-B", HERE / "build.py", folder / "kit",
                             work / "diamond.crates", "-o", folder / "program", "--jobs", str(jobs)],
                            capture_output=True, text=True, stdin=subprocess.DEVNULL)
    times = {}
    for line in log.read_text().splitlines():
        name, step, start, end = json.loads(line)
        if step != "link":
            first, last = times.get(name, (start, end))
            times[name] = (min(first, start), max(last, end))
    return result, folder / "program", times


def overlap(a, b):
    return min(a[1], b[1]) - max(a[0], b[0])


def check(prefix):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        for name, text in SOURCES.items():
            (work / name).write_text(text)
        programs = []
        for label, jobs in (("serial", 1), ("parallel", 4)):
            result, program, times = build(prefix, work, label, jobs)
            if result.returncode:
                raise ValueError(f"{label} build failed\n{result.stderr[-2048:]}")
            said = subprocess.run([program], capture_output=True, text=True, check=True).stdout
            if said != "41\n":
                raise ValueError(f"{label}: expected 41, got {said!r}")
            base, left, right, app = (times[n] for n in ("base", "left", "right", "app"))
            if not (base[1] <= min(left[0], right[0]) and max(left[1], right[1]) <= app[0]):
                raise ValueError(f"{label}: a crate started before its dependency ended: {times}")
            shared = overlap(left, right)
            if (shared > 0) != (jobs > 1):
                raise ValueError(f"{label}: left and right overlapped for {shared:.2f} s")
            print(f"PASS {label}: left and right " + (f"overlapped for {shared:.1f} s" if jobs > 1
                  else "ran one after the other") + ", base first, app last, printed 41", flush=True)
            programs.append(program.read_bytes())
        if programs[0] != programs[1]:
            raise ValueError("the serial and the parallel program differ")
        print(f"PASS both programs are the same {len(programs[0])} bytes", flush=True)

        (work / "left.rt").write_text("pub fn value() -> u32 { base::one().wrapping_add(true) }\n")
        result, program, times = build(prefix, work, "failing", 4)
        if result.returncode != 1 or os.path.lexists(program) or "app" in times \
                or "left.rt:1" not in result.stderr or "crate left" not in result.stderr:
            raise ValueError(f"failing build: status {result.returncode}, ran {sorted(times)}\n"
                             f"{result.stderr[-2048:]}")
        print("PASS wrong type in left: status 1, no program, app never started", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="an installed native kit")
    check(parser.parse_args().prefix.resolve(strict=True))
