# Inspect observed code

The native probe maps a recorded instruction to a C source line using Apple
debug information. For Rattle guest code, supply a function association and
two builds with matching machine bytes. These routes give different evidence.

## Native probes on Apple Silicon

Use Python 3.9 or later and Xcode command line tools. Work in a new directory.
Starting from the checkout root, run these commands.

```sh
tool="$PWD/macos/trace/rat_trace.py"
sample="$PWD/macos/trace/score.c"
work=$(mktemp -d)
cd "$work"
python3 "$tool" build "$sample" first
python3 "$tool" record first first.json 7
python3 "$tool" element first first.json award
python3 "$tool" page first first.json browse.html
```

Open `browse.html` locally. Click **award** to reveal the observed source
line, context and build hash. These links come from `RAT_ELEMENT` markers
executed by the sample. The page has no script, server or browser extension.
It is a view of one recorded run. It cannot inspect an unrelated web page.
The HTML includes source text and traces contain the sampled integer values.
Keep them private.

The record command prints a runtime PC and a slide. Use those exact values.

```sh
python3 "$tool" pc first "$PC" --slide "$SLIDE"
```

The header records the address of the arm64 call instruction and the slide
of the main image. The lookup subtracts the slide, checks the function's
half-open address range, and matches its start and name against `nm`.
`dwarfdump` supplies the source location. The map binds the executable,
debug image and source by SHA-256, with a matching arm64 UUID. Keep the
original source at its recorded path. Use a single C translation unit and
thread. Marks must have unique element IDs. Standard error belongs to the
probe. The executable runs with your permissions. Use only trusted inputs.

## First observed difference

```sh
sed 's/3 \* level/4 * level/' "$sample" > other.c
python3 "$tool" build other.c second
python3 "$tool" record second second.json 7
python3 "$tool" diff first.json second.json
```

In this example, the third observation differs. The `bonus` function emits
21 in the first run and 28 in the second. The comparison checks the same
argument list, record order, mark kind, function, label and sampled value.
It ignores relocated addresses. A missing tail is reported at its first
missing event. Checksums and counts catch accidental truncation. The first
observed difference need not be the cause. Unmarked code, process environment
and external state are outside this comparison.

## Rattle guest functions

Use an unstripped Linux ARM64 PIE and the corresponding Mac executable.
The Linux link and Mac link must use the same object inputs and order.
List available symbols with `python3 macos/validate.py` as described by its
help. Supply the exact symbol spelling and an unambiguous source function.

```sh
python3 "$tool" bind "$SOURCE_RT" "$ELF" "$MACHO" guest \
  --symbol "$SYMBOL" --function "$FUNCTION"
python3 "$tool" pc guest "$PC" --slide "$SLIDE"
```

For this route, the tool uses the actual `__RRO` segment address from
[the Mach-O reader](../macho.py). It subtracts the runtime slide and that
anchor, then checks the Linux function's address and size. The
[byte checker](../validate.py) must accept the entire selected function,
so a rewritten system call, a duplicate, a missing name or a changed
instruction prevents the association. The stored map includes all three
file hashes.

The caller supplies the source association. The compiler's Mac assembly
has no statement-level debug mapping. Matching bytes confirm only the
selected function's machine code across the two images. The reported source
span is textual and cannot establish how that code was produced.

## Review two edits

```sh
python3 "$tool" edits original.rt left.rt right.rt
```

Supply three versions of one file in base, left, right order. Overlaps use
zero-based half-open line intervals in the base. An insertion has equal start
and end. Touching an insertion boundary counts as a possible conflict.
Identical edits are identified separately. Function spans use one-based
inclusive lines.

For named functions at the file root the checker compares the declaration,
outer attributes and contract clauses up to the body. Whitespace or comment
changes inside that text count too. Removed and added names are included.
The scanner skips nested items, methods, declarations without bodies and
contents of comments, strings and raw strings. It refuses duplicate root
functions. It does not expand macros, evaluate conditional compilation or
prove contract equivalence. For an AnTT file every textual edit is flagged
for review.

## Tests

Run `python3 -B macos/trace/test_trace.py -v`. The native tests compile and
run the C probe and check the offline page's links and locations. The guest
test uses the paired handwritten assembly fixture in
[test_validate.py](../test_validate.py) and needs LLVM LLD. It exercises
the machine-code mapping with an explicit illustrative source association.
It makes no claim that a Rattle compiler generated the fixture.
