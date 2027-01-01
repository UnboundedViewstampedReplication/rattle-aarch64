#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the certificate of each case in cases.txt, make its image again, and see what is refused.

usage: check.py ANTT TREE    TREE is the folder that ../contract/tree.sh prepares

The proofs are those of ../contract/theory with Exits, and only the data in the case's own folder differs."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib
import os
import re
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "contract"))
from altered import IMAGE, LIMITS, PROGRAM, control

DATA = ["Given", "Lowered", "Hints", "Pieces"]
CONTRACT = HERE.parent / "contract"
CASES = [line.split() for line in (HERE / "cases.txt").read_text().splitlines() if line and line[0] != "#"]
ROW = """-- SPDX-License-Identifier: Apache-2.0

-- What cases.txt says of this case.

from BoundImage.Certificate use status
from std.Path use refl, ◌≡◌

pub is_in_table : status ≡ {}
is_in_table = refl
"""


def project(root, folder, case, status, here):
    """The project `contract` with the data of the case in the folder `here` instead of its own."""
    src = root / folder / "src"
    src.mkdir(parents=True)
    shutil.copy(root / "contract/antt-project.json", root / folder)
    shutil.copy(root / "contract/src/Reads.antt", src)
    for path in [*CONTRACT.glob("theory/*.antt"), HERE / "Exits.antt", *(here / case / f"{module}.antt" for module in DATA)]:
        shutil.copy(path, src)
    (src / "Row.antt").write_text(ROW.format(status))
    (src / "Lib.antt").write_text("".join(f"pub mod {path.stem}\n" for path in sorted(src.glob("*.antt"))))
    return src


def check(antt, root, folder, module, env, jobs):
    run = subprocess.run([antt, "check", *LIMITS[:-1], jobs, f"{folder}/src/{module}.antt"], cwd=root, env=env,
                         capture_output=True, text=True)
    out = run.stdout + run.stderr
    found = re.search(rf"^{folder}/src/{module}\.antt: ([1-9]\d*) declaration\(s\) admitted, 0 rejected, 0 with holes", out, re.M)
    if run.returncode or not found or re.search(r"^axiom |rests on.*axiom", out, re.M):
        raise SystemExit(f"{folder}, {module}: not accepted\n{out[-3000:]}")
    return int(found[1])


def certified(antt, tree, env, jobs, case, status, digest, here=HERE):
    root = tree / "rattle"
    src = project(root, f"case-{case}", case, status, here)
    counts = [check(antt, root, f"case-{case}", module, env, jobs) for module in ["Certificate", "Exits", "Row"]]
    image = tree / f"image-{case}"
    subprocess.run([sys.executable, "-I", HERE.parents[1] / "loop/literal.py", "write", src / "Pieces.antt", image], check=True)
    if hashlib.sha256(image.read_bytes()).hexdigest() != digest:
        raise SystemExit(f"{case}: the image in the proof has another digest")
    return f"PASS {case}: certified, status {status}, {'+'.join(map(str, counts))} declarations"


def remade(antt, tree, env, case, status, here=HERE):
    folder = f"again-{case}"
    src = project(tree / "rattle", folder, case, status, here)
    for module in DATA:
        (src / f"{module}.antt").unlink()
    run = subprocess.run(["bash", CONTRACT / "make.sh", tree, folder, here / case / f"{case}.rt", "main", tree / folder],
                         env=dict(env, JOBS="2"), capture_output=True, text=True)
    if run.returncode:
        raise SystemExit(f"{case}: cannot be made again\n{run.stdout}{run.stderr}")
    if (tree / folder / "file").read_bytes() != (tree / f"image-{case}").read_bytes():
        raise SystemExit(f"{case}: another image when made again")
    for module in DATA:
        if (src / f"{module}.antt").read_bytes() != (here / case / f"{module}.antt").read_bytes():
            raise SystemExit(f"{case}: another {module} when made again")
    return f"PASS {case}: the program, the hints and the image are the same when they are made again"


def controls():
    """For each case a false postcondition, and the image of the case before it. The last ones change what the body does."""
    source = {case: (HERE / case / f"{case}.rt").read_text() for case, *_ in CASES}
    data = lambda case, module: (HERE / case / f"{module}.antt").read_text()
    of = lambda case: (f"case-{case}", source[case], f"image-{case}")
    for (case, status, _), (other, *_) in zip(CASES, CASES[-1:] + CASES):
        clause = f"result ≡ {status}"
        yield (f"{case}, a false postcondition", {"meets_contract"}, [(clause, f"result ≡ {int(status) + 1}")], "main", PROGRAM,
               {}, None, of(case))
        theirs = {module: [(data(case, module), data(other, module))] for module in ["Hints", "Pieces"]}
        yield f"{case}, the image of {other}", {"is_the_generator's"}, (), "main", "text", theirs, None, of(case)
    yield ("comparison, the other way round, all made again", {"meets_contract"}, [("4u8 < 8u8", "8u8 < 4u8")], "main", IMAGE, {},
           None, of("comparison"))
    yield ("local, a product that overflows, all made again", {"returns_byte", "is_byte", "meets_contract"},
           [("x * 4u8", "x * 40u8")], "main", IMAGE, {}, None, of("local"))
    stops = {"returns_byte", "is_byte", "meets_contract"}
    yield ("gcd_252_105, a loop that divides by zero, all made again", stops, [("while b != 0", "while a != 0")], "main", IMAGE,
           {}, None, of("gcd_252_105"))
    yield ("sum_to_10, one round more, all made again", {"meets_contract"}, [("i < n", "i <= n")], "main", IMAGE, {}, None,
           of("sum_to_10"))
    yield ("sum_to_10, a sum that overflows in the loop, all made again", stops, [("triangle(10)", "triangle(23)")], "main",
           IMAGE, {}, None, of("sum_to_10"))
    yield ("sum_to_7, a loop that never ends, all made again", stops, [("i = i + 1", "i = i + 0")], "main", IMAGE, {}, None,
           of("sum_to_7"))


if __name__ == "__main__":
    antt, tree = (Path(arg).resolve() for arg in sys.argv[1:3])
    env = dict(os.environ, ANTT=str(antt), ANTT_CACHE_DIR=str(tree / "cache"), LC_ALL="C.UTF-8")
    print("== The certificates", flush=True)
    # The first run checks all that the cases share, and the others take that from its cache.
    print(certified(antt, tree, env, "4", *CASES[0]), flush=True)
    with ThreadPoolExecutor(3) as pool:
        for line in pool.map(lambda row: certified(antt, tree, env, "2", *row), CASES[1:]): print(line, flush=True)
        print("== Made again", flush=True)
        for line in pool.map(lambda row: remade(antt, tree, env, *row[:2]), CASES): print(line, flush=True)
        print("== Altered", flush=True)
        results = list(pool.map(lambda row: control(antt, tree, *row), controls()))
    for good, line in results: print("PASS" if good else "FAIL", line)
    sys.exit(not all(good for good, _ in results))
