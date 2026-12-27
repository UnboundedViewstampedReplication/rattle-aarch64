# LLVM O3 comparison for a Rattle u32 function

This experiment implements a small, independent source translator.
[lower.py](lower.py) reads the [Rattle Rust dialect](../../rattle/tests/dialect/README.md)
and emits LLVM IR. Clang runs its O3 passes directly on that IR. The C
adapter parses one argument and prints the result. The computation lives
in the separately compiled LLVM module.

The complete comparison runs three executables for every input.

* LLVM compiles the emitted `rat_eval` function at O3.
* The [native Rattle optimizer](../optimizer/README.md) compiles the
  original `.rt` function with a generated `#[unconfined]` main at O3.
* Rustc independently compiles the same function and main at optimization
  level 3 with checked arithmetic and abort on panic. Its source drops
  only the dialect directive and omits the Rattle attribute on main.
  Rustc uses LLVM too. It supplies an independent frontend.

## Run

Use Python 3, Clang from the Xcode command line tools, rustc and a trusted
native Rattle optimizer installation. Choose a new output directory.

```sh
python3 -B macos/llvm/run.py macos/llvm/example.rt \
  --optimizer "$OPT_PREFIX" -o "$RUNNER_TEMP/llvm-compare"
```

For a standalone check without the Rattle installation, select the two
compiler mode explicitly.

```sh
python3 -B macos/llvm/run.py macos/llvm/example.rt \
  --llvm-only --input 319 --input 320 -o ./llvm-check
```

This second command records `native_rattle_o3` as null. A failed native
build in the complete comparison stops the command. It never switches to
the two compiler mode automatically.

The default 15 inputs include zero, both sides of the signed 32 bit
boundary and the maximum u32. Add up to 128 more with repeated `--input`.
The runner requires successful exits, empty standard error and identical
canonical decimal output with a newline. A disagreement reports the first
failing input. Only a completed comparison publishes the directory, with
source files, raw and optimized IR, object, executables and
`results.json` containing hashes, compiler versions and every observation.

## Subset and limits

Use [example.rt](example.rt) as the template. The first non-comment line
must be `#![dialect(Rust)]`. The only item is
`fn evaluate(x: u32) -> u32`. Accepted expressions use decimal literals
with a `u32` suffix, the input, prior immutable `let` bindings,
parentheses, `wrapping_add`, `wrapping_sub`, `wrapping_mul`, bitwise
`&`, `|`, `^` and shifts by literals below 32. A final unsigned
comparison can select two expressions with `if` and `else`. Both arms
must be pure and total, so lowering to LLVM `select` is safe within this
subset. Bindings use lowercase names without shadowing. Input is limited
to 32 KiB of ASCII and 512 tokens.

Unsupported syntax fails. There is no general Rattle MIR translation,
pointer support, proof checking or equivalence claim. Matching a finite
set of outputs is evidence only for those cases.

## Tests

```sh
python3 -B macos/llvm/test_llvm.py -v
RATTLE_OPT_PREFIX="$OPT_PREFIX" python3 -B macos/llvm/test_llvm.py -v
```

The tests include Python expected values for two functions, an intentional
comparison of different functions, malformed source, shift bounds and a
missing native prefix. The three-way test skips without a real prefix.
