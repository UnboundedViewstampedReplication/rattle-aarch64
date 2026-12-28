# The compiler's unit groups on a Mac and on ARM64 Linux

The groups are the 75 `rattle_test` targets of `//compiler/...` and `//tools/...`. Both hosts run one list: the
Mac replays the compile steps that Bazel reports for each group's harnesses, so the crates, their files and their
words are Linux's, under the arm64 view. `results.tsv` has each group and its totals on both hosts.

| host | groups run | cases passed | failed | not run |
| --- | --- | --- | --- | --- |
| ARM64 Linux | 75 | 1051 | 0 | none |
| macOS 27.3, M2 Max | 73 | 1034 | 0 | 2 groups, 17 cases |

The two hosts pass the same cases by name in the 73 groups.

- The first run had two failures on both hosts, in `flat_branches_run`: `bytes_in_a_row_are_loaded_at_once` and
  `so_are_those_behind_an_object_that_holds_no_address_of_the_frame`. The test was out of date: Quick writes a byte
  load as LDARB, and the test looked for the other byte loads only. The values were right. With the test repaired,
  that group ran again on both hosts and passed its 18 cases. The other totals are from the first run.
- Not run on the Mac: `antt_tests_run` (7 cases) and `drafts_tests_run` (10). Their harnesses link Rust code
  through `//compiler/antt-facade`, and nothing here joins foreign code to a Mac image.
- Control: with `assert_ne!` turned into `assert_eq!` in `an_id_depends_on_where_names_end`, both hosts report
  `base_tests_run` as 6 passed and 1 failed, and name that case.

These are unit tests, not proofs.

## The commands

In `rattle/`, on ARM64 Linux, with `VIEW` for
`--define=a64_logic=on --define=a64_assembler=on --define=a64_quick=on`:

```sh
groups=$(bazel query 'attr(name, "_run$", tests(//compiler/... + //tools/...))')
bazel test $VIEW --test_output=all --keep_going $groups > units.log 2>&1
bazel aquery $VIEW --output=jsonproto "deps($(echo $groups | tr ' ' +))" > actions.json
bazel build $VIEW --remote_download_toplevel //compiler/backend/aarch64/tables/listings:table_listings_source
python3 ../arm64-evidence/unit-groups/groups.py sources actions.json
```

The last line names the generated files that the Mac needs (one, plus a note for each group with foreign code).
Copy them from `$(bazel info execution_root)` to the same paths below a folder `generated`, and take
`actions.json` and `units.log` to the Mac. There, with a compiler kit `KIT` of the same checkout:

```sh
python3 arm64-evidence/unit-groups/groups.py mac actions.json generated KIT out
python3 arm64-evidence/unit-groups/groups.py linux units.log linux.json
python3 arm64-evidence/unit-groups/groups.py table out/record.json linux.json
```
