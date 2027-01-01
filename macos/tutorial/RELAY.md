# A first contract on Apple Silicon

Make a two-input relay always transmit its first input. Break one branch,
find the first failing input and repair the relay with a different circuit.
Everything runs on this Mac after the dependencies are downloaded.

## Install the checker

Start at the root of a trusted source checkout on Apple Silicon with macOS 15
or later, the Xcode command line tools, native Python 3 and rustup. The
[toolchain file](../../antt/rust-toolchain.toml) selects the Rust version.
Use a fresh directory so each build produces a new executable.

```sh
work=$(mktemp -d)
(cd antt && cargo fetch --locked)
python3 -B macos/proofs/install.py "$work/antt-core"
cp macos/contracts/relay.rt "$work/relay.rt"
```

The installer builds the kernel from the locked sources and checks a true
and a false statement. It prints the kernel digest. Keep this terminal open.

## Write and run the relay

Read the body of [relay.rt](../contracts/relay.rt). The postcondition
`ensures { result ≡ x }` applies to every pair of inputs. If the second
input is high, the relay passes the first through. Otherwise it flips the
first twice. Predict the output for input `1 0`.

```sh
python3 -B macos/contracts/build_llvm.py "$work/relay.rt" \
  --checker "$work/antt-core" --cache "$work/receipts" -o "$work/relay"
"$work/relay" 1 0
"$work/relay" 0 1
```

Expect 1 and 0. Read the four rows in `observations`. Each gives x, y and
the observed result. AnTT checked the [Boolean translation](../contracts/README.md)
before the LLVM build. The program itself passed all four input tests.
The translation and native code are outside the theorem. The full Rattle
verdict and the kernel for this small subset are separate checks.

## Break the implementation

Remove one inversion in the false branch. Keep the promise unchanged.

```sh
sed 's/!(!x)/!x/' "$work/relay.rt" > "$work/broken.rt"
python3 -B macos/contracts/build_llvm.py "$work/broken.rt" \
  --checker "$work/antt-core" --cache "$work/receipts" -o "$work/broken"
```

Expect exit 1 with a rejection of `Contract.post`. For x=false and y=false
the relay now returns true. The failed build leaves no `broken` executable.
A missing tool or syntax error has a different status and gives no such evidence.

## Repair it with gates

Copy the original file to `$work/gates.rt`. Replace the entire expression
`if y { x } else { !(!x) }` with `(x && y) || (x && !y)`. Exactly one
of y and its negation can be true. Why is that sufficient?

```sh
python3 -B macos/contracts/build_llvm.py "$work/gates.rt" \
  --checker "$work/antt-core" --cache "$work/receipts" -o "$work/gates"
"$work/gates" 1 0
```

Expect 1 and a fresh check for the new source. To repeat all steps automatically,
including both edits and all eight successful program runs, use the same
terminal and checker.

```sh
RATTLE_CORE="$work/antt-core" sh macos/tutorial/relay.sh "$work/replay"
```

Omit `RATTLE_CORE` and choose another new directory to repeat installation
as well. Continue with [background checking](../contracts/README.md#follow-edits-in-the-background)
or the [arithmetic lesson](README.md) using the general compiler.
