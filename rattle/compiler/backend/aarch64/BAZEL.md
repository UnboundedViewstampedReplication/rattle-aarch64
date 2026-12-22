# Bazel and the twins

**Only a `theorem_test` counts as checked.** A `bazel build` of a proved crate with `proves_on_build = False` runs
none of its proof steps, not even its own contracts, so its success says nothing about them.

**No `select` in a BUILD file that bootstrap reads.** `bootstrap/steps.sh` reads the file's text and takes every
line that starts with a label for a crate. Put the `select` in `logic.bzl`, as `proofs_for_machine` does.

`overlay` makes `bootstrap/steps.sh` use an AArch64 crate in place of an x86-64 one. This is the same swap for Bazel. On an AArch64 machine, the target `//compiler/backend/machine:machine_constants` has the providers of its twin `//compiler/backend/aarch64/machine:machine_constants`, and so has everything that names the x86-64 label. On x86-64 nothing changes: the same actions, outputs and proofs.

## Use

Nothing is needed. `bazel build //compiler/backend/link` on AArch64 compiles `link` against the twins, and skips the proofs that the twins can't give.

| To | Pass |
|---|---|
| use no twin, as on x86-64 | `--define=a64_twins=none` |
| not use the twin `NAME` | `--define=a64_NAME=off` |
| use a twin that is off by default | `--define=a64_NAME=on` |

`NAME` is a key of `TWINS` in `twins.bzl`: `baseline`, `quick`, `runtime`, `tables`, `adapters`, `hosted`, `machine`, `listings`, and the four `o3_` crates. The `o3_` ones are off by default, as their lines in `overlay` are commented. A flag is part of the build's configuration, so a build with another set of twins builds its own copy of every crate above them.

`--define=a64_logic=on` and the default build write the same `bazel-out`: a run that is to stand as evidence, with a
shared `--disk_cache` set, passes `--disk_cache=` to ignore it.

## How it works

`rattle_library` has a parameter `twin`, which a crate's BUILD file sets to `twin("NAME")` from `twins.bzl`:

```
rattle_library(
    name = "machine_constants",
    twin = twin("machine"),
    ...
)
```

The rule gets an attribute `twin`, a `select()` on the setting `//compiler/backend/aarch64:use_NAME`. The setting holds on an AArch64 platform, unless a flag turns it off. Then the attribute is the twin's label, and the target builds nothing of its own: `_library_impl` in `bazel/rules.bzl` returns the twin's `CrateInfo`, `ForeignInfo`, `OutputGroupInfo`, `DefaultInfo` and, if it has one, `ProofInfo`. `NAME.tests` stands for the twin's `NAME.tests` the same way. Otherwise the attribute is empty, and the rule runs as before.

So the x86-64 label keeps its name, its package and its crate name, which Bazel takes from the label (`crate_name` in `bazel/proofs.bzl`, and every `declare_file` in `bazel/rules.bzl`). A crate above it names that label, and gets the twin's interface and objects.

- **A twin is a crate of its own**, in its own package, with its own BUILD file and the crate name of its x86-64 crate. Its deps may name x86-64 labels, which are swapped in turn: `aarch64/hosted` names `//compiler/backend/runtime`, and gets the runtime's twin. A twin must not name its own x86-64 label, which would be a cycle.
- **`UnprovedInfo`.** A proved crate may not depend on an unproved one, so a twin that isn't proved would fail the analysis of every proved crate above it. The twin's stand-in carries `UnprovedInfo` instead of `ProofInfo`. A proved crate that has a dependency with it skips its proof (no Contracts, Theorem or Typing), compiles, and passes the mark on. A proved program with the mark links as one that isn't proved, and gets no verdict. Where nothing is marked, the old check stays, so x86-64 builds fail on an unproved dependency as they did. A twin that has specs and proofs is proved like any crate, and so is everything above it.
- **`overlay` and `twins.bzl`** list the same twins, and `//compiler/backend/aarch64:twins_test` fails if they differ. A line of `overlay` that starts with `#` is a twin with `default = False`. A twin with `overlay = False` is for proofs only, and is not in `overlay`.

## Why this and not the other ways

