# Which seven wins?

Give the left input tag 1 and the right input tag 2. Compare two sevens.
With `>` the right tag wins. With `>=` the left tag wins. Both maxima are 7.

[The program](ties.rt) checks both tags on [seven pairs](cases.tsv) of
unsigned 64-bit keys. Run it with your Rattle compiler as a single file
in the Rust dialect. It makes no library calls. Exit 0 means every pair
passed. Exit 1 through 7 identifies the first failing row, counting from
the first pair after the header. There is no printed output.

On Apple Silicon with the [Mac package](../../macos/package/dev/README.md),
start at the repository root.

```sh
out=$(mktemp -d)
rattle-mac community/maximum/ties.rt -o "$out/ties" && {
    "$out/ties"
    echo "$?"
}
```

For `rustc`, remove the dialect marker and wrap the byte result in a Rust
entry point. The comparisons and expected tags stay the same.

```sh
out=$(mktemp -d)
sed -e '/^#!\[dialect(Rust)\]/d' -e 's/^fn main()/fn check()/' \
    community/maximum/ties.rt > "$out/ties.rs"
echo 'fn main() { std::process::exit(check().into()) }' >> "$out/ties.rs"
rustc --edition 2021 "$out/ties.rs" -o "$out/ties" && {
    "$out/ties"
    echo "$?"
}
```

To test the check, change `>` to `>=` in `strict` in a copy. Expect exit 1.
Comparing the keys as signed integers instead first fails on row 5,
where bit 63 is set on the left. Include your target, compiler revision,
flags and exit status when sharing a result. The tags show which input won.
The compiler can produce that result without branching.

### Recorded runs

On 29 December 2026, Julian Altmann and Paris Moschovakos independently
ran the [same seven pairs](cases.tsv) on macOS 27.3. The original program
exited 0 in every build. When each tester changed `>` to `>=` in
`strict`, the test failed on the first pair, `(7, 7)`, as expected.

| Tested by | Chip | Rattle build | Pairs passed |
| --- | --- | --- | --- |
| Julian Altmann | M4 | v0.1.4 (`e4a4a62eb`) | 7 of 7 |
| Paris Moschovakos | M2 Max | [Mac kit 0.3.2](https://github.com/parasxos/rattle-arm64/releases/tag/v0.3.2) | 7 of 7 |

#### Julian Altmann, M4

Julian reported three builds with `--unproved --target arm64-macos`.
He ran the default build, then added `-O3 --no-fallback`, then
`-O3 --whole-program --no-fallback`. No functions fell back or were
declined. The Rust wrapper passed with `rustc 1.100.1 --edition 2021 -O`.

With whole-program optimization, both functions used `cmp`, two `and`
instructions, `csel` and `ret`. The condition on `csel` was `ls` for
`strict` and `lo` for `inclusive`. With `-O3 --no-fallback`, the modified
program exited 1.

#### Paris Moschovakos, M2 Max

Paris ran the single file build and the hosted compiler in Quick and
O3 modes. Both hosted builds used `--target aarch64-macos --unproved`.
O3 added `-O3 --no-fallback`. The Rust wrapper passed with `rustc 1.100.1`.
In the single file and Rust runs, the modified `strict` gave exit 1
and the signed comparison gave exit 5.

These runs check which input won for seven pairs. They give no proof
for other inputs or for the Mac executables.
