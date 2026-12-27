# WC12. Four-way instruction comparison

The [Rattle assembler probe](encode.rt) emits one word for each of the
26 instruction forms covered in WC03. The [Mac runner](hardware.py)
compiles ordinary assembly and checks **all** linked instruction words
against that [emission](../records/encoded.txt) before calling a stub.
Apple's assembler provides an independent encoding check. The program
runs on Apple Silicon without a JIT or an emulator.

[Lean](Model.lean) reconstructs each encoding from operands and computes
the next state. It only receives the inputs. [AnTT](Model.antt) decodes
the same word with the production A64 model and evaluates `run_word`.
The [generator](model.py) turns each pair of input and hardware output
rows into a concrete equality, checked by the kernel. A trap or a fault
cannot satisfy an equality to a successful observation.

## Measurements

| Source | Result |
| --- | --- |
| [Compiler](../records/encoded.txt) | 26 distinct 32-bit words |
| [Apple M2 Max](../records/oracle.txt) | 26 matching words and 34 executions on macOS 27.3 |
| [Lean 4.33.1](../records/lean.txt) | 34 matching outputs, 442 fields |
| [AnTT](../records/antt.txt) | 34 checked output equalities over the same fields |

Each row in [before](../records/before.txt) and [after](../records/after.txt)
holds the instruction name, its decimal word, then 13 unsigned decimal values.
These are PC, X0 through X5, X30, the NZCV nibble and four little-endian
64-bit memory words starting at X4. The runner captures the successor
with a flag-neutral ADR at each landing site. Real addresses may change
between runs. Use the same input file for both models.

The cases exercise both directions of BEQ, CBZ and CBNZ, link changes,
subtraction overflow, equality and carry, arithmetic wraparound, byte,
word and paired memory effects. The results are single instruction
observations with fixed operands. They do not measure other registers,
other memory, concurrent behavior or compiler correctness in general.

## Replay

1. On AArch64 Linux with the staged compiler and matching native
   [harness](../../../rattle/compiler/backend/aarch64/runtime/tests/native/run.sh)
   crates, set `RATTLE` and `OW_CRATES`. From the repository root run
   `bash arm64-evidence/wc/oracle/encode.sh > encoded.txt`.
   The probe compiles the production assembler and uses the harness
   object crate. The staged linker runs with `--unproved`.
2. Copy that word file to a fresh output directory on Apple Silicon,
   set `out` to that directory, and run from this directory.

   ```sh
   python3 -IB hardware.py "$out/encoded.txt" "$out"
   lean --run Model.lean "$out/before.txt" > "$out/lean.txt"
   python3 -B compare.py "$out"
   ```

3. In the [prepared Linux proof view](../../ow/theory/FiniteProcess.md#reproduce-the-scoped-check)
   with the same output directory available and `ANTT` set, run
   `bash ../arm64-evidence/wc/oracle/model.sh "$out/before.txt" "$out/after.txt"`.
   This check uses the normal cache. The receipt includes input and model hashes.

The saved rows also permit model checks without running native code.
