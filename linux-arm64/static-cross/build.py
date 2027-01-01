"""Build a static ARM64 Linux program on an Apple Silicon Mac, with the installed kit.

    python3 -B linux-arm64/static-cross/build.py --kit KIT app.rt -o app

KIT is the installed Mac package's folder. Its `rattle-host` runs on the Mac and writes Linux code,
and it links a program without C or Rust functions itself, so no Linux toolchain is needed. The
library is compiled from the sources that the kit ships. No proof is checked.
"""
import argparse, subprocess, sys
from pathlib import Path

# Each library crate after the crates that it uses.
LIBRARY = (("core", ""), ("os", "core"), ("access", "core,os"), ("heap", "core,os,access"),
           ("global", "core,heap"), ("alloc", "core,access,global"),
           ("std", "core,os,access,global,alloc,heap"))
LEVELS = {"baseline": ["--baseline"], "dev": [], "O3": ["-O3", "--no-fallback"]}


def build(kit, source, output, level="dev"):
    """Compile `source` to the static Linux executable `output`, or raise with the compiler's words."""
    compiler, sources = kit / "bin/rattle-host", kit / "share/rattle/library"
    if not compiler.is_file() or not sources.is_dir():
        raise ValueError(f"{kit} has no bin/rattle-host and share/rattle/library")
    crates = [f"{name}={sources / name / 'src/lib.rt'}" + (f",{below}" if below else "")
              for name, below in LIBRARY]
    name = source.stem.replace("-", "_")
    done = subprocess.run(
        [compiler, "build", "--target", "aarch64-linux", "--unproved", *LEVELS[level],
         "--library-crates", ",".join(n for n, _ in LIBRARY), "--crate-name", name,
         "--output", output.resolve(), *crates, f"{name}={source.resolve()},core,std"],
        capture_output=True, text=True)
    if done.returncode:
        raise ValueError(f"rattle-host ended with {done.returncode}\n{(done.stdout + done.stderr)[-2000:]}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", type=Path, help="the root file of a crate that uses std")
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--kit", type=Path, required=True)
    parser.add_argument("--level", choices=LEVELS, default="dev")
    args = parser.parse_args()
    try:
        build(args.kit, args.source, args.output, args.level)
    except ValueError as error:
        sys.exit(f"error: {error}")


if __name__ == "__main__":
    main()
