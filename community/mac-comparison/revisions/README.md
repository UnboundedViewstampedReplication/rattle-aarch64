# What changed between Mac releases?

Keep dated copies of the observations in a private folder. The script reads
files, never invokes either compiler and never posts or edits a task.

For each release pair, copy [pins.json](../pins.json) and update the
observation date, host, SDK, versions, source revisions, formula URLs and
formula SHA256 digests. Verify those inputs independently. Use a fresh
directory for each port. Save successful help output under the command name,
for example `rattle-mac.txt` and `rattle-mac test.txt`. Use the same command
names across dates. Write just `[absent]` for a confirmed removal. A missing
observation of a previously measured command stops the comparison.

Optionally put a `features.json` in each folder with reviewed observations
from release notes or trials, for example
`{"project.default":"MIR checked"}`. Keep unchanged observations between
dates. Removing an entry means the capability was withdrawn. The tool
notices exact long options and lists such as `{build,test}`. Short flags,
subcommand prose and defaults require review. Changed help files are listed
even when only their wording changed. A missing help mention cannot establish
that an option fails. Keep the trial records with each snapshot.

From this directory, set `d` to a new observation folder with `ours` and
`mpe` subdirectories and `prior` to the earlier snapshot path.

```sh
python3 -B changes.py capture "$d/pins.json" "$d/ours" "$d/mpe" "$d/snapshot.json"
python3 -B changes.py diff "$prior" "$d/snapshot.json" "$d/links.json" \
    "$d/accepted.json" "$d/review.json"
python3 -B test_changes.py
```

A local `links.json` maps observations to relevant row IDs, for example
`{"rattle-mac --doctor":["setup"],"feature project.default":["build"]}`.
The accepted file is a JSON list of completed IDs, e.g. `["setup"]`.
The report separates affected completed IDs in `reopen` from work already
open. `add` contains proposed rows for newly differing, unmapped peer
observations. Verify those with a common input before changing a plan.
A different version number alone reopens nothing. All four input digests
are recorded in the report. Outputs cannot replace an existing file.
