# AnTT's unit tests on two file systems

On a Mac the check runs `cargo test --workspace --lib` of `antt/` twice, from a case-sensitive
scratch volume of at most 2 GB and from the disk's own APFS, which ignores case. On AArch64 Linux it
runs them once. It needs Cargo's dependencies, about 1 GB of disk and several GB of memory.

```sh
python3 -B linux-arm64/checker-tests/check.py                    # all of them
python3 -B linux-arm64/checker-tests/check.py tests::the_walk::  # the tests whose names hold this
```

Measured on macOS 27.3 (M2 Max), on a heavily loaded machine: 25 test programs, 7099 passed and 24
failed on the case-sensitive volume, 7095 and 28 on the default file system.

- **Only on the default file system:** `the_walk::..a_child_spelled_like_the_library_covers_it..`
  and `..a_path_goes_down_behind_each_of_several_rows`, which name two files alike but for case
  (`D/K/lib.antt` is also `D/K/Lib.antt`, and `r.antt` is `R.antt`). The tests are left as they are.
- **Timing tests** (`..linear..`, `shapes::..`, `chains::section`) failed here and there, as they
  ask for a calm machine.
- **On both, because this is not Linux:**
  - `antt-proved-store` (11 of 12) maps memory with Linux's `mmap` flags. It runs on Linux alone.
  - Cache tests that miss `Prim.Derive`: the cache is keyed by the executable's ELF build id, read
    from `/proc/self/exe`. Without it each process has its own key.
  - `Illegal byte sequence`: a test writes a file name that isn't UTF-8, which APFS refuses.

On ARM64 Linux, kernel 7.0.0-1020-azure with 4,096-byte pages, on a GitHub machine: 24 test
programs, 7127 passed, 0 failed, 44 ignored
([run 52355245999](https://github.com/parasxos/rattle-arm64/actions/runs/52355245999), commit 2c7528691).

Limits: unit tests only, not the workspace's test programs.
