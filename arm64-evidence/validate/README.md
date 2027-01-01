# Checking a signed program against its MIR

```sh
python3 -B arm64-evidence/validate/validate.py "$PREFIX" arm64-evidence/validate/calls.rt --controls
```

`$PREFIX` is an installed kit with the hosted compiler. The check builds the program, verifies its
signature, checks that the signed file holds the words of the linked image
([holds.py](../wc/relax/holds.py)), and writes the program's MIR with the same kit. `dump/main.rt`, built
with this checkout's `mir` crate, prints that MIR. `validate.py` then runs each function of the program,
and each function that it calls, symbolically twice: its MIR, and the words in the signed file. Every path
must have the same branch conditions, the same calls with the same arguments, and the same result, as
bit-vector terms of the same width. The record gives the file's SHA-256, the checked functions with their
numbers of paths, and the assumed calls.

The check also runs the MIR of `main` and of what it calls on their constants, one function inside the
other, and runs the program: its exit status must be the byte that the MIR gives to `exit_group`.

`chain.rt` is the small case of this: `main` makes two calls in a row, keeps the first result on its stack,
and passes both to a third call. Each call must go to the function that the MIR names, each function must
return to the address that its caller left, and the program exits with 114.

```sh
python3 -B arm64-evidence/validate/validate.py "$PREFIX" arm64-evidence/validate/chain.rt --controls
```

It is a checking tool, not a proof: the Python script states what each instruction does, and nothing
relates that to the processor model.

**Covered**: integers and `bool`, up to six arguments, wrapping add, subtract and multiply, and, or, exclusive
or, shifts by constants, casts, comparisons, `if`, `match` and direct calls of functions without generics.
`calls.rt` has `add`, `mix`, `low`, `bigger` and `pick`, `main`, and `core`'s `wrapping_add` and
`wrapping_mul`. Signed values, casts and `else` chains are handled but have no test here.

**Refused** as not supported: loops, references and other memory than the function's own frame, generics,
traits, floats, division, and any instruction that the script doesn't list.

**Assumed**: the stack check at each entry passes (its other way stops the program); `std::rt::enter_main`
returns and keeps the caller's frame; `std::os::linux::exit_group` ends the process with its argument;
`mir-text` and the kit's `mir` step give the MIR that the program was built from.

With `--controls` the check then changes one instruction in a copy of the file (another operation,
condition, width or call target, a saved register not restored) and takes the MIR of a changed source. Each
must be refused with the function's name. The changed copies skip the signature and image checks, which
would refuse them first.

Measured on macOS 27.3 (M2 Max), about ten minutes, most of it compiling the MIR of the libraries.
