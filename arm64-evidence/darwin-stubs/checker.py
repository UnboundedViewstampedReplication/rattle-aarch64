#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the specs/ and proofs/ of a folder as the crate darwin_stubs, with the compiler of a kit.

usage: KIT=/path/to/kit checker.py FOLDER

The assembler's specification of its encoder, which mount.sh stages, is checked first and the crate on it.
No program is compiled. Exit 0: all checked. 1: refused, with the checker's message above. """
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def checked(kit, crates, work):
    """interface, contracts, theorem and typing for each crate."""
    share = kit / "share/rattle"
    options = ["--logic-hashes", str(share / "logic/hashes")]
    for line in (share / "logic/hashes").read_text().splitlines():
        logic = line.split()[0]
        options += ["--logic", f"{logic}={share / 'logic' / logic}"]

    def step(action, name, output, *args):
        print(f"checker: {action} {name}", flush=True)
        subprocess.run([str(kit / "bin/rattle-host"), action, "--crate-name", name, "--threads", "5",
                        "--output", output, "--library-crates", "core", *args],
                       cwd=work, check=True, stdin=subprocess.DEVNULL)

    step("logic", crates[-1][0], "checked", *options)
    options += ["--checked-logic", "checked"]
    for index, (name, source, specs, proofs) in enumerate(crates):
        below = [c[0] for c in crates[:index]]
        faces = [w for d in below for w in ("--interface", d + ".interface")]
        codegen = [w for d in below for w in ("--codegen-interface", d + ".rtc")]
        read = [w for d in below for w in ("--contracts", d + ".contracts")]
        step("interface", name, name + ".interface", source, *faces, *codegen,
             "--codegen-output", name + ".rtc")
        inputs = [source, *faces, *codegen, *options, *read]
        step("contracts", name, name + ".contracts", *inputs, *antt(specs))
        step("theorem", name, name + ".theorem", *inputs, "--contracts", name + ".contracts",
             *(antt(proofs) if proofs else ["--antt", f"Lib.antt={share / 'host/Lib.antt'}"]))
        step("typing", name, name + ".typing", name + ".theorem", *options, *read,
             "--contracts", name + ".contracts")


def antt(root):
    return [w for p in sorted(root.rglob("*.antt"))
            for w in ("--antt", f"{p.relative_to(root).as_posix()}={p}")]


def main(argv):
    if len(argv) != 1 or "KIT" not in os.environ:
        sys.exit(__doc__)
    kit, folder = Path(os.environ["KIT"]).resolve(strict=True), Path(argv[0]).resolve(strict=True)
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch).resolve()
        subprocess.run(["bash", str(HERE / "mount.sh"), str(work)], check=True)
        assembler = work / "a64_assembler"
        (assembler / "Lib.antt").write_text(
            "".join(f"pub mod {p.stem}\n" for p in sorted(assembler.glob("*.antt"))))
        (work / "core").mkdir()
        (work / "core/lib.rt").write_text('#[lang = "prelude"] pub mod prelude {}\n')
        (work / "core/Lib.antt").write_text("")
        (work / "empty.rt").write_text("")
        out = work / "out"
        out.mkdir()
        try:
            checked(kit, [("core", work / "core/lib.rt", work / "core", None),
                          ("a64_assembler", work / "empty.rt", assembler, None),
                          ("darwin_stubs", work / "empty.rt", folder / "specs", folder / "proofs")], out)
        except subprocess.CalledProcessError as error:
            print(f"checker: REFUSED at {error.cmd[1]} {error.cmd[3]}")
            return 1
    print("checker: CHECKED")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
