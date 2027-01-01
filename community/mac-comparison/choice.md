# Which kit did you use for the next build?

This [trial](cohort.md) is optional. Use one Apple Silicon Mac with macOS 26
or newer, the same SDK throughout and Python 3.11 or newer. Check that
`OUR` and `MPE` point to the absolute paths of the trusted drivers for
[ARM64 0.4.2 and MPE 2026.12.30](pins.json). The script checks the inputs.
It cannot verify your installed versions.

From this directory, run the command once with your assigned first kit.
Use `--first arm64` instead if ARM64 goes first.

```sh
python3 -B choice.py --first mpe --arm64 "$OUR" --mpe "$MPE"
```

Each kit builds the same two crates with its default options, first with
five and then with six. Expect 10 and 12, each with exit code zero.
The edit happens in a temporary copy. A failure stays in the summary.
Proof labels cover MIR only. The script sends nothing.

For your next real build use whichever kit you want, or neither. If you
want to share a result, copy only the four result lines and their kit
headings in order. Add the versions you used, any help for each kit, and
your actual next choice (`arm64`, `mpe`, `neither` or `tie`). If you have
not decided, leave it unanswered. Keep names, paths, logs and code private.
