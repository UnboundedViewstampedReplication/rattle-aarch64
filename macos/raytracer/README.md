# Check the ray tracer on Apple Silicon

This check builds the demo of [the ray tracer example](../../rattle/examples/ray_tracer/README.md)
as a native Mac program, and compares small pictures with those of an independent build. It is a
finite test. **No proof covers a Mac executable.**

```sh
python3 -B macos/raytracer/demo.py /path/to/rattle-host "$PWD/tracer"
python3 -B macos/raytracer/check.py tracer/demo --desk
```

You need Apple Silicon, Python 3.9 or later, Xcode command line tools, and a trusted hosted
compiler that takes `--target aarch64-macos`, such as `rattle-host` from the
[developer package](../package/dev/README.md).

[Our results](results.json) are from an Apple M2 Max with macOS 27.3. All 21 crates built, and
every picture was the independent build's, byte for byte. This check measures no speed.

## What it builds

[demo.py](demo.py) reads the crates, their dependencies and the options from the example's
[BUILD.bazel files](../../rattle/examples/ray_tracer/demo/BUILD.bazel), and refuses an attribute
that it has no compiler option for. That gives 21 crates from this checkout, seven of them the
standard library, and `-O3 --whole-program --no-fallback`. `build.json` lists them with the
digests of the compiler, the sources and the program.

The kernel for large scenes is x86 machine code upstream. On ARM64 an unproved build runs its
[reference in Rattle](../../rattle/examples/ray_tracer/kernel/src/reference.rt) instead.

## What it checks

| Renderer | Scene | Size | Rounds |
| --- | --- | --- | --- |
| `fast` | town, stairs | 16×9 and 64×36 | 5 each |
| `plain` | stairs | 16×9 | 5 |
| `plain` | town | 16×9 | 1 |
| `fast` | desk, 5.2 million shapes, with `--desk` | 16×9 | 1 |

Each run has to end with status 0 and print nothing else. The picture needs the header
`P6 WIDTH HEIGHT 255` and exactly three bytes for each pixel, with the SHA-256 in
[pictures.json](pictures.json), in every round. While the program runs, `check.py` counts its
threads. At 64×36 `fast` has to have three or more at once, and `plain` never more than one.

Only the desk is large enough to reach the kernel. It takes 1 GB of memory.

## Where the expected pictures come from

[reference.py](reference.py) leaves the contracts, ghost code and machine code out of the same
sources, and compiles what remains with rustc and Rust's own library. Neither a Rattle compiler nor
its library takes part. We used rustc 1.100.1 on x86-64 Linux, and on the Mac it gave the same
pictures. To repeat that, run

```sh
python3 -B macos/raytracer/reference.py "$PWD/reference"
python3 -B macos/raytracer/check.py reference/demo
```

The desk needs another way. Its shapes are placed with `sin` and `cos`, which Rust takes from the
system and Rattle from its own library, and some land a few units apart. Rust's own desk differs
between Linux and macOS too. So `--claim` lets the example's
[second program](../../rattle/examples/ray_tracer/claim/src/main.rt), also built with rustc, render
the scene file that the native demo saved. The two pictures have to be equal.

```sh
python3 -B macos/raytracer/check.py tracer/demo --desk --claim reference/claim
```

`pictures.json` has the digests of that scene file and picture. After a change to the example,
`check.py --record` writes the other digests from a reference build.

## Test the check

```sh
RATTLE_RAYTRACER_RUSTC=rustc python3 -B macos/raytracer/test_check.py -v
```

It runs the check on substitute programs, and expects it to find each of 15 planted faults, such
as a missing byte, a changed pixel and a renderer without threads. It needs no Rattle compiler. With
the variable it also builds the reference and checks its pictures.
