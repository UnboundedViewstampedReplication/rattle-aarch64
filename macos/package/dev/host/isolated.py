#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the compiler and check the libraries from a copy that holds only the inputs of the result.

  python3 -B macos/package/dev/host/isolated.py OUT --seed CLI --bundle BUNDLE \
      --library LIBRARY.a --shims antt.shims --vendor VENDOR [--store DIR]

The inputs are copied into OUT/in and digested. Their digests, with the macOS build and the tools,
make the key. Both stages then run under a sandbox profile that denies reading every file but
those of the system, the installed tools, OUT and the linker. A result is kept under its key,
and a later run with an equal key names the run that proved it instead of proving again.
"""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import platform
import secrets
import shutil
import subprocess
import sys
import time

REPO = Path(__file__).resolve().parents[4]
TREES = ("antt", "x86-model", "rattle", "macos", "LICENSE", "NOTICE")
# Files the run cannot do without. Git lists the rest, and every listed file has to be there.
REQUIRED = ("macos/hosted/generations.py", "macos/package/dev/host/inputs.py",
            "macos/package/dev/host/proof.py", "macos/proofs/install.py", "antt/Cargo.lock",
            "rattle/library/core/src/lib.rt", "rattle/logic/linux/table/model.lock")
# What a stage may read besides the copy: the system and the installed tools.
TOOLS = ("/System", "/usr", "/bin", "/sbin", "/Library", "/Applications", "/opt/homebrew", "/dev",
         "/private/etc", "/private/var/db", "/private/var/select")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def identity(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def group(name):
    """The part of the key that a repository file belongs to."""
    if name.startswith("rattle/library/"):
        return "library"
    if name.startswith(("rattle/logic/", "antt/lib/", "antt/port/", "x86-model/")):
        return "logic"
    if name.startswith("antt/"):
        return "checker"
    if name.startswith("macos/"):
        return "scripts"
    return "compiler"


def tracked(repo):
    """The repository's inputs. Documentation is left out, and so is whatever Git doesn't list."""
    names = subprocess.check_output(["git", "-C", repo, "ls-files", "-z", "--", *TREES])
    names = [n for n in names.decode().split("\0") if n and not n.endswith(".md")]
    missing = [n for n in {*names, *REQUIRED} if not os.path.lexists(repo / n)]
    require(not missing, f"missing required input {min(missing) if missing else ''}")
    unlisted = sorted(set(REQUIRED) - set(names))
    require(not unlisted, f"required input not listed by Git: {unlisted}")
    return sorted(names)


def clone(source, target):
    """Make an APFS clone, which takes no space until it is written to. Copy where there is none."""
    if ctypes.CDLL(None).clonefile(os.fsencode(source), os.fsencode(target), 0) != 0:
        shutil.copy2(source, target)


def copy(source, target):
    """Copy one input and return its digest. A link stays a link, inside the copy."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.is_symlink():
        link = os.readlink(source)
        require(not os.path.isabs(link), f"absolute link in the inputs at {source}")
        os.symlink(link, target)
        return "link " + link
    clone(source, target)
    return sha(target)


def stage_inputs(repo, given, root):
    """Fill the copy and return the digest of each part of the key."""
    parts = {}
    for name in tracked(repo):
        parts.setdefault(group(name), []).append((name, copy(repo / name, root / "repo" / name)))
    for part, source in given.items():
        require(source.exists(), f"missing required input {part}: {source}")
        files = sorted(p for p in source.rglob("*") if not p.is_dir()) if source.is_dir() else [source]
        require(files, f"missing required input {part}: {source} is empty")
        for path in files:
            name = path.relative_to(source).as_posix() if source.is_dir() else ""
            parts.setdefault(part, []).append((name, copy(path, root / part / name if name else root / part)))
    return {part: identity(sorted(files)) for part, files in sorted(parts.items())}


def linker():
    sys.path.insert(0, str(REPO / "macos"))
    import macho
    return Path(macho.find_lld()).resolve(strict=True)


def tools_path():
    """The search path without the folders that a stage cannot read."""
    return os.pathsep.join(p for p in os.environ["PATH"].split(os.pathsep) if p.startswith(TOOLS))


