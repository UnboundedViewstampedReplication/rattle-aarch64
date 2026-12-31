# Do the same server tests behave alike on Linux?

[31 December 2026](https://github.com/parasxos/rattle-arm64/actions/runs/52943763855).
All 157 process statuses matched on native ARM64 and x86 Linux.
Rattle exported 156 cases. The last case ran only under Rust.
The strict comparison failed on seven tests on both machines.

| On each machine | Count | Result |
| --- | ---: | --- |
| Rattle passes | 143 | The harness returned 50. |
| Panic recovery | 12 | Both processes died with SIGILL. The pinned script lists six of these. |
| 2,000 connections | 1 | All opened. Linux reported zero of six expected thread names. Both processes died with SIGILL. |
| Unwind only | 1 | The Rust memory test passed. Rattle did not export it. |

We ran the 13 aborting cases again with rustc on the original sources.
All 13 passed on both machines. The Foundation's
[current list](https://github.com/rattle-foundation/rattle/blob/0e63c1c803b0008cf46310d50fdc7e5351096030/stack/rattle.sh#L67-L86)
already describes all 13. Only the time printed by the
[2,000 connection test](https://github.com/rattle-foundation/rattle/blob/3e22653e6810e6b75ae012f654f33dd083a10882/stack/server/src/tests/asynch.rs#L940-L968)
differed in the primary records. There were no timeouts or missing test IDs.

[ARM64](results/aarch64-linux.json) · [x86](results/x86_64-linux.json) ·
[Rust controls on ARM64](results/aarch64-linux-controls.json) ·
[Rust controls on x86](results/x86_64-linux-controls.json)

Run `python3 compare.py results/x86_64-linux.json results/aarch64-linux.json`
from this directory. It exits with failure for the six additional panic cases
and the thread count assertion. The original expectations stay in place.

## What ran

[Run the comparison](https://github.com/parasxos/rattle-arm64/actions/workflows/foundation-server.yml)
on the two native GitHub Linux runners. It uses the [Foundation source](https://github.com/rattle-foundation/rattle/tree/3e22653e6810e6b75ae012f654f33dd083a10882)
and that project's compiler. The question comes from [issue 31](https://github.com/rattle-foundation/rattle/issues/31#issuecomment-8227049294).
This is an external compatibility experiment. None of its compiler or library
files enter our distribution.

The [first build](https://github.com/parasxos/rattle-arm64/actions/runs/52941063428)
stopped on **both** targets before the tests. The pinned runtime calls
`io::Error::last_os_error()` after the C library's `poll`. That method is
absent from this Rattle standard library. For Rattle alone, [runtime.py](runtime.py)
checks the source hash and stages the runtime in a temporary directory.
Its Unix wait uses Rattle's own Linux `poll` and decodes the returned error
directly.

The [next build](https://github.com/parasxos/rattle-arm64/actions/runs/52941857760)
reached the server on both targets. Rattle lacks `Option::as_pin_mut`.
In the staged server we pin the mutable borrow of the timer for each poll.
The timer type implements `Unpin`.

The [third build](https://github.com/parasxos/rattle-arm64/actions/runs/52942596902)
reported a lifetime error on ARM64 in the `accept_all` test helper.
Its thread callback captures nothing, so the staged helper uses a local
function with the same body. All three adaptations apply only to Rattle.
They leave the 157 test bodies, both compiler backends and the Rust reference
unchanged.

The x86 runner builds the bootstrap compiler from the pin with the Foundation's
checksum pinned Preview 4 seed. The same compiler builds both unproved test
executables. This follows [BackendCat's Linux comparison](https://github.com/BackendCat/rattle/tree/94e913b2da9c1130c83fcadffdaeb7ad9977ce75/tools/linux-arm64-2).
Each native runner checks the binary architecture and the exported test IDs,
then executes each test in a fresh process with only loopback networking.

| Cases in the pinned source | What we check on each architecture |
| --- | --- |
| 150 ordinary | Rattle's harness returns 50. |
| 6 using panic recovery | Rattle aborts on panic. Report matching SIGILLs separately from passing tests. |
| 1 memory accounting case | Only rustc includes the unwind module. Run that test with rustc on each machine and label it separately. |

The two results artifacts contain one row per test with signed process status,
timeouts, and complete stdout and stderr in base64. Extract them into separate
directories and run `python3 compare.py x86/results.json arm/results.json`.
Raw byte differences are reported even for the Rust harness, which prints
elapsed time. A timeout is a failure even if both targets time out.

The [first execution](https://github.com/parasxos/rattle-arm64/actions/runs/52943174888)
identified two issues with the harness. Three tests use `wide()` to raise
the file limit and restart themselves with Rust's `--exact`. Rattle's
harness takes a numeric ID. Each case already has its own process, so the
runner now raises the limit and sets the helper's `STACK_SERVER_WIDE=1`
to enter the test body directly. Both targets build from a shared staging
directory so the panic messages include the same source paths. We keep
the raw output. For each unsuccessful Rattle case, `controls.json` records
the corresponding rustc run on the original source.

## Can Linux see a thread name?

Select **Check Linux thread naming alone** when dispatching the workflow.
It builds [this small program](thread-name.rt) with the pinned compiler
and its standard library, without the server adaptations. A child thread
sets its own 15 byte name, reads it back and checks what Linux reports
in `/proc/thread-self/comm`. This isolates the system call from
`std::thread::Builder`, which also has to make the call.