| Way | Why not |
|---|---|
| `select()` on the attributes `root`, `srcs`, `deps`, `proved` | It loads (`proved = select(...)` passes the macros, whose `if` on it takes a `select` as true), but each x86-64 BUILD file then has to copy the twin's flags and dependencies, which drift from the twin's own BUILD file. Each twin's `src/lib.rt` needs `exports_files`, since Bazel refuses another package's source file (`Visibility error: target '//compiler/backend/aarch64/machine:src/lib.rt' is not visible`). The twin's own targets, `.tests` and proofs are then built twice, once under each label. |
| `alias(actual = select(...))` or `label_flag` | The x86-64 target would have to move to another name, since the alias takes its label. A rule names its outputs and its crate after its label, so that changes the crate name, every output path and every action. |
| One attribute `twin` that forwards providers | Chosen. One definition of a twin, in its own package. The attribute is empty on x86-64, so no action changes. |

## What was checked

On the tree as it was before this change, with this change added (a separate Bazel workspace):

- **x86-64 is the same.** `bazel aquery` of the Rattle steps of the closures of `runtime`, `tables`, `table_listings`, `adapters`, `hosted`, `link` and `x64_backend` has 745 actions. With `--define=a64_twins=none` it has the same 745, equal in every field (command line, inputs, outputs, environment, action key), but for the hash of the configuration, which any `--define` changes. The order of the actions differs from one query to the next. (The check ran on AArch64, which had no x86-64 target platform with a C toolchain. `--define=a64_twins=none` selects the branch that an x86-64 platform selects, which is the default of each `select`.)
- **The twins are used.** By default `link`'s Object steps read `aarch64/machine/machine_constants.rti`, and `--define=a64_machine=off` and `--define=a64_twins=none` give the x86-64 one. `link` has no Contracts, Theorem or Typing step with the twins, and has them without.
- **A twin builds through its x86-64 label.** `bazel build //compiler/backend/machine:machine_constants` makes `bazel-bin/compiler/backend/aarch64/machine/machine_constants.rti` and `.rtc`: 34 actions, ok.
- **The whole compiler analyses.** `bazel aquery` of the Object steps of the closure of `//compiler/cli/rattle` (1,681 of them) succeeds with the twins on.
- **The list test fails when it should.** `twins_test` passes, and fails when `overlay` has a line that `twins.bzl` lacks.

## Variant packages

A twin that is mostly its x86-64 crate's files (the proof crates, `link` and `object`, when only their A64 values differ) can be a package of links: `src`, `specs` and `proofs` are relative links to the x86-64 folders, or to their files, with real files where the text differs. It is a twin like any other. The swap needs no other mechanism, and a package of links needs no other swap, since a consumer reaches a twin only through the x86-64 label's `twin` attribute.

What works (a scratch package in the workspace; nothing in the repository):

- `glob(["src/**"])` finds a link to a file, and a link to a folder with the files below it.
- A twin of `machine_constants` whose `src` is a link to a folder, and one whose `src/lib.rt` is a link to a file, both build: 9 actions, ok, in the sandbox.
- A link to `compiler/limits/{src,specs,proofs}` gives the Contracts step the same module names as `//compiler/limits:limits`: `Agrees.antt=...`, since a name is the file's path in its package, and the package's is the same.

Not tested: a proof that runs through links, and a twin of proved crates that all have links.

What a package of links needs:

- The same crate name as the x86-64 crate, in its BUILD file, and `twin = twin("NAME")` on the x86-64 crate.
- A script that makes it, and a test that fails when an x86-64 file has neither a link nor a real file beside it. A glob doesn't see a file that the x86-64 folder gains later.
- `overlay = False` in its `TWINS` entry if bootstrap.sh builds from the x86-64 source, as it does when only the proofs differ. `twins_test` then leaves it out.
- The proved twin's deps, which are proved x86-64 labels or twins of them.

## A twin that changes what a shared crate means

The virtual `assembler` crate that stands for `x86/assembler` in a proof build is one. Every crate that names `x86/assembler` would get it if the twin were on, and the quick and optimizing generators import the whole x86-64 `Instruction` set. So it is off in a default build (`default = False`, `overlay = False`), and it has no switch of its own (`setting = "a64_logic"`): the AArch64 proof view uses it. Crates that need the x86-64 one are not in that view.

