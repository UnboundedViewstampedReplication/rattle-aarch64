# SPDX-License-Identifier: Apache-2.0
"""Run python3 -B community/flags/pair.py on AArch64 Linux.

Requires Python 3.7+ and gcc with -mno-outline-atomics. Runs only the two
generated store-buffering tests. These probe hardware, not the Rattle compiler.
"""
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

LITMUS = Path(__file__).resolve().parents[2] / "rattle/compiler/backend/aarch64/model/tests/litmus"
PAIR = ("sb.stlr+ldar", "sb.str+ldr")
SEED, RUNS = 1, 300000  # Split evenly across the harness's three layouts.


def generate(out):
    os.environ.pop("LOWERING", None)  # Use this checkout's lowering model.
    if not (LITMUS / "shapes.py").is_file():
        raise SystemExit("The litmus tests are missing from this checkout")
    sys.path.insert(0, str(LITMUS))
    import shapes
    selected = [v for v in shapes.variants() if v.name in PAIR]
    if [(v.name, v.kind) for v in selected] != list(zip(PAIR, ("arm", "control"))):
        raise SystemExit("Expected the two SB variants in shapes.py")
    shapes.variants = lambda: selected
    shapes.emit(out)

    # The generator always appends LSE atomicity helpers. Drop those and
    # their C callers in the temporary build. Leave the race code intact.
    asm = out / "threads.S"
    body, _ = asm.read_text().split("\t.global lt_add\n")
    asm.write_text(body)
    harness, rest = (LITMUS / "litmus.c").read_text().split("// ---- Atomicity")
    _, main = rest.split("int main(")
    call = "if (!shape && !prefix) failures += atomics(first_cpu, iters / 4, tsv);"
    if main.count(call) != 1:
        raise SystemExit("Unexpected atomicity dispatch in litmus.c")
    (out / "pair.c").write_text(harness + "int main(" + main.replace(call, ""))


def main():
    if platform.system() != "Linux" or platform.machine() != "aarch64":
        raise SystemExit("Run on AArch64 Linux")
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        generate(out)
        binary, results = out / "pair", out / "counts.tsv"
        subprocess.run(["gcc", "-O2", "-pthread", "-march=armv8-a", "-mno-outline-atomics",
                        out / "pair.c", out / "threads.S", "-o", binary], check=True)
        print(f"seed={SEED} layouts=3 runs_per_variant={RUNS}", flush=True)
        subprocess.run([binary, "-s", "SB", "-c", "0", "-l", "3", "-n", str(RUNS),
                        "--seed", str(SEED), "-o", results], check=True,
                       stdout=subprocess.DEVNULL, timeout=120)
        counts = {}
        for line in results.read_text().splitlines():
            shape, name, kind, runs, both_zero, verdict = line.split("\t")
            if (shape != "SB" or name in counts or int(runs) != RUNS
                    or (name, kind) not in zip(PAIR, ("arm", "control"))
                    or not 0 <= int(both_zero) <= RUNS or verdict == "BAD VALUE"):
                raise SystemExit(f"Invalid observation: {line}")
            counts[name] = int(both_zero)
            print(f"{name} both_zero={both_zero}/{runs}")
        if tuple(counts) != PAIR:
            raise SystemExit("Missing or unexpected SB results")
        if counts[PAIR[0]]:
            raise SystemExit("Unexpected ordered outcome. Investigate before drawing conclusions.")
        if not counts[PAIR[1]]:
            print("Inconclusive. The plain control never showed both reads returning zero.")
        else:
            print("Only the plain control showed both reads returning zero in this sample.")


if __name__ == "__main__":
    main()
