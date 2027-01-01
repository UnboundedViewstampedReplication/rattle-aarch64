# The adapters on AArch64

The twin of `abi/ffi/adapters`, with its crate name and public items. For each function at the border it writes an adapter between our convention and C's, which here is AAPCS64. It replaces the x86-64 crate in an AArch64 build (`compiler/backend/aarch64/overlay`). `adapters_test` checks its contracts (`--define=a64_logic=on`): the code can't overflow or step out of bounds. As on x86-64, the theorem about executables doesn't cover what it makes.

| File | What it has |
|---|---|
| `classes.rt` | What a type is to C: words, floats, or large |
| `plan.rt` | Where each word of a call goes in each convention |
| `code.rt` | The adapter's code, to C and from C |
| `pointers.rt` | Makes `extern "C" fn` pointers point to code. It is the x86-64 crate's file |
| `lib.rt` | The public items, the same as x86-64's, but that `bound_floats` gives a `nop` |

## The plan

A value of C's is one of three kinds.

| Kind | What it is | C passes it |
|---|---|---|
| Words | Up to 16 bytes, and not floats | In one or two of `x0` to `x7`, else all on the stack |
| Floats | A float, or a struct of up to four floats of one size | A float register for each, else all on the stack |
| Large | More than 16 bytes, and not floats | By the address of a copy that the caller makes |

Rattle passes a value of up to 16 bytes in the next one or two words, and a float in a float register. A larger one it passes by its address. Its words are `x0` to `x5` and then the stack, and its floats `v0` to `v7`.

Where C differs from the x86-64 convention:

- It has eight word registers, not six.
- A struct of floats goes one float to a register, so two singles that Rattle holds in a word are two registers, `s0` and `s1`. Three or four doubles are larger than 16 bytes, so Rattle passes their address, and C has them in registers.
- A value that doesn't fit in the registers that are left of its kind, words or floats, takes all of them, so what follows of that kind goes on the stack too. Nothing fills the gap. The other kind of register is still free: a ninth double is on the stack, and the `int` after it is in `x0`.
- A value that is 16-aligned starts in an even register, or at a multiple of 16 on the stack.
- In a Mac library, what C passes is read as Darwin does it: on the stack a scalar or a struct of floats takes its own size at its own alignment, not whole words, any other struct takes whole words, and a 16-aligned value may start in an odd register (`add_darwin`, which `cli` reaches through `abi/mac_adapters`). `macos/library/test_abi.py` calls such exports from C, and `test_signatures.py` compares 96 signatures, drawn with a fixed seed, with C. A `#[repr(transparent)]` wrapper of one scalar is taken for a struct there.
- A large value is copied by the adapter, in its frame, and C gets the copy's address. Three or four doubles that C has on its stack are copied there.
- A result of up to 16 bytes is in `x0` and `x1`, and floats in `v0` to `v3`. A larger one goes to the address in `x8`.

Rattle returns up to 56 bytes in `x9`, `x2`, `x3`, `x1`, `x0`, `x4` and `x5`, and a larger result at the address in `x7`. A result of 17 to 56 bytes that is in memory for C is in registers for Rattle, and the adapter loads them.

A narrow number is extended to 64 bits where it goes to C, and where it comes back, since compilers differ on that. A bool is made 0 or 1. A slice's address that C leaves null is 4096 where Rattle takes it.

## The frame

A call to C has one frame. From `x29` down it has the saved registers, which are `x0` to `x7`, `d0` to `d7` and a word more, then the room for a large result, for copies, and for C's stack arguments, at `sp`. The adapter saves the registers first and reads each word from there.

A call from C has two parts. The first runs on C's stack. It saves the registers there, in the same order, and `x8` after them, which takes `RED_ZONE_BYTES` (144) bytes. It sets `x9` to the second part and jumps to `_enter`, which `hosted` defines. A link may put a stub on that branch, which changes `x16`, so the address can't be there. `_enter` readies the thread, and calls the second part with `x6` at the saved registers, on this stack or on another. That part has a frame of its own, and it keeps `x6` in the word above its `x29`. Nothing else may call `enter()`.

A frame is a multiple of 16 bytes, and it checks `sp` against `x27` as Rattle's functions do.

## What it needs

- `Runtime::Copy` takes the destination in `x0`, the source in `x1` and the count in `x2`. The adapters treat every register that a call may change as changed. The copy routine of `aarch64/baseline` changes `x9`, `x3`, `x2`, `x1`, `x0`, `x16` and `x17`, so the two agree.
- `Runtime::Overflow` is what a frame that is too large jumps to.
- A foreign function's stub has to leave `x0` to `x8` as they are. That is `hosted`'s stub, which uses `x16` and `x17`.

## How it is checked

- `bazel build //compiler/backend/aarch64/adapters:adapters` compiles it, and the crates below it.
- The plan was compared by hand with what GCC does on AArch64 for: two and three singles, three doubles by value and as a result, a struct of a double and an int, a pair after five integers, 21 bytes by address and as a result, an `__int128` after seven integers, a pair that doesn't fit and the integer after it, and three doubles after eight.
- `bazel test //tests/ffi/...` passes natively: 73 tests, with `values` and `called` for what C passes otherwise than we do, in both directions, and `callbacks` for the registers that a callee keeps. The two tests that run only when named, `large` and `large_values`, pass too.

## What is proved

For a call to a C function with at most eight parameters and at most one result, each a Boolean or an integer of up to 64 bits, two contracts hold:

- `Plan::of`, on the values of such a signature, makes the plan that the two conventions give: each parameter is one word, the result is one word, and nothing goes on C's stack, to a copy or through memory (`Planned` in `specs/Calls.antt`).
- `code::call`, on such a plan, writes words that are the steps of `specs/Calls.antt`: the frame, the saved registers, each argument loaded and extended into C's register, a `bl` that reaches the named function, and the result extended into `x9`. It says so of any place where the code is loaded, over all its bytes.

`specs/Signatures.antt` says which types these are, and `proofs` shows that the plan reads them as such.

`run/` says what those steps do on the model of the processor (`a64_model`), for a signature of up to eight parameters, from any state where the stack is aligned, has 176 bytes above the limit in `x27` and lies below 2^63 (`Ready`; the check of the stack then falls through). `specs/Run.antt` is the statement and `specs/Theorem.antt` proves it:

- At the branch, register `i` holds parameter `i` extended as its type says, the stack pointer is 176 bytes lower and aligned, and memory outside those bytes is unchanged.
- Given a function that keeps the stack pointer, `x19` to `x29` and those 176 bytes, the adapter returns to the caller with `sp` and `x19` to `x30` as they were, the reply extended into `x9`, and memory as the function left it. The function may write anywhere else (`Callee`, a premise).
- `specs/Values.antt` says it in the values of MIR: a word that holds a value of the type, byte by byte as the calling convention has it, still holds it on the other side. For a Boolean, the word that comes in has 0 or 1 in its low byte (a premise).

No premise says anything of the bits above a value's own, in an argument or a reply, so one statement serves Linux and Apple. It joins the claim on `code::call` by the step lists, which are the same; that the `bl` reaches the function with `x30` set stays outside. `a64_call_run_test` checks it (`--define=a64_logic=on`).

- That `Plan::new` hands `Plan::of` the types of the header it reads is not proved.
- Floats, pointers, structs, calls through a pointer and calls from C are outside.

## Open

- A struct of three or four doubles, in float registers or on the stack after `v7`, is written and read against GCC's output, but no test runs it. `tests/ffi/values` has none.
- `bound_floats` gives a `nop`, since AAPCS64 has no count of float registers for a variadic call. Nothing calls it.
