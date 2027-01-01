# A program as a Mac app

`pack.py` builds a program with an installed kit and wraps it in an app bundle for ARM64, with the
identifier, version and icon that you give and an ad hoc signature.

```sh
python3 -B macos/app/pack.py program.rt --kit PREFIX --id com.example.program --version 1.0 \
    --icon icon.png -o Program.app
```

A console program keeps its input and output. Run `Program.app/Contents/MacOS/Program` from a terminal,
or have macOS start the app with them in files:

```sh
open -g -n --stdin in.txt --stdout out.txt --stderr err.txt Program.app
```

## Check it

```sh
python3 -B macos/app/check.py --kit PREFIX
```

It packs [lines.rt](lines.rt), runs the app in both ways from a folder outside the checkout and compares
what it writes. It then changes one byte of the program, the icon and the version in copies, and macOS's
`codesign` has to refuse each. This is a test on one program, not a proof.

## Limits

- Opened from the Finder, a console program has no window: its output isn't shown. A program that serves a
  web page has to be opened in a browser by hand.
- `open` doesn't give the program's exit status, and may say that it can't wait for a program that ends at
  once.
- The signature is ad hoc. It names no developer and the app isn't notarised, so another Mac that downloads
  it asks before running it or refuses.
- The kit's compiler doesn't check proofs. Files that the program reads aren't put into the bundle.
