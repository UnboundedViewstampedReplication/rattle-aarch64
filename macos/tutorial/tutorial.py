#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check a native Mac example or verify its contract with the Linux proof compiler."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
MAC = HERE.parent
SOURCE = HERE / "src/main.rt"
CONTRACT = "ensures { result ≡ left + right }"
FALSE = "ensures { result ≡ 260 }"
EXPECTED = b"two trays: 260\nempty: 0\nfull: 510\n"
FLAGS = ["--nofetch", "--repository_disable_download", "--run_validations",
         "--sandbox_default_allow_network=false", "--lockfile_mode=off",
         "--jobs=2", "--color=no", "--curses=no"]


def replace_once(text, original, replacement):
    if text.count(original) != 1:
        raise ValueError(f"expected a single {original!r} in the lesson")
    return text.replace(original, replacement)


def run_check(program, expected):
    result = subprocess.run([program], stdin=subprocess.DEVNULL, capture_output=True, timeout=15)
    if (result.returncode, result.stdout, result.stderr) != (0, expected, b""):
        raise ValueError(f"unexpected program result: {result}")
    print(result.stdout.decode(), end="", flush=True)


def installed_example(launcher, compiler):
    # Homebrew links both commands into the keg's bin directory. The launcher
    # itself lives under libexec/bin and selects its sibling compiler.
    command = launcher.resolve(strict=True)
    if not compiler.samefile(command.with_name(compiler.name)):
        raise ValueError("the launcher and compiler belong to different installations")
    example = command.parents[1] / "examples/hello.rt"
    if not example.is_file():
        raise ValueError(f"missing installed example {example}")
    return example


def native(prefix, handoff):
    sys.path.insert(0, str(MAC / "package"))
    import install
    install.require_mac()
    with tempfile.TemporaryDirectory(prefix="rattle-tutorial-") as tmp:
        work = Path(tmp).resolve()
        if handoff:
            import pack
            archive = work / "rattle.tar.gz"
            digest = pack.pack(prefix, handoff, archive)
            prefix = work / "installed"
            subprocess.run([sys.executable, "-IB", MAC / "package/install.py", archive,
                            prefix, "--sha256", digest], check=True, timeout=300)
            print("PASS offline install from local archive", flush=True)
        compiler, launcher = prefix / install.COMPILER, prefix / install.LAUNCHER
        install.verify_binary(compiler)
        if handoff or launcher.exists() or launcher.is_symlink():
            command = [launcher]
            hello = installed_example(launcher, compiler)
        else:
            command = [sys.executable, "-B", MAC / "bootstrap/build.py", prefix]
            hello = MAC / "hello.rt"
        lesson = work / "lesson.rt"
        lesson.write_bytes(SOURCE.read_bytes())
        edit = work / "edit.rt"
        edit.write_text(replace_once(lesson.read_text(), "combined(250, 10)", "combined(250, 11)"))
        for source, expected in ((hello, b"Hello from ARM64\n"), (lesson, EXPECTED),
                                 (edit, EXPECTED.replace(b"260", b"261"))):
            output = work / source.stem
            subprocess.run([*command, source, "-o", output], cwd=work, check=True, timeout=900)
            install.verify_binary(output)
            run_check(output, expected)
        print("PASS native hello, lesson and edit. The bootstrap does not check proofs.")


def inputs(tree):
    module = ('bazel_dep(name = "rattle")\n'
              f'local_path_override(module_name = "rattle", path = {json.dumps(str(tree))})\n')
    files = {"MODULE.bazel": module.encode(), ".bazelversion": (tree / ".bazelversion").read_bytes()}
    for name in ("src/main.rt", "proofs/Lib.antt", "BUILD.bazel"):
        files[name] = files["control/" + name] = (HERE / name).read_bytes()
    files["control/src/main.rt"] = replace_once(files["src/main.rt"].decode(), CONTRACT, FALSE).encode()
    return files


def prepare(folder, tree):
    files = inputs(tree)
    folder.mkdir(mode=0o700)
    for name, data in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as file:
            file.write(data)
    print(f"Prepared lesson and false contract in {folder}. No proof was run.")


def check_workspace(folder, tree):
    files = inputs(tree)
    for name, expected in files.items():
        path = folder / name
        if path.resolve(strict=True) != path or path.read_bytes() != expected:
            raise ValueError(f"changed tutorial input {name}, prepare a new workspace")
    for base in (folder, folder / "control"):
        if (base / "BUILD").exists():
            raise ValueError("unexpected alternate BUILD file")
        for sub in ("src", "proofs", "specs", "lemmas"):
            root = base / sub
            if root.is_symlink() or any(p.relative_to(folder).as_posix() not in files
                                        for p in root.rglob("*")):
                raise ValueError(f"unexpected files under {root}")