def image(lld):
    """The system and tools outside the copy, which the key names by version or digest."""
    def text(*cmd):
        return subprocess.check_output(cmd, text=True, env={**os.environ, "PATH": tools_path()}).strip()
    sdk = Path(text("xcrun", "--show-sdk-path"))
    return {"macos": text("/usr/bin/sw_vers", "-buildVersion"), "arch": platform.machine(),
            "python": platform.python_version(), "rustc": text("rustc", "-vV"),
            "cargo": text("cargo", "--version"), "clang": text("xcrun", "clang", "--version"),
            "sdk": sha(sdk / "SDKSettings.json"), "lld": sha(lld)}


def profile(out, lld):
    quoted = lambda path: json.dumps(str(path))
    # The linker's own toolchain folder holds the libraries that it loads.
    allowed = [*TOOLS, out, lld.parents[4]]
    return "".join([
        "(version 1)(allow default)(deny network*)(deny file-read*)(allow file-read-metadata)",
        '(allow file-read* (literal "/")',
        # xcrun keeps its table of tool paths in the user's temporary folder.
        ' (regex #"/xcrun_db[^/]*$")',
        # The link script's `mktemp` ignores TMPDIR. Only folders with its names are readable there.
        ' (regex #"^/private/var/folders/[^/]+/[^/]+/T/tmp\\.[^/]+(/|$)")',
        *(f" (subpath {quoted(p)})" for p in allowed),
        ")",
    ])


def confined(out, lld, command, **options):
    """Run one stage's command in the sandbox, with an environment that names only the copy."""
    env = {"PATH": tools_path(), "HOME": str(out / "home"), "TMPDIR": str(out / "tmp"),
           "CARGO_HOME": str(out / "cargo-home"), "CARGO_NET_OFFLINE": "true",
           "RATTLE_LLD": str(lld), "RATTLE_MACOS_MIN": "26.0", "MACOSX_DEPLOYMENT_TARGET": "26.0",
           "PYTHONDONTWRITEBYTECODE": "1", "LANG": "C"}
    for name in ("home", "tmp", "cargo-home"):
        (out / name).mkdir(exist_ok=True)
    return subprocess.run(["/usr/bin/sandbox-exec", "-p", profile(out, lld), *map(str, command)],
                          env=env, cwd=out, stdin=subprocess.DEVNULL, **options)


# What the compiler stage needs before it can name the compiler: the sources and their ID.
MATERIALIZE = """
import sys; from pathlib import Path
repo = Path(sys.argv[1])
sys.path[:0] = [str(repo / "macos/rebuild"), str(repo / "macos/optimizer"), str(repo / "macos")]
import seed
print(seed.materialize(Path(sys.argv[2]), Path(sys.argv[3]), True)[2])
"""

# The library check, with no cache of crate proofs.
PROVE = """
import sys; from pathlib import Path
repo, kit, work = map(Path, sys.argv[1:])
sys.path[:0] = [str(repo / "macos/package/dev/host"), str(repo / "macos")]
import cross, proof
work.mkdir()
crates = [(n, kit / "share/rattle/library" / n / "src/lib.rt", d) for n, d in cross.LIBRARY.items()]
proof.verify(kit / "bin/rattle-host", kit / "share/rattle", crates, work, library=True)
"""


def stages(out, lld, jobs):
    """Build the compiler and the checker, then check the libraries with them."""
    root = out / "in"
    repo = root / "repo"
    python = [sys.executable, "-B", "-s"]

    def run(command, **options):
        return confined(out, lld, command, check=True, **options)

    found = run([*python, "-c", MATERIALIZE, repo, root / "bundle", out / "sources"],
                stdout=subprocess.PIPE, text=True)
    compiler_id = found.stdout.split()[-1]
    print(f"Stage compiler: {compiler_id}", flush=True)
    (root / "seed").chmod(0o700)
    # Two generations: the seed's writes objects with the seed's header, which only a compiler
    # built from them can link.
    def generation(seed, name):
        run([*python, repo / "macos/hosted/generations.py", "build", seed, root / "bundle",
             out / name, "--cli-sha256", sha(seed), "--manifest-sha256",
             sha(root / "bundle/SHA256SUMS"), "--source-id", compiler_id, "--refresh-source-id",
             "--jobs", jobs, "--library", root / "bridge", "--library-sha256", sha(root / "bridge"),
             "--shims", root / "shims", "--shims-sha256", sha(root / "shims")])
        return out / name

    built = generation(generation(root / "seed", "first") / "rattle", "generation")
    # The compiler that checks is linked anew, with a bridge and a checker built from the copy's
    # AnTT. The generation above was linked with the given library, which only has to compile.
    kit = out / "kit"
    run([*python, repo / "macos/package/dev/host/compile.py", kit, "--repository", repo,
         "--generation", built, "--receipt-sha256",
         sha(built / "generation.json"), "--vendor", root / "vendor"])
    run([*python, repo / "macos/package/dev/host/inputs.py", out / "staged", "--sources",
         out / "sources", "--generation", built / "generation.json", "--repository", repo])
    for name in ("library", "logic"):
        (out / "staged/share/rattle" / name).rename(kit / "share/rattle" / name)
    print("Stage libraries", flush=True)
    run([*python, "-c", PROVE, repo, kit, out / "proof"])
    checked = sorted(p for p in (out / "proof").iterdir() if p.suffix in (".theorem", ".typing"))
    require(checked, "the library check wrote no theorem")
    return {"compiler_id": compiler_id, "compiler": sha(kit / "bin/rattle-host"),
            "checker": sha(kit / "bin/antt-core"),
            "checked": {p.name: sha(p) for p in checked}}


