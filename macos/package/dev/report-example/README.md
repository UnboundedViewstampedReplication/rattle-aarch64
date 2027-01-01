# One program, two independent answers

Use a kit that lists `rattle-mac report` in its help. Release 0.4.2 predates
this command. Run it in this directory on a trusted project.

```sh
rattle-mac report app.crates
rattle-mac report --json app.crates
```

[answer()](main.rt) promises 42 and returns 42. The test expects 42.
Change one number at a time, starting from the original each time.

| Change | Checked build | Runtime tests | Exit |
| --- | --- | --- | --- |
| None | Pass | Pass | 0 |
| Promise 43 | Fail | Pass | 1 |
| Expect 43 in the test | Pass | Fail | 1 |

The first phase runs a temporary `--prove` build and checks for a program
MIR verdict. No theorem covers the Mac executable. The second runs
`rattle-mac test` even if the build failed. It builds its own unproved
test program. Only use sources you trust and leave them unchanged until
both phases finish.

Pass a single `.rt` file or an executable `.crates` project. For a project
the default is to test the last crate. Add `--workspace` to test all crates
with a test runner that supports this option. An empty or entirely ignored
suite cannot pass. Diagnostics from both phases go to stderr. With
`--json`, stdout carries `ok` and the per-phase statuses and exit codes.
Usage errors return 2.

Run `python3 -IB ../check_report.py KIT` to try the three cases on
temporary copies. Use the directory containing `bin/rattle-mac` as KIT.
