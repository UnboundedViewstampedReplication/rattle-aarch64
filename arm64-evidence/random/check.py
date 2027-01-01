#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""python3 -B arm64-evidence/random/check.py KIT --container NAME --out NEW_FOLDER [--seeds A-B] [--functions N]

The random programs of gen.py on a Mac and on ARM64 Linux, against what gen.py computes itself. KIT is an
installed Mac package's folder: its rattle-mac builds the Mac programs, and its rattle-host the same
sources for Linux, both with the development generator. The runs are those of ../common/corpus.py, on
both hosts. A container that runs ARM64 Linux with python3 is the Linux host.
"""
import argparse
import concurrent.futures
import json
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent / "common"), str(ROOT / "linux-arm64/static-cross")]
import build as static_cross  # noqa: E402
import corpus  # noqa: E402
import gen  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "macos"))
import unproved  # noqa: E402

PROTOCOL = {"arguments": [], "ulimits": ["-s 8192"]}


def case(label):
    return {"label": label, "protocols": {name: PROTOCOL for name in corpus.PROTOCOLS}}


def reason(output):
    """The compiler's or the linker's error line."""
    errors = [line for line in output.splitlines() if line.startswith("error")]
    return errors[-1][:200] if errors else output.strip()[-300:]


def outcome(row, expected):
    """What became of one program: "agreed", "differed", "timeout" or "crash"."""
    seen = [corpus.decoded(it) for name in corpus.PROTOCOLS for it in row[name]]
    if any(it["ending"] == "timeout" for it in seen):
        return "timeout"
    if any(it["ending"] != "exit 0" for it in seen):
        return "crash"
    return "agreed" if all(it["stdout"] == expected.encode() for it in seen) else "differed"


def on_mac(folder, labels):
    return {row["label"]: row for row in corpus.run_cases(folder, [case(n) for n in labels], 1, 4)}


def on_linux(container, folder, labels, out):
    """The same runs by corpus.py inside the container."""
    def docker(*words, check=True):
        return subprocess.run(["docker", *words], capture_output=True, text=True, check=check).stdout
    place = docker("exec", container, "mktemp", "-d", "/tmp/random.XXXXXX").strip()
    for name in ("corpus.py", "declared.py"):
        docker("cp", "-q", str(HERE.parent / "common" / name), f"{container}:{place}/{name}")
    docker("cp", "-q", str(folder), f"{container}:{place}/bin")
    (out / "cases.json").write_text(json.dumps({"cases": [case(n) for n in labels]}))
    docker("cp", "-q", str(out / "cases.json"), f"{container}:{place}/cases.json")
    docker("exec", container, "python3", "-B", f"{place}/corpus.py", "run", f"{place}/bin", f"{place}/result.json",
           "--cases", f"{place}/cases.json", "--runs", "1", "--jobs", "4")
    docker("cp", "-q", f"{container}:{place}/result.json", str(out / "linux-result.json"))
    result = json.loads((out / "linux-result.json").read_text())
    kernel = docker("exec", container, "uname", "-rm").strip()
    return {row["label"]: row for row in result["programs"]}, kernel


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("kit", type=Path)
    parser.add_argument("--container", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--seeds", default="1-24")
    parser.add_argument("--functions", type=int, default=40)
    args = parser.parse_args()
    kit, out = args.kit.resolve(), args.out.resolve()
    first, last = map(int, args.seeds.split("-"))
    out.mkdir(parents=True)
    for name in ("source", "mac", "linux", "mismatches"):
        (out / name).mkdir()
    programs = {f"seed{s}": gen.program(s, args.functions) for s in range(first, last + 1)}

    def make(label):
        source = out / "source" / f"{label}.rt"
        source.write_text(programs[label][0])
        done = subprocess.run([kit / "bin/rattle-mac", "-o", out / "mac" / label, source, *unproved.words(kit)], capture_output=True,
                              text=True, timeout=900)
        refused = {"mac": reason(done.stderr)} if done.returncode else {}
        try:
            static_cross.build(kit, source, out / "linux" / label, "dev")
        except ValueError as error:
            refused["linux"] = reason(str(error))
        return label, refused

    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        refused = {label: why for label, why in pool.map(make, programs) if why}
    accepted = [n for n in programs if n not in refused]
    if not accepted:
        sys.exit(f"FAIL: every program was refused: {next(iter(refused.values()))}")
    # The control: the first program's files under another name, with one expected value wrong. It goes
    # the way of any mismatch: reported, saved and run once more.
    lines = programs[accepted[0]][1].splitlines(keepends=True)
    head, value = lines[0].rsplit(" ", 1)
    wrong = f"{head} {int(value, 16) ^ 1:x}\n" + "".join(lines[1:])
    programs["control"] = (programs[accepted[0]][0], wrong, programs[accepted[0]][2])
    (out / "source/control.rt").write_text(programs["control"][0])
    for host in ("mac", "linux"):
        shutil.copy(out / host / accepted[0], out / host / "control")
    ran = [*accepted, "control"]
    mac = on_mac(out / "mac", ran)
    linux, kernel = on_linux(args.container, out / "linux", ran, out)

    counts, bad, control = {}, [], {}
    for host, rows in (("mac", mac), ("linux", linux)):
        for label in ran:
            _, expected, recursive = programs[label]
            result = outcome(rows[label], expected)
            if label != "control":
                key = f"{host}, {'recursive' if recursive else 'not recursive'}"
                counts.setdefault(key, {}).setdefault(result, 0)
                counts[key][result] += 1
            if result != "agreed":
                bad.append((host, label, result))
    # Each mismatch is saved by its seed and run once more.
    for host, label, result in bad:
        shutil.copy(out / "source" / f"{label}.rt", out / "mismatches")
        if host == "mac":
            again = on_mac(out / "mac", [label])
        else:
            again_out = out / "mismatches" / label
            (again_out / "bin").mkdir(parents=True)
            shutil.copy(out / "linux" / label, again_out / "bin")
            again, _ = on_linux(args.container, again_out / "bin", [label], again_out)
        repeated = outcome(again[label], programs[label][1])
        if label == "control":
            control[host] = [result, repeated]
        else:
            print(f"mismatch: {host} {label}: {result}; again: {repeated}")
    bad = [it for it in bad if it[1] != "control"]

    record = dict(seeds=args.seeds, functions=args.functions, inputs=len(gen.INPUTS), programs=last - first + 1,
                  accepted=len(accepted), refused=refused, counts=counts, mismatches=bad, control=control,
                  linux=kernel)
    (out / "record.json").write_text(json.dumps(record, indent=1) + "\n")
    print(f"{last - first + 1} programs of {args.functions} functions, {len(accepted)} accepted, {len(refused)} refused; "
          f"Linux {kernel}")
    for key, found in sorted(counts.items()):
        print(f"{key}: " + ", ".join(f"{n} {what}" for what, n in sorted(found.items())))
    print(f"control, one wrong expected value for {accepted[0]}: " + ", ".join(
        f"{host} {first_}, again {second}" for host, (first_, second) in control.items()))
    for label, why in sorted(refused.items()):
        print(f"refused, so compared nowhere: {label}: " + ", ".join(f"{h}: {w}" for h, w in why.items()))
    if control != {host: ["differed"] * 2 for host in ("mac", "linux")} or bad or 2 * len(accepted) < last - first + 1:
        sys.exit("FAIL")
    print("PASS; it is a test of these programs, not a proof")


if __name__ == "__main__":
    main()