def stored(entry):
    """The record kept for this key, if it is whole."""
    try:
        data = json.loads(entry.read_bytes())
        record = data["record"]
        require(data["sha256"] == identity(record) and record["key"] == entry.stem,
                "the record differs from its checksum")
        return record
    except FileNotFoundError:
        return None
    except (ValueError, KeyError, TypeError) as error:
        print(f"Refused the stored record: {error}", file=sys.stderr, flush=True)
        return None


def origin(repo):
    """Where the inputs came from, for `pinned.py`. It isn't part of the key."""
    def git(*args):
        return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()
    sys.path.insert(0, str(repo / "macos"))
    import cross
    return {"commit": git("rev-parse", "HEAD"),
            "modified": bool(git("status", "--porcelain", "-uno", "--", *TREES)),
            "graph": {name: list(deps) for name, deps in cross.LIBRARY.items()}}


def check(repo, given, out, store, jobs=4):
    """Return the record of the run that proved these inputs, running it if there is none."""
    require(not os.path.lexists(out), "choose a new output directory")
    out.mkdir(parents=True)
    out = out.resolve()
    lld = linker()
    parts = stage_inputs(repo, given, out / "in")
    system = image(lld)
    key = identity({"parts": parts, "image": system})
    entry = store / f"{key}.json"
    record = stored(entry)
    if record:
        print(f"REUSED key {key[:16]}: proved by run {record['run']}, {record['started']}. "
              "Nothing was built or checked now.", flush=True)
        return record
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    run = f"{started}-{secrets.token_hex(4)}"
    print(f"Run {run}, key {key[:16]}", flush=True)
    begin = time.monotonic()
    outputs = stages(out, lld, jobs)
    for name, path in given.items():
        require(path.exists(), f"missing required input {name}: {path}")
    record = {"run": run, "started": started, "seconds": round(time.monotonic() - begin),
              "key": key, "parts": parts, "image": system, **origin(repo), **outputs}
    store.mkdir(parents=True, exist_ok=True)
    partial = entry.with_suffix(".partial")
    partial.write_text(json.dumps({"record": record, "sha256": identity(record)}, indent=2) + "\n")
    partial.replace(entry)
    print(f"PROVED key {key[:16]}: run {run}, {record['seconds']} s", flush=True)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path, help="new directory for the copy and both stages")
    for name, text in (("seed", "trusted native Rattle CLI"), ("bundle", "generated source bundle"),
                       ("library", "prebuilt AnTT static library"), ("shims", "its shim source"),
                       ("vendor", "cargo vendor directory for the checker")):
        parser.add_argument("--" + name, type=Path, required=True, help=text)
    parser.add_argument("--repository", type=Path, default=REPO)
    parser.add_argument("--store", type=Path,
                        default=Path.home() / "Library/Caches/rattle/isolated")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    given = {"seed": args.seed, "bundle": args.bundle, "bridge": args.library, "shims": args.shims,
             "vendor": args.vendor}
    try:
        check(args.repository.resolve(strict=True), given, args.out, args.store.absolute(), args.jobs)
    except subprocess.CalledProcessError as error:
        parser.exit(1, f"isolated: a stage failed with status {error.returncode}\n")
    except (ValueError, OSError) as error:
        parser.exit(1, f"isolated: {error}\n")


if __name__ == "__main__":
    main()
