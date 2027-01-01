#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""first_hour.py KIT DIR [--prove]: a new user's commands, run as the two pages print them.

  python3 -B first_hour.py --pages     only: are the pages' `sh` blocks the ones this file knows?

KIT is an installed Rattle (what `brew --prefix rattle-arm64` has in `libexec`), DIR a folder that
doesn't exist yet. The commands run with an empty HOME, the kit and the system on PATH and no
network. `brew` itself isn't run: .github/workflows/mac-tap.yml does that. `--prove` adds the
documented proof and a false program that it has to refuse; both take a long time.
"""
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
SAMPLE = "$(brew --prefix rattle-arm64)/libexec"
HELLO = "Hello from ARM64\n"

INSTALL = f'''brew install parasxos/tap/rattle-arm64
sample="{SAMPLE}/examples/hello.rt"
rattle-mac "$sample" -o "$(mktemp -d)/hello" --run
'''
QUICK = f'''rattle --help
project="{SAMPLE}/examples/hello.crates"
rattle-mac "$project" --quick --unproved -o ./quick --run
'''
PROVE = f'''project="{SAMPLE}/examples/hello.crates"
rattle-mac "$project" --prove -o "$(mktemp -d)/checked" --run
'''
# For people who build the kit, not for its users: not run here.
BUILD = '''python3 -B macos/package/dev/bundle.py "$prefix" "$handoff" kit.tar.gz
mkdir unpacked
tar -xzf kit.tar.gz -C unpacked
(cd unpacked/rattle && shasum -a 256 -c SHA256SUMS)
python3 -IB macos/package/dev/live/smoke.py "$PWD/unpacked/rattle"
'''

# Every `sh` block of each page, in order.
PAGES = {
    "README.md": [INSTALL],
    "macos/package/dev/README.md": [INSTALL, QUICK, PROVE, BUILD],
}

BROKEN = 'fn main() {\n    let x: u32 = "a";\n}\n'
FALSE = '''#[total]
fn identity(value: u8) -> u8
    ensures { result ≡ value }
{
    value
}

#[total]
fn main() -> u8
    ensures { result ≡ 42 }
{
    identity(43)
}
'''


def pages(root=ROOT):
    """Fails where a page has a block that isn't in PAGES, or lacks one that is."""
    for page, known in PAGES.items():
        found = re.findall(r"^```sh\n(.*?)^```$", (root / page).read_text(encoding="utf-8"),
                           re.MULTILINE | re.DOTALL)
        for number, (block, expected) in enumerate(zip(found, known), 1):
            if block != expected:
                raise ValueError(f"{page}: `sh` block {number} isn't the one that first_hour.py knows:\n{block}")
        if len(found) != len(known):
            raise ValueError(f"{page}: {len(found)} `sh` blocks, first_hour.py knows {len(known)}")


def files(folder):
    return {p.relative_to(folder).as_posix(): p.lstat().st_mtime_ns
            for p in folder.rglob("*") if not p.is_dir()}


class User:
    def __init__(self, kit, work):
        self.kit, self.work = kit, work
        self.home, self.tmp = work / "home", work / "tmp"
        for folder in (self.home, self.tmp, work / "bin", work / "tools"):
            folder.mkdir()
        for command in ("rattle-mac", "rattle-live", "rattle-trace", "rattle-bootstrap"):
            (work / "bin" / command).symlink_to(kit / "bin" / command)
        compiler = kit / "bin/rattle"
        (work / "bin/rattle").symlink_to(compiler if compiler.exists() else kit / "bin/rattle-host")
        # The formula puts its own Python and Bash before the system's.
        (work / "tools/python3").symlink_to(sys.executable)
        tools = kit / "tools" if (kit / "tools/python3").exists() else work / "tools"
        self.path = f"{work / 'bin'}:{tools}:/usr/bin:/bin:/usr/sbin:/sbin"

    def run(self, label, script, status=0):
        folder = self.work / label
        folder.mkdir()
        start = time.monotonic()
        done = subprocess.run(
            ["/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)(deny network*)",
             "/bin/sh", "-euc", script],
            cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, text=True,
            env={"HOME": str(self.home), "TMPDIR": str(self.tmp), "PATH": self.path})
        seconds = time.monotonic() - start
        if done.returncode != status:
            raise ValueError(f"{label}: ended with {done.returncode}, not {status}\n{done.stdout[-2000:]}{done.stderr[-4000:]}")
        print(f"ran {label}: {seconds:.1f} s", flush=True)
        return folder, done.stdout, done.stderr


