#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Link a hosted compiler with rattle-native, against its Rust bridge as a pinned dylib.

`pin` is the one step with Apple's tools: clang makes the dylib from the bridge archive,
prelinks the runtime that binds it, and compiles rattle-native. `link` uses only what
`pin` wrote and the compiler of the generation. `check` does both and tries the result.
`generations` has a relinked compiler compile the compiler's crates and link its
successor, twice, and compares the two successors.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
MAC = HERE.parent
sys.path[:0] = [str(HERE), str(MAC)]
import cross
import layout
import macho

BRIDGE = "librattle_bridge.dylib"
PINNED = (BRIDGE, "runtime", "rattle-native", "descriptor")
CLI_LIBS = "core,os,access,heap,global,alloc,std"
NOTHING = {"PATH": "/var/empty"}


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(*args, **options):
    subprocess.run([str(a) for a in args], check=True, **options)


def binding(objects):
    """The functions that the runtime binds, and the assembly which binds them."""
    functions = layout.abi((objects / "antt.shims").read_text())
    table, jumps = layout.imports((objects / "rattle.imports").read_bytes())
    if set(jumps) != set(functions) | layout.LIBC:
        raise ValueError("the image's imports differ from the generated shims")
    names, targets, veneers = [], [], []
    for name in sorted(jumps):
        target = "rat_host_spawn" if name == "pthread_create" else name
        widths = functions.get(name, [])
        if len(widths) > 8 or 1 in widths:
            target = "rat_abi_" + name
            veneers += layout.veneer(name, widths)
        names.append(f'.asciz "{name}"')
        targets.append(f".quad _{target}")
    runtime = (MAC / "native/runtime.s").read_text()
    assert runtime.count(".quad L_launch") == 1
    assembly = [
        # ld places segments in the order of their first sections: this one precedes the guest's.
        # rat_enter has replaced SP. Give the program's first code libc's arguments of main.
        ".section __RIMPORT,__text,regular,pure_instructions", ".p2align 3",
        ".globl _rat_host", "_rat_host:", "ldr x0, [sp]", "add x1, sp, #8",
        "add x2, x1, x0, lsl #3", "add x2, x2, #8", "b L_main",
        f".space {layout.TABLE - 20}", "L_main:", f".space {layout.PROGRAM - layout.TABLE}",
        runtime.replace(".quad L_launch", ".quad _rat_host"),
        ".section __TEXT,__text,regular,pure_instructions", ".p2align 2", *veneers,
        ".section __TEXT,__rnames", *names,
        ".section __DATA,__rbinds", ".p2align 3", *targets,
    ]
    return table, [n for n in jumps if n not in layout.LIBC], "\n".join(assembly) + "\n"


def pin(args):
    objects = args.generation.resolve() / "objects"
    out = args.pinned
    out.mkdir()
    table, shims, assembly = binding(objects)
    (out / "descriptor").write_bytes(layout.descriptor(table))
    sdk = macho.sdk()
    clang = ["xcrun", "clang", "-arch", "arm64", "-isysroot", sdk,
             "-mmacosx-version-min=" + macho.minimum()]
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        exports = work / "exports"
        exports.write_text("".join(f"_{name}\n" for name in sorted(shims)))
        run(*clang, "-dynamiclib", f"-Wl,-install_name,@executable_path/{BRIDGE}",
            f"-Wl,-exported_symbols_list,{exports}", *[f"-Wl,-u,_{name}" for name in shims],
            "-Wl,-S", args.bridge.resolve(), "-liconv", "-framework", "Security",
            "-framework", "CoreFoundation", "-o", out / BRIDGE)
        (work / "runtime.s").write_text(assembly)
        segments = [f"-Wl,-segprot,{name},{p},{p}" for name, p in
                    (("__RIMPORT", "rx"), ("__RRO", "r"), ("__RTEXT", "rx"), ("__RDATA", "rw"))]
        run(*clang, "-O1", "-Wl,-no_adhoc_codesign,-no_fixup_chains,-headerpad,0x200,-x", *segments,
            "-I", macho.RUNTIME, HERE / "hosted.c", macho.RUNTIME / "gate.s", work / "runtime.s",
            out / BRIDGE, "-o", out / "runtime")
        # rattle-native as a kit has it (macos/native/build.sh), with the runtime of user programs.
        run(*clang, "-O1", "-Wl,-no_adhoc_codesign,-no_fixup_chains,-headerpad,0x200,-x", *segments[1:],
            macho.RUNTIME / "shim.c", macho.RUNTIME / "gate.s", MAC / "native/runtime.s",
            "-o", work / "own")
        run(*clang, "-O2", "-Wall", "-Wextra", "-Werror",
            f"-Wl,-sectcreate,__TEXT,__rtemplate,{work / 'own'}", MAC / "native/main.c",
            "-o", out / "rattle-native")
    pins = {name: checksum(out / name) for name in PINNED}
    (out / "pins.json").write_text(json.dumps(pins, indent=1) + "\n")
    print("pinned", pins[BRIDGE])


