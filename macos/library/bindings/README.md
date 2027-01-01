# Call one Mac library from C, C++ and Swift

[The example](example/numbers.rt) calls its integer type `Word` and its function
`add`. Expose the function to all three clients as `Numbers_sum`.

Use an Apple Silicon Mac with macOS 26 or newer, Node 20, Python 3, Xcode
command line tools and a kit with [staticlib](../README.md). Set `KIT` to
the directory containing `bin/rattle-host`. Release 0.4.2 predates staticlib.

From this directory, choose a fresh output folder outside the project.

```sh
python3 -IB emit.py example/numbers.crates --kit "$KIT" --module Numbers \
    --export numbers::add=sum --unproved -o out
cat out/exports.json
python3 -B test.py "$KIT"
```

The test builds in a temporary directory. Clang, Clang++ and Swift each
call the library and require 17 plus 25 to equal 42. A separate request
for `numbers::first` fails at argument 1 because that parameter is a slice.

For C and C++ use `#include "Numbers.h"`. For Swift use `import Numbers`.
Give each compiler `-I out/include`, `out/libexports.a` and the link flags
as shown in [test.py](test.py). The header uses Apple's symbol spelling
to bind to the original function. The module prefix scopes the names
in source. It cannot resolve duplicate symbols from separate archives.

## Checks and limits

Repeat `--export crate::function` for each public unmangled C function
in a crate root. Add `=alias` to change the client name. Use trusted
projects and kits. The tool copies the source directory once, checks that
the requested exports have C declarations and reads their resolved argument
and result types with the [MIR reader](../../mir/read.mjs). An alias to an
integer therefore needs no handwritten declaration or source substitution.

The archive builder receives the compiler's assembly from the original
project. A temporary declaration list supplies the builder's stack checks
and never becomes machine code. Each requested symbol must appear exactly
once in the archive's defined global symbols. Only then does the tool
write the Clang module map, header and resolved signatures.

The supported layouts are scalar integers, floats, booleans and unit
results. Pointers, aggregates and unresolved generic types are refused.
The caller remains responsible for safety and contract preconditions.
The metadata checks establish neither functional correctness nor a
theorem about a Mac binary. Archive compilation requires `--unproved`.
