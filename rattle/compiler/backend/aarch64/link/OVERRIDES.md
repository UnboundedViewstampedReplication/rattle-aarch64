# What differs from x86-64's text

The files of this package that are real files beside the x86-64 crate's, with the same relative paths. Each is a whole-file copy with only the named lines edited.

<!-- addresses.py: begin -->
- `lemmas/Mapping.antt`: AArch64's segments of the headers.
- `proofs/Invariants/Elf/Sections.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), and no other line differs from x86-64's `link/proofs/Invariants/Elf/Sections.antt`. <!-- sha256 56fb20d8652e94ddfd379cd5a9a118fb57738ed778973c1c6167876cfe8cbb24 -->
- `specs/Internal/Elf.antt`: the image may end where user space does, `base + locals_end sizes ≤ 2 ^ 48`: AArch64 Linux has no guard page. `specs/Placement.antt` and `lemmas/Mapping.antt` say the same.
- `specs/Placement.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), and no other line differs from x86-64's `link/specs/Placement.antt`. <!-- sha256 575573a85edd2e99f91d57219817ee37f2ee99dcc9fd5b5ae32e1b270d466eaf -->
<!-- addresses.py: end -->

## Edited by hand

- `specs/Loading.antt`: x86-64's text over `model/a64-linux`'s `ProcessImage`, with AArch64's ELF headers and flags.
- `specs/Memory.antt`: `HasProgram.branches_reach` says that where there is a branch, the text is within `DIRECT_REACH`. `HasProgram.cache_apart` says that the code's range ends before the cache's.
- `specs/Internal/Elf.antt`: the image may end where user space does, `base + locals_end sizes ≤ 2 ^ 48`: AArch64 Linux has no guard page. `specs/Placement.antt` and `lemmas/Mapping.antt` say the same.
- `lemmas/Mapping.antt`: AArch64's segments of the headers.
- `lemmas/Program.antt`: `has_program` takes `ReachesBy`, which on AArch64 bounds the whole image by `ADDRESS_REACH`, 2 ^ 32, and gets `is_reachable` from it.
- `specs/Loading.antt`, further: `IsStaticPie` also says that there are segments, each readable and not empty, the first at address 0; `FitsIn` also bounds the largest `p_align`.
- `specs/Internal/Elf.antt`, `lemmas/Program.antt`: `CanWrite.is_modest` (the alignment is within the image's size), proved in `can_write` from the items' room; `fits_in_reach` turns `link`'s size into `FitsIn (2 ^ 32)`.
- `lemmas/Program.antt`, further: `reaches_of`, the converse of `can_link`'s reach. `proofs/Answers/Reaching.antt` (new) answers with it the one goal of `write` that the tactic leaves on AArch64, and `proofs/Answers.antt` lists it.
- `src/relink.rt`: a whole link is `link_far`'s, so that a program past 4 GiB relinks as it links. No theorem covers a relink on x86-64 either.
- `large/` (only here): a program with statics past 4 GiB through `rattle build`, and `//tests/config:large_code` in the sizes that AArch64 needs.
- `tests/`: the twin of `link/tests`. `programs.rt`, `errors.rt`, `stubs.rt` and `relink.rt` give the tests AArch64's fields, where a branch names a function: a `b` or `bl` as a `Branch26`, an address as an `adrp` and an `add`. `file.rt` has the addresses of the 64 KiB segments. The other files are links.
- `tests/page_sizes.sh`, `tests/stacks.rt`, `tests/remap.rt` (only here): run programs on kernels with 4, 16 and 64 KiB pages in QEMU.
