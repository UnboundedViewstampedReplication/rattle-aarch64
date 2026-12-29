# The compiler's MIR, pinned, for two hosts

`export.py` unpacks one commit, writes the MIR of every crate of the compiler with one compiler
binary, and records each crate's source files, MIR file and digest, the target and the host in
`manifest.json`. It prints the manifest's SHA-256, the pin. Keep the pin apart from the inventory:
nothing is signed, so the pin is all that ties the files to who made them.

```sh
python3 -B macos/mir-inventory/export.py --compiler KIT/bin/rattle-host --generated TREE \
  --commit COMMIT --out NEW
python3 -B macos/mir-inventory/compare.py verify NEW --pin PIN --commit COMMIT --tree TREE/rattle
python3 -B macos/mir-inventory/compare.py compare MAC LINUX --pin-first PIN1 --pin-second PIN2
python3 -B macos/mir-inventory/compare.py against macos/mir-inventory/pinned.json LINUX \
  --pin-manifest PIN1 --pin PIN2
```

`--generated` is a tree whose `build/` holds the generated table listings and logic hashes, which
need AnTT to make. The inventory keeps a copy under `generated/`, which the other host gives to
`--generated`, and their digests are in the manifest like every source's. The compiler binary has to
be built from the commit's compiler sources, since a MIR file's first line names the compiler that
wrote it. On Linux, run `export.py` with the Linux compiler built from the same commit, then compare.
A comparison refuses inventories of two commits or of other sources, and names the first function or
declaration that differs in each crate, as a difference of the host, or of the target when the two
targets differ.

`check.py` runs the refusals on copies of an inventory: a changed byte, a missing file, another
commit's inventory, a changed function, which has to be named, and a changed source.

On macOS 27.3 (M2 Max), with the compiler of commit 7114c5508 and the generated files that a Linux
build of that commit writes: 214 crates, 52 MB of MIR, all of them byte for byte what that Linux
compiler writes. The installed Mac package ships the hashes of five more libraries than a Linux build
generates, so with its hashes two crates, `compiler_source` and `logic_hashes`, are from other
sources. An earlier run with an empty stand-in for the hashes gave the same bytes for both targets from
two different folders, which wasn't repeated.
[pinned.json](pinned.json) is the manifest of that
inventory, and `against` compares another host's inventory with it where the Mac's MIR files aren't
at hand. A MIR file's first line names its compiler's sources, so `against` also says whether each
file's functions and declarations alone are equal.

## A Linux compiler from the Mac's saved MIR

`bodies` writes a crate's MIR, and `object` writes code from that alone. `seed.py export` runs
`bodies` for the Linux target over every crate of the compiler and pins the files. `seed.py build`
checks every digest, refuses a copy with one byte changed, runs `object` over the saved files and no
source, links them with the image of a native build, and compares the result with the native
compiler, naming the first crate whose saved MIR or object differs.

```sh
python3 -B macos/mir-inventory/seed.py export --compiler KIT/bin/rattle-host --generated TREE \
  --commit COMMIT --out SEED
python3 -B macos/mir-inventory/seed.py build SEED --pin PIN --compiler STAGE2 --native BUILD --out NEW
```

`BUILD` is what [linux-arm64/ci/build.sh](../../linux-arm64/ci/build.sh) writes. The image, which is
AnTT in Rust and the names of the foreign functions, comes from that native build, so it isn't
seeded. On macOS 27.3 the 214 crates of 7114c5508 give 76 MB of saved MIR. The
[workflow](../../.github/workflows/linux-arm64.yml) writes it on a GitHub Mac with the compiler that
Homebrew installs, so none of it is in the repository.
[seed.json](seed.json) is its pinned manifest, and `export --expect` names the first generated file or
crate that differs from it.

On Linux 7.0.14 ARM64 (a container on the same Mac, 29 December 2026), the seed of 7114c5508 gives the same MIR for 214 of 214
crates as that host writes itself, the same 214 objects and the same compiler, byte for byte. A copy with one byte changed is
refused. The pin is the SHA-256 of seed.json.

The first seed of that commit was wrong: the walk of the Mac export didn't follow the linked folders of a twin crate, so it
stamped another compiler ID than the bootstrap's. The Linux build's comparison with its own MIR refused it, with 212 of 214
crates equal; only the 16-byte ID and the build ID of the compiler differed. Every export now takes the ID a second time, as
the bootstrap does, and stops if the two differ.

Limits: run on that one Linux host. The generated listings and hashes are taken as given. No
theorem says that equal MIR means equal programs.