def link(args, compiler=None):
    generation, pinned = args.generation.resolve(), args.pinned.resolve()
    pins = json.loads((pinned / "pins.json").read_text())
    for name in PINNED:
        if checksum(pinned / name) != pins[name]:
            sys.exit(f"FAIL: {name} is not the pinned file")
    out = args.output.resolve()
    out.mkdir()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        run(compiler or generation / "rattle", "link", "--library-crates", CLI_LIBS, "--crate-name", "rattle",
            "--output", work / "joined", "--unproved", "--image", pinned / "descriptor",
            *sorted((generation / "objects").glob("*.object")), cwd=work, env=NOTHING)
        run(pinned / "rattle-native", "--hosted", work / "joined", "--runtime", pinned / "runtime",
            "-o", out / "rattle", env=NOTHING)
    shutil.copy(pinned / BRIDGE, out / BRIDGE)
    print("linked", checksum(out / "rattle"))


def refused(command, needle, **options):
    done = subprocess.run([str(a) for a in command], capture_output=True, text=True, **options)
    if done.returncode == 0 or needle not in done.stderr:
        sys.exit(f"FAIL: not refused for {needle!r}: {done.returncode} {done.stderr[:2000]}")
    return next(line for line in done.stderr.splitlines() if needle in line)


def units_of_library(share):
    return [f"{name}=" + ",".join([str(share / "library" / name / "src/lib.rt"), *needs])
            for name, needs in cross.LIBRARY.items()]


