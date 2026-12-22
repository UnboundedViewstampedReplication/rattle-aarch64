# What differs from `refinement/x86`

`generate.py` makes `Rattle.x86_processor` for AArch64; `../linux/generate.py` calls it. One line for each file here. A module with no file here is x86-64's text.

- `specs/Instruction`: `Registers`, `MayRun` and `Step` are those of `theory/processor`. No resume flag, no interrupt table (`ReadsGate`), no canonical addresses; user space is 2^48. `IsOrdinary` is the float control alone, and `registers_of` reads any other control as 0. A kernel entry is `svc`, `udf`, or `brk` before `udf`. A host has no baseline features.
- `specs/Processor`: `Abi` and `x86` are `A64Native.Running`'s over `a64_chip`; the host is not looked at.
- `specs/Subset`: nothing is left out of the model's instructions, and `HasAvx512` asks nothing.
- `specs/Lemmas/SameCode`: what a fetch reads is the image's code alone.
- `lemmas/Fetching`: an attempt starts by translating `pc`, over `X86.Isa`. It asks that `pc` is a multiple of 4: otherwise the fetch faults first.
- `lemmas/SystemCall`: `svc` leaves every register, and `pc` 4 on. It has the round trip of the registers through the model's state.
- `lemmas/ModelFacts`: AArch64 has no segments or restore records.
- `lemmas/Text`: an instruction is a word, fetched as `theory/processor` says; `entry_instruction` asks a `pc` that is a multiple of 4; a trap is `udf` or `brk`.
- `lemmas/Entry`: `svc`, `udf` and `brk` are fetched and end; `enters` also asks that `pc` is a multiple of 4.
- `lemmas/Breakpoint`: empty, `brk` faults at once.
- `lemmas/Execute`: empty, only a test of x86-64 runs `Rattle.x64` instructions on the chip.
- `lemmas/User/Matches`: user space is 2^48.
- `lemmas/User/Thread`: no resume flag or interrupt table; `IsContext` says what `svc` leaves; kernel entries are told apart by their words.
- `lemmas/User/Alone`: an attempt is `a64Isa`; a translation has no gate to refuse.
- `lemmas/User/Control`: no canonical addresses.
- `generate.py`: the library is listed without `Internal` (`Atomics`, `Permissions`, `Showing`). It is what x86-64's proofs of emitted `Rattle.x64` code use; `refinement/linux` imports none of it.
- `check.sh`: generates this library over the model of `model/a64-linux` and checks it alone.
- `../process`: patches of `refinement/model/process`, by their paths under its `src`, applied in the copy that `generate.py` makes: the handlers that AArch64 has and the four kinds of its faults.
