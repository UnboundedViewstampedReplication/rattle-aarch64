#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the actual native compiler, cache, live watcher and Rust dialect."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import selectors
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
MAC = HERE.parent
sys.path.insert(0, str(MAC))
import compare
import live
from worker import build, INTERRUPTED


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def signed(path):
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", path], check=True, timeout=30)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def project(work):
    folder = work / "sources"
    main = folder / "app/main.rt"
    rates = folder / "rates/lib.rt"
    for path in (main, rates):
        path.parent.mkdir(parents=True)
    text = (MAC / "live/main.rt").read_text()
    declaration = "const AWARD: u64 = 10;"
    require(text.count(declaration) == 1, "unexpected score keeper")
    rates.write_text("// SPDX-License-Identifier: Apache-2.0\npub " + declaration + "\n")
    main.write_text(text.replace(declaration, "use rates::AWARD;"))
    manifest = folder / "scores.crates"
    manifest.write_text("rates rates/lib.rt std\napp app/main.rt std rates\n")
    return manifest


def invoke(prefix, src, work, name, cache=None, mode="normal"):
    trace = work / (name + ".log")
    program = work / name
    got = compare.run("build " + name,
                      [sys.executable, "-B", HERE / "worker.py", prefix, src, program,
                       cache or "", trace, mode], b"", 600)
    expected = INTERRUPTED if mode == "interrupt" else 0
    require(got.status == expected, f"{name} exited {got.status}: {got.stderr[-2000:]!r}")
    calls = trace.read_text().splitlines()
    if mode == "interrupt":
        require(not program.exists(), "interrupted build published a program")
        return None, calls
    digest = signed(program)
    win = compare.run(name, [program, "win"], b"0\n", 10)
    require(win.status == 0 and not win.stderr and win.stdout.strip() in (b"10", b"11"),
            f"{name} produced unexpected result {win!r}")
    return (digest, int(win.stdout)), calls


def wait_activation(stream, src, db, timeout=600):
    deadline = time.monotonic() + timeout
    with selectors.DefaultSelector() as selector:
        selector.register(stream, selectors.EVENT_READ)
        while selector.select(max(0, deadline - time.monotonic())):
            line = stream.readline()
            require(line, "watcher stopped before activation")
            event = json.loads(line)
            if event["event"] == "building":
                continue
            require(event["event"] == "activated", f"watcher failed: {event}")
            require(event["source"] == live.fingerprint(src), "watcher used stale source")
            with closing(sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)) as conn:
                row = conn.execute("SELECT program,digest FROM versions WHERE session='main' AND id=?",
                                   (event["version"],)).fetchone()
            require(row and row[1] == event["source"], "wrong program in live store")
            return hashlib.sha256(row[0]).hexdigest()
    raise TimeoutError("watcher did not activate before timeout")


@contextmanager
def watching(prefix, src, work):
    db = work / "state.sqlite"
    cmd = [sys.executable, "-B", MAC / "live.py", "--db", db, "watch",
           "--native", prefix, "--cache", work / "watch-cache", "--interval", "0.1", src]
    with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          bufsize=0, cwd=work) as watcher:
        try:
            yield lambda: wait_activation(watcher.stdout, src, db)
        finally:
            if watcher.poll() is None:
                watcher.send_signal(signal.SIGINT)
                try:
                    watcher.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    watcher.kill()
                    watcher.wait()


def steps(*names):
    return [f"{name} {kind}" for name in names for kind in build.KINDS]


def incremental(prefix, src, work):
    cache = work / "cache"
    both = steps("rates", "app") + ["app link"]
    app = steps("app") + ["app link"]
    original, calls = invoke(prefix, src, work, "initial")
    require(original[1] == 10 and calls == both, "expected a clean initial build")
    require(invoke(prefix, src, work, "cold", cache) == (original, both), "cold cache differs")
    require(invoke(prefix, src, work, "warm", cache) == (original, ["app link"]),
            "unchanged crates did not both hit the cache")
    with watching(prefix, src, work) as activated:
        require(activated() == original[0], "watched initial program differs")
        main = src.parent / "app/main.rt"
        text = main.read_text()
        before = "saturating_add(AWARD)"
        require(text.count(before) == 1, "unexpected award expression")
        edit = work / "edit.rt"
        edit.write_text(text.replace(before, "saturating_add(AWARD + 1)"))
        os.replace(edit, main)
        watched = activated()
    clean, calls = invoke(prefix, src, work, "clean")
    require(clean[1] == 11 and calls == both and clean[0] != original[0], "edit had no effect")
    require(clean[0] == watched, "watched edit differs from clean build")
    require(invoke(prefix, src, work, "incremental", cache) == (clean, app),
            "edit must reuse rates and rebuild app")
    return clean


