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
every picture was the independent build's, byte for byte. [Two larger pictures](#two-larger-pictures-and-their-speed)
have times, processor time and memory at each level of optimization.

## What it builds

[demo.py](demo.py) reads the crates, their dependencies and the options from the example's
[BUILD.bazel files](../../rattle/examples/ray_tracer/demo/BUILD.bazel), and refuses an attribute
that it has no compiler option for. `--level baseline` and `--level quick` take that generator's
options instead. That gives 21 crates from this checkout, seven of them the
standard library, and `-O3 --whole-program --no-fallback`. `build.json` lists them with the
digests of the compiler, the sources and the program. The program holds the full paths of its
source files, so another checkout folder gives it another digest.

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
`check.py --record --full` writes the other digests from a reference build.

## Two larger pictures and their speed

![A town on a hill, a bridge and a train that blows bubbles](town.png)
![Stairs](stairs.png)

[measure.py](measure.py) builds the demo three times at each level, and renders the town at 480×270
and the stairs at 640×360 three times with each program, in turns. Every picture has to be the
independent build's, and every build of a level has to give the same assembly.

```sh
python3 -B macos/raytracer/measure.py run /path/to/rattle-host speed.json --rustc reference/demo
python3 -B macos/raytracer/measure.py show speed.json
```

**The pictures don't differ.** Baseline, Quick, O3 and rustc gave the same bytes in all 60 runs, on
both Macs, so there is no deviation to explain.
[xymoxy's port](https://github.com/xymoxy/rattle/blob/35ec6e7190974e0bff0e7839f638e1b4d9e02a2b/rattle/bootstrap/macos/README.md#L61-L67)
publishes the same two pictures, and they have the same pixels too, all 129,600 and 230,400. The
example's sources are the same there.

**The compiler's version matters more than the Mac.** The 0.3.2 compiler renders at O3 with
1.4 and 1.5 times the cycles of rustc's build, which is `-O` with overflow checks.

The compiler of main at bd01147de ("Lower the vector multiply-add lane by lane") was measured at the
smaller size of 64×36. These are millions of cycles on the M2 Max, the best of three, on a Mac in use:

| Picture | Main at bd01147de | Main before it | 0.3.2 | rustc |
| --- | ---: | ---: | ---: | ---: |
| town | 839 | 26,644 | 753 | 535 |
| stairs | 343 | 13,537 | 279 | 182 |

That is 1.11 and 1.23 times the published compiler's cycles, and 1.57 and 1.88 times rustc's. All four
programs gave the same picture of each scene. Before that commit, main's O3 left 11 of 435 functions
to the baseline generator, because it had no proof for the vector multiply-add. It now leaves none.

**The 0.4.0 compiler (5a723b4d9) is slower at O3 than 0.3.2.** These are billions of cycles at the larger size
on the M2 Max, the median of seven runs in turns. No run was more than 1 % from its median:

| Picture | 0.4.0 | 0.3.2 | Ratio |
| --- | ---: | ---: | ---: |
| town, 480×270 | 28.3 | 24.0 | 1.18 |
| stairs, 640×360 | 24.1 | 18.1 | 1.33 |

The pictures are the same. 0.3.2's program has 114 vector multiply-adds (`fmla`). 0.4.0's has none and does
each lane by itself, because the description of the processor that the proofs rest on doesn't have that
instruction.

Main has `fmla` in that description since 30 December 2026 ([the check on the chip](../../arm64-evidence/fmla/README.md)),
and O3 uses it 114 times again. 0.4.1 has it.
The same sizes and unit, the median of nine runs in turns, none more than 3 % from its median:

| Picture | Main with `fmla` | 0.4.0 | 0.3.2 | Main to 0.4.0 | Main to 0.3.2 |
| --- | ---: | ---: | ---: | ---: | ---: |
| town, 480×270 | 24.2 | 28.1 | 23.8 | 0.86 | 1.02 |
| stairs, 640×360 | 18.4 | 23.7 | 18.0 | 0.78 | 1.03 |

The tables below are 0.3.2's. The larger size, 480×270 and 640×360:

| Picture | Level | Seconds, M1 | Processor s, M1 | Seconds, M2 Max | Processor s, M2 Max | Billion cycles, M2 Max | Memory, MB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| town | baseline | 567 | 1,606 | 307 | 1,370 | 4,085 | 326 |
| town | Quick | 319 | 902 | 172 | 759 | 2,252 | 325 |
| town | **O3** | **3.0** | **8.6** | 1.8 | 8.2 | 24.4 | 164 |
| town | rustc | 2.5 | 7.2 | 1.1 | 5.8 | 17.6 | 64 |
| stairs | baseline | 544 | 1,542 | 287 | 1,298 | 3,855 | 328 |
| stairs | Quick | 297 | 846 | 154 | 698 | 2,091 | 327 |
| stairs | **O3** | **2.5** | **7.2** | 1.4 | 6.2 | 18.6 | 164 |
| stairs | rustc | 1.9 | 5.4 | 0.9 | 4.2 | 12.5 | 56 |

And the builds, with four compiler threads:

| Level | Seconds, M1 | Processor s, M1 | Seconds, M2 Max | Processor s, M2 Max | Memory, MB | Program, MB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| baseline | 28.9 | 63 | 51.6 | 51 | 290 | 1.8 |
| Quick | 26.3 | 59 | 29.1 | 49 | 261 | 1.5 |
| **O3** | 52.2 | 115 | 45.2 | 90 | 366 | 1.0 |

Linking takes one to three seconds more. Each number is the median of three. The memory is the M2 Max's.

- **M1:** [speed-m1.json](speed-m1.json), one of GitHub's virtual Macs with 3 cores and macOS 26.7.3. It ran
  nothing else, so its seconds count. It counts no cycles.
  [This workflow](../../.github/workflows/mac-raytracer.yml) repeats it.
- **M2 Max:** [speed-m2.json](speed-m2.json), 12 cores and macOS 27.3.
  [speed-m2-main.json](speed-m2-main.json) records main before the repair. Other work kept that Mac very busy, so its seconds are only a rough guide.
  Processor time and cycles depend less on that. Cycles moved by at most 5 % between rounds.
- **Load:** the records have it before each run, and it includes the demo's own 256 threads.

Baseline and Quick are slow here because almost all the work is on vectors. Quick leaves 54 functions to
the baseline generator, all with the note that it has no code for one of their operations on vectors.

xymoxy gives 9.8 s for the town and 9.9 s for the stairs with our O3 options, and for an earlier version
59.3 s and 53.5 s with about ten cores busy. It names neither the Mac nor the processor time of the
newer figures, so they can't be set against ours as a measure of the compilers.

## Test the check

```sh
RATTLE_RAYTRACER_RUSTC=rustc python3 -B macos/raytracer/test_check.py -v
```

It runs the check on substitute programs, and expects it to find each of 15 planted faults, such
as a missing byte, a changed pixel and a renderer without threads. It needs no Rattle compiler. With
the variable it also builds the reference and checks its pictures. For `measure.py` it uses a substitute
for Apple's `time`, and expects a wrong picture, a failed run and an unknown report to be found.
