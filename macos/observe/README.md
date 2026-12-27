# Checks of built Mac programs

Each check builds what it needs with the installed Mac compiler, looks at the result or runs it,
and then shows that it refuses a planted fault. They are tests on one machine, not proofs.

```sh
python3 -B macos/observe/run.py CHECK --kit "$(brew --prefix rattle-arm64)/libexec"
```

`--kit` defaults to `RATTLE_KIT`, then to the `rattle-mac` on `PATH`. The checks need Python 3 and
the Xcode command line tools. They print the macOS build that they ran on. The results below are
from macOS 27.3 (26C62) on an M2 Max with kit 0.3.2.

## symbols

A program reaches Darwin's services by name, through the runtime's calls into `libSystem`. This
check reads the imported names of a built program, resolves each on the Mac as the loader would,
and fails on a missing name or on two names with one address. It found 136 names, all present and
all at distinct addresses. It refuses `_memmove` added to the list, which has the address of
`_memcpy`, and a name that nothing exports.

Limits: the names are those of the built file, since no model in this repository names symbols.
`dyld_stub_binder` belongs to the loader and is not resolved. Addresses hold for one run of one
build of macOS.
