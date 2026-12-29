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

### Recorded run

On an M2 Max with macOS 27.3, the [0.3.2 Mac kit](https://github.com/parasxos/rattle-arm64/releases/tag/v0.3.2)
returned 0 for the single file build and for the hosted compiler in Quick
and O3 modes. The hosted runs used `--target aarch64-macos --unproved`
and O3 added `-O3 --no-fallback`. The Rust wrapper returned 0 with
`rustc 1.100.1`. These results record execution only. In the single file
and Rust runs, the two changes above gave exits 1 and 5 respectively.
