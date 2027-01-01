# Random programs at three levels

[generate.py](generate.py) turns a seed into a plain Rust program: three cases for each of small
integer stores into arrays and structs, integer and float arithmetic, generics and traits, closures,
borrows, enums, collections, raw pointers, threads and futures. [corpus.py](corpus.py) builds each at
the baseline level, with `--quick` and at O3 with a Mac kit, runs them and compares with rustc.

    python3 corpus.py run --kit KIT

Seeds 1 to 12 are pinned in [seeds.tsv](seeds.tsv). The report counts, for each level, the cases
generated and the cases that level accepts, names what it refuses and fails on any difference. One
differing case for each topic and level is shrunk block by block and saved with both outputs in
`random-results`. `python3 test_corpus.py` checks the pins, the counts and the shrinking, without a
compiler.

Rattle asks a proof for some operators and checks none of them in an unproved build
([REFERENCE.md](../../rattle/docs/REFERENCE.md), "Operators need a proof"), so two levels may differ on
a program that breaks one, and both are right. The generated programs keep every such condition: all
conversions and float arithmetic sit in a fixed prelude that masks its input, and `check` in
`generate.py` refuses a program text with `as`, `+ - *`, negation, or a divisor, shift count or index
outside the allowed forms.

The control changes one instruction in each built program and expects a difference:

    python3 corpus.py plant --kit KIT

## The cases of rattle/tests/random

    python3 corpus.py run --kit KIT --upstream [--topics numbers,values] [--seeds 1-2]

[rattle/tests/random](../../rattle/tests/random/README.md) prints a hundred small cases for a topic.
[upstream.py](upstream.py) lays them out as crates and gives rustc the spelling of each `// twin:`
comment. Much of what it prints is meant to be refused: the line that an error names is blanked, or
its case dropped, until rustc and all three levels accept one and the same program. So a level never
runs another program than rustc, and the report of each topic and seed counts the cases generated and
accepted, and the lines blanked and cases dropped for each compiler with their reasons. Seeds 1 and 2
of each topic are pinned in [upstream.tsv](upstream.tsv). A case that prints or ends otherwise than
with rustc is saved alone. These cases may break a condition that no one checks, so read such a case
for that before calling it a fault of the compiler.

Seeds 1 and 2 of the 21 topics, 4,200 cases, with rustc 1.100.1 on an Apple Silicon Mac. The three
levels agreed with each other on every accepted case.

| Topic | Compared | Equal | Differ | Why they differ | Refused, mostly by |
|---|---|---|---|---|---|
| captures | 106 | 84 | 22 | rustc's version: clones and drop order | rustc: moved values, `FnOnce` |
| comparisons | 200 | 200 | 0 | | |
| constants | 171 | 171 | 0 | | Rattle: const parameters of other types |
| files | 200 | 100 | 100 | documented: error numbers | |
| foreign | 6 | 6 | 0 | | rustc: the foreign code isn't linked here |
| futures | 98 | 96 | 2 | documented: depth of the stack | rustc |
| inference | 183 | 183 | 0 | | rustc |
| library | 4 | 4 | 0 | | rustc: size of `Self` |
| lifetimes | 154 | 154 | 0 | | rustc |
| macros | 191 | 191 | 0 | | rustc: a name defined twice |
| named | 66 | 66 | 0 | | Rattle: "nothing named `T` is in scope" |
| names | 3 | 3 | 0 | | rustc: names defined twice |
| numbers | 154 | 154 | 0 | | rustc |
| objects | 1 | 1 | 0 | not comparable | rustc: types and sizes |
| opaque | 28 | 28 | 0 | | rustc: names not in scope |
| order | 173 | 168 | 5 | front end: drop order | rustc |
| patterns | 190 | 190 | 0 | | rustc |
| pointers | 200 | 200 | 0 | | |
| text | 195 | 195 | 0 | | rustc |
| threads | 164 | 160 | 4 | library: `==` on `Arc` | rustc |
| values | 165 | 165 | 0 | | rustc |

No difference was traced to the ARM64 or Mac part, apart from the documented one:

- Error numbers. A Rattle program on a Mac reads Linux's numbers ([darwin](../darwin/README.md)).
  `upstream.py` writes rustc's 63 as 36 before it compares. That leaves 6 of the 100 cases, which
  make an error from a number of their own (11, 116 or 122), so that each side names another error.
- Depth of the stack. Two cases recurse deeper than either compiler promises.
- rustc's version. The pinned nightly, rustc 1.99.0-nightly of 2026-08-14, prints what Rattle prints
  for the 22 cases of captures: clones and drop order in `move` closures changed after it.
- Drop order, 5 cases of order. 4 of them print under the pinned nightly as under 1.100.1. The front
  end decides this.
- `Arc`, 4 cases of threads. rustc's library compares the pointers of two `Arc`s first. Rattle's calls
  the value's `eq`, which these cases print. 2 of them were run under the pinned nightly, which prints
  as 1.100.1 does.

None of these was run on x86-64. The smallest case of the first kind:

```rust
struct Loud { key: u8 }  // drop prints "drop {key}"
struct D(Loud);          // drop prints "drop D"
fn main() {
    let d = D(Loud { key: 4 });
    let _x = Loud { key: 9 };
    { let _f = move || { if let Loud { key: 0..=255 } = d.0 { println!("yes") } }; println!("in"); }
    println!("after");
}
```

rustc 1.100.1 prints `in`, `after`, `drop 9`, `drop D`, `drop 4`. All three levels and the pinned
nightly print `in`, `drop D`, `drop 4`, `after`, `drop 9`. With a `match` arm in place of the
`if let`, all agree with 1.100.1.

The published kits up to 0.3.2 refuse a large program with "no room for the stubs after the code".
The source is already repaired.

Limits:

- Tests, not proofs, on the programs that these seeds give.
- The programs never overflow, so no panic is compared. `check` reads the text, not the types. Unsafe code is a few raw pointer writes.
- Two threads of a program only join or add to an atomic, so no order between threads is tested.
