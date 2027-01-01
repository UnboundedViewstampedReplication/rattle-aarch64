# Generate AArch64 hardware test inputs

[inputs.rt](inputs.rt) writes the seven tab separated fields that Open Rattle's
hardware recorder reads. Each row describes one instruction, initial registers
and any memory it uses. The generator never executes those instructions.

The default run matched all 162,000 rows of the
[Open Rattle generator](https://github.com/openrattleorg/rattle/blob/3e4221258aa79774cf75fef1bacf8c07b4f97cb3/arm64-model/test/hardware/inputs.py)
byte for byte on an ARM64 Mac. That is 38,485,922 bytes, with 1,000 cases for
each of 162 forms. This port addresses the generator in
[openrattleorg/rattle#2551](https://github.com/openrattleorg/rattle/issues/2551).
[Our proposed change](https://github.com/openrattleorg/rattle/pull/8990) updates its callers there.

## Run on a Mac

From this directory with [rattle-mac](../../macos/package/dev/README.md)
installed, build once and generate one case per form.

```sh
out=$(mktemp -d)
rattle-mac inputs.rt --unproved -o "$out/inputs"
"$out/inputs" 1 > "$out/one.tsv"
bash check.sh "$out/inputs"
```

The optional argument is a signed 64 bit decimal count. Zero and negative
counts produce no rows. The executable needs no Python interpreter. The build
uses Rattle's Rust dialect with proofs disabled. There is no proof of the
generator or of any processor's behavior.

[check.sh](check.sh) compares SHA256 digests of stdout against the pinned
script's outputs for counts `-1`, `0`, `1`, `2`, `17`, the default and `2000`.
It runs offline with Bash and either `shasum` or `sha256sum`.

The proposed hardware comparison uses 2,000 cases per form. At that count the two generators matched byte for
byte across 324,000 rows (77,157,888 bytes). To repeat that comparison, pass
`2000` to both generators in the commands below.

## Repeat the byte comparison

We ran both programs with each of those arguments and compared their output
files with `cmp`. To repeat the default run, set `reference` to a reviewed
local copy of the linked Python file. Its SHA256 is
`130a5c4c0eaec7d2fcc7cca00d84ec27ff47995933cf58fc023c8b02e88b557c`.

```sh
python3 -IB "$reference" > "$out/python.tsv"
"$out/inputs" > "$out/rattle.tsv"
cmp "$out/python.tsv" "$out/rattle.tsv"
```

To check that the comparison catches a single changed bit, flip the low
bit of the instruction in row 2 in a copy. Run this after a successful
comparison. Expect `cmp` to exit 1 at byte 159, line 2 (`addImm-1`).

```sh
LC_ALL=C sed '2s/9120028d/9120028c/' "$out/rattle.tsv" > "$out/changed.tsv"
cmp "$out/python.tsv" "$out/changed.tsv"
```

## How the sequence stays reproducible

Each form and case number starts a new random stream. The port reproduces
Python's version 2 string seed using one SHA512 block and the MT19937
initialization by Matsumoto and Nishimura. Even a choice from a list of one
advances the stream. So does computing a default for a register that already
has a value. Floating point operands are assembled from integer bits, including
NaNs and signed zeros.

The instruction table, operand rules and output format come from Open Rattle
contributors under [Apache 2.0](../../LICENSE). This Rattle implementation
keeps those rules independent of the processor model.

## What happens four bytes before a page boundary?

The instruction `ADRP` uses the 4 KiB page containing the instruction,
even on a Mac with 16 KiB system pages. At offset `0xffc`, adding one
page gives an address just four bytes past the instruction.

To try the boundary cases behind [Open Rattle’s ADRP proposal](https://github.com/openrattleorg/rattle/pull/8963)
on Apple Silicon with the Xcode Command Line Tools, run from this directory:

```sh
python3 -IB adrp.py
```

[adrp.py](adrp.py) asks the Mac assembler to encode each instruction and
executes it in a temporary library. It checks the location of the instruction,
the word and the returned value. No computed address is dereferenced.
[The M2 Max recording](adrp.tsv) reports the returned address in bytes
relative to the instruction’s 4 KiB page. For a destination of XZR we
instead checked that X0 kept its input. X5 results are copied to X0.

The signed page counts include both extremes. The three offsets put the
instruction at the start, middle and last word of the page. These 21 cases
run independently of the generator above. We did not run the proposed model.
