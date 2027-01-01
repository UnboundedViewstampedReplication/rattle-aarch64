# How long do frees take after the allocating thread exits?

Freeing 2,000 shuffled blocks took 19,834 ns after the allocating thread
exited and 6,459 ns on the current thread’s own pages. That’s 3.07 times
as long. This is
one run of the [Foundation benchmark](https://github.com/rattle-foundation/rattle/tree/fcc21c23d24e5c547157d13f146538866dd5fca1/rattle/library/heap/tests/left)
for [issue 928](https://github.com/rattle-foundation/rattle/issues/928#issuecomment-8269116930).

| Block size | Blocks | Own pages | Ended thread’s pages | Ratio |
| ---: | ---: | ---: | ---: | ---: |
| 448 B | 2,000 | 6,459 ns | 19,834 ns | 3.07 |
| 64 B | 20,000 | 62,125 ns | 148,333 ns | 2.38 |
| 4,096 B | 2,000 | 127,333 ns | 310,917 ns | 2.44 |

[Raw output](output.txt), 1 January 2027. Each time is the median for the
whole free loop over 15 processes, seed 7. The script truncates ratios to
two decimal places. Returning empty pages is part of the timed loop.
Both untimed cases matched the expected output byte for byte.

## What ran

Apple M2 Max with macOS 27.3, Docker Engine 29.8.2, ARM64 Linux
7.0.14-linuxkit, 4 KiB pages. The AArch64 executable ran in a Linux VM.
Scheduling and load can affect the timings. This run measures only shuffled
frees at one revision. It cannot isolate the effect of a patch or establish
the cost of address ordered frees.

The heap, benchmark program, inputs and timing script came unchanged from
Foundation `fcc21c23d24e5c547157d13f146538866dd5fca1`. The compiler and
six supporting libraries came from
[ARM64 Linux Preview 5](https://github.com/parasxos/rattle-arm64/releases/tag/v0.1.0-arm64-preview.5)
at `5682cfff3f6e0c4182c35f7bc048be98712c1c17`. The compiler SHA256 was
`23a2dd6053df6deb2cb8f68044c7a65df918aabdc544bced037e452b53c28d72`.
The compiler did not recognize
the new `win64_fn` language item in Foundation’s core library. The program and
the standard library, including thread shutdown, both use the same Foundation
heap. The build used `-O3 --unproved`.

## Repeat on ARM64 Linux

Start in an empty directory with the Preview 5 compiler built locally.
Set `RATTLE` to the absolute path of that executable with `export RATTLE=/path/to/rattle`. Copy
[run.sh](run.sh) into the directory. The script expects two sibling
checkouts, and writes the executable outside both.

```sh
git clone --filter=blob:none --no-checkout https://github.com/rattle-foundation/rattle.git source
git -C source sparse-checkout init --cone
git -C source sparse-checkout set rattle/library
git -C source checkout --detach fcc21c23d24e5c547157d13f146538866dd5fca1
git clone --depth=1 --branch v0.1.0-arm64-preview.5 --filter=blob:none --sparse https://github.com/parasxos/rattle-arm64.git port
git -C port sparse-checkout set rattle/library
bash run.sh
```
