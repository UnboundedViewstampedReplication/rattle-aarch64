#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a trusted Mac project. Relative options start beside the project file."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[3]
sys.path.insert(0, str(HERE))
import build  # noqa: E402


def main():
    parser = argparse.ArgumentParser(prog="rattle-mac project", description=__doc__, allow_abbrev=False)
    parser.add_argument("project", type=Path, help=".rt, dialect .rs, .crates or mixed .toml")
    parser.add_argument("-o", "--output", required=True, type=Path, help="new executable")
    parser.add_argument("--work", type=Path, help="scratch parent outside the source directory")
    parser.add_argument("--store", type=Path, help="private cache parent outside the source directory")
    parser.add_argument("--jobs", type=int, help="maximum concurrent Rattle crates (1 to 99)")
    parser.add_argument("--library", type=Path, help="compatible bootstrap library directory, unproved only")
    parser.add_argument("--manifest", action="store_true", help="read a mixed .crates file")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--unproved", action="store_true", help="skip proof checks, required for mixed inputs")
    mode.add_argument("--prove", action="store_true", help="allow missing library proofs to be built")
    args = parser.parse_args()
    try:
        source = args.project.resolve(strict=True)
        if not source.is_file() or source.suffix not in (".rt", ".rs", ".crates", ".toml"):
            parser.error("choose a .rt, dialect .rs, .crates or .toml file")
        root = source.parent
        output = root / args.output
        if not output.parent.is_dir() or output.exists() or output.is_symlink():
            parser.error("choose a new output file in an existing folder")
        mixed = args.manifest or source.suffix == ".toml"
        if mixed:
            if not args.unproved or source.suffix not in (".crates", ".toml"):
                parser.error("mixed builds need --unproved and a .crates or .toml file")
            if args.jobs is not None or args.library or args.store:
                parser.error("mixed builds do not accept --jobs, --library or --store")
        else:
            build.cross.project(source)
        if args.jobs is not None and not 1 <= args.jobs <= 99:
            parser.error("--jobs must be between 1 and 99")
        library = None
        if args.library:
            if not args.unproved:
                parser.error("--library selects bootstrap files and requires --unproved")
            library = (root / args.library).resolve(strict=True)
            for name in build.LIB_FILES:
                if not (library / name).is_file():
                    parser.error(f"missing library input {library / name}")
        work = (root / args.work).resolve() if args.work else None
        store = (root / args.store).resolve() if args.store else None
        for path in (work, store):
            if path and (path.is_relative_to(root) or path.is_relative_to(KIT)):
                parser.error("keep --store and --work outside the project and kit")
        if work:
            work.mkdir(mode=0o700, parents=True, exist_ok=True)
        if args.unproved and not mixed:
            print("rattle-mac: unproved bootstrap project", file=sys.stderr)
            build.build(KIT, source, output, cache_dir=store and store / "baseline",
                        jobs=args.jobs or 1, library_dir=library, work_dir=work)
            return
        env = os.environ.copy()
        if args.jobs:
            env["RATTLE_PROOF_JOBS"] = str(args.jobs)
        if store:
            env["RATTLE_PROOF_CACHE"] = str(store / "proofs")
        with tempfile.TemporaryDirectory(dir=work or output.parent) as tmp:
            artifact = Path(tmp) / "program"
            flags = ["manifest", "--unproved"] if mixed else ["--prove"] if args.prove else []
            subprocess.run([KIT / "bin/rattle-mac", *flags, source, "-o", artifact],
                           env=env, check=True)
            build.publish(artifact, output)
    except KeyboardInterrupt:
        parser.exit(130, "rattle-mac project: cancelled\n")
    except subprocess.CalledProcessError as error:
        parser.exit(error.returncode if error.returncode > 0 else 1)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
