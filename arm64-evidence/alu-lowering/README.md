# The arithmetic of two operands, from the generator's instruction to the Arm model

The baseline generator writes an x86-shaped instruction set and lowers it to AArch64. This takes one family,
`Alu op left source` at 64 bits (`add`, `adc`, `sub`, `sbb`, `and`, `or`, `xor` and `cmp`, with a register, a
number or memory on the right), and states what is proved about its lowering and what isn't.

```sh
bash linux-arm64/ci/view.sh NEW_DIRECTORY
cd NEW_DIRECTORY/rattle && ANTT=PATH/TO/antt bash ../arm64-evidence/alu-lowering/check.sh
```

## Proved

[Family.antt](Family.antt) states two theorems, each proved by the library's own lemma:

| Statement | From | To |
|---|---|---|
| `instruction_to_code` | the meaning of `Alu op left source` in `virtual/specs/Machine.antt` | the AArch64 instructions that `virtual/specs/Lowering.antt` names, run on a small AArch64 machine |
| `code_to_model` | one AArch64 `Alu op d n m` on that machine | the same instruction in the Arm model, without a fault |

The check also requires three false versions to be refused: the lowering of another operation, the Arm step of
another operation, and the Arm step without the condition that the instruction can run.

## Assumptions

* The meaning of the input is the model in `Machine.antt`. That it is what an x86-64 processor does is not
  proved here.
* The first statement holds for an instruction with a word (`InRange`), placed as the lowering says, with a
  user address after it, from states that match, under the rights for its memory access.
* It holds only where the instruction can run (`CanExecute`): `adc` and `sbb` need a carry that is known, and
  an instruction on the stack pointer must keep it on the stack.
* The checker is AnTT, with its native numbers, characters and strings. No axiom is added here.

## Unknown

* That the Rust function `lower.rt` writes exactly what `Lowering.antt` names. That is the contract of the
  virtual crate, which the compiler's own theorem test checks. This command doesn't.
* The other instructions of the code besides the one `Alu` word (moves and memory accesses), and the step from
  an instruction to its 32 bits. The libraries have theorems for them that this doesn't restate.
* 32 bits and narrower, and every other family.
* The quick and O3 generators lower through `x64_lower`, for which there is no theorem of this kind. It is
  [tested against an x86-64 reference](../lowering-mac/forms.tsv), which is not a proof.

## Failing

* No case of the family fails a proof. The false versions above are the ones that do, as they should.
* `adc` or `sbb` with an unknown carry is outside the first statement.

The commands are for ARM64 Linux. The check also passed with AnTT on a Mac, over a view composed on Linux.
