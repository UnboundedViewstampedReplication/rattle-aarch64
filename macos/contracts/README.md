# Check a Boolean contract on Apple Silicon

This experiment translates one small, total Rattle function to core AnTT.
The native checker checks a theorem about that translation. The parser,
translation and correspondence to Rattle semantics remain trusted. The full
Rattle verifier, the compiler and the linked Mach-O are outside the theorem.
For the separate Linux Rattle proof workflow, see the [tutorial](../tutorial/README.md).

## Try a contract

Run these commands from the checkout root on Apple Silicon. Set up Python 3,
Xcode command line tools, Rust and locked dependencies as described in
[the native checker instructions](../proofs/README.md). Use a trusted checkout
and tools. Keep the following temporary directory for the rest of the lesson.

    work=$(mktemp -d)
    python3 -B macos/proofs/install.py "$work/antt-core"
    cp macos/contracts/relay.rt "$work/relay.rt"
    python3 -B macos/contracts/check.py "$work/relay.rt" --checker "$work/antt-core"

Read [relay.rt](relay.rt). The postcondition promises the result is always
the first argument. One branch returns it directly. The other negates it
twice. For each of the four possible inputs, the proof proposes reflexivity
of the computed value. The kernel must reduce the body to the promised result
in each branch. The checker also requires a constructor index mismatch or type mismatch at the same theorem
when only the postcondition is changed to demand true for every input.

The report identifies the exact source, checker, checking code and both core
inputs by SHA256. A fresh check must report receipt_reused as false.
To inspect the generated proof term and run the kernel yourself, use

    (cd macos/contracts && python3 -B -c 'from pathlib import Path; from translate import Parser; print(Parser(Path("relay.rt").read_bytes()).parse().core())') > "$work/relay.core.antt"
    "$work/antt-core" --kernel new --show Contract.post "$work/relay.core.antt"

This uses the release's new kernel. The theorem must report no axioms and
zero items answered by native code. Checking the printed term alone omits
the independent negative control.

## Change the promise

Create a second source that promises the value of the second argument.

    sed 's/result ≡ x/result ≡ y/' "$work/relay.rt" > "$work/wrong.rt"
    python3 -B macos/contracts/check.py "$work/wrong.rt" --checker "$work/antt-core"

Expect exit 1, a kernel IndexMismatch at Contract.post and the counterexample
x=false, y=true. The result is false and the promise demands true. A parse
error, a missing checker, a timeout or an unexpected diagnostic gives exit 2.
None of those outcomes counts as a counterexample.

## Build and run the checked source

Set RATTLE_NATIVE_PREFIX to your [native bootstrap](../bootstrap/README.md)
installation. Use a fresh output path.

    python3 -B macos/contracts/check.py "$work/relay.rt" --checker "$work/antt-core" \
      --prefix "$RATTLE_NATIVE_PREFIX" -o "$work/relay"
    "$work/relay"

The build runs only after successful checking. The library input retains
every byte of the original file, including the total annotation and contract.
A separate executable crate calls it on all inputs in order. The unproved
bootstrap build must pass strict signature verification and print four lines
containing false, false, true and true, in that order. The program appears
at the requested path only after the outputs and inputs are checked again.
The signature is ad hoc. A later source edit does not alter this executable.

## Follow edits in the background

Use one private state directory per edit session. Run the watcher in the
foreground or put it in the background as shown.

    python3 -B macos/contracts/watch.py start "$work/relay.rt" --checker "$work/antt-core" \
      --state "$work/watch" --interval 0.5 > "$work/watch.log" &
    watcher=$!
    python3 -B macos/contracts/watch.py status "$work/relay.rt" \
      --checker "$work/antt-core" --state "$work/watch"

Try changing the promise to y, saving, then changing it back to x. Query
status after each save. Stop the worker with `kill "$watcher"`. Use
`start --once` to process just one revision in the foreground.

Use the status command for decisions. It checks current file identities even
if the worker is stopped or busy. Exit 0 means checked for the current bytes,
exit 1 means rejected, and exit 2 covers checking, stale or error. The log
is historical. Polling can miss edits reverted between samples. If the checker
or source disappears, status fails closed. Restart after changing checking
code or to retry a transient failure on unchanged inputs.

Both check.py and watch.py start accept an optional `--cache "$work/receipts"`.
Keep that directory and the state directory private, owned by you and mode
0700. Reuse requires the exact source bytes, checker binary, checking code,
flags and both generated inputs. Both saved checker responses are validated
again. A reused receipt records a prior kernel run. The local checksum
detects damage but cannot authenticate a record supplied by someone else.
Omit the cache for fresh checks. Never accept untrusted receipts or state.

## Accepted language and tests

The parser consumes the complete UTF-8 file. It accepts one public function
with the layout in relay.rt, a bit_ prefix followed by a lowercase letter
and up to 35 lowercase letters, decimal digits or underscores. Use one to
three bool arguments named x, y and z in order. The result must be bool.
Use a single ensures clause equating result to a parameter, true or false,
with whitespace around ≡. A body can use those same atoms, parentheses,
!, &&, || and if with both branches. Parenthesize a conditional used within
another expression. The only optional comment is the exact license header
from relay.rt. Use spaces, tabs and LF for whitespace. The bounds are
8192 bytes and 160 tokens. Unsupported syntax fails before proof or build.

Run the portable parser and failure checks on any host with Python 3.
Only the second and third commands exercise the native checker. The third
also runs the actual compiler integration.

    python3 -B macos/contracts/test_contracts.py -v
    RATTLE_CORE="$work/antt-core" python3 -B macos/contracts/test_contracts.py -v
    RATTLE_CORE="$work/antt-core" RATTLE_NATIVE_PREFIX="$RATTLE_NATIVE_PREFIX" \
      python3 -B macos/contracts/test_contracts.py -v

For an independent Linux control, build the release antt-core on Linux
and run the following command there. It checks five positive and six
negative cases using the same generated terms and diagnostic checks.
It writes no receipts and gives no evidence about macOS execution.

    python3 -B macos/contracts/linux_control.py antt/target/release/antt-core

## Compile the checked function directly

On a Mac with the native AnTT checker and Xcode command line tools, the
following command checks the contract and the negative control before
lowering the parsed function to LLVM IR. It runs the signed program on
every possible input and only then publishes the executable.

```sh
python3 -B macos/contracts/build_llvm.py macos/contracts/relay.rt \
  --checker "$work/antt-core" -o "$work/relay-llvm"
"$work/relay-llvm" 1 0
```

Pass one 0 or 1 for each parameter. This example returns 1. This path
supports only the Boolean grammar above. The proof covers the translated
function. The parser, LLVM lowering, C argument handling and machine code
remain outside that theorem.
