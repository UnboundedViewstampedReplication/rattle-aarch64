# OW29 guarded compare and swap emission

On AArch64 Linux with Bash, GNU coreutils, sed and diff, use a staged
AArch64 Rattle compiler and the matching `$WORK/crates` directory from
`rattle/compiler/backend/aarch64/runtime/tests/native/run.sh`.

```sh
RATTLE=/path/to/rattle OW_CRATES=/path/to/work/crates \
  bash arm64-evidence/ow/services/proof/cas/emission/run.sh
```

The runner copies the prebuilt standard libraries, the harness stand-ins
for base, object and limits, and the native assembler into a temporary
directory. It compiles the virtual assembler, Quick encoder, x86 instruction
and machine crates, AArch64 x64_lower and probe directly from this tree,
then links with `--unproved`. The [receipt](result.txt) includes the staged
compiler hash. The runner rejects any difference from [the complete
word listings](expected), including extra instructions, and the probe
rejects relocations.

For 1, 2, 4 and 8 byte operands, the four rows per width cover

* `quick` calls `words::sync(COMPARE_SWAP)` through `Encoder::finish`.
* `based` calls the `lower_sync_instruction` entry used by O3's walk
  for a base address. Both this and Quick use X0 as the address and
  X2 as the replacement. They extend X9 into X16, branch on X16,
  then execute CASAL, reconstruct the flags and return the old value in X9.
* `indexed` enters `Lower::inst` with an indexed memory operand. This
  fallback computes X17 as X0 plus eight times X3. It branches on X9
  and executes CASAL with X9 as expected value and X2 as replacement.
* `baseline` calls the original `lower_instruction` for exactly the
  same input as `based`. Its five words must remain unchanged.

Every guard is a CBZ with a displacement of four bytes. Taken and
fallthrough paths both reach the adjacent CASAL. [The model proof](../src/Lib.antt)
covers the corresponding instruction lists. This probe checks the two O3
entry points directly, without building the whole O3 walk, executing the
generated instructions, or proving a weak-memory property of the compiler.
