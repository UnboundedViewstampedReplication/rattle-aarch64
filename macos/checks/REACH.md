# Branch reach in Mac images

[test_reach.py](../test_reach.py) needs Apple Silicon, the Xcode command line
tools and LLD. It uses no Rattle compiler. [reach.py](reach.py) builds a
Rattle program with a hosted compiler and reads its far jumps.

```sh
python3 -B macos/test_reach.py -v
python3 -B macos/checks/reach.py "$KIT/bin/rattle-host" -O3 26213 26214 26217 26218
```

## Limits of the instructions

One signed image follows each branch ahead and back, both to the last word it
can encode and one word further. The test decodes the target of each from the
linked file, then the program follows them all and exits with 42.

| Branch | Furthest ahead | Furthest back | One word further |
| --- | --- | --- | --- |
| `b`, `bl` | 134217724 | 134217728 | A veneer of `adrp`, `add` and `br x16` |
| `b.eq`, `cbz` | 1048572 | 1048576 | The opposite condition over a `b` |
| `tbz` | 32764 | 32768 | The opposite condition over a `b` |

The assembler refuses the short form one word further and no program is left.

## The branch to the gate

The Mac linker resolves only one kind of guest branch, the `b` from a system
call's stub to `_rat_gate`. The gate comes before the program and the stubs
after its code, so the branch spans the read-only data and all the code.

| Distance | LLD 21.1.8 | Apple ld-27200 |
| --- | --- | --- |
| -134217724 | Runs | Runs |
| -134217728 | Runs | Refused as out of range |
| -134217732 | Refused as out of range | Refused as out of range |

Neither linker adds a branch island. LLD places the program right after the
gate, so data and code can take almost 128 MiB. Apple's linker places it
16 MiB higher, which leaves 112 MiB. A larger program does not link. Rattle's
own veneers start at 128 MiB of code, so no complete Mac program uses them.
The test runs veneers of the same three instructions instead.

LLD also refuses a gate relocation that is not relative to the instruction,
has the wrong width or names no symbol. `rattle-native` encodes this branch
itself. Its images stay under 64 MiB, so the test calls its encoder directly
and checks that it refuses a distance past the limits or between words.

## Rattle's own jumps

`reach.py` makes a program whose `if` and `while` each jump over a body of the
given number of statements. It lists the jumps over a body in the linked code
and compares the program's four results with Python's. A single conditional
branch has to stay within 1048576 bytes, and the longer form does not.

Measured on 2026-12-27 on an M2 Max with macOS 27.3 and the compilers of kit
0.3.2, in about 40 builds. Every result was right.

| Generator | Longest single branch seen | Shortest longer form seen |
| --- | --- | --- |
| Baseline | None | Used for every size, up to 2519948 bytes |
| Quick | 168884 | 168892 |
| O3, ahead | 1047388 | 1048548 |
| O3, back | 1048416 | 1048580 |

O3 keeps 64 bytes in reserve (`NEAR` in
[walk.rt](../../rattle/compiler/backend/aarch64/o3/assemble/src/walk.rt)).
Quick counts items at their largest size, so it switches at about a sixth of
the reach. That is safe and costs one instruction. `rattle-native` also built
and ran the baseline program with jumps of 2519948 bytes.
