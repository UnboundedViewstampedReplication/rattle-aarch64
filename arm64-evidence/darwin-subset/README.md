# The 26 instructions of the Darwin model

[wcygan/rattle](https://github.com/wcygan/rattle/blob/02ea19c125823f1d4cf46880b03e409fd852e521/docs/arm64-refinement.md)
has an AnTT model of ARM64 for its macOS backend, `Arm64`, with 26
instructions. This folder maps each of them to its encoder, its decoder and
its step rule, there and in this repository's
[A64 model](../../rattle/compiler/backend/aarch64/model/a64), and lists what
the 26 leave out. It is about that model at commit `02ea19c12`, not about the
macOS programs that this repository builds.

## The map

[map.tsv](map.tsv) has a row for each constructor, with the line of its
clause in each source, its fixed bits and its instruction in `A64`. No
constructor lacks an encoder, a decoder or a step rule, in either model.

| Group | Constructors |
| --- | --- |
| Moves | `Movz` `Movk` |
| Arithmetic | `AddImm` `SubImm` `AddReg` `SubReg` `SubsReg` `Mul` |
| Logic | `AndReg` `OrrReg` `EorReg` |
| Memory | `Ldr64` `Str64` `Ldrb` `Strb` `Stp64` `Ldp64` |
| Address | `Adrp` |
| Control | `B` `BCond` `Cbz` `Cbnz` `Bl` `Blr` `Ret` `Nop` |

## What is proved

| Theorem | What it says |
| --- | --- |
| [`same_word`](src/Words.antt) | For all operands in range, the Darwin encoder and the encoder of `A64` give the same word. |
| [`same_step`](src/Steps.antt) | From the same state, the two step rules give the same registers, stack pointer, `pc`, flags and memory, if `Safe` holds. |
| [`darwin_round_trip`](src/RoundTrip.antt) | For all operands in range, the Darwin decoder gives the instruction back from its word. |
| [`a64_round_trip`](src/RoundTrip.antt) | For all operands in range, so does the decoder of `A64` from the word of `A64`. |
| [`altered`](src/RoundTrip.antt) | A 32-bit word that differs from the instruction's word in any bit does not decode to it in the Darwin model. |

`darwin_round_trip` and `altered` cover the 26 constructors. The other three
leave out `b.al`, which `A64` does not have.

For `same_step`, the registers have to hold numbers below 2⁶⁴ (`Words`).
`Safe` asks nothing of 20 instructions. A load or store must not run past
address 2⁶⁴ − 1, and needs `sp` to be a multiple of 16 if that is its base.
`Ldp64` also needs two different registers.

[samples.tsv](samples.tsv) runs the Darwin model on the 365 instructions that
an Apple processor ran under Linux, recorded for the A64 model. Each
constructor has at least one sample where the model gives the processor's
state.

| Samples | The Darwin model |
| --- | --- |
| 36 | gives the state that the processor gave |
| 6 | goes on where the processor faulted on the address of a load or store |
| 1 | keeps the top byte of the address in `x30` in `pc` after `ret`, which the processor drops. `A64` keeps it too. |
| 322 | does not decode the word |

### Round trips

The word of `A64` is the one that the assembler emits: the contract of
[`encode`](../../rattle/compiler/backend/aarch64/assembler/src/encode.rt) is
that its bytes are those of the specification used here.

- **`mul`.** `A64` decodes `mul` as `madd` with the zero register, which is
  the same word. `mul_step` proves that both do the same. The other
  instructions come back as they were.
- **Across.** The Darwin decoder gives the instruction back from the word of
  `A64`, and `A64` from the word of the Darwin encoder (`darwin_reads_ours`,
  `ours_reads_darwin`). On every word that the Darwin model decodes, but for
  `b.al`, `A64` gives the same instruction (`same_decoder`).
- **One altered bit.** `movz x0, #0x1234, lsl #16` is `d2a24680`. With bit 0
  altered, both models decode a `movz` to `x1`. With bit 30 altered, the
  Darwin model decodes nothing and `A64` a `movn`.
- **Altered encoders and decoders.** With `ldrb` given another opcode in the
  Darwin encoder, the kernel refuses `darwin_round_trip`. With `movz` given
  the opcode of `movn` in the encoder of `A64`, it refuses `a64_round_trip`.
  [controls.py](controls.py) has these and five more.

The proof of `darwin_round_trip` is that repository's own, and is checked
again here. That of `a64_round_trip` rests on the
[round trip of `A64`](../../rattle/compiler/backend/aarch64/model/a64/src/Proofs/RoundTrip.antt).

## What is missing

[backend.tsv](backend.tsv) has the 144 instruction encoders of that backend.
The model has 25 of them, and the kernel confirms for each of the other 119
that the model does not decode its word. The backend's sources call 111 of
the 119. That is a search of the text, not of what a program runs.

**Flags.** Only `SubsReg` writes the flags, and only `BCond` reads them. The
rules agree with `A64` on all four flags and on 14 conditions.

| Missing | Encoders |
| --- | --- |
| Writes flags | `subs` and `cmp` with an immediate, `adds`, `fcmp` |
| Reads and writes flags | `adcs`, `sbcs` |
| Reads flags | `csel`, `cset` |

The model also has no `ands`, `adc`, `sbc` or 32-bit instruction that sets
flags. The backend has no encoder for those.

**Width.** All 26 work on 64 bits, but for `Ldrb` and `Strb`.

| Missing | Encoders |
| --- | --- |
| Loads and stores of 32 and 16 bits | `ldr`, `str`, `ldrh`, `strh` |
| Loads that extend the sign | `ldrsb`, `ldrsh`, `ldrsw` |
| Extension | `uxtb`, `uxth`, `sxtb`, `sxth` |
| Bit operations on 32 bits | `clz`, `rbit`, `rev`, `rev16` |

There is no 32-bit arithmetic, logic, move, `cbz` or `cbnz` either, and no
shifted or extended operand. The backend has no encoder for those.

**The rest.** `stp` that writes back before and `ldp` that writes back after,
shifts, division, `msub`, `umulh`, `smulh`, 64-bit `clz`, `rbit`, `rev` and
`rev16`, `movn`, `br`, `brk`, `svc`, `yield`, 17 ordered, exclusive and
barrier instructions, and 59 float and vector instructions. `Ret` is only for
`x30`. In the other direction, the backend has no encoder for `Cbz`, `Cbnz`
and `Nop`.

**Behaviour.** [Gaps.antt](src/Gaps.antt) shows each of these on one
instruction:

| Case | Darwin model | A64 model |
| --- | --- | --- |
| Load or store from an `sp` that is not a multiple of 16 | goes on | faults |
| `ldp` of one register twice | takes the second word | has no result |
| Store across 2⁶⁴ | wraps to address 0 | does not wrap |
| Fetch from a `pc` that is not a multiple of 4 | goes on | has no fetch |
| `b.al` | is decoded, and always branches | is not decoded |
| `b.nv` | is not decoded | is not decoded |

Neither model has access rights: memory is one flat function.

## What this does not say

- That `A64` decodes no altered word to the same instruction. `altered` is
  about the Darwin decoder, and `same_decoder` only about words that it
  decodes.
- That a macOS processor in macOS does the same. The samples were recorded
  under Linux.
- Anything about the Lean model or the compiler of that repository, or about
  whole programs.

That model is checked here with this repository's AnTT and libraries, not
with its own.

## Run it

This takes a built `antt`, and GitHub for the first run, which also generates
the model's mounts. After that it takes four minutes on four cores.

```sh
ANTT=/path/to/antt arm64-evidence/darwin-subset/check.sh
```

[check.txt](check.txt) is its output: 159 declarations admitted and none
refused, from an empty cache and with no axiom, and 17 altered copies
refused. `nat`, `char` and `string` are computed by AnTT's native extensions,
as in the other checks here.
