# Zero-length statics and their sections

[wcygan/rattle](https://github.com/wcygan/rattle/blob/02ea19c125823f1d4cf46880b03e409fd852e521/docs/arm64-refinement.md#L74-L76)
writes Mach-O objects itself and once gave symbols of an empty section the
section number 0. These two checks look for the same fault here. They need
Apple Silicon, the Xcode command line tools and LLD, and the second one also
needs rustc and a hosted compiler with its library sources.

```sh
python3 -B macos/test_sections.py -v
python3 -B macos/checks/sections.py "$KIT/bin/rattle-host" --library "$KIT/share/rattle/library"
```

## Named statics of no bytes

[test_sections.py](../test_sections.py) names zero-length statics in a
handwritten image, at the start, in the middle and at the end of a data
section and alone in an empty one. In the object file and in the program of
each linker, every name has to be under its own section and at its own
offset. The link has to print nothing, and the program checks the addresses
again as it runs.

Clang, LLD 21.1.8 and Apple's ld-27200 get all of them right on macOS 27.3.
Both linkers keep the empty sections.

| Changed by hand in the object file | LLD | Apple |
| --- | --- | --- |
| Section number 0 | Crashes, no program | Crashes, no program |
| The number of the section before, which ends at the same address | Links silently | Links silently |

So a wrong neighbour shows up only in a comparison with the source, which the
test makes. The test repeats the second change and leaves out the first, as
every crash of a linker leaves a report on the Mac.

## Statics of Rattle programs

[sections.py](sections.py) builds [sections.rs](sections.rs) with Baseline,
Quick and O3 and links each with both linkers, and builds it with
`rattle-native`. The program has six statics of no bytes between five that
have some, and prints their addresses. Each static has to be in the section
that the Linux file has it in, and the rest of the output has to match rustc's
program. The link has to print nothing, and every symbol of the object file
and the program has to name a section that holds its address.

All seven programs passed on 2026-12-27 on an M2 Max with macOS 27.3 and kit
0.3.2, so nothing in the Mac output needed a change. The fault can't occur
there for two reasons.

* Rattle's linker lists no symbol for an item of no bytes (`is_listed` in
  [symbols.rt](../../rattle/compiler/backend/aarch64/link/src/elf/symbols.rt)),
  and the [Mac writer](../../rattle/compiler/cli/src/macos.rt) names no guest
  static at all.
* The writer leaves the section numbers to Clang, and none of its sections is
  empty. The read-only data starts with a page of headers, an image without
  code is refused, and the variables are padded to at least one page.

An empty static can have the address where `__data` ends and `__bss` starts,
as `NO_COUNTS` has with Quick. Tools that look up an address may then show
either section.
