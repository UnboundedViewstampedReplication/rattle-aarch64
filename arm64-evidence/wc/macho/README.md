# WC04. Mach-O emission and fetch

**Proved: for any list of words, a loader takes the Mach-O file that the
writer makes, and the processor fetches word `i` at the entry plus `4 * i`.**
The file can be loaded at any slide that is a multiple of 16 KiB. The writer
gives a signed file from LLD byte for byte. The loader is a model, and no
proof says that macOS does the same.

## What is proved

| Theorem | Statement |
| --- | --- |
| [SmallImage.loads](../src/SmallImage.antt) | The loader takes the file of `Small` and finds its three segments and its entry. |
| [SmallImage.fetches](../src/SmallImage.antt) | At each index, `Fetches` of [WC05's processor](../README.md#wc05-darwin-processor) gives the word of the list. By `no_other` it gives no other word. |
| [SmallImage.placement](../src/SmallImage.antt) | The entry is the first word and a multiple of 4. All words are in the one segment that can be executed. The section names the same address as the segment. |
| [SmallImage.all_bytes](../src/SmallImage.antt) | Every number in the file is a byte. |
| [MachORead.plan_read](../src/MachORead.antt) | The loader reads back any list of load commands that the writer writes, if the fields fit their widths. |
| [MachOFetch.fetched](../src/MachOFetch.antt) | For **any** file that the loader takes: a fetch from an executable segment gives the four bytes that the file has there, low byte first. |

`Small` has the words, the offset of the first, other load commands, the
stack size, the flags and what follows the code. `Fine` asks that the words
are below 2^32, that there is at least one, that the offset is a multiple of
4 behind the load commands, and that sizes fit their fields.

## What the loader checks

| | Rule in [MachO.antt](../src/MachO.antt) |
| --- | --- |
| Header | Magic number `feedfacf`, ARM64, an executable. The load commands fill the size that the header gives. |
| Byte order | All numbers and words are read low byte first. |
| Entry | One `LC_MAIN`, a multiple of 4, behind the load commands, in the segment that has the header and can be executed. |
| Alignment | Each segment starts on a 16 KiB boundary in memory and in the file. |
| Segments | They are in order, do not overlap, lie within the file, and none can be both written and executed. |

It refuses 32-bit segments, initial thread states and encrypted pages, which
it does not model, and ignores other commands.

## Two real files

**A small program.** [link.sh](link.sh) links `mov x0, #42; ret` with LLD
18.1.3, which signs it: 16,832 bytes. [Answer.exact](../src/Answer.antt)
proves that the writer gives these bytes. With
[WC06](../exit/README.md), `Answer.exits` proves that every run of the
loaded file in that model exits with 42, and `is_allowed` that MIR allows it.

**A program that Rattle compiled.** `rattle-emit`, from the package
rattle-driver 0.3.2, has 16,620,136 bytes. [RattleHeader](../src/RattleHeader.antt)
has its first 2,096, the header and the load commands. The loader takes
every file of that length with this beginning, and `fetches` gives all
3,833,856 words of the compiled code segment as the file has them.

[image.py](image.py) compares both modules with the files.

## A file of the native writer

[NativeHello](../src/NativeHello.antt) has the header, load commands
and import tables of `hello.rt` as `rattle-native` of the kit 0.3.2 wrote it.
[NativeCheck](../src/NativeCheck.antt) states that the loader takes it, that each section is in its
segment at the same place in memory and file, without overlap, that the dyld tables lie in
`__LINKEDIT` one after another, and that each imported pointer is inside a section of a writable
segment. It reads each imported pointer with its symbol and library: they are the 6 and the 133
that [NativeHello](../src/NativeHello.antt) lists by name, all from the one library that the image
loads, and the entry is in `__TEXT`. Refused: a section moved by one page, an import past its
section, a file one byte short of its last segment, a name without its ending zero and a library
that is not loaded. The signature is
not looked at (see below), and that macOS loads what the header says is trusted.

[NativeWriter](../src/NativeWriter.antt) states where the C writer puts the program's segments and
that the four in this header are those. An overlapping segment and a section offset that does not
fit its four bytes are refused. The C code itself is in no theorem.

[NativeSupported](../src/NativeSupported.antt) says which files of that writer are supported, and
`native_ok` asks for that and the layout:

| | Supported |
| --- | --- |
| Header | 64-bit ARM64, no variant, an executable, flags `0x200085`, reserved word 0 |
| Commands | the thirteen kinds in the table below, filling exactly the size in the header; any other is refused |
| Segment contents | rights equal to most rights: none, read, read and write, or read and execute; no flag but `SG_READ_ONLY` |
| Numbers | a file below 4 GiB, since the tables' and the signature's offsets have four bytes; segments on 16 KiB pages, sections inside them |

Refused: other header flags, an unlisted command, `__TEXT` that may be made writable and a file of
4 GiB. The C writer is compared on what it writes, for this program; it is not proved.

### Fields

| Command | Compared | Read, not compared | Excluded |
| --- | --- | --- | --- |
| Header | all eight words | | |
| `LC_SEGMENT_64` | addresses, sizes, rights, flags: alignment and order of all, and the values of the program's four | number of sections | names |
| Its sections | address, size, offset: inside the segment, no overlap; type "zeros"; place of each imported pointer | names, alignment, other flags | relocations, the three reserved words |
| `LC_MAIN` | entry | | stack size |
| `LC_DYLD_INFO_ONLY` | offsets and sizes inside `__LINKEDIT`, one after another; the two binding tables' contents | | contents of the rebase, weak and export tables |
| `LC_FUNCTION_STARTS`, `LC_DATA_IN_CODE`, `LC_CODE_SIGNATURE` | offset and size, the same way | | contents, so the signature |
| `LC_LOAD_DYLIB` | their number | | name, versions, time |
| `LC_UUID` | | | the identifier |
| `LC_SYMTAB`, `LC_DYSYMTAB`, `LC_LOAD_DYLINKER`, `LC_BUILD_VERSION`, `LC_SOURCE_VERSION` | | | the whole command and what it points at |

### The signature, excluded

The theorems read `LC_CODE_SIGNATURE`'s offset and size and no byte of the signature. All its
fields are excluded: the SuperBlob's magic, length, blob count, slot and offset; the
CodeDirectory's magic, length, version, flags, `hashOffset`, `identOffset`, `nSpecialSlots`,
`nCodeSlots`, `codeLimit`, `hashSize`, `hashType`, `platform`, `pageSize`, `spare2`,
`scatterOffset`, `teamOffset`, `spare3`, `codeLimit64`, `execSegBase`, `execSegLimit` and
`execSegFlags`; the identifier and the page hashes. `LC_UUID`, which is taken from a hash of the
file, is excluded too. [signature.py](signature.py) prints them, and checks without any theorem
that they are the whole signature, with the values that `link.h` writes.

**Checked** on a Mac (Apple Silicon) with the elaborator of the installed kit 0.3.2, by
[check-kit.sh](check-kit.sh) through [check_antt.py](check_antt.py): the five files as published,
on the three libraries that `MachO.antt` imports, and every false claim of that script refused. The full run,
[check.sh](check.sh) with `antt` itself, checks the five files too ([record](../records/macho.txt)).

```sh
bash arm64-evidence/wc/macho/check-kit.sh PREFIX
python3 -I arm64-evidence/wc/macho/native.py check ./hello
```

## Changed files

[AnswerChanges](../src/AnswerChanges.antt) changes a few bytes of the small
program.

| Change | Loader |
| --- | --- |
| Magic number high byte first, x86-64, or load commands 8 bytes shorter | refuses |
| `__TEXT` at half a page, `__LINKEDIT` off a page in the file, over `__TEXT`, or past the end of the file | refuses |
| Code not executable, or also writable | refuses |
| Entry in the middle of a word, or none | refuses |
| Words high byte first | fetches `400580d2`, which the model does not decode |
| `#43` for `#42` | fetches `d2800560` |
| Entry one word later | fetches `ret` first |

[broken.py](broken.py) also changes the writer, the loader and the
modules in nine ways. The checker rejects each.

## On Apple Silicon

`image.py run` runs the small program and the 14 changed ones, each with a new
signature. The [record](../records/image.txt) is from an Apple M2 Max with
macOS 27.3, where two runs gave the same.

| File | macOS |
| --- | --- |
| The small program | status 42 |
| `#43` for `#42` | status 43 |
| Entry one word later | status 1, the argument count that `ret` leaves in `x0` |
| Words high byte first | illegal instruction at the entry, on the word `400580d2` that the model fetches |
| The 11 that the model refuses | none ends normally |

Of those 11, macOS does not start the one with the magic number high byte
first, and seven end with SIGKILL, which does not say why. The other three
do start, so the model is stricter there than macOS. The crash reports say
how they end:

- **Code also writable:** the dynamic linker stops it before its code runs,
  with "`__TEXT` segment permissions is not 'r-x'".
- **Entry in the middle of a word:** the dynamic linker jumps to it, and the
  processor raises an alignment fault for the program counter.
- **x86-64:** Rosetta runs the bytes as x86-64 code, up to an illegal
  instruction.

## What stays open

- **macOS.** The rules are this model's. They were not taken from Apple's
  source or proved of it. The runs above are 15 examples on one Mac.
- **The dynamic linker** and the signature are not modelled. The loader
  passes over their commands.
- **The Rattle compiler's own writer.** Its Mac files are assembled and
  linked by Clang and a linker. The theorem about `rattle-emit` is about the
  finished file, not about how it was made or what its code does.

## Reproduce

From the view used for [WC03](../README.md#wc03-reserved-register-and-stack),
with `ANTT` set to an absolute checker path. It starts from an empty cache
and takes under a minute.

```sh
bash ../arm64-evidence/wc/macho/check.sh
```

The [record](../records/macho.txt) has 284 declarations (199 for the writer and loader, 85 for the files of
`rattle-native`), with no holes and
none rejected, and the ten controls. The [file record](../records/linked.txt)
has the hashes of the two real files. From the repository root:

```sh
bash arm64-evidence/wc/macho/link.sh /tmp/answer
python3 -IB arm64-evidence/wc/macho/image.py linked /tmp/answer
```

On Apple Silicon, also from there, run
`python3 -IB arm64-evidence/wc/macho/image.py run`. The
[workflow](../../../.github/workflows/mac-image.yml) does that on a GitHub
machine.
