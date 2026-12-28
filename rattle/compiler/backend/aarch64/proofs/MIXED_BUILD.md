# A build that mixes O3 and the baseline generator

`o3_driver` offers each function to O3, and the baseline generator compiles what O3 declines. This page follows the MIR of one such build to the bytes of its executable. Paths are under `compiler/backend`.

## The steps and what each relates

| Step | Contract | It relates |
|---|---|---|
| `compile_all`, `aarch64/baseline_driver/src/steps.rt` | `Every IsPiece` | For each crate, its MIR to the definitions in its piece: the code of its functions, its static data and its tables (`HasOrigin`, `codegen/specs/Internal/Pieces.antt`). A function without code fails the build (`check_compiled`) |
| in it, `compile_function`, `codegen/src/code.rt` | `IsCode` | One function's MIR to its code. O3 is offered it first (`compile_proved` ensures `IsOptimized`, which holds O3's `IsCompiled`), then the baseline generator's `compile` |
| `link_pieces`, `codegen/src/linked.rt` | `IsLinked` | The pieces, with the runtime, to the linked bytes, for every list of crates that the pieces cover and whose data they own |
| `executable_for`, `codegen/src/compare.rt` | `IsBuiltFrom`, given `IsLinked` | It checks that the linked bytes have the code and data of each of the crates' items, and that the crates meet what the pieces assume |
| `o3_driver::executable`, `aarch64/o3_driver/src/lib.rt` | `IsBuiltFrom limits config crates main bytes` | All of the above, for the crates it was given: what is proved of their MIR holds of the file, and if the MIR never faults, the executable does only what it allows (`codegen/specs/Program.antt`) |

So the theorem of a mixed program is one theorem, whichever generator compiled which function. `bazel test --define=a64_logic=on //compiler/backend/aarch64/o3_driver:o3_driver_test` checks the last row from the contracts above it.

The program `aarch64/o3_driver/verified` states the same of what it writes: on status 0 the output is built from the input it read (`Exits`, `verified/specs/Results.antt`). Its verdict wasn't run for this page.

## The dev generator

A release build for AArch64 has no fallback to the dev generator: `Config::o3` selects `Generator::Optimizing` (`build/src/config.rt`), and a function that O3 declines returns `None` (`build/src/generate.rt`), after which `compile_function` calls the baseline generator (`codegen/src/code.rt`). The dev generator (`Config::dev`, `Generator::Quick`) has its own `is_compiled` for each function it accepts (`codegen/quick/src/lib.rt`; see `GENERATORS.md`). `o3_driver` doesn't use it, and nothing on this page relates a dev build to an executable.

## One build, and one that fails

`aarch64/o3_driver/mixed.sh`, on arm64 Linux, builds `aarch64/o3_driver/example` through `o3_driver/run`. That program reads the MIR file and reports; it has no theorem of its own, and calls `o3_driver::executable`, which does. One run:

```
file: depth 128, main 16823389031857355108, 14 crates, 298 functions
o3: offered 298, declined 1
declined: example::widen
MIR        bf29de6d25cde2aaa89af698c4177a87aa2c5baf4a779d2d13c0415477441c62
executable 84bc938c13b97c563bb5ae7d580dce1d7b10c391aa3127c6aaf07fe495fa0881
run        status 80, as the source says
error: the input isn't a file of MIR
cut file   status 1, nothing written
```

O3 took the other 297, `example::total` among them. The sums are of this tree; another tree gives other ones. The last two lines are the failed attempt: the MIR file cut at 1,000 bytes. Both drivers write the output only after a build succeeded, and end with status 1 otherwise. `Exits` claims nothing of a run that ends with another status than 0, so that nothing was written is read from the code and seen in this run, not proved.

## What is assumed, and what isn't covered

- The theorem is of the list of crates that `executable` was given. That it is the program in a source file rests on the front end, and that it is what the MIR file holds rests on `baseline_driver::read`'s contract. What each piece was told of the other crates (`Neighbors`) is assumed nowhere: `executable_for` checks it.
- A contract sees nothing of another type's private fields, so what one holds, such as O3's tables in `Worker`, rests on that type's invariant.
- The compiler's libraries (`core`, `alloc`, `std`, the pool) are assumed at their contracts and theorems, as in any verdict. So are the processor's and the system's models.
- Runtime: its code is part of the bytes that `IsBuiltFrom` speaks of. This page states nothing else of it.
- The final file: the theorem is of the bytes that `executable` returns. A file on a disk is covered only if it is those bytes; nothing here compares them.
- Threads: nothing.
