# Sensitivity of the linked-code checks

Two scripts compare a linked Mac program with the Linux file that it was made
of. This folder flips one bit at a time in private copies, asks both, and runs
the altered program in an emulator to see whether the bit matters.

- [validate.py](../../macos/validate.py) compares the functions that you name.
  Here it gets every function that it can compare.
- [holds.py](../wc/relax/holds.py) compares the whole image, including each
  system call's stub. Its rule is the one of
  [Holds.antt](../wc/relax/Holds.antt).

## Results

Neither check passed a single flipped bit where it says it looks. All misses
lie in parts that a check leaves out, or come from what it believes about the
Linux file. No miss is unexplained.

Bits flipped in the Mac program, all four programs together. "Changes the
program" counts the flips that a run showed to matter:

| Part of the Mac program | Bytes | Flipped | Changes the program | Equivalent | Unknown | validate.py refused | holds.py refused |
|---|---|---|---|---|---|---|---|
| Functions that validate.py can compare | 498,192 | 16,000 | 994 | 293 | 14,713 | 16,000 | 16,000 |
| Functions with a system call | 9,968 | 1,000 | 221 | 22 | 757 | 0 | 1,000 |
| Functions that share a name | 47,020 | 500 | 45 | 10 | 445 | 0 | 500 |
| Tables between functions | 27,332 | 1,000 | 85 | 0 | 915 | 0 | 1,000 |
| System call stubs | 3,840 | 1,000 | 360 | 3 | 637 | 0 | 793 |
| Read-only data | 262,144 | 1,000 | 1 | 0 | 999 | 0 | 1,000 |
| Variables | 16,384 | 1,000 | 5 | 0 | 995 | 0 | 1,000 |
| Runtime gate (`gate.s`) | 2,160 | 1,000 | 304 | 9 | 687 | 0 | 0 |
| Runtime C code (`shim.c`) | 59,312 | 1,000 | 0 | 0 | 1,000 | 0 | 0 |
| Headers, imports, signature, padding | 327,776 | 1,000 | 0 | 0 | 1,000 | 6 | 157 |

Both checks compare bytes, so they also refuse the 293 equivalent changes in
the first row. That is what they are for, but a refusal alone doesn't show that
a program is wrong.

Bits flipped in the Linux file, with the Mac program left alone:

| Part of the Linux file | Flipped | validate.py refused | passed | passed, comparing less | holds.py refused | passed | passed, comparing less |
|---|---|---|---|---|---|---|---|
| The compared functions | 1,000 | 1,000 | 0 | 0 | 1,000 | 0 | 0 |
| Their symbols | 1,000 | 811 | 111 | 78 | 188 | 812 | 0 |
| Its headers, every bit | 47,360 | 3,037 | 44,323 | 0 | 15,554 | 31,779 | 27 |

What validate.py can compare, by where the functions come from:

| Program | Functions | Can compare | Application, bytes | Library, bytes | Runtime, bytes |
|---|---|---|---|---|---|
| `cat`, Quick | 141 | 132 | 456 | 0 | 37,688 |
| `cat`, O3 | 140 | 131 | 824 | 0 | 37,488 |
| `app`, Quick | 409 | 349 | 91,252 | 158,112 | 37,916 |
| `app`, O3 | 325 | 291 | 56,936 | 96,992 | 37,516 |

