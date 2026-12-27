# Your first Rattle contract

For a first contract entirely on a Mac, start with [the relay](RELAY.md).

Add the item counts of two trays on Apple Silicon. Then use the full Linux
compiler to check the arithmetic for every pair of counts. The Mac bootstrap
can run the code while you edit it. It has no proof driver.

Start in the root of this checkout. Keep the same source revision on both
machines. Use trusted tools and input files. The example runs locally with
the permissions of your account.

## 1. Install on Apple Silicon

Use macOS 15 or later, Python 3.9 or later and Xcode command line tools.
On macOS 15 also install the stable Rust toolchain through rustup for its
Darwin linker. See [linker selection](../README.md).

If you already have a trusted bootstrap archive, put its path in
`$ARCHIVE` and its independently verified SHA-256 digest in
`$EXPECTED_SHA256`. Pick a new installation directory.

```sh
prefix="$HOME/.local/rattle-bootstrap"
python3 -IB macos/package/install.py "$ARCHIVE" "$prefix" --sha256 "$EXPECTED_SHA256"
work=$(mktemp -d)
"$prefix/bin/rattle-mac" "$prefix/examples/hello.rt" -o "$work/hello" --run
```

Look for `Hello from ARM64`. The [offline package guide](../package/README.md)
explains how to make an archive and what the ad hoc signature checks.

### Starting from source

Without an archive, follow the [bootstrap instructions](../bootstrap/README.md)
to create a handoff on Linux ARM64 and check its digest on the Mac. Link it
on the Mac with the same checkout. This creates a compiler and library that
use the build driver from the checkout.

```sh
prefix="$HOME/rattle-native"
python3 -B macos/bootstrap/mac.py "$HOME/rattle-handoff" "$prefix"
work=$(mktemp -d)
python3 -B macos/bootstrap/build.py "$prefix" macos/hello.rt -o "$work/hello" --run
```

## 2. Add two counts

Open [src/main.rt](src/main.rt). A tray holds up to 255 items. Adding two
full trays in a `u8` would overflow. Convert each operand to `u16` before
adding. Try predicting the result of `combined(250, 10)`.

```rattle
#[total]
fn combined(left: u8, right: u8) -> u16
    ensures { result ≡ left + right }
{
    left as u16 + right as u16
}
```

The `ensures` clause states a mathematical equality. Both arguments and
the result stand for natural numbers. The `#[total]` annotation also asks
the verifier to establish termination and absence of panics under Rattle's
[contract rules](../../rattle/docs/GUIDE.md#contracts). Printing belongs
in the separate `#[unconfined]` entry point.

Copy the example so you can edit it. The shell function below selects the
driver for the installation you chose.

```sh
cp macos/tutorial/src/main.rt "$work/trays.rt"
build_trays() {
  if test -x "$prefix/bin/rattle-mac"; then
    "$prefix/bin/rattle-mac" "$work/trays.rt" -o "$1" --run
  else
    python3 -B macos/bootstrap/build.py "$prefix" "$work/trays.rt" -o "$1" --run
  fi
}
build_trays "$work/trays"
```

Expect these three lines.

```text
two trays: 260
empty: 0
full: 510
```

Change `combined(250, 10)` to `combined(250, 11)` in `$work/trays.rt` and
run `build_trays "$work/edited"`. The first line should now say 261. Choose
a fresh output name each time. The compiler deliberately refuses to replace
an existing file.

To automate the checks on clean copies, use the following command. It
prints the original source digest, verifies the arm64 code signatures and
compares exit status, stdout and stderr for hello, the original and the edit.

```sh
python3 -B macos/tutorial/tutorial.py native "$prefix"
```

With a source bootstrap and the [complete package handoff](../package/README.md#make-a-package-on-apple-silicon)
you can also test packing and installing into a temporary directory first.

```sh
python3 -B macos/tutorial/tutorial.py native "$prefix" --handoff "$HOME/rattle-handoff"
```

## 3. Verify the contract on Linux

Use the full Linux [compiler build](../../rattle/README.md#building-from-source)
and its matching Bazel version. The [Linux ARM64 guide](../../rattle/compiler/backend/aarch64/BUILDING.md)
lists the hardware, tools and memory requirements. The proof step needs
`rattle/build/rattle`. The smaller Mac handoff and a Linux bootstrap compiler
alone lack this capability.

The [Bazel rule](BUILD.bazel) requests a proved binary.
[proofs/Lib.antt](proofs/Lib.antt) selects the library's default tactic for
the generated obligations. One obligation is that addition fits in the
result type. Both inputs are at most 255, so their sum is at most 510,
well below the `u16` maximum of 65,535.

Point `$BAZEL` at the installed Bazel executable matching
`rattle/.bazelversion`. Run from the repository root on Linux. Prepare a
new private workspace outside the checkout. Compare the printed source
digest with the Mac run if you want to check they used the same file.

```sh
proof_work=$(mktemp -d)/trays
python3 -B macos/tutorial/tutorial.py prepare "$proof_work"
diff -u "$proof_work/src/main.rt" "$proof_work/control/src/main.rt" || test "$?" -eq 1
```

The control changes only the postcondition to `result ≡ 260`. This is
true for the first printed example and false even for two empty trays.
The code is unchanged, so running the two versions alone could miss the
mistake.

Bazel needs its repositories available in this workspace. On a first
setup, fetch dependencies on a network-enabled Linux host using

```sh
(cd "$proof_work" && "$BAZEL" --batch --ignore_all_rc_files fetch //:program //control:program)
```

The verifier disables dependency downloads. Run the actual check with

```sh
python3 -B macos/tutorial/tutorial.py prove "$proof_work" --bazel "$BAZEL"
```

It inspects the `RattleTheorem` and `RattleVerdict` actions for each target,
checks that the verdict consumes the theorem, builds the original and
checks the executable's output. It requires the second build to reject
the false return condition with a goal containing `⟦result ≡ 260⟧`.
Missing tools, a syntax error or a successful build of the control all
fail the check. To inspect the two builds by hand, run the following
commands separately. Expect the second build to fail.

```sh
(cd "$proof_work" && "$BAZEL" --batch --ignore_all_rc_files build --run_validations //:program)
(cd "$proof_work" && "$BAZEL" --batch --ignore_all_rc_files build --run_validations //control:program)
```

A successful Linux verdict may reuse trusted Bazel caches. On ARM64 the
contract applies to the compiler's MIR. This exercise gives no theorem
about a Mac or Linux ARM64 executable, the Mac shim or the compiler itself.
The printed lines are runtime observations. The arithmetic contract says
nothing about text formatting.

## Preflight without either compiler

```sh
python3 -B macos/tutorial/test_tutorial.py -v
```

These tests check workspace preparation and the handling of simulated
action graphs and diagnostics. With `rustc` available, a separate control
runs the arithmetic on all 65,536 input pairs after stripping the Rattle
annotations. This checks the example design only. Record the native
and Linux results separately.
