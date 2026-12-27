#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Generate a tap formula from an already built Rattle bootstrap archive."""
import argparse
from pathlib import Path
import re
import tempfile

from install import digest, unpack, require_mac

NAME = "rattle-arm64"
REPOSITORY = "https://github.com/parasxos/rattle-arm64"

# Applied inside the test block after Homebrew resets SDKROOT.
TEST_LINKER = """    %w[LINKER LLD TEST_SDKROOT].each do |setting|
      key = "RATTLE_#{setting}"
      ENV[key] = ENV.fetch("HOMEBREW_#{key}") if ENV.key?("HOMEBREW_#{key}")
    end
    if ENV.key?("RATTLE_TEST_SDKROOT")
      # Stdenv also prepends its own SDK headers through CPATH. Mixing
      # those with another SDK's libSystem breaks pipe2 and dup3 on 27.
      ENV.delete("CPATH")
      ENV["SDKROOT"] = ENV.fetch("RATTLE_TEST_SDKROOT")
    end
"""

TEMPLATE = '''# SPDX-License-Identifier: Apache-2.0
class RattleArm64 < Formula
  desc "Experimental Rattle baseline compiler for Apple Silicon"
  homepage "@REPO@"
  url "@URL@"
  version "@VERSION@"
  sha256 "@SHA@"
  license "Apache-2.0"

  depends_on arch: :arm64
  depends_on macos: :sequoia

  def install
    system "/usr/bin/shasum", "-a", "256", "-c", "SHA256SUMS"
    system "/usr/bin/codesign", "--verify", "--strict", "bin/rattle-bootstrap"
    libexec.install Dir["*"]
    # Give Homebrew its top-level metadata without moving the files that
    # are covered by the preview's internal checksum manifest.
    %w[LICENSE NOTICE].each { |name| FileUtils.cp(libexec/name, prefix/name) }
    bin.install_symlink libexec/"bin/rattle-mac", libexec/"bin/rattle-bootstrap"
  end

  test do
''' + TEST_LINKER + '''    %w[rt crates].each do |extension|
      program = testpath/"hello-#{extension}"
      system bin/"rattle-mac", libexec/"examples/hello.#{extension}", "-o", program
      assert_equal "Hello from ARM64\\n", shell_output(program)
    end
  end
end
'''


def generate(archive, version, output, url=None):
    require_mac()
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", version):
        raise ValueError("use a numeric dotted version")
    if output.name != NAME + ".rb":
        raise ValueError(f"name the formula {NAME}.rb")
    archive = archive.resolve(strict=True)
    if not re.fullmatch(r"[a-zA-Z0-9_.-]+\.tar\.gz", archive.name):
        raise ValueError("expected a simple .tar.gz archive name")
    if url is not None:
        pattern = re.escape(REPOSITORY) + r"/releases/download/[A-Za-z0-9][A-Za-z0-9._-]*/" + re.escape(archive.name)
        if not re.fullmatch(pattern, url):
            raise ValueError("use this repository's release URL with the same archive filename")
    with tempfile.TemporaryDirectory() as tmp:
        unpack(archive, Path(tmp))
    text = (TEMPLATE.replace("@REPO@", REPOSITORY).replace("@VERSION@", version)
            .replace("@SHA@", digest(archive)).replace("@URL@", url or archive.as_uri()))
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as f:
        f.write(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--version", required=True, help="numeric dotted version")
    parser.add_argument("-o", "--output", type=Path, required=True, help="new Formula/rattle-arm64.rb")
    parser.add_argument("--url", help="release asset URL for this repo, defaults to local archive")
    args = parser.parse_args()
    generate(args.archive, args.version, args.output, args.url)


if __name__ == "__main__":
    main()