## Adding a twin

1. Write the twin's crate in its own package, with the x86-64 crate's name.
2. Add it to `TWINS` in `twins.bzl`, and to `overlay` with the same default, unless it is only for proofs (`overlay = False`).
3. Put `twin = twin("NAME")` in the x86-64 crate's `rattle_library` (or `printed_crate`), and `load("//compiler/backend/aarch64:twins.bzl", "twin")`.
4. `bazel test //compiler/backend/aarch64:twins_test`.

## Proofs over the A64 chip

**The AArch64 proof view is one define, `--define=a64_logic=on`.** A verdict about AArch64 is a `theorem_test` run
with it, as `bazel test --define=a64_logic=on //compiler/backend/abi/tables:tables_test`. It is off by default, and it

- puts the logic's 48-bit libraries in (`logic.bzl`);
- makes `x86/assembler` stand for the virtual crate (`twins.bzl`);
- gives `object`, `abi/tables/linking` and `abi/tables/recipes` their AArch64 specs and proofs (`proofs_for_machine`).

An x86-64 crate whose proofs rest on 47 bits and that has its own AArch64 target is not part of the view:
`codegen/baseline/refinement:x64_refinement` is `proofs/x64_refinement` there.

The proof libraries in `model/` and `theory/` are antt projects, which plain antt checks. A crate's proof can't import
them: it sees its logic, which is checked before any crate, and the specs of the crates below it. They import the
assembler's specs, which import `base` and `object`, so they can't be in a logic. So each is also a crate with no
code, in `proofs/NAME`, as `x86/assembler/theory` is a crate over `assembler`.

`specs.bzl` has the rule, `crate_antt`. It writes a crate's specs/ and lemmas/ from other packages' files: a
library's src/ becomes specs/, and `rename` turns `A64Small.Core64` into `Rattle.a64_small.specs.Core64`, so the
library keeps one text. Given several `layers`, a later one's file stands in place of an earlier one's of the same
path, which puts a twin's copies over x86-64's files (`proofs/x64_refinement`). The package of a `crate_antt`
target has no .antt file of its own at those paths.

The crates depend on `assembler:a64_assembler`, which is the assembler crate, under the name that the specs use.
`a64_model`, `a64_small` and `a64_native` have a `_test` that checks them. `virtual:assembler` is a proved crate
that reads its specs from `proofs/virtual_specs`; `proofs/virtual_theory` and `proofs/x64_refinement` are the crates
above it, checked once it passes. `proofs/tables_specs` has the tables twin's specs and proofs; the twin is not proved
yet. Not there yet: the generator.

## What it doesn't do

- It swaps whole crates. A crate that is nearly the same on both machines needs a twin that holds its own copy of the files.
- It is not a `--target` choice. The build follows the machine that runs it, as `bootstrap.sh` does.
- `NAME.dev` and `NAME_files` of an x86-64 crate stay the x86-64 crate's, since they are for editing and packaging it.
- `theorem_test` on a crate that stands for an unproved twin fails its analysis, since it needs `ProofInfo`. All of them are `manual`.

## The top statements (`refinement/x86`, `refinement/linux`)

`model/a64-linux/a64_linux.bzl` is a repository rule, `@a64_linux_model`. From x86-64's files, this
folder's and the patches it makes what the `generate.py` scripts make: the model of an AArch64 Linux
process (`chip`, `user`), the libraries over it (`words`, `process`), `x86_processor` and `linux`. `kept.txt` lists the modules taken from x86-64's model;
`generate.py` stops if it differs from what it computes. A patch is applied to the file at its own path.

`model/a64` imports the assembler crate's types, which a logic can't see, so these are crates with
specs only, under `proofs/`: `a64_linux_chip`, `a64_linux_user`, `a64_x86_words`, `a64_x86_process`,
`a64_x86_processor` (crate `x86_processor`) and
`a64_linux_claim` (crate `linux`, which takes the calls' numbers from `aarch64/runtime`). Test them with `--define=a64_logic=on`.