def require(condition, message):
    if not condition:
        raise ValueError(message)


def first_hour(kit, work, prove):
    pages()
    work.mkdir()
    before = files(kit)
    user = User(kit, work)

    def documented(block):
        lines = block.replace(SAMPLE, str(kit)).splitlines(keepends=True)
        return "".join(line for line in lines if not line.startswith("brew "))

    if (kit / "bin/rattle").exists():
        user.run("identity", "rattle --version --json")
    _, said, _ = user.run("doctor", "rattle-mac --doctor")
    require('"runtime_probe": "passed"' in said, f"doctor: {said}")
    _, said, _ = user.run("first-program", documented(INSTALL))
    require(said == HELLO, f"the first program said {said!r}")
    folder, said, _ = user.run("quick", documented(QUICK))
    require(said.startswith("usage: rattle ") and said.endswith(HELLO) and (folder / "quick").is_file(),
            f"the Quick block said {said[-400:]!r}")

    # What a newcomer gets wrong: the message names their file, or the command they typed.
    (work / "wrong-type").mkdir()
    (work / "wrong-type/bad.rt").write_text(BROKEN)
    done = subprocess.run([str(work / "bin/rattle-mac"), "bad.rt", "-o", "bad"], cwd=work / "wrong-type",
                          capture_output=True, text=True, env={"HOME": str(user.home), "PATH": user.path})
    require(done.returncode == 1 and "bad.rt:2:18" in done.stderr and not (work / "wrong-type/bad").exists(),
            f"a type error: status {done.returncode}\n{done.stderr}")
    print("refused a type error, named bad.rt")
    _, _, errors = user.run("no-output", "rattle-mac missing.rt --run", status=2)
    require("usage: rattle-mac " in errors and "build.py" not in errors, f"without -o: {errors}")

    if prove:
        folder, said, errors = user.run("proof", documented(PROVE))
        require(said == HELLO and "Program MIR checked" in errors, f"the proof said {said!r}\n{errors[-2000:]}")
        (work / "false.rt").write_text(FALSE, encoding="utf-8")
        folder, said, errors = user.run("false-proof", "rattle-mac ../false.rt --prove -o answer --run", status=1)
        require("goal returns" in errors and not (folder / "answer").exists(),
                f"the false program was refused for another reason\n{errors[-4000:]}")
    else:
        print("not run: the documented proof and the false program (--prove)")

    require(files(kit) == before, "a command wrote into the kit, which an uninstall would have to know")
    kept = sorted(files(user.home))
    # Uninstalling removes the kit alone, so this is what stays with the user.
    other = [f for f in kept if not f.startswith(("Library/Caches/rattle/", "Library/Caches/com.apple.python/"))]
    require(not other, f"left in HOME: {other[:20]}")
    size = sum((user.home / f).lstat().st_size for f in kept)
    print(f"stays in HOME after an uninstall: {len(kept)} files of caches, {size / 1e6:.1f} MB")
    print(f"PASS{'' if prove else ' without the proofs'}")


def main(argv):
    if argv == ["--pages"]:
        pages()
        return print("PASS: every `sh` block of the two pages is known")
    words = [w for w in argv if w != "--prove"]
    if len(words) != 2:
        sys.exit(__doc__)
    first_hour(Path(words[0]).resolve(strict=True), Path(words[1]).resolve(), "--prove" in argv)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except ValueError as error:
        sys.exit(f"FAIL: {error}")