def check_graph(graph, package):
    label = f"//{package}:program"
    targets = {t["id"] for t in graph["targets"] if t["label"].lstrip("@") == label}
    prefix = package + "/" if package else ""
    outputs = {}
    forbidden = {"--unproved", "--unproved-module", "--trial", "--only", "--axiom", "--no-callees"}
    for step in ("theorem", "verdict"):
        selected = [a for a in graph["actions"] if a.get("targetId") in targets
                    and a.get("mnemonic") == "Rattle" + step.title()]
        if len(selected) != 1:
            raise ValueError(f"missing or ambiguous {step} action for {label}")
        args = selected[0]["arguments"]
        if (step not in args or "--checked-logic" not in args or "--output" not in args
                or "--crate-name" not in args or args[args.index("--crate-name") + 1] != "program"
                or any(word.partition("=")[0] in forbidden for word in args)):
            raise ValueError(f"expected a checked {step} for {label}")
        outputs[step] = args[args.index("--output") + 1]
        if step == "theorem":
            if (prefix + "src/main.rt" not in args or "--antt" not in args
                    or "Lib.antt=" + prefix + "proofs/Lib.antt" not in args):
                raise ValueError(f"missing source or proof in {label}")
        elif outputs["theorem"] not in args:
            raise ValueError(f"verdict does not consume {label}'s theorem")


def check_rejection(status, text):
    # The return expression is the only one with this postcondition.
    hit = re.search(r"goal returns(?:, line [0-9]+)? : ⟦result ≡ 260⟧", text)
    if status != 1 or not hit:
        raise ValueError(f"expected the false postcondition to remain open, got {status}:\n{text[-1600:]}")
    print(hit.group(0))


def prove(folder, tree, bazel):
    if platform.system() != "Linux":
        raise ValueError("use Linux with the full compiler for the theorem and verdict")
    if not (tree / "build/rattle").is_file():
        raise ValueError("build the full Linux compiler in rattle/build/rattle first")
    check_workspace(folder, tree)
    command = [bazel, "--batch", "--ignore_all_rc_files"]
    for package in ("", "control"):
        target = f"//{package}:program"
        print(f"Checking {target}", flush=True)
        query = [*command, "aquery", *FLAGS, "--output=jsonproto", "--include_commandline",
                 f'mnemonic("Rattle(Theorem|Verdict)", {target})']
        graph = subprocess.check_output(query, cwd=folder, timeout=600)
        check_graph(json.loads(graph), package)
        build = [*command, "build", *FLAGS, target]
        if package:
            result = subprocess.run(build, cwd=folder, capture_output=True, timeout=3600)
            check_rejection(result.returncode, (result.stderr + result.stdout).decode(errors="replace"))
        else:
            subprocess.run(build, cwd=folder, check=True, timeout=6 * 3600)
            run_check(folder / "bazel-bin/program", EXPECTED)
        check_workspace(folder, tree)
    print("PASS Linux theorem and verdict build, output and false contract rejection.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    mac = commands.add_parser("native", help="run the Mac lesson with an installed or bootstrap prefix")
    mac.add_argument("prefix", type=Path)
    mac.add_argument("--handoff", type=Path, help="first pack and install this matching bootstrap")
    for action in ("prepare", "prove"):
        cmd = commands.add_parser(action)
        cmd.add_argument("workspace", type=Path, help="new directory for prepare, same for prove")
        cmd.add_argument("--tree", type=Path, default=MAC.parent / "rattle")
        if action == "prove":
            cmd.add_argument("--bazel", type=Path, required=True, help="installed Linux Bazel binary")
    args = parser.parse_args()
    print("Lesson source SHA-256", hashlib.sha256(SOURCE.read_bytes()).hexdigest(), flush=True)
    try:
        if args.action == "native":
            native(args.prefix.resolve(strict=True), args.handoff and args.handoff.resolve(strict=True))
        elif args.action == "prepare":
            prepare(args.workspace.absolute(), args.tree.resolve(strict=True))
        else:
            prove(args.workspace.resolve(strict=True), args.tree.resolve(strict=True),
                  args.bazel.resolve(strict=True))
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
        parser.exit(1, f"tutorial: {error}\n")


if __name__ == "__main__":
    main()