The Mac's own signature check is the net under both. `codesign --verify
--strict` refused all 400 copies with a bit flipped anywhere in the file, and
196 of 200 with one inside the signature. Of the other four bits, three are in
the name that the signature gives the program and one is in a format mark
([signatures.json](signatures.json)). It shows that a file changed after
signing, not that it was right before.

## What the misses are

[misses.tsv](misses.tsv) lists all 1,126, each with the file, the byte, the bit,
the instruction before and after, and the case that shows it. Any line can be
[repeated](#run-it). One of each kind:

| Kind | Passed by | Misses | Line | Example |
|---|---|---|---|---|
| Runtime gate | both | 304 | 107 | the gate saves `x3` in place of `x2`, and `cat` prints nothing |
| Stub, one of its three references to the runtime | both | 79 | 49 | the last branch lands 64 bytes early, before the gate |
| Stub, any other word | validate.py | 281 | 41 | `and x16` becomes `and x0` |
| Function with a system call | validate.py | 221 | 2 | `_start` passes on a wrong stack address |
| Function that shares its name | validate.py | 45 | 517 | a branch skips one instruction |
| Table between functions | validate.py | 85 | 527 | a run reads an address that isn't there |
| Variables or read-only data | validate.py | 6 | 682 | `app` prints nothing |
| Linux file, a symbol | validate.py | 78 | 175 | `cat::write_all` is compared only in part |
| Linux file, a section header | holds.py | 27 | 194 | the code is compared only in part |

- **validate.py** needs one function per name and none with a system call, so
  it can't be asked about the runtime's nine system call wrappers or, in
  `app`, 51 functions at Quick and 25 at O3 that share a name. It also
  takes each function's place and size from the Linux file's symbols.
- **holds.py** compares seven of a stub's ten words, and of the three that lead
  to the runtime only the kind of instruction: words 2 and 3 (from 0), which
  find the thread's memory, and word 9, the branch to the gate. `gate.s` and
  `shim.c` aren't in the Linux file, so it has nothing to compare them with. It
  takes the extent of the code from the Linux file's section headers.

## How a change is judged

1. **Programs.** `cat` and the two crates of `macos/hosted/modes-example`, each
   compiled at Quick and O3 by main's `rattle-host` of 2026-12-27 and linked
   with Apple's linker on macOS 27.3. The folder [pairs](pairs) has the files.
2. **Changes.** 4,000 random bits in the functions that validate.py can
   compare and 250 in each other part, for each program, with seed 2718. In
   the headers of the Linux file, every bit.
3. **Equivalent.** The old and the new instruction leave the same registers
   and memory from 200 random states and about 100 chosen ones
   ([twins.py](twins.py)). This is a test, not a proof. Most of them are
   `lsr #0` or `asr #0` in place of `lsl #0`, or `mov w16, #8` for
   `mov x16, #8`. As a cross-check, 682 such changes in words that the runs
   use changed none of the runs.
4. **Different.** In one of six cases for `cat` or nine for `app`, the altered
   program ends otherwise, prints something else or makes other system calls.
   [machine.py](machine.py) runs the program's own code, stubs and gate in
   Unicorn and answers the system calls itself, so no altered program ever
   runs on a real system. Unaltered, all four print there what they print on
   the Mac.
5. **Unknown.** Everything else, mostly because no case reaches the bit.

[results.json](results.json) has the counts for each program and part, why a
change stayed unknown, and what each case does unaltered.

## Run it

Anywhere with Python 3, `unicorn` 2.1.4 and `capstone` 5.0.9:

```sh
python3 -B arm64-evidence/sensitivity/flips.py OUT
python3 -B arm64-evidence/sensitivity/flips.py --replay 2
```

The first takes nine minutes on four cores. It fails if a check passes a
changed byte that it says it covers. The second repeats one line of
[misses.tsv](misses.tsv). On an Apple Silicon Mac,
[pairs.py](pairs.py) builds the four pairs again and
[signatures.py](signatures.py) asks `codesign`.

## What it does not show

- It is a sample of single bits. It says nothing about changes that touch
  several places, such as a function and its symbol together.
- Apple's linker made all four Mac programs. The files that `rattle-native`
  writes, which have a launcher and can have their stubs elsewhere, are not
  measured.
- Both checks trust the Linux file. Whether that file is right is another
  question.
- The runtime's C code and the program's headers are not run here, so a change
  there stays unknown. `codesign` notices it.
- A change without a visible effect in these cases can have one in others.
