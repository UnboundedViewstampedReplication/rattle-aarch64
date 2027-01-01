# Linux AArch64 workload checks

These are observations, separate from a proof about all launches or all
programs. The Rattle executables here are ordinary unproved builds. The
[comparison baseline](https://github.com/christopherowen/rattle-arm64/blob/b5b494aace4729ab09e4bdb8322d1c697b31651f/rattle/ports/arm64/README.md#what-was-run)
describes the workloads. There is no dependency on that port.

## Programs and edge cases (OW33 and OW27)

From the repository root, set `RATTLE` to an AArch64 Rattle compiler. We
used the Apple Silicon hosted compiler, SHA-256
`0a416750014e169ecde5270f6138c363ff739d710b13c27dc1f6beba2c0e5236`.
The default target produces a Linux ELF. Run the tests on AArch64 Linux.

```sh
c=arm64-evidence/ow/cases
sh "$c/build.sh" ./batches
sh "$c/build.sh" ./edges edges
python3 "$c/compare.py" ./batches
./edges
qemu-aarch64 -cpu neoverse-n1 ./edges
objdump -d ./edges | grep -B 24 -A 18 '<cases::wide>'
```

[All 916 comparisons passed](results/compare.txt) on an Apple M2 Max
running LinuxKit in a hardware VM. The peer's list program is unpublished.
The independent replacement allocates four vectors, buckets input bytes
by residue modulo four, reverses each bucket and writes the result. A
Python reference visits the input in reverse. The 900 byte sequences
cover 7,445,318 bytes with a maximum length of 200,000. Twelve argument
checks include a closed descriptor, invalid UTF-8, 2,000 arguments and
100,000-byte strings. The four pick cases require successful exits at
zero and two choices and SIGILL plus the expected panic text at three
and 2,000 choices. These are equivalent workload sizes, with independent
inputs and oracles. We check the panic message even though the comparison
baseline reports a missing message on an older QEMU.

[Both hardware and QEMU user mode](results/edges.txt) passed signed zero,
infinity, quiet and signaling NaNs, subnormal and rounding tie checks
in each precision. The checks require quiet NaN results without fixing
the payload. Integer moves check 15 offsets, including one aligned
control. In this build, the call to `cases::wide` at 0x10d20 uses x0
through x5 plus eight stacked words including two pointers. The callee
reloads them above its 96-byte frame. [A full 64 KiB Linux guest](results/rattle64.txt)
also ran this ELF and a vector and raw argument smoke test. To repeat
that run, use a guest directory containing `batches`, `edges` and
[guest.sh](guest.sh) as `run.sh` with the [guest runner](../guest/boot.sh).

## Process entry (OW20 and OW26)

Run in a Linux environment with a static AArch64 libc and procfs. Use a
fresh directory. For the 64 KiB case pass that directory to the guest
runner, which starts the supplied `run.sh`.

```sh
out=$(mktemp -d)
sh arm64-evidence/ow/cases/startup.sh "$out"
(cd "$out" && ./launch 15500)
```

A static assembly entry probe records the original x0 through x30 and
stack pointer before entering libc. The child checks the stack mapping,
alignment, counts, pointer boundaries, contiguous string storage and
the page-size auxiliary entry. The parent compares every byte, including
NUL terminators, with its own inputs and checks that all 31 registers
were zero. Linux inserts an empty first argument for a zero-argument
exec. This is a probe of Linux process entry. The Rattle checks above
cover what reaches application code.

Both machines passed eleven fixed layouts. The largest uses 1,800,018
bytes of strings. The seed is 20261227 on both kernels.

* [LinuxKit 7.0.14, 4 KiB](results/linux4096.txt) passed 15,500 additional
  randomized starts and compared 118,233,285 bytes on the Apple M2 Max.
* [Ubuntu 6.8.0-163, 64 KiB](results/linux65536.txt) under QEMU system
  emulation passed the first 500 randomized starts and 3,617,969 bytes.

The [four-worker test](stress.sh) ran the same first 15,000 random inputs
on both kernels with the same two static executables. Each worker advanced
the same random stream and executed its own residue class modulo four.
Both runs checked 114,387,410 bytes. The eleven fixed cases and all
four groups of 3,750 had identical counts and outcomes. These launches
overlap with the earlier runs and do not increase the unique input count.

| Machine | Kernel | Pages | Receipt |
|---|---|---:|---|
| Apple M2 Max, hardware VM, 12 virtual CPUs | LinuxKit 7.0.14 | 4 KiB | [15,000 starts](results/stress4096.txt) |
| QEMU 8.2.2 TCG, max profile, 4 emulated CPUs | Ubuntu 6.8.0-163 | 64 KiB | [15,000 starts](results/stress65536.txt) |

For the longer test, copy `stress.sh` as `run.sh` into the output directory.
Use a writable working directory. To repeat the comparison, set `kernel`
to a gzip-compressed 64 KiB AArch64 Linux kernel image compatible with
the guest runner and use an AArch64 Linux host with static BusyBox,
QEMU system emulation and cpio.

```sh
cp arm64-evidence/ow/cases/stress.sh "$out/run.sh"
(cd "$out" && sh ./run.sh) > native.txt
OW_TIMEOUT=480 bash arm64-evidence/ow/guest/boot.sh "$out" "$kernel" > guest.txt
diff -u <(grep -E '^(PASS|shard=)' native.txt) <(grep -E '^(PASS|shard=)' guest.txt)
```

There was no M5 or DGX Spark run. The kernel selected placement for each
stack. [A Rattle program's own launches](../launch-stress/README.md) were
stressed on a Mac and on ARM64 Linux.

## Hardware instruction model (OW21)

The peer reports 9,568 cases in an older run and 6,458 in its later
snapshot. Those are distinct tests. Its [generator](https://github.com/christopherowen/rattle-arm64/blob/b5b494aace4729ab09e4bdb8322d1c697b31651f/rattle/ports/arm64/tests/compare_with_arm.py#L153-L158)
draws a seed by default. The report does not identify a seed for the
later run, so exact historical operand identity remains unknown.

The independent [Rattle recorder](../../../rattle/compiler/backend/aarch64/model/tests/vectors)
and AnTT checker compared the same 10,059 inputs in five groups. The
[processor record](results/cpu.txt) is the AArch64 Linux VM on M2 Max.
This comparison uses seed 20261221 from the recorder. The native run
used AnTT SHA-256 `441ee4e2386f63d213af1449139d33a1da9164a7b016cff836d4bc83e21adee6`.
The QEMU run used a fresh build of AnTT from this tree, SHA-256
`b8d60402145ed0623ab73eacbb39b2e06bd3bd09861ff7da5e0094c7fda5fadc`.
Both runs used new proof caches. These checks use the default AnTT
kernel and its project native extensions.

* [Native CPU](results/native-model.txt) admitted 9,794 reflexivity
  lemmas, including 31 synthesized SVC outcomes. The recorder never
  executes SVC. An additional 203 cases use normal form checks, including
  72 misaligned accesses where the model is stricter than hardware.
  Tagged addresses account for 62 skipped cases.
* [QEMU 10.0.13 Neoverse N1](results/qemu-model.txt) disagrees with the
  model on [16 operations](results/qemu-diff.tsv). All used deliberately
  misaligned SP values. The physical processor and the model faulted
  while QEMU user mode executed the instructions.
* [Raw comparison](results/raw.txt) also shows 72 unaligned accesses
  that faulted only in QEMU and 15 SIGILL reports with different signal
  codes. QEMU's max CPU profile gave unrelated vector register changes
  in this signal-based recorder, so the recorded comparison pins N1.
  The separate SIMD group is outside these five groups. The all-groups
  recorder stopped in its Python reference at `KeyError: 'FloatsAdd'`
  after producing the recordings. No SIMD reference pass is claimed.

Use a disposable source tree since the mount generator writes to
`rattle/build`. Set `ANTT` and `QEMU` to absolute Linux executable
paths. The second model check propagates its nonzero exit on mismatches.
Its `failures.tsv` and both reports remain available in the work directory.

```sh
work=$(mktemp -d)/replay
bash arm64-evidence/ow/cases/model.sh "$work"
python3 arm64-evidence/ow/cases/summarize.py "$work/recording" "$work/n1"
```

## Matched category sizes (OW21)

The independent [generator](matched.py) also exercises 6,458 instructions
at seed 20261227. It uses our existing register, operand and instruction
generators and GNU as. The category sizes follow the published comparison
test, with independently selected inputs. The 600 random cases draw 120
from each of the five groups.

| Category | Executed |
|---|---:|
| Condition codes and branches in both directions | 702 |
| Integer operations, shifts and extensions | 780 |
| Float operations, comparisons, conversions and moves | 3,992 |
| Random instructions | 600 |
| Aligned atomic and ordered accesses at four widths | 384 |
| Total | 6,458 |

[The recording and kernel check](results/matched.txt) cover 6,458 matching
outcomes on the Apple M2 Max Linux VM and QEMU user mode with the Neoverse
N1 profile. Every instruction ran. The verifier checks the complete
observations for equality, then submits one exact AnTT lemma per shared
observation. It uses the normal A64 model for 6,394. A separate AnTT
project checks 64 LDAPR cases with [a test-only step](rcpc.antt) on
naturally aligned private memory. It decodes the observed opcodes and
checks the zero-extended value, registers, PC and memory. This says
nothing about interthread ordering, and adds no LDAPR support to the
compiler. There is no claim of historical operand identity.

Run from a disposable repository root on AArch64 Linux with LSE and RCpc,
Python 3, GCC, GNU binutils, static libc, AnTT and QEMU user mode. Pass
absolute executable paths if the tools are outside PATH.

```sh
bash arm64-evidence/ow/cases/matched.sh "$(mktemp -d)/run"
```

## Supplemental replay of published generator inputs (OW21)

The [public-data run](results/public.txt) used the exact 6,458 test
inputs produced by the [pinned comparison generator](https://github.com/christopherowen/rattle-arm64/blob/b5b494aace4729ab09e4bdb8322d1c697b31651f/rattle/ports/arm64/tests/compare_with_arm.py)
with random count 600 and our explicit seed 20261227. The historical
seed is unknown. The independent workload above needs no external data.

We exported only the assembly text and numeric inputs. Our assembler
resolved branch labels at the specified distances, our recorder used
its own instruction slot, and each memory operand kept its specified
address and the byte pattern in the 256-byte block it touches. All
6,458 hardware observations matched QEMU user mode with the N1 profile.
AnTT checked each common result in one of three fresh projects.

| Inputs | Step checked |
|---:|---|
| 6,376 | The compiler model's `A64.Step.run_word` |
| 64 | The private, aligned [LDAPR step](rcpc.antt) |
| 18 | [Float operations naming V8 through V15](extra.antt), using the existing FloatLib arithmetic |

The original checker rejected those 18 cases because its
[register type](../../../rattle/compiler/backend/aarch64/model/a64/src/Registers.antt)
omits those registers. The two test extensions take the actual instruction
word and initial state. They leave the compiler model unchanged.
The replay covers the instruction observations only. It excludes the
peer's separate encoding-only and memory-permission checks.

For this optional comparison, review the linked pinned generator, save it
as `compare_with_arm.py` and use the read-only, networkless container
below. The exporter checks the generator SHA-256 before running its
input generation, then exits at the case list. The adapter checks the
export SHA-256 before assembling anything. No external model or compiler
is loaded.

```sh
c="$PWD/arm64-evidence/ow/cases"
docker run --network none --read-only --memory 512m --pids-limit 10 \
    --rm -i --user 65534:65534 -v "$c/export_inputs.py:/input.py:ro" \
    python:3.12-slim python3 -IB /input.py < compare_with_arm.py > inputs.jsonl
bash "$c/matched.sh" "$(mktemp -d)/run" "$PWD/inputs.jsonl"
```
