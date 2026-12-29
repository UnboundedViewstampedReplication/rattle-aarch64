#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""DR11, one image of cases/ or larger/ on ARM64 Linux, from nothing: build it from its source, compare its digest with the one in
cases.txt, check its theorems from an empty cache with AnTT and then with each kernel of antt-core, and run those very bytes.

usage: kernels.py OUT CASE [--controls]

OUT is a fresh folder. ANTT and ANTT_CORE name the two checkers, built from this checkout. With --controls, also see that each
kernel refuses the proof for an image with one word changed, and that a file with one byte changed is refused and not started."""
from pathlib import Path
import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
LIMITS = ["--step-limit", "400000000000", "--memory-limit", "9GiB", "-j", "4"]
MOST = 100 << 20  # bytes of one log
SECONDS = 5400  # for one checker: a kernel has taken 852 s on a loaded machine
RUNS = 100


def measured(name, command, log, cwd, env):
    """Runs COMMAND into LOG, for at most SECONDS and without filling it beyond MOST, and gives its status and what it wrote."""
    start = time.time()
    with open(log, "wb") as kept:
        running = subprocess.Popen(list(map(str, command)), cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        late = threading.Timer(SECONDS, running.kill)
        late.start()
        size = 0
        while chunk := os.read(running.stdout.fileno(), 1 << 16):
            size += len(chunk)
            if size > MOST:
                running.kill()
                raise SystemExit(f"FAIL {name}: its log passed {MOST} bytes")
            kept.write(chunk)
        _, status, used = os.wait4(running.pid, 0)
        late.cancel()
    if time.time() - start >= SECONDS: raise SystemExit(f"FAIL {name}: more than {SECONDS} seconds")
    running.returncode = os.waitstatus_to_exitcode(status)
    print(f"{name}: exit {running.returncode}, {time.time() - start:.0f} s, peak {used.ru_maxrss / 1048576:.1f} GiB", flush=True)
    return running.returncode, log.read_text(errors="replace")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_checked(image, digest, status):
    """Starts IMAGE only if it has this digest. Gives why not, or nothing once all runs have ended as proved."""
    if sha256(image) != digest: return f"its digest is {sha256(image)[:16]}…, not {digest[:16]}…"
    image.chmod(0o500)
    for run in range(1, RUNS + 1):
        done = subprocess.run([image], env={}, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        if (done.returncode, done.stdout, done.stderr) != (status, b"", b""):
            raise SystemExit(f"FAIL run {run} ended with {done.returncode}, not {status}")


def hardware():
    for command in [["uname", "-srm"], ["lscpu"], ["free", "-h"]]:
        out = subprocess.run(command, capture_output=True, text=True, check=True).stdout
        if command == ["lscpu"]:
            out = "".join(line + "\n" for line in out.splitlines()
                          if re.match(r"(Architecture|CPU\(s\)|Vendor ID|Model name|Model|Stepping|BogoMIPS):", line))
        print(out, end="", flush=True)


def main(out, case, controls):
    if platform.system() != "Linux" or platform.machine() not in {"aarch64", "arm64"}:
        raise SystemExit("FAIL this needs ARM64 Linux")
    antt, core = (Path(os.environ[name]).resolve() for name in ["ANTT", "ANTT_CORE"])
    out.mkdir()
    out = out.resolve()
    hardware()
    for path in [antt, core]: print(f"{sha256(path)}  {path.name}", flush=True)
    subprocess.run(["bash", HERE / "contract/tree.sh", out], check=True, env=dict(os.environ, ANTT=str(antt)))
    tree = out / "tree"
    root, evidence = tree / "rattle", tree / "arm64-evidence/dr"
    folder = "larger" if (evidence / "larger" / case).is_dir() else "cases"
    here = evidence / folder
    sys.path[:0] = [str(evidence / "cases"), str(evidence / "larger")]
    import check
    status, digest = next((int(status), digest) for name, status, digest in
                          (line.split() for line in (here / "cases.txt").read_text().splitlines() if line and line[0] != "#")
                          if name == case)
    cache = out / "cache"
    env = dict(os.environ, ANTT=str(antt), ANTT_CACHE_DIR=str(cache), LC_ALL="C.UTF-8")

    print("== Built from the source", flush=True)
    src = check.project(root, f"one-{case}", case, status, here)
    for module in check.DATA: (src / f"{module}.antt").unlink()
    made = tree / f"made-{case}"
    subprocess.run(["bash", evidence / "contract/make.sh", tree, f"one-{case}", here / case / f"{case}.rt", "main", made],
                   check=True, env=dict(env, ANTT_CACHE_DIR=str(tree / "cache"), JOBS="4"))
    image = made / "file"
    if sha256(image) != digest: raise SystemExit(f"FAIL {case}: built {sha256(image)}, recorded {digest}")
    print(f"PASS {case}: the image built from the source has the recorded digest {digest}", flush=True)

    theorems = {"Certificate": ["is_bound"], "Exits": ["ends_with_status", "is_not_endless"], "Row": ["is_in_table"]}
    if folder == "larger":
        import arms
        arms.add_arms(src, case)
        theorems |= {"Arms": ["is_kept"], "Call": ["takes_this_arm", "is_same_status"]}
    (src / "Top.antt").write_text("".join(f"from BoundImage.{module} use {', '.join(names)}\n" for module, names in theorems.items()))
    with open(src / "Lib.antt", "a") as lib: lib.write("pub mod Top\n")
    if cache.exists(): raise SystemExit("FAIL the cache is not empty")

    print("== The theorems, from an empty cache", flush=True)
    top = f"one-{case}/src/Top.antt"
    code, text = measured("antt check", [antt, "check", *LIMITS, top], out / "check.log", root, env)
    if code or not re.search(rf"^{top}: 0 declaration\(s\) admitted, 0 rejected, 0 with holes", text, re.M) \
            or re.search(r"^axiom |rests on.*axiom", text, re.M):
        raise SystemExit(f"FAIL {case}: AnTT doesn't accept it\n{text[-3000:]}")
    shown = [word for module, names in theorems.items() for name in names for word in ["--show", f"BoundImage.{module}.{name}"]]
    checked = lambda kernel, folder, show: [core, "--kernel", kernel, *LIMITS, "--stack-size", "4GiB", "--allow-native-ext",
                                            "nat,char,string", "--hashes", *show, folder]
    for kernel in ["new", "proved"]:
        code, text = measured(f"antt-core --kernel {kernel}", checked(kernel, cache, shown), out / f"{kernel}.log", root, env)
        axioms = re.findall(r"axioms: (.*)$", text, re.M)
        if code or not text.endswith("passed\n") or not axioms or set(axioms) != {"none"}:
            raise SystemExit(f"FAIL {case}: the {kernel} kernel doesn't accept it\n{text[-3000:]}")
    print(f"PASS {case}: both kernels accept {', '.join(name for names in theorems.values() for name in names)}, no axiom",
          flush=True)

    why = run_checked(image, digest, status)
    if why: raise SystemExit(f"FAIL {case}: not started, {why}")
    print(f"PASS {case}: {digest} ran {RUNS} times, each ended with {status} and wrote nothing", flush=True)
    if not controls: return

    print("== Controls", flush=True)
    wrong = root / f"wrong-{case}"
    shutil.copytree(root / f"one-{case}", wrong)
    pieces = wrong / "src/Pieces.antt"
    text = pieces.read_text()
    word = re.search(r"^words_7_0 = \[ (\d+),", text, re.M)[1]
    pieces.write_text(text.replace(f"words_7_0 = [ {word},", f"words_7_0 = [ {int(word) ^ 1},"))
    (wrong / "src/Top.antt").write_text("from BoundImage.Pieces use piece_0\n")
    other = out / "cache-wrong"
    measured("antt check of the changed words", [antt, "check", *LIMITS, f"wrong-{case}/src/Top.antt"], out / "wrong.log", root,
             dict(env, ANTT_CACHE_DIR=str(other)))
    changed, = other.rglob("BoundImage.Pieces.oantt")
    mix = out / "cache-mix"  # the accepted files, with that one in place of the image's words
    for path in cache.rglob("*"):
        if path.is_file() and path.name != changed.name:
            (mix / path.relative_to(cache)).parent.mkdir(parents=True, exist_ok=True)
            os.link(path, mix / path.relative_to(cache))
    shutil.copy(changed, mix / changed.relative_to(other))
    for kernel in ["new", "proved"]:
        code, text = measured(f"antt-core --kernel {kernel} on the changed word", checked(kernel, mix, shown[:2]),
                              out / f"wrong-{kernel}.log", root, env)
        said = re.search(r'"(BoundImage\.Certificate\.[^"]*)": TypeMismatch', text)
        if code != 1 or not said or "is_the_generator's" not in said[1]:
            raise SystemExit(f"FAIL the {kernel} kernel on a changed word\n{text[-3000:]}")
        print(f"PASS refused by the {kernel} kernel, one word of the image changed: TypeMismatch in {said[1]}", flush=True)
    altered = out / "altered"
    data = bytearray(image.read_bytes())
    data[-1] ^= 1
    altered.write_bytes(data)
    why = run_checked(altered, digest, status)
    if not why: raise SystemExit("FAIL a changed file was started")
    print(f"PASS refused before it runs, one byte of the file changed: {why}", flush=True)


if __name__ == "__main__":
    flags = sys.argv[3:]
    if len(sys.argv) < 3 or flags not in ([], ["--controls"]): raise SystemExit(__doc__)
    main(Path(sys.argv[1]), sys.argv[2], bool(flags))
