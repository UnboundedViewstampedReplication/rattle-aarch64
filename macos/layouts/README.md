# What nested and repeated generic layouts cost

Four scripts, each of which checks every program's output.

```sh
python3 -B macos/layouts/run.py MAC_HOSTED_RATTLE -o results.json                # depth and count
python3 -B macos/layouts/reuse.py MAC_HOSTED_RATTLE -o reuse.json                # one layout or many
python3 -B macos/layouts/invalidation.py MAC_HOSTED_RATTLE -o invalidation.json  # edits
python3 -B macos/layouts/stack.py MAC_HOSTED_RATTLE -o stack.json                # peak stack
```

The last three need `rattle-native` beside the compiler.

## What was run

An arm64 Mac with 12 processors, macOS 27.3, one run of `run.py` and of `invalidation.py`. The compiler was
a generation of `0864f504d`, with the library and scripts of `3f30711bb` or a commit shortly before it. The
machine was busy (load 28 to 204 for `run.py`, 79 to 133 for `invalidation.py`, about 35 for `reuse.py`), so
the tables give processor time. The JSON files have the wall time and the load of each row. This is no
benchmark.

Memory is the peak resident size of the compiler's process.

## Depth and count

Each build compiles the library from source, which is most of its cost. "Fallbacks" counts O3's notes of
functions or passes that it gave up on.

| Case | Quick | Baseline | O3 | O3 fallbacks | Peak stack, Quick and O3 |
| --- | --- | --- | --- | --- | --- |
| deep 8 | 40 s, 263 MB | 48 s, 270 MB | 46 s, 288 MB | 0 | 784 KB, 784 KB |
| deep 32 | 38 s, 257 MB | 47 s, 274 MB | 48 s, 295 MB | 0 | not measured |
| deep 128 | 42 s, 259 MB | 45 s, 279 MB | 48 s, 274 MB | 0 | 784 KB, 784 KB |
| deep 256 | 41 s, 261 MB | 49 s, 278 MB | 50 s, 278 MB | 0 | not measured |
| deep 512 | 43 s, 262 MB | 49 s, 277 MB | 50 s, 277 MB | 0 | not measured |
| deep 1024 | 53 s, 259 MB | 56 s, 286 MB | 59 s, 287 MB | 0 | 784 KB, 784 KB |
| deep 2048 | 81 s, 259 MB | 87 s, 335 MB | 94 s, 316 MB | 0 | not measured |
| deep 4096 | 199 s, 432 MB | 200 s, 458 MB | 212 s, 422 MB | 0 | 784 KB, 784 KB |
| deep 256, default limit (aborts as it runs) | 44 s, 268 MB | 49 s, 272 MB | 49 s, 289 MB | 0 | not measured |
| named 256, default limit (refused) | 47 s, 261 MB | 49 s, 294 MB | 56 s, 306 MB | 0 | not measured |
| same 256 | 46 s, 263 MB | 42 s, 292 MB | 49 s, 297 MB | 0 | not measured |
| distinct 256 | 46 s, 259 MB | 45 s, 289 MB | 50 s, 303 MB | 0 | not measured |
| unused 256 | 42 s, 255 MB | 50 s, 290 MB | 48 s, 299 MB | 0 | not measured |
| same 256, `--no-fallback` | | | 49 s, 302 MB | 0 | not measured |
| distinct 256, `--no-fallback` | | | 47 s, 301 MB | 0 | not measured |
| recursive (refused) | 47 s, 258 MB | | | | not measured |

`deep N` nests one generic type N times, with `--max-type-depth` raised from 128 levels. No case crashed.
At the default limit the generic program builds and aborts as it runs, as
[the reference](../../docs/REFERENCE.md) says, and the same nesting written out as named structs is refused.

## Peak stack

**The peak stack doesn't grow with depth**: it was 784 KB, to a byte, at depths 8, 128, 1024 and 4096 and
with 1024 layouts, shared, distinct or unused. The compiler's worker has 4.3 MB. So the deepest chain of
calls is one that all these programs share.

`stack.py` measures it with the library compiled beforehand, `--threads 1` and one `--max-type-depth` of 4160
for every case, so these builds differ from the table's. `ulimit -s` doesn't reach the worker's stack, which
the compiler maps itself: the builds succeed under `ulimit -s 64`. So [stackmark.c](stackmark.c), inserted
into the compiler, finds the lowest byte that was written, on a stack that starts as zeros. As the control,
`--help` reaches only 17 KB. A frame that was claimed and never written isn't counted. The stacks of the Mac's
own threads and of the compiled programs weren't measured.

## One layout many times, or as many different ones

With the library compiled beforehand, the median of three builds. `same` has N functions that use one
closed layout, `distinct` N layouts, and `unused` N arguments that the type doesn't use.

| Level, N | same | distinct | unused |
| --- | --- | --- | --- |
| Quick, 256 | 0.53 s, 50 MB | 0.58 s, 51 MB | 0.56 s, 50 MB |
| Quick, 1024 | 1.47 s, 69 MB | 1.70 s, 71 MB | 1.72 s, 72 MB |
| Baseline, 256 | 0.62 s, 48 MB | 0.62 s, 49 MB | 0.61 s, 48 MB |
| Baseline, 1024 | 1.66 s, 67 MB | 1.68 s, 68 MB | 1.59 s, 67 MB |

The three differ by little: the most is 1024 layouts at Quick, 1.72 s and 1.70 s against 1.47 s for one. At this size
the layouts are a small part of a build, and one run on a busy machine can't tell smaller differences.

## Edits of a shared layout

One `--incremental` session, and three edits of one line in the crate that declares the layout. Each edit
changes what the program prints, and the output from before it is refused, so a stale layout would end the
run. Processor time, against two builds from scratch:

| Level, edit | session | library compiled | library from source |
| --- | --- | --- | --- |
| Quick, field in the shared layout | 0.43 s | 0.60 s | 48 s |
| Quick, unused generic argument | 0.35 s | 0.66 s | 47 s |
| Quick, function body | 0.02 s | 0.60 s | 49 s |
| Baseline, field in the shared layout | 0.47 s | 0.60 s | 52 s |
| Baseline, unused generic argument | 0.34 s | 0.51 s | 50 s |
| Baseline, function body | 0.02 s | 0.59 s | 50 s |
