#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the Mac release's files from this checkout, install them into a folder and check it.

  python3 build_release.py OUT --version 0.4.0 --kit KIT --bundle DIR --antt DIR --vendor DIR --notices DIR

OUT must not exist, without --from. KIT is the published kit whose compiler seeds the build, BUNDLE its generated sources, ANTT
the folder with librattle_host.a and antt.shims, VENDOR the crates of antt/Cargo.lock, NOTICES the hosted
dependencies' notices. Each is checked against the SHA-256 below before the first step. The checkout has to be
clean: its commit is the release's. Rust 1.100.1 is taken from --rust or PATH.

Every step's command is printed, its output is OUT/log/STEP.log and its exit code and time are a line of
OUT/log/steps.tsv. The first step that fails ends the run. Nothing is downloaded, pushed or installed outside OUT.
After a failure, --from STEP goes on in the same OUT: what that step and the later ones made is moved to
OUT/aside-N, never deleted. The checkout may differ from the first run's only in this script and its test.

The formula in OUT names commits of a repository that only OUT has: it is for the check, not for the tap.
"""
import argparse
import hashlib
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
# A change of an input is a change here. A folder's sum is over the lines "SHA-256  path" of its files, in order.
PINS = {
    "kit/bin/rattle-host": "0a416750014e169ecde5270f6138c363ff739d710b13c27dc1f6beba2c0e5236",
    "kit/bin/rattle-bootstrap": "fa65b7f528c97f0318a63fffe954a8b62fe5d57bb12a4fc1ceba4990d2b785be",
    "bundle/SHA256SUMS": "a9ee8ed91a6ad64d4bfa53f94a1e9d451816ecefb46f0decf63a5c707a59e7f7",
    "antt/librattle_host.a": "53c5503ad12c5a7a29d29762cb3b1c65e9fa4695dc76742aa21b062f56403270",
    "antt/antt.shims": "596fd5973e9e401057d0fdf3a377a8d47497ef7ef6b98d448e6b984c1fe1732e",
    "vendor": "e0e286e317f3e20cc20c6a21f72a104405e8be57b39bd3479db49aa18525f19f",
    "notices": "bda3e7459b2e7d4e6d79f932b7bc0d5b674b43ed5717bcc776411950b5c9c246",
}


def digest(path):
    """A file's SHA-256, or a folder's."""
    if path.is_file():
        return hashlib.sha256(path.read_bytes()).hexdigest()
    if not path.is_dir():
        raise ValueError(f"{path} is missing")
    lines = sorted((p.relative_to(path).as_posix(), digest(p)) for p in path.rglob("*") if p.is_file())
    return hashlib.sha256("".join(f"{sha}  {name}\n" for name, sha in lines).encode()).hexdigest()


def check_inputs(folders, pins=PINS):
    for key, pin in pins.items():
        name, _, rest = key.partition("/")
        path = folders[name] / rest
        if digest(path) != pin:
            raise ValueError(f"{path} is not the pinned {key}")


def aside(paths, out):
    """Move what an earlier try left of these paths into a new folder."""
    left = [path for path in paths if path.exists()]
    if not left:
        return
    number = 1
    while (out / f"aside-{number}").exists():
        number += 1
    for path in left:
        if not path.exists():  # it went with its folder
            continue
        target = out / f"aside-{number}" / path.relative_to(out)
        target.parent.mkdir(parents=True, exist_ok=True)
        path.rename(target)


def run(steps, log, env=os.environ, first=None):
    """Run (name, command, options) in order. A command can be a function, called when its step comes.

    Options: cwd, env (added), ok(code, output), which says whether the step did what it had to (exit 0 without),
    and makes, the paths the step creates. With `first`, the steps before it are left out, and what it and the later
    ones made is moved aside. The log folder's parent holds what the steps make.
    """
    names = [name for name, _, _ in steps]
    if first is not None:
        if first not in names:
            raise ValueError(f"no step {first}: {', '.join(names)}")
        steps = steps[names.index(first):]
        aside([path for _, _, options in steps for path in options.get("makes", ())], log.parent)
    log.mkdir(parents=True, exist_ok=True)
    for name, command, options in steps:
        start = time.time()
        words = [str(w) for w in (command() if callable(command) else command)]
        added = options.get("env", {})
        shown = shlex.join([*(f"{k}={v}" for k, v in added.items()), *words])
        print(f"== {name}\n{shown}", flush=True)
        output = log / f"{name}.log"
        with output.open("w") as out:
            code = subprocess.run(words, cwd=options.get("cwd"), env={**env, **added}, stdin=subprocess.DEVNULL,
                                  stdout=out, stderr=subprocess.STDOUT).returncode
        line = f"{name}\texit {code}\t{time.time() - start:.0f} s"
        print(line, flush=True)
        with (log / "steps.tsv").open("a") as table:
            table.write(f"{line}\t{shown}\n")
        if not options.get("ok", lambda code, text: code == 0)(code, output.read_text(errors="replace")):
            raise ValueError(f"step {name} failed, see {output}")


def steps(args, commit):
    """The release's steps. `commit` is the one the base archive records."""
    out, files, version = args.out, args.out / "files", args.version
    python, bare = sys.executable, [sys.executable, "-IB"]
    host_dev, hosted = HERE / "host", REPO / "macos/hosted"
    library, shims = args.antt / "librattle_host.a", args.antt / "antt.shims"
    seed = args.kit / "bin/rattle-bootstrap"
    archive = out / f"rattle-host-{version}.tar.xz"
    base, driver = f"rattle-tahoe-{version}.tar.gz", f"rattle-driver-{version}.tar.gz"
    minimum = {"RATTLE_MACOS_MIN": "26.0", "MACOSX_DEPLOYMENT_TARGET": "26.0"}

    def identity():
        """The first step's output names the ID of these sources."""
        text = (out / "log/01-source-id.log").read_text(errors="replace")
        return text.rpartition("unexpected compiler ID ")[2].split()[0]

    def generation(compiler, target, source_id):
        return [python, "-B", hosted / "generations.py", "build", compiler, args.bundle, out / target,
                "--cli-sha256", digest(compiler), "--manifest-sha256", PINS["bundle/SHA256SUMS"],
                "--source-id", source_id, "--refresh-source-id", "--jobs", str(args.jobs),
                "--library", library, "--library-sha256", PINS["antt/librattle_host.a"],
                "--shims", shims, "--shims-sha256", PINS["antt/antt.shims"]]

    def named_id(code, text):
        """The first build is given no ID, so that it fails and prints the one of these sources."""
        return code != 0 and "unexpected compiler ID " in text

    def git(*words):
        return ["git", "-C", files, "-c", "user.name=release", "-c", "user.email=release@example.invalid",
                "-c", "commit.gpgsign=false", *words]

    def formula():
        head = subprocess.check_output(["git", "-C", files, "rev-parse", "HEAD"], text=True).strip()
        return [python, "-B", HERE / "tap_formula.py", "--repo", files, "--version", version,
                "--base", f"{head}:{base}", "--host", f"{head}:{archive.name}", "--driver", f"{head}:{driver}",
                "-o", out / "rattle-arm64.rb"]

    materialize = ('import sys; from pathlib import Path; sys.path[:0]=["rebuild","optimizer","."]; import seed; '
                   'seed.materialize(Path(sys.argv[1]), Path(sys.argv[2]), True)')
    prefix = out / "prefix"
    return [
        ("01-source-id", lambda: generation(args.kit / "bin/rattle-host", "gen.id", "0" * 16), {"ok": named_id, "makes": [out / "gen.id"]}),
        ("02-generation", lambda: generation(args.kit / "bin/rattle-host", "gen", identity()), {"makes": [out / "gen"]}),
        ("03-generation-again", lambda: generation(out / "gen/rattle", "gen2", identity()), {"makes": [out / "gen2"]}),
        ("04-sources", [python, "-B", "-c", materialize, args.bundle, out / "sources"], {"cwd": REPO / "macos", "makes": [out / "sources"]}),
        ("05-inputs", [*bare, host_dev / "inputs.py", out / "stage", "--sources", out / "sources",
                       "--generation", out / "gen2/generation.json"], {"makes": [out / "stage"]}),
        ("06-compile", lambda: [*bare, host_dev / "compile.py", out / "stage", "--generation", out / "gen2",
                                "--receipt-sha256", digest(out / "gen2/generation.json"),
                                "--vendor", args.vendor],
         {"makes": [out / "stage/share/rattle/host", out / "stage/bin/rattle-host", out / "stage/bin/antt-core"]}),
        ("07-host-archive", [python, "-B", HERE / "resources.py", archive, "--assets", out / "stage",
                             "--notices", args.notices], {"makes": [archive]}),
        ("08-parts", [python, "-B", HERE / "parts.py", "split", archive, files], {"makes": [files]}),
        ("09-driver-archive", [python, "-B", HERE / "resources.py", files / driver,
                               "--emitter", out / "stage/share/rattle/host/rattle-emit"], {"makes": [files / driver]}),
        ("10-seed", [python, "-B", REPO / "macos/rebuild/seed.py", seed, args.bundle, out / "base",
                     "--cli-sha256", PINS["kit/bin/rattle-bootstrap"], "--manifest-sha256",
                     PINS["bundle/SHA256SUMS"], "--refresh-source-id"], {"makes": [out / "base"]}),
        ("11-base-archive", [python, "-B", HERE / "bundle.py", out / "base/prefix", out / "base/handoff",
                             files / base, "--version", version, "--host-stage", out / "stage"],
                            {"env": minimum, "makes": [files / base]}),
        ("12-git-init", ["git", "init", "-q", files], {"makes": [files / ".git"]}),
        ("13-git-add", git("add", "-A"), {}),
        ("14-git-commit", git("commit", "-qm", "release files"), {}),
        ("15-formula", formula, {"makes": [out / "rattle-arm64.rb"]}),
        ("16-install", [python, "-B", HERE / "assemble.py", out / "rattle-arm64.rb", files, prefix], {"makes": [prefix]}),
        ("17-one-source", [python, "-B", HERE / "one_source.py", prefix, commit, "--repo", REPO], {}),
        ("18-control", [*bare, host_dev / "control.py", prefix], {}),
        ("19-smoke", [*bare, HERE / "live/smoke.py", prefix], {}),
        ("20-tests", [*bare, HERE / "check_tests.py", prefix], {}),
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path, help="a new folder")
    parser.add_argument("--version", required=True)
    for name in ("kit", "bundle", "antt", "vendor", "notices"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--from", dest="first", metavar="STEP", help="go on in OUT from this step")
    parser.add_argument("--rust", type=Path, help="folder with rustc, rustdoc and cargo 1.100.1")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--min-free", type=int, default=30, help="GB that have to be free at the start")
    args = parser.parse_args()
    args.out = args.out.absolute()
    for name in ("kit", "bundle", "antt", "vendor", "notices"):
        setattr(args, name, getattr(args, name).resolve())
    env = dict(os.environ)
    if args.rust:
        env["PATH"] = f"{args.rust.resolve()}{os.pathsep}{env['PATH']}"
    try:
        if args.first is None and (args.out.exists() or args.out.is_symlink()):
            raise ValueError(f"{args.out} exists: name a new folder")
        check_inputs({name: getattr(args, name) for name in ("kit", "bundle", "antt", "vendor", "notices")})
        git = ["git", "-C", str(REPO)]
        if subprocess.check_output([*git, "status", "--porcelain", "--", "rattle", "macos", "antt"]):
            raise ValueError("this checkout has changes: its commit would not name what is built")
        head = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
        commit = head
        if args.first is None:
            args.out.mkdir(parents=True)
            (args.out / "commit").write_text(head + "\n")
        else:
            started = (args.out / "commit").read_text().strip()
            changed = subprocess.check_output([*git, "diff", "--name-only", started, head], text=True).split()
            other = sorted(set(changed) - {f"macos/package/dev/{n}" for n in ("build_release.py", "test_release.py")})
            if other:
                raise ValueError(f"changed since the first run, start a new one: {', '.join(other)}")
            # A base that stays keeps the commit it recorded.
            recorded = args.out / "base/prefix/SOURCE"
            names = [name for name, _, _ in steps(args, head)]
            if args.first in names and names.index(args.first) > names.index("10-seed"):
                commit = recorded.read_text().strip()
        free = shutil.disk_usage(args.out).free >> 30
        if free < args.min_free:
            raise ValueError(f"{free} GB free, {args.min_free} needed")
        run(steps(args, commit), args.out / "log", env, args.first)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"stopped: {error}")
    print(f"PASS files in {args.out / 'files'}, installed and checked in {args.out / 'prefix'}, source {commit}")


if __name__ == "__main__":
    main()
