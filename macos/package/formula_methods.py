#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise Homebrew's Formula and Keg methods directly, without CLI install/upgrade."""
import argparse
import os
from pathlib import Path
import tempfile

import formula
import install
import lifecycle
import pack


METHODS = """
require "extend/ENV"
require "formulary"
require "formula_assertions"
require "keg"
require "tab"
file, stage, dest, checksum, previous = ARGV
f = Formulary.from_path(Pathname(file))
raise "wrong destination" unless f.prefix == Pathname(dest) && !f.prefix.exist?
raise "wrong formula or archive" unless f.test_defined? && f.stable.checksum.to_s == checksum
f.prefix.mkpath
Dir.chdir(stage) { f.install }
Tab.create(f).write
(f.prefix/".brew").mkpath
FileUtils.cp(file, f.prefix/".brew")
unless previous.empty?
  old = Pathname(previous)
  raise "wrong previous keg" unless old.parent == f.prefix.parent && old != f.prefix
  Keg.new(old).unlink
end
Keg.new(f.prefix).link
f.extend(Homebrew::Assertions)
ENV.extend(Stdenv)
ENV.setup_build_environment(formula: f, testing_formula: true)
Pathname.activate_extensions!
f.run_test
raise "expected both example checks" unless f.assertions >= 2
"""


def check(work, archive, checksum):
    root, brew = lifecycle.brew_copy(work)
    file = root / "Library/Taps/parasxos/homebrew-rattle/Formula/rattle-arm64.rb"
    rack = root / "Cellar" / formula.NAME
    previous = ""
    if install.digest(archive) != checksum:
        raise ValueError("archive changed")
    for version in ("0.1.0", "0.1.1"):
        if previous:
            file.unlink()
        formula.generate(archive, version, file)
        if not previous and (root / "Library/Homebrew/cmd/trust.rb").is_file():
            brew("trust", "--formula", lifecycle.TAPPED_NAME)
        if previous:
            plan = brew("upgrade", "--dry-run", "--no-ask", lifecycle.TAPPED_NAME, capture=True)
            print(plan, flush=True)
            if not any(formula.NAME in line and f"{previous.name} -> {version}" in line
                       for line in plan.splitlines()):
                raise ValueError("brew upgrade --dry-run did not select the expected change")
            if (root / "Library/Taps/homebrew/homebrew-core").exists():
                raise ValueError("unexpected homebrew/core checkout")
        stage = work / version
        stage.mkdir()
        install.unpack(archive, stage)
        keg = rack / version
        brew("ruby", "-e", METHODS, file, stage, keg, checksum, previous)
        for name in (install.LAUNCHER, install.COMPILER):
            command = root / name
            if not command.is_symlink() or command.resolve(strict=True) != keg / "libexec" / name:
                raise ValueError(f"{name} did not link to version {version}")
        previous = keg
        print(f"PASS Homebrew Ruby Formula#install, Keg#link and Formula#run_test {version}", flush=True)
    brew("uninstall", "--force", lifecycle.TAPPED_NAME)
    for name in (install.LAUNCHER, install.COMPILER, "Cellar/" + formula.NAME):
        if os.path.lexists(root / name):
            raise ValueError(f"left behind {name}")
    print("PASS brew uninstall. Ruby method checks do not establish brew install or upgrade.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path)
    parser.add_argument("handoff", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="rattle-methods-", dir="/private/tmp") as tmp:
        work = Path(tmp).resolve()
        archive = work / "rattle-arm64.tar.gz"
        digest = pack.pack(args.prefix.resolve(strict=True), args.handoff.resolve(strict=True), archive)
        check(work, archive, digest)
