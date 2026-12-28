# Checking cat's executable

This checks, for one program, [`cat`](../../../../../tests/programs/cat) built for AArch64 Linux, what the port proves of an
executable. It takes two steps: the theorem, and the file. [PORT.md](../../PORT.md#what-is-open) says where this stands among the
port's claims.

## Before you start

An AArch64 Linux machine with the tools, Rust, Bazelisk as `bazel` and the compiler in `rattle/build/rattle`
([BUILDING.md](../../BUILDING.md)). The checker, from `antt/`:

```sh
cargo build --release -p antt-core
```

## 1. The theorem

From `rattle/`:

```sh
compiler/backend/aarch64/proofs/cat/check.sh /tmp/cat-check
```

It empties the folder that you name, and it goes on in this order.

1. `bazel test //tests/programs/cat:cat.baseline_test` checks `cat`'s MIR against its claim (`Program.theorem`).
2. `bazel test --define=a64_logic=on` on `proofs/cat:a64_cat_test` and `proofs/codegen:codegen_test` checks the driver's theorem
   ([`specs/Cat.antt`](specs/Cat.antt)) and the code generator's contracts. It writes over the first build's checked terms, so the
   script keeps a copy of each build's.
3. `antt-core` checks [`instance.core.antt`](instance.core.antt), which applies the driver's theorem to `cat`, on those copies.

It ends with `check: PASS`. `Program.theorem` and `Instance.theorem` then name the same 14 crates and `main`, and neither rests on
an axiom. Together they say: any file for which `IsBuiltFrom` holds of `cat`'s 14 crates, run on the modelled arm64 Linux, never
crashes. Besides the runtime's own calls it only reads descriptor 0 and writes descriptor 1. What it has written is a prefix of
what it has read, at most 4096 bytes behind. If it exits 0, a read gave 0 and all that was read is written. If it exits 1, its
last read or write failed. It exits with no other status and does not panic or fault. It may stop with `SIGTRAP` for lack of stack
or memory, even before its first read. It is partial correctness: not that `cat` ends, copies all its input or reaches `main`.
That a given file satisfies `IsBuiltFrom` is the hard part, which the next step is about.

## 2. The file

```sh
compiler/backend/aarch64/proofs/cat/verify.sh write /tmp/cat.arm64
echo hello | compiler/backend/aarch64/proofs/cat/verify.sh run /tmp/cat.arm64
```

`write` runs `baseline_driver`, whose `steps::executable` returns only bytes for which `IsBuiltFrom` holds of the crates that it
takes. `run` computes them again and runs the file only if it is those bytes. To see a changed byte refused:

```sh
cp /tmp/cat.arm64 /tmp/cat.changed
python3 -c 'p = "/tmp/cat.changed"; b = bytearray(open(p, "rb").read()); b[4096] ^= 1; open(p, "wb").write(b)'
compiler/backend/aarch64/proofs/cat/verify.sh run /tmp/cat.changed   # "not the computed bytes; not run", status 3
```

`cat.arm64` isn't the file that `bazel build` writes for `cat`: that one comes from `backend::build`, whose contracts are not
checked on AArch64.

## One theorem of each generator

From `rattle/`:

```sh
bazel test --define=a64_logic=on --test_env=RATTLE_REVISION=$(git rev-parse HEAD) \
  //compiler/backend/aarch64/proofs/cat:replay_baseline \
  //compiler/backend/aarch64/proofs/cat:replay_quick \
  //compiler/backend/aarch64/proofs/cat:replay_o3
```

| Target | Theorem of |
|---|---|
| `replay_baseline` | `baseline_driver`: the driver over the baseline generator's functions |
| `replay_quick` | `proofs/flat`: the dev generator, whose `compile` ensures `is_compiled` |
| `replay_o3` | `proofs/codegen/optimizing:o3`: the optimizing generator |
| `replay_encode` | `quick/encode`: a small one, to try the test itself |

Each is one crate's theorem: its functions meet their contracts in any program where the crates below meet theirs, which are
theorems of their own. Each takes the checked terms that Bazel built and has `antt-core` check them with `--kernel new` and with `--kernel proved`. It
passes only if both pass and print the same statement and axioms, the theorem rests on no axiom but those that the target lists,
and both refuse a claim that the theorem proves an empty type. Its outputs
(`bazel-testlogs/compiler/backend/aarch64/proofs/cat/replay_NAME/test.outputs/`) are `manifest.json` (statement, target,
revision, SHA-256 of the terms, axioms, what the theorem does not say, the inputs), `statement.core.antt` with the whole
statement, `term.sha256` and the checker's output. Which inputs came from a cache can't be told from inside a test. The two
kernels are not independent: one was ported from the other.

## What stays trusted

No one checked term joins the steps above.

- The checker, its kernel and its native arithmetic; Bazel, `order.py` and these scripts, which choose what it reads.
- That the driver's binary computes what its source says. It is not run inside the checker, and no theorem is about the bytes of
  one executable.
- That `baseline_driver/run/src/main.rt`, which passes what it read to `steps::executable` and writes the result, is right (read,
  not proved), and that the default view, which the driver is built in, has the text that was checked in the AArch64 view.
- That the driver's input decodes to the theorem's limits, `main` and crates. [`specs/Tie.antt`](specs/Tie.antt) states this, and
  nothing in this tree checks it: it was checked once, on the whole file that `verify.sh` pins, by scripts that aren't here,
  which take the names to expect from the theorem's listing. Function names, hints and the id beside a static's name are not in
  the theorem.
- The models of the processor (ARMv8.1, its vectors tested on one chip, `svc` never run on hardware) and of Linux, with x86's
  ordering of memory.
- The start. The kernel has 4 KiB pages and 48-bit user addresses and a valid vDSO if there is one. The parent doesn't block
  `SIGPIPE`, installs no system call filter that acts on `sysinfo`, `getrlimit`, `rt_sigprocmask`, `rt_sigaction`, `read`, `write`
  or `exit_group`, leaves a stack limit above what arguments and environment need, and hands over no file that reaches the
  process's own memory. Nothing outside changes its memory or limits.

What the command line builds has no theorem, and no other program is covered by this.

## Time

One run on a new machine (24 December 2026: 8 cores, 16 GiB of memory, Amazon Linux 2023), with the results of earlier proofs in
Bazel's cache, so without them the two builds take longer:

| Step | Time |
|---|---|
| `cargo build --release -p antt-core` | 1.3 min |
| `check.sh`, whole | 13.5 min: 6.5 for `cat`'s verdict, 4.7 for the two proofs, about 2 for the rest |
| `verify.sh write` | 50 s |
| each `verify.sh run` | 25 s |