def recovery(prefix, src, work, clean):
    cache = work / "restart-cache"
    _, calls = invoke(prefix, src, work, "interrupted", cache, "interrupt")
    require(calls == steps("rates", "app")[:-1], "unexpected interruption point")
    require(invoke(prefix, src, work, "restart", cache) == (clean, steps("app") + ["app link"]),
            "interrupted build did not recover cleanly")
    cache = work / "parallel-cache"
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda name: invoke(prefix, src, work, name, cache, "race"),
                                ("left", "right")))
    for result, calls in results:
        require(result == clean and calls[:3] == steps("rates"), "parallel build differs")
    require(invoke(prefix, src, work, "reuse", cache) == (clean, ["app link"]),
            "parallel publication left an incomplete cache")


def dialect(prefix, work):
    # The bootstrap accepts .rs directly. The public .crates parser currently
    # accepts .rt roots only, so drive the same compiler steps explicitly.
    root = work / "score.rs"
    shutil.copyfile(HERE / root.name, root)
    compiler, library = prefix / "bin/rattle-bootstrap", prefix / "lib"
    common = ("--crate-name", "score", "--library-crates", build.LIBS)
    deps = []
    for name in ("core", "std"):
        deps.extend(["--interface", library / (name + ".interface"),
                     "--codegen-interface", library / (name + ".codegen-interface")])
    with (library / "core.interface").open("rb") as f:
        family, revision, kind = f.readline(1024).split()
    require(family == b"rattle" and kind == b"interface", "invalid core interface")
    for step in (*build.KINDS, "mir"):
        out = work / ("score." + step)
        flags = ["--baseline"] if step == "object" else []
        build.run(compiler, step, *common, "--output", out, *flags, *deps, root.name, cwd=work)
        with out.open("rb") as f:
            require(f.readline(1024).split() == [b"rattle", revision, step.encode()],
                    f"unexpected {step} header")
            length = f.read(8)
            require(len(length) == 8 and f.tell() + int.from_bytes(length, "little") < out.stat().st_size,
                    f"truncated {step}")
    objects = [library / (name + ".object") for name in build.LIBS.split(",")]
    objects.append(work / "score.object")
    elf, assembly, program = (work / name for name in ("score.elf", "score.s", "score"))
    for out, flags in ((elf, []), (assembly, ["--target", "aarch64-macos"])):
        build.run(compiler, "link", *common, "--output", out, "--unproved", *flags, *objects, cwd=work)
    build.link(assembly, program)
    signed(program)
    return elf, program


def rust(work):
    source = work / "score.rs"
    if not source.exists():
        shutil.copyfile(HERE / source.name, source)
    require(source.read_bytes() == (HERE / source.name).read_bytes(), "changed dialect source")
    options = argparse.Namespace(rustc="rustc", rust=source, timeout=90, edition="2024")
    return Path(compare.reference(options, work))


def observation(binary, seed):
    result = compare.run("score", ["score", str(seed)], b"", 15, binary)
    expected = (seed + 2 * 21 + 3 * 34 + 4 * 55) % (1 << 32)
    require(result == compare.Result(0, f"{expected}\n".encode(), b""), f"{seed}: {result!r}")
    return result


def score_symbol(symbols):
    # This fixture is a non-generic root function in a baseline build.
    # Neither a helper nor a specialized instance establishes its identity.
    wanted = "score::weighted_score"
    count = sum(name == wanted for name, _, _ in symbols)
    require(count == 1, f"expected one {wanted} function, found {count}")
    return wanted


def linked(elf, program):
    import validate
    name = score_symbol(validate.symbols(elf))
    offset = validate.check(elf, program, [name])[name]
    broken = program.with_name("damaged.macho")
    shutil.copyfile(program, broken)
    # This copy is never executed. Change one byte inside the selected function.
    with broken.open("r+b") as f:
        f.seek(offset)
        byte = f.read(1)[0]
        f.seek(offset)
        f.write(bytes([byte ^ 1]))
    try:
        validate.check(elf, broken, [name])
    except ValueError as exc:
        require("differs in Mac image" in str(exc), f"unexpected validation error: {exc}")
    else:
        raise ValueError("function validator accepted damaged program")
    return name


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path)
    prefix = parser.parse_args().prefix.resolve(strict=True)
    build.require_mac()
    signed(prefix / "bin/rattle-bootstrap")
    with tempfile.TemporaryDirectory(prefix="rattle-checks-") as tmp:
        work = Path(tmp).resolve()
        src = project(work)
        clean = incremental(prefix, src, work)
        print(f"PASS P04 clean, incremental and watched signed programs match {clean[0]}", flush=True)
        print("PASS P05 link only on unchanged source, then rates reused after edit", flush=True)
        recovery(prefix, src, work, clean)
        print("PASS P07 two concurrent writers, interrupted build and retry", flush=True)
        elf, program = dialect(prefix, work)
        reference = rust(work)
        for seed in (0, 7, 4294967295):
            require(observation(reference, seed) == observation(program, seed), "rustc disagreement")
        print("PASS P09 same score.rs and three inputs, signed Mac image vs rustc", flush=True)
        name = linked(elf, program)
        print(f"PASS P13 {name} matched ELF, damaged Mac function rejected", flush=True)


if __name__ == "__main__":
    main()
