# Disassemble two Rattle functions on Apple Silicon

In [ties.rt](../maximum/ties.rt), `strict` tests `a > b` and `inclusive`
tests `a >= b`. Each returns the winning input's tag. Which instructions
change when you add the equals sign?

Use the [Mac kit](../../macos/package/dev/README.md) and Xcode Command
Line Tools. From the repository root, build a Linux ELF file and read
just those two symbols. This never runs the generated program.

```sh
kit="$(brew --prefix rattle-arm64)/libexec"
out=$(mktemp -d)
"$kit/bin/rattle-host" build --unproved -O3 --no-fallback \
    --target aarch64-linux --crate-name ties --output "$out/ties.elf" \
    --library-crates core "core=$kit/share/rattle/library/core/src/lib.rt" \
    ties=community/maximum/ties.rt,core &&
xcrun llvm-objdump --disassemble-symbols=ties::strict,ties::inclusive "$out/ties.elf"
```

On an M2 Max with macOS 27.3, kit 0.4.0 (`5a723b4d9c41`) and Apple LLVM
21.0.0, the instructions were

```asm
<ties::strict>:
    uxtb w2, w2
    uxtb w9, w3
    cmp  x1, x0
    csel x9, x2, x9, lo
    ret

<ties::inclusive>:
    uxtb w2, w2
    uxtb w9, w3
    cmp  x0, x1
    csel x9, x2, x9, hs
    ret
```

Both the operand order and the condition change. On equal keys, `lo`
(unsigned lower) is false, so `strict` keeps the right tag in `x9`.
`hs` (unsigned higher or same) is true, so `inclusive` picks the left
tag from `x2`. [The seven test pairs](../maximum/TIES.md) include three ties.

[Compiler Explorer request #10284](https://github.com/compiler-explorer/compiler-explorer/issues/10284)
asks for upstream Rattle `3237c1496` on x86-64 Linux. This local ARM64
example uses the same approach of disassembling a linked ELF by symbol.
The Mac wrapper's `--emit-asm` produces an image with byte directives.
Use the hosted compiler above to get named functions. This build compiles
`core` from source and skips proofs. No theorem covers the output.