def try_cli(cli, pinned, share, work):
    """What a linked compiler has to do, and to refuse."""
    work.mkdir()
    run("/usr/bin/codesign", "--verify", "--strict", cli)
    # It builds a program, which the pinned writer makes a Mac executable of.
    build = [cli, "build", "--unproved", "--threads", "1", "--library-crates", CLI_LIBS,
             "--crate-name", "app", *units_of_library(share)]
    run(*build, "--output", work / "hello.elf", f"app={MAC / 'hello.rt'},core,std",
        cwd=work, env=NOTHING)
    run(pinned / "rattle-native", "--image", work / "hello.elf", "-o", work / "hello", env=NOTHING)
    said = subprocess.run([str(work / "hello")], capture_output=True, text=True, check=True).stdout
    if "Hello from ARM64" not in said:
        sys.exit(f"FAIL: hello printed {said!r}")
    wrong = work / "wrong.rt"
    text = (MAC / "hello.rt").read_text()
    head = "fn main() -> u8 {"
    assert text.count(head) == 1
    wrong.write_text(text.replace(head, head + "\n    let _n: u32 = true;"))
    typed = refused([*build, "--output", work / "wrong.elf", f"app={wrong},core,std"],
                    "expected `u32`, found `bool`", cwd=work, env=NOTHING)

    # AnTT is behind the bridge: it checks the whole logic.
    logic = share / "logic"
    names = [line.split()[0] for line in (logic / "hashes").read_text().splitlines()]
    run(cli, "logic", "--crate-name", "app", "--output", work / "checked",
        "--logic-hashes", logic / "hashes",
        *(word for name in names for word in ("--logic", f"{name}={logic / name}")),
        cwd=work, env=NOTHING)

    alone = work / "alone"
    alone.mkdir()
    shutil.copy(cli, alone / "rattle")
    gone = refused([alone / "rattle", "--help"], "Library not loaded")
    data = bytearray((pinned / BRIDGE).read_bytes())
    data[len(data) // 2] ^= 1
    changed = work / "changed"
    shutil.copytree(pinned, changed)
    (changed / BRIDGE).write_bytes(data)
    broken = refused(["/usr/bin/codesign", "--verify", "--strict", changed / BRIDGE], "invalid")
    unpinned = refused([sys.executable, "-B", Path(__file__).resolve(), "link", work, changed,
                        work / "out"], "is not the pinned file")
    shutil.rmtree(changed)
    return f"controls: {typed!r}, {gone.strip()[:60]!r}, {broken[-60:]!r}, {unpinned!r}"


def check(args):
    work = args.output.resolve()
    work.mkdir()
    pinned = work / "pinned"
    pin(argparse.Namespace(generation=args.generation, bridge=args.bridge, pinned=pinned))
    for name in ("one", "two"):
        link(argparse.Namespace(generation=args.generation, pinned=pinned, output=work / name))
    cli = work / "one/rattle"
    if cli.read_bytes() != (work / "two/rattle").read_bytes():
        sys.exit("FAIL: two links differ")
    said = try_cli(cli, pinned, args.share.resolve(), work / "tried")
    print(f"PASS: {cli.stat().st_size} bytes, the same twice, verified by codesign; "
          f"builds hello and checks the logic; {said}")


def compile_crates(compiler, sources, units, out, jobs):
    """The compiler's crates, with the generated shims and imports, in `out`/objects."""
    import generations as chain
    out.mkdir()
    chain.compile_all(compiler, sources, units, out / "objects", jobs)


def bridge_archive(args, shims, work):
    """librattle_host.a for these shims, from the checkout's AnTT and vendored crates."""
    sys.path[:0] = [str(MAC / "package/dev/host")]
    import generations as chain
    spec = importlib.util.spec_from_file_location("host_compile", MAC / "package/dev/host/compile.py")
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    os.environ.update(RATTLE_MACOS_MIN="26.0", MACOSX_DEPLOYMENT_TARGET="26.0")
    host.adapt(MAC.parent, work / "adapted")
    (work / "bridge").mkdir()
    return host.bridge(chain.native, work / "adapted", shims, args.vendor.resolve(), work / "bridge")


MATERIALIZE = """
import sys; from pathlib import Path
mac = Path(sys.argv[1])
sys.path[:0] = [str(mac / "rebuild"), str(mac / "optimizer"), str(mac)]
import seed
seed.materialize(Path(sys.argv[2]), Path(sys.argv[3]), True)
"""


def generations(args):
    import generations as chain
    work = args.output.resolve()
    work.mkdir()
    sources = work / "sources"
    # rebuild/ has its own native.py, so its copy of the sources runs on its own.
    run(sys.executable, "-B", "-c", MATERIALIZE, MAC, args.bundle.resolve(), sources)
    units = chain.capture.plan(sources)
    print(f"{len(units)} crates", flush=True)
    pinned, share = work / "pinned", args.share.resolve()
    compiler, linked = args.compiler.resolve(), []
    for number in (2, 3):
        objects = work / f"objects-{number}"
        compile_crates(compiler, sources, units, objects, args.jobs)
        if not pinned.exists():
            with tempfile.TemporaryDirectory(dir=work) as tmp:
                library = bridge_archive(args, objects / "objects/antt.shims", Path(tmp).resolve())
                pin(argparse.Namespace(generation=objects, bridge=library, pinned=pinned))
        out = work / f"generation-{number}"
        link(argparse.Namespace(generation=objects, pinned=pinned, output=out), compiler)
        compiler = out / "rattle"
        linked.append(out)
    two, three = (out / "rattle" for out in linked)
    for out in linked:
        print(out.name, checksum(out / "rattle"), try_cli(out / "rattle", pinned, share,
                                                        work / f"tried-{out.name}"), flush=True)
    if two.read_bytes() != three.read_bytes():
        sys.exit(f"FAIL: generations 2 and 3 differ: {two} {three}")
    print(f"PASS: generations 2 and 3 are the same {two.stat().st_size} signed bytes, "
          f"{len(units)} crates each, bridge {checksum(pinned / BRIDGE)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    one = modes.add_parser("pin")
    one.add_argument("generation", type=Path)
    one.add_argument("bridge", type=Path, help="librattle_host.a")
    one.add_argument("pinned", type=Path, help="new folder")
    two = modes.add_parser("link")
    two.add_argument("generation", type=Path)
    two.add_argument("pinned", type=Path)
    two.add_argument("output", type=Path, help="new folder")
    three = modes.add_parser("check")
    three.add_argument("generation", type=Path)
    three.add_argument("bridge", type=Path, help="librattle_host.a")
    three.add_argument("share", type=Path, help="share/rattle of a kit for the generation's sources")
    three.add_argument("output", type=Path, help="new folder")
    four = modes.add_parser("generations")
    four.add_argument("compiler", type=Path, help="generation 1: a rattle that `link` wrote")
    four.add_argument("bundle", type=Path, help="the three generated crates")
    four.add_argument("vendor", type=Path, help="vendored crates of AnTT's lock file")
    four.add_argument("share", type=Path, help="share/rattle of a kit, for its library and logic")
    four.add_argument("output", type=Path, help="new folder")
    four.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    {"pin": pin, "link": link, "check": check, "generations": generations}[args.mode](args)


if __name__ == "__main__":
    main()
