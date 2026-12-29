# What differs from x86-64's text

The AArch64 text of `codegen/{specs,lemmas}`. A file here replaces the x86-64 file at the same path.
`//compiler/backend/aarch64/proofs/codegen:codegen_test` checks them.

- `specs/Program.antt`: `IsBuiltFrom` is x86-64's with one more premise on both fields, `IsPlain` of the program:
  no function makes a call whose form `is_covered` of `runtime/specs/Calls.antt` rejects (`runtime/README.md` lists them).
  Reason: AArch64's Linux has no such call, so the runtime's routine makes another one (`open` arrives as
  `openat`), and the trace would name a call that the program did not make. The covered forms say at their `svc` what is asked for
  the program. A program that makes a call that is left out is
  outside the theorem.
- `specs/Internal/Copies.antt`: `IsBuiltBeside.if_closed` takes `IsPlain` of the program too, for the same
  reason.
- `specs/Lemmas/AnyClaim.antt`: `meets_any_claim` takes `IsPlain` and hands it on.
- `specs/Internal/Definitions.antt`: in `HasByteRoutines`, the copy, fill and compare routines are native code
  (`DefinesNativeRoutine`), since that is how the generator has them.
- `specs/Lemmas.antt`, `lemmas/Linking.antt`: name the modules that only AArch64 has.
- `specs/Internal/Pieces.antt`: `IsLinked` also gives `HasCompiledForm`: the objects, what the compiler holds of
  them, and that the file has their layout (`IsLinkedBody`), for a theorem of a loader that isn't Linux's.
  `src/compare.rt` has the clause `compiled` on `executable_for` for it, and `src/compare.rt` and
  `src/linked.rt` are the files of `src/` that are not links to x86-64's. `src/compare.diff` lists the lines in which the two differ, and
  `//compiler/backend/aarch64:twins_test` fails on any other difference. `proofs/Answers/` has the answers that
  change.
- `specs/Internal/Pieces.antt` also has `HasCompiledFormBeside`, the same record for a build with copies: its
  descriptions lead only to copies that the build made. `lemmas/Theorem.antt` gives it by `compiled_beside`, the
  counterpart of `compiled_with` for any copies.
- `src/linked.rt`: `executable_beside` has a second clause, `form`: with no copies, what it links also has
  `HasCompiledForm`, for a theorem of a loader that isn't Linux's. `lemmas/Theorem.antt` has `compiled_with` for
  it, and `proofs/Answers/Linked.antt` answers it. `src/linked.diff` lists the lines in which the file differs
  from x86-64's, and `//compiler/backend/aarch64:twins_test` fails on any other difference.
- `lemmas/Theorem.antt`: hands `IsPlain` on, takes the native routines (`still_has_native`), and links with
  `objects_run_with_copies` of `lemmas/Linking/Linked.antt`.
- `lemmas/Linking/*`: only here. What `codegen/common/linking/lemmas` has for x86-64, over AArch64's records and
  the images that `link` lays out with veneers. `Linked.antt` is not named `Theorem`, since the build leaves
  modules of that name out.
- `lemmas/Abi.antt`: only AArch64. `same_abi`: the `Abi` that the generator's theorem speaks of (over the virtual
  core) is the runtime's (over `Convention64`).
- `lemmas/Premises.antt`, `lemmas/Sound.antt`: only AArch64. `HasSoundCode`, which the runtime theory asks of
  the code, and its proof from what `link` checks.
- `lemmas/Parts/Starting.antt`: the copy, fill and compare routines are native (`still_native`).

# What the theorem takes

The statement is x86-64's (`IsBuiltFrom`), with one premise more: `IsPlain`, that the MIR names no system call
that the runtime translates into another (`specs/Program.antt`). That the code is sound, which the runtime
theory asks, follows from what `link` checks (`lemmas/Sound.antt`). Images with veneers are covered
(`objects_run_with_copies` of `lemmas/Linking/Linked.antt`).

The theorem says nothing of what a relocated pointer's word holds beyond `prepared_ram`: `theory/final`'s
`IsRelocated` is not used by this route.

<!-- addresses.py: begin -->
- `specs/Closed.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), and no other line differs from x86-64's `codegen/specs/Closed.antt`. <!-- sha256 a3806202438dd94f3504f1f60dd544ed6941b1e620cef92b4264d7ff6d08cd30 -->
- `specs/Lemmas/Closed/Statics.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), and no other line differs from x86-64's `codegen/specs/Lemmas/Closed/Statics.antt`. <!-- sha256 18fbb13cc5ba7e697bc177ee38069346700b67f92f0070a2c2bca402e2f8cd62 -->
<!-- addresses.py: end -->
