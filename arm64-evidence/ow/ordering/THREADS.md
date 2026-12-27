# Linux runtime stress (OW23, OW31, OW32)

These are executable tests of the port's generated runtime. The C program
uses the existing descriptor and ABI bridge in
[the native harness](../../../rattle/compiler/backend/aarch64/runtime/tests/native).
It links without libc. Thread entry, stack allocation, clone, stack release,
futex wait, wake and exit use the AArch64 runtime emitted from this tree.
GCC 13 on Ubuntu 24.04 compiles the worker logic, including its LSE atomics.
This does not test the Rattle compiler's lowering of those C operations.

From the repository root on AArch64 Linux with Bash, GCC and a Rattle
compiler, choose a fresh directory. The native harness normally reserves
256 MiB in BSS. The generator here gives its *test configuration* 1 MiB
for unused tables so the complete process fits under the 64 MiB limit.
The harness and runtime sources in the checkout stay unchanged.

```sh
out=$(mktemp -d)
RATTLE=/path/to/rattle bash arm64-evidence/ow/ordering/compile.sh "$out"
(cd "$out" && sh run.sh)
```

Run the same output directory under the [64 KiB guest](../guest/boot.sh)
with its kernel image. `run.sh` uses BusyBox or standard Linux shell tools.
The two runs used the same compiler, generated assembly and static program.

| Input | SHA-256 |
| --- | --- |
| Linux ARM64 Rattle compiler | 7db757a71e92c2e44b09954efb5827debfb0a9edfbd365d146fdb1f56ce7b419 |
| Generated runtime assembly | c0d4bb2dc2af5d52509ee1f82a491a89700a6ba78677b6585f58a6b9c7e9d3ab |
| Linked test program | ecf91e7e95c5153bc6e54129565cd58b7b9c313194123b3536efad08b440c1d2 |

| Linux | CPU | Page bytes | Workers before memory refusal |
| --- | --- | ---: | ---: |
| [LinuxKit 7.0.14](linux4096.txt) | Apple M2 Max, 12 virtual CPUs, hardware virtualization | 4096 | 27 |
| [Ubuntu 6.8.0-163-generic-64k](linux65536.txt) | QEMU 8.2.2 TCG, 4 emulated CPUs | 65536 | 26 |

Each run completed all of the following.

* Ten executions each started 40 threads twice. Round one used 512 KiB
  stacks and round two used 320 KiB. Each worker recursed to within 11 KiB
  of the runtime's stack limit. The second round used at least 320,960
  bytes per worker. All workers coordinated through a futex gate and a
  contended sleeping lock. In each round 960 tickets were unique, 960
  successful compare exchanges incremented the counter, at least 960
  deliberately failing comparisons returned the observed value, and the
  locked count was 960. No stale message, altered local, changed frame
  canary, premature timeout, duplicate ticket or counter mismatch occurred.
* A timed wait on an unchanged word returned ETIMEDOUT after at least
  1.2 seconds on the monotonic clock. Three negative tests omitted the
  second round's gate wake. All 40 sleepers timed out in each test.
  The harness requires exit 42 from this control. A shell timeout, crash
  or ordinary successful exit fails the test.
* RLIMIT_AS was 64 MiB. Three rounds spawned 2 MiB stacks until a start
  failed. A writable 32 MiB mapping was unavailable while the workers lived,
  then became available and passed write and read checks after retirement.
* In a separate process RLIMIT_NPROC=0 made the kernel refuse thread
  creation. The initramfs process first dropped root privileges. After
  each batch of 64 refusals a 32 MiB mapping passed the same checks.
  The tests establish reuse at this scale. They cannot rule out all leaks.
