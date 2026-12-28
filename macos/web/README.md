# Bit Loom

[Open the live demo](https://parasxos.github.io/rattle-arm64/#demo) or open `index.html` in a browser with WebAssembly enabled. No server, npm
dependencies or network connection are required. Edit the expression in
`pattern`, compile, and choose a row. The slider picks the input and every
square shows one bit of the result. The first example gives 4128831 for 42.
The download link saves the actual WebAssembly binary.

The independent JavaScript compiler accepts one pure Rust-dialect function
called `pattern` taking and returning a `u32`. It emits a module with one
export and no imports. It handles integer bit operations, fixed shifts,
wrapping addition, subtraction and multiplication, and rotations. It rejects
ordinary addition, loops, memory, imports and contracts. This is a separate
experiment with a small subset of source syntax. It does not use the ARM64
compiler, implement its full diagnostics or establish any proof.

Test with Node.js 20 or later and Rust with the 2024 edition.

```sh
node macos/web/test.js
```

The check compares 469 results with separately compiled Rust functions,
including the three examples, and checks ten unsupported inputs. The
[workflow](../../.github/workflows/wasm.yml) also runs the page in Chrome.

[Watch the captioned introduction](https://parasxos.github.io/rattle-arm64/bit-loom.mp4)
or [rebuild the walkthrough](../walkthrough/README.md).

Click a row or choose **Show source** to select the expression that produced
the output. The compiler records the first and last tokens of the expression,
including line numbers. Editing clears the selection report and invalidates the
compiled module until the next successful build. This language subset has one
expression, so all rows trace back to the same source span.

## Page assets

The homepage and Bit Loom share this directory. The [Pages workflow](../../.github/workflows/wasm.yml)
publishes the files in [the public list](public.txt) from `main`.

The self-hosted Latin variable font is [Space Grotesk](https://github.com/floriankarsten/space-grotesk)
from [Fontsource 6.0.1](https://www.npmjs.com/package/@fontsource-variable/space-grotesk/v/6.0.1).
It is distributed under the [SIL Open Font License 1.1](OFL.txt).
