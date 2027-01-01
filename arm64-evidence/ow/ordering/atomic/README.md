# AArch64 instruction transitions (OW16)

[Lib.antt](src/Lib.antt) imports this backend's actual A64 instruction
groups and assembler types. For a state and each access width, it gives
the successor state under the appropriate register, stack and alignment
conditions. The operations are LDAR, STLR, SWPAL, LDADDAL, successful
and failed CASAL, and DMB ISH. The update proofs exclude register 31
as a base. The ordering labels that require an acquire exclude a discarded
result. Separate lemmas classify misaligned loads, stores and updates.

CASAL compares the low lanes. On failure it returns the old word in the
expected register and leaves every byte unchanged. The group's access
classifier still calls this an update. That label cannot justify adding
a release event for a failed comparison.

Run from the root of a clean Linux checkout with the AnTT CLI built from
the same sources and placed on PATH. Mount generation uses the repository's
normal build directory.

```sh
(cd rattle && MOUNTS_EXTRA=modules-proofs MOUNTS_OUT=build/mounts-proofs bash bootstrap/mounts/generate.sh)
cd arm64-evidence/ow/ordering/atomic
antt check --no-cache -j 3 src
```

[Fresh result](check.txt). The checker uses its native natural-number,
character and string extensions. The result covers group execution after
decoding, without asserting a process theorem or assigning a stronger
memory order than the architecture permits.
