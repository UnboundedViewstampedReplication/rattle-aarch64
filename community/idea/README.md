# Run the current Rattle file on Apple Silicon

Use Eugene Petrenko’s [Rattle and AnTT](https://github.com/jonnyzzz/ij-rattle)
plugin for editing. A separate [IntelliJ IDEA external tool](https://www.jetbrains.com/help/idea/configuring-third-party-tools.html)
can call the local [Homebrew compiler](../../macos/package/dev/README.md).
The action works independently of the plugin’s gutter buttons and needs
no [download support in the plugin](https://github.com/jonnyzzz/ij-rattle/issues/26).

## Try the command first

With `rattle-arm64` 0.4.1 installed, run this from the repository root.

```sh
tool="$PWD/community/idea/run.sh"
compiler="$(brew --prefix rattle-arm64)/bin/rattle-mac"
sample="$(mktemp -d)/hello.rt"
cp macos/hello.rt "$sample"
printf '%s\n' "$tool" "$compiler" "$sample"
"$tool" "$compiler" "$sample"
```

The copy keeps the example separate from the unrelated proof files in
`macos/proofs`. Look for `Program MIR checked` and `Hello from ARM64`. The check covers
the program’s intermediate representation. The Mac executable and runtime
remain unproved. Run only trusted programs.

## Add the action

In Settings, open Tools > External Tools and add a local tool.
Use the first two paths printed above. Replace the example compiler path if yours differs.

| Field | Value |
| --- | --- |
| Name | Run Rattle on Mac |
| Program | The first path, ending in `community/idea/run.sh` |
| Arguments | `"/opt/homebrew/opt/rattle-arm64/bin/rattle-mac" "$FilePath$"` |
| Working directory | `$FileDir$` |

Open the copy of `hello.rt` at the third path, save any edits and choose
Tools > External Tools > Run Rattle on Mac. The [macros](https://www.jetbrains.com/help/idea/built-in-macros.html)
supply the current file and its directory. Choose a standalone `.rt` program
with a main function. The [script](run.sh) builds in a temporary directory
and removes it on exit.

We tested the command from a shell. The IDE steps follow the JetBrains
documentation and still need a run in IDEA.
