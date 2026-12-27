# System call numbers against pinned kernel headers

The language names a Linux system call by its x86-64 number, and the ARM64
runtime makes the call by its ARM64 number. [check.py](check.py) compares
the tables of such numbers with [headers.tsv](headers.tsv), which has the
numbers of the Linux 7.0 headers for both machines. All of them match. It
needs only Python, and `check-arm64.py` runs it.

```sh
python3 -IB arm64-evidence/syscalls/check.py --list
python3 -B arm64-evidence/syscalls/test_check.py
```

[checked.txt](checked.txt) is the output of the first command. It lists each
direct mapping and, apart from them, each legacy adapter.

| Compared | Entries | Source |
| --- | --- | --- |
| Direct rows of the runtime: ARM64 has a call of that name. 11 of them also convert a flag or a structure. | 272 rows, 183 calls | [calls.rt](../../rattle/compiler/backend/aarch64/runtime/src/calls.rt), and the x86-64 number in [its x86-64 twin](../../rattle/compiler/backend/runtime/src/calls.rt) |
| Legacy adapters: ARM64 lacks the call, and another stands in for it, such as `openat` for `open`. | 29 | the same |
| Calls that the runtime makes for itself, such as `mmap` | 15 | [linux.rt](../../rattle/compiler/backend/aarch64/runtime/src/linux.rt) |
| x86-64 numbers that translated calls carry in their `svc` | 39 | `flags.rt`, `stat.rt`, `events.rt`, `times.rt` and `forms.rt`, beside it |
| The first compiler's table, evaluated at each number below 512 | 194 | [Numbers.antt](../../rattle/bootstrap/backend-aarch64/src/Runtime/Numbers.antt) |
| Calls in the first compiler's own routines | 18 | [Runtime.antt](../../rattle/bootstrap/backend-aarch64/src/Runtime.antt) |
| Pairs by which the proofs name a call | 449 | [CallNumbers.antt](../../rattle/compiler/backend/aarch64/proofs/refinement/linux/specs/CallNumbers.antt) |
| Names in the Linux models | 284 and 320 | the [ARM64 patch](../../rattle/compiler/backend/aarch64/model/a64-linux/user/Abi/Sysno.antt.patch) and the [x86-64 table](../../x86-model/x86-user/antt/X86User/Abi/Sysno.antt) it changes |
| Newer calls that a check of the model adds to the Linux 6.8 headers | 8 | [newer.txt](../../rattle/compiler/backend/aarch64/model/tests/abi/newer.txt) |

A row such as `fcntl_getfd` is compared with the call that its name begins
with, `fcntl`. The 36 calls that the ARM64 model says are absent have no
ARM64 number in the headers either.

## Swapped numbers

[test_check.py](test_check.py) exchanges each number of each table with the
next one that differs from it, and the check refuses every such change. One
test swaps `read` and `write` in a copy of the sources and runs the command,
which fails and names both rows.

## The headers

[headers.py](headers.py) has the names and SHA-256 of two Ubuntu 26.04
packages, and writes `headers.tsv` from the `asm/unistd_64.h` in each. The
hashes are those of the archive's package index, whose signature was checked
with Ubuntu's archive key. To repeat this, with `dpkg-deb`:

```sh
mkdir packages
for machine in amd64 arm64; do
  curl -f --output-dir packages -O "https://archive.ubuntu.com/ubuntu/pool/main/c/cross-toolchain-base/linux-libc-dev-$machine-cross_7.0.0-13.13cross1_all.deb"
done
python3 -IB arm64-evidence/syscalls/headers.py packages --check
```

The sources say that they were checked against Linux 6.8, which lacks the
calls from 462 on. When this was recorded, every call in Ubuntu's 6.8
headers (`6.8.0-25.25cross1`) and in the constants of the `linux-raw-sys`
0.12.1 crate had the same number as here, on both machines.

## What this does not show

It compares numbers in sources. It does not look at the code of a compiled
program, at how an adapter converts arguments and results, or at the numbers
written out in the runtime's specifications, which the proofs compare with
its code. Which call stands in for a legacy one is written in `check.py` as
`calls.rt` documents it. That the adapters behave as the legacy calls do is
the subject of the [native tests](../../rattle/compiler/backend/aarch64/runtime/tests/native/README.md).
