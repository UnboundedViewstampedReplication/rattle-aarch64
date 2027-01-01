#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Write the tap's formula for a release of several files, each named by commit and SHA-256.

  python3 tap_formula.py --version 0.3.2 --base COMMIT:rattle-tahoe-0.2.0.tar.gz \\
      --host COMMIT:rattle-host-0.3.0.tar.xz --driver COMMIT:rattle-driver-0.3.2.tar.gz -o rattle-arm64.rb

The files are read from the commit itself, in the git repository --repo, so a formula can't name bytes that the
commit doesn't have. --host names the whole archive: its parts NAME.a, NAME.b, ... are at that commit (parts.py).
--proofs FILE with --proofs-url URL adds the release's proof records, so that the plain command of a brew user is
checked from the first build. Without them, a version after 0.3.2 refuses the plain command until there are records.
Nothing is pushed or installed. The commits have to be public before the formula works.
Before a release, `python3 -B test_release.py --published` checks that this writes the formula of 0.3.2 again.
"""
import argparse
import hashlib
from pathlib import Path
import re
import string
import subprocess

# What the formula installs and checks, which assemble.py does too.
SIGNED = ("rattle-bootstrap", "rattle-native")
HOSTED = ("rattle-host", "antt-core")
TREES = ("share/rattle/library", "share/rattle/logic")
NOTICES = "notices/antt/hosted"
DRIVER_FOLDER = "share/rattle/host"
EMITTER = "rattle-emit"

TEMPLATE = '''# SPDX-License-Identifier: Apache-2.0
class RattleArm64 < Formula
  desc "Rattle compiler, native linker and live developer tools for Apple Silicon"
  homepage "https://github.com/parasxos/rattle-arm64"
  url "https://raw.githubusercontent.com/parasxos/rattle-arm64/@BASE_COMMIT@/@BASE_NAME@"
  version "@VERSION@"
  sha256 "@BASE_SHA@"
  license "Apache-2.0"

  depends_on arch: :arm64
  depends_on macos: :tahoe
  depends_on "bash"
  depends_on "python@3.13"

@HOST_RESOURCES@  resource "driver" do
    url "https://raw.githubusercontent.com/parasxos/rattle-arm64/@DRIVER_COMMIT@/@DRIVER_NAME@"
    version "@DRIVER_VERSION@"
    sha256 "@DRIVER_SHA@"
  end
@PROOFS_RESOURCE@
  def install
    system "/usr/bin/shasum", "-a", "256", "-c", "SHA256SUMS"
    %w[@SIGNED@].each do |command|
      system "/usr/bin/codesign", "--verify", "--strict", "bin/#{command}"
    end
    libexec.install Dir["*"]
    %w[LICENSE NOTICE].each { |name| FileUtils.cp(libexec/name, prefix/name) }
    # Each part has its own Homebrew digest. Check the combined archive
    # before extracting it and then verify the installed file inventory.
    archive = buildpath/"compiler.tar.xz"
    File.open(archive, "wb") do |stream|
      %w[@HOST_NAMES@].each do |name|
        part = resource(name)
        part.verify_download_integrity(part.cached_download)
        IO.copy_stream(part.cached_download.to_s, stream)
      end
    end
    archive.verify_checksum Checksum.new("@HOST_SHA@")
    system "/usr/bin/tar", "-xJf", archive
    cd "rattle" do
      system "/usr/bin/shasum", "-a", "256", "-c", "SHA256SUMS"
      %w[@HOSTED@].each do |command|
        system "/usr/bin/codesign", "--verify", "--strict", "bin/#{command}"
        (libexec/"bin").install "bin/#{command}"
      end
      (libexec/"share/rattle").install @TREES@
      (libexec/"notices/antt").install "@NOTICES@"
      libexec.install "SHA256SUMS" => "HOST.sha256"
    end
    resource("driver").stage do
      system "/usr/bin/shasum", "-a", "256", "-c", "SHA256SUMS"
      system "/usr/bin/codesign", "--verify", "--strict", "@EMITTER@"
      (libexec/"@DRIVER_FOLDER@").install Dir["*"]
    end
@COMPILER_INSTALL@
    bin.install_symlink libexec/"bin/rattle-bootstrap"
    (libexec/"tools").install_symlink Formula["python@3.13"].opt_bin/"python3.13" => "python3"
    (libexec/"tools").install_symlink Formula["bash"].opt_bin/"bash"
    %w[rattle-mac rattle-live rattle-trace].each do |command|
      (bin/command).write_env_script libexec/"bin"/command, "PATH" => "#{libexec}/tools:$PATH"
    end
@PROOFS_INSTALL@  end

  test do
    assert_match "usage: rattle", shell_output("#{bin}/rattle --help")
    assert_predicate libexec/"share/rattle/library/std/src/lib.rt", :file?
    assert_predicate libexec/"share/rattle/host/rattle-emit", :executable?
    system bin/"rattle-mac", libexec/"examples/hello.rt", "--quick"@UNPROVED@, "-o", testpath/"quick"
    assert_equal "Hello from ARM64\\n", shell_output(testpath/"quick")
    %w[rt crates].each do |extension|
      program = testpath/"hello-#{extension}"
      system bin/"rattle-mac", libexec/"examples/hello.#{extension}"@PLAIN@, "-o", program
      assert_equal "Hello from ARM64\\n", shell_output(program)
    end
    system bin/"rattle-live", "new", "counter"
    assert_match "AWARD", (testpath/"counter/main.rt").read
    system bin/"rattle-trace", "source", "counter/main.rt", "main"
  end
end
'''

# The release's proof records, a second file. The kit installs only a file that its own list names.
PROOFS_RESOURCE = '''
  resource "proofs" do
    url "@URL@"
    version "@VERSION@"
    sha256 "@SHA@"
  end
'''

PROOFS_INSTALL = '''
    records = resource("proofs")
    records.verify_download_integrity(records.cached_download)
    (libexec/"share/rattle/proofs.sha256").write "@SHA@  @NAME@\\n"
    system libexec/"tools/python3", "-IB", libexec/"share/rattle/host/install_proofs.py", records.cached_download
'''

RESOURCE = '''  resource "@NAME@" do
    url "https://raw.githubusercontent.com/parasxos/rattle-arm64/@COMMIT@/@FILE@"
    version "@VERSION@"
    sha256 "@SHA@"
  end

'''


def fill(text, values):
    for key, value in values.items():
        text = text.replace(f"@{key}@", value)
    return text


def listed(text):
    """The files a formula names, with their SHA-256: base, host parts in order, the joined sum, driver.

    The proof records aren't among them: they are no part of the kit's files."""
    text = re.sub(r'  resource "proofs" do\n.*?\n  end\n', "", text, flags=re.S)
    found = re.findall(r'url "[^"]+/([A-Za-z0-9_.-]+)"\n(?: +version "[^"]+"\n)? +sha256 "([0-9a-f]{64})"', text)
    whole = re.findall(r'Checksum\.new\("([0-9a-f]{64})"\)', text)
    if len(found) < 3 or len(whole) != 1:
        raise ValueError("not a formula that tap_formula.py wrote")
    return found[0], found[1:-1], whole[0], found[-1]


def formula(repo, version, base, host, driver, proofs=None):
    """The formula's text. `base`, `host` and `driver` are COMMIT:NAME.

    `proofs` is (FILE, URL): the archive of proof records and where the release has it."""
    def git(*words):
        done = subprocess.run(["git", "-C", str(repo), *words], capture_output=True)
        if done.returncode:
            raise ValueError(f"git {words[0]} {words[-1]}: {done.stderr.decode().strip()}")
        return done.stdout

    def named(value):
        commit, _, name = value.partition(":")
        if not re.fullmatch("[0-9a-f]{40}", commit) or not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
            raise ValueError(f"{value}: expected a full commit, a colon and a file name")
        return commit, name

    def number(name):
        found = re.search(r"-([0-9]+(?:\.[0-9]+){1,3})\.tar\.(?:gz|xz)$", name)
        if not found:
            raise ValueError(f"{name}: no version before .tar.gz or .tar.xz")
        return found[1]

    def read(commit, name):
        return git("cat-file", "blob", f"{commit}:{name}")

    def sha(data):
        return hashlib.sha256(data).hexdigest()

    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", version):
        raise ValueError("use a numeric dotted version")
    base_commit, base_name = named(base)
    driver_commit, driver_name = named(driver)
    host_commit, host_name = named(host)
    files = git("ls-tree", "--name-only", host_commit).decode().splitlines()
    parts = sorted(f for f in files if re.fullmatch(re.escape(host_name) + r"\.[a-z]", f))
    if not parts or parts != [f"{host_name}.{c}" for c in string.ascii_lowercase[:len(parts)]]:
        raise ValueError(f"{host_name}: the commit's parts are not a, b, c, ... without a gap: {parts}")
    whole = hashlib.sha256()
    resources, names = [], []
    for part in parts:
        data = read(host_commit, part)
        whole.update(data)
        names.append(f"host-{part[-1]}")
        resources.append(fill(RESOURCE, {"NAME": names[-1], "COMMIT": host_commit, "FILE": part,
                                         "VERSION": number(host_name), "SHA": sha(data)}))
    # Up to 0.3.2 no build checked proofs unless asked, and the launcher took no --unproved.
    unproved = "" if tuple(map(int, version.split("-")[0].split("."))) <= (0, 3, 2) else ', "--unproved"'
    records = {"PROOFS_RESOURCE": "", "PROOFS_INSTALL": "", "PLAIN": unproved}
    if proofs:
        if not unproved:
            raise ValueError(f"version {version} takes no proof records")
        file, url = proofs
        named = url.rsplit("/", 1)[-1]
        if not url.startswith("https://") or not re.fullmatch(r"[A-Za-z0-9_.-]+", named):
            raise ValueError(f"{url}: not an https address of a file")
        value = {"URL": url, "SHA": sha(Path(file).read_bytes()), "NAME": named, "VERSION": version}
        # A plain build in the test is a checked one, which is what a user gets.
        records = {"PROOFS_RESOURCE": fill(PROOFS_RESOURCE, value), "PROOFS_INSTALL": fill(PROOFS_INSTALL, value),
                   "PLAIN": ""}
    compiler = '    bin.install_symlink libexec/"bin/rattle-host" => "rattle"'
    if tuple(map(int, number(base_name).split("."))) > (0, 4, 2):
        compiler = '    (bin/"rattle").write_env_script libexec/"bin/rattle", "PATH" => "#{libexec}/tools:$PATH"'
    return fill(TEMPLATE, {
        "COMPILER_INSTALL": compiler,
        **records,
        "UNPROVED": unproved,
        "VERSION": version, "BASE_COMMIT": base_commit, "BASE_NAME": base_name,
        "BASE_SHA": sha(read(base_commit, base_name)), "HOST_RESOURCES": "".join(resources),
        "SIGNED": " ".join(SIGNED), "HOSTED": " ".join(HOSTED),
        "TREES": ", ".join(f'"{name}"' for name in TREES), "NOTICES": NOTICES, "EMITTER": EMITTER,
        "DRIVER_FOLDER": DRIVER_FOLDER, "HOST_NAMES": " ".join(names),
        "HOST_SHA": whole.hexdigest(), "DRIVER_COMMIT": driver_commit,
        "DRIVER_NAME": driver_name, "DRIVER_VERSION": number(driver_name),
        "DRIVER_SHA": sha(read(driver_commit, driver_name))})


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument("--version", required=True)
    for name in ("base", "host", "driver"):
        parser.add_argument(f"--{name}", required=True, help="COMMIT:NAME")
    parser.add_argument("--proofs", type=Path, help="the release's archive of proof records")
    parser.add_argument("--proofs-url", help="where the release has that file")
    parser.add_argument("-o", "--output", type=Path, required=True, help="a new file")
    args = parser.parse_args()
    if bool(args.proofs) != bool(args.proofs_url):
        parser.error("--proofs and --proofs-url go together")
    try:
        text = formula(args.repo, args.version, args.base, args.host, args.driver,
                       args.proofs and (args.proofs, args.proofs_url))
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(text)
    except (OSError, ValueError) as error:
        raise SystemExit(f"refused: {error}")


if __name__ == "__main__":
    main()
