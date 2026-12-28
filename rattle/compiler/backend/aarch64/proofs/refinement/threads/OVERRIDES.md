# What differs from x86-64's text

The files of this package that are real files beside the x86-64 crate's, with the same relative paths. Each is a whole-file copy with only the named lines edited.

<!-- addresses.py: begin -->
- `src/Build.antt`: generated: `2 ^ 47` is `2 ^ 48` on 3 lines (an address bound: user space is 48 bits), 3 of them with more than the number (the fourth column of `addresses.tsv`), and no other line differs from x86-64's `refinement/threads/src/Build.antt`. <!-- sha256 6d6716ae4b34f8c0d512f0e71009028aca3efec53fda93dc757657405e15b4fb -->
- `src/Loaded.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), 1 of them with more than the number (the fourth column of `addresses.tsv`), and no other line differs from x86-64's `refinement/threads/src/Loaded.antt`. <!-- sha256 363bf2e8f2d32527a8479c1aafb1ccddeee25c1b608be67c334ff1237b273097 -->
- `src/Machine.antt`: edited in place: `2 ^ 47` is `2 ^ 48` on 0 lines that `addresses.tsv` lists (an address bound). The rest of this file is its own copy. <!-- lines 0 -->
- `src/Proofs/Landing/Atomic.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), 1 of them with more than the number (the fourth column of `addresses.tsv`), and no other line differs from x86-64's `refinement/threads/src/Proofs/Landing/Atomic.antt`. <!-- sha256 13474ce0d7eee5e126399b833f7f0cd60c85c26be31280da48777c6de2525c40 -->
- `src/Proofs/Landing/Ghost.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), 1 of them with more than the number (the fourth column of `addresses.tsv`), and no other line differs from x86-64's `refinement/threads/src/Proofs/Landing/Ghost.antt`. <!-- sha256 b9b28f0db41b46f9bdd6c317c56bfe92fd5a4b70b0da2f6b89e11ca00d03e459 -->
- `src/Proofs/Landing/Laws.antt`: generated: `2 ^ 47` is `2 ^ 48` on 2 lines (an address bound: user space is 48 bits), 2 of them with more than the number (the fourth column of `addresses.tsv`), and no other line differs from x86-64's `refinement/threads/src/Proofs/Landing/Laws.antt`. <!-- sha256 51b48ffcdb6c867f2d5e9dc3c0eb19b3847e552a74e4bca5da85961d587457cd -->
- `src/Proofs/Landing/Writing.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), 1 of them with more than the number (the fourth column of `addresses.tsv`), and no other line differs from x86-64's `refinement/threads/src/Proofs/Landing/Writing.antt`. <!-- sha256 7906605eb57491764d7a5ec9b9f923d4db1180577f5eea41fd335408d53eb37d -->
- `src/Proofs/Protocol.antt`: edited in place: `2 ^ 47` is `2 ^ 48` on 0 lines that `addresses.tsv` lists (an address bound). The rest of this file is its own copy. <!-- lines 0 -->
- `src/Proofs/Sharing/Clear.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), 1 of them with more than the number (the fourth column of `addresses.tsv`), and no other line differs from x86-64's `refinement/threads/src/Proofs/Sharing/Clear.antt`. <!-- sha256 7327430d30f87c92e5f8eb9c2bd2da76ef5ddb249d7e4d0b96107f1138d8a5ee -->
- `src/Proofs/Sharing/Pages.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), 1 of them with more than the number (the fourth column of `addresses.tsv`), and no other line differs from x86-64's `refinement/threads/src/Proofs/Sharing/Pages.antt`. <!-- sha256 7a6eee74c35e5ad4fb4d83bc00d6295527d1554a48c733eca7397f85c97027e6 -->
- `src/Proofs/Sharing/Regions.antt`: generated: `2 ^ 47` is `2 ^ 48` on 2 lines (an address bound: user space is 48 bits), 2 of them with more than the number (the fourth column of `addresses.tsv`), and no other line differs from x86-64's `refinement/threads/src/Proofs/Sharing/Regions.antt`. <!-- sha256 3b3625092c70490f025fa8d638b3486e85730cae9f30d04cca18e814e31355ce -->
- `src/Proofs/Sharing/Threads.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), 1 of them with more than the number (the fourth column of `addresses.tsv`), and no other line differs from x86-64's `refinement/threads/src/Proofs/Sharing/Threads.antt`. <!-- sha256 77f17f9e5793cc39f97d1d5908e3a3b54aaa21a25fe6da3b3c4ad6d0d5fc4999 -->
- `src/Proofs/SharingLaws.antt`: generated: `2 ^ 47` is `2 ^ 48` on 2 lines (an address bound: user space is 48 bits), 2 of them with more than the number (the fourth column of `addresses.tsv`), and no other line differs from x86-64's `refinement/threads/src/Proofs/SharingLaws.antt`. <!-- sha256 2c29b98c1c5ffdeefcc9e6f7d195c717ab74bcabd0df9b52a2e8ed5d69cb8b08 -->
- `src/Proofs/Steps/Futexes.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), 1 of them with more than the number (the fourth column of `addresses.tsv`), and no other line differs from x86-64's `refinement/threads/src/Proofs/Steps/Futexes.antt`. <!-- sha256 1b443b6549d1a84eacee9c9f84be682971b0ea210b3461150c9b7dfecb3075cf -->
- `src/Proofs/Steps/Outer.antt`: edited in place: `2 ^ 47` is `2 ^ 48` on 1 line that `addresses.tsv` lists (an address bound). The rest of this file is its own copy. <!-- lines 1 -->
- `src/Runs.antt`: edited in place: `2 ^ 47` is `2 ^ 48` on 1 line that `addresses.tsv` lists (an address bound). The rest of this file is its own copy. <!-- lines 1 -->
- `src/Stubs.antt`: edited in place: `2 ^ 47` is `2 ^ 48` on 0 lines that `addresses.tsv` lists (an address bound). The rest of this file is its own copy. <!-- lines 0 -->
<!-- addresses.py: end -->

By hand: `src/Machine.antt`, `HasReturn (some it)` asks only `8 ≤ it.bytes.size`, not that the last word of the lent stack is `it.returns_to`. On x86-64 the vDSO finds its way back through that word. On AArch64 it returns through `x30`, and `HasClock.returns` (`runtime/theory/specs/Linux.antt`) says so: the routine's proof (`lemmas/Vdso/Routine.antt`, `has_link`) shows that `x30` holds the address after the call. A word read from memory can't serve as `returns_to`: a call that sends nothing needs one transfer for every memory (`IsFound`).
By the same change, `src/Proofs/Lending.antt` is a copy: `still_returns` has no word to keep.

By hand: a spawn that Linux would reject for its size is refused without asking, so that a region of more than 2^47
bytes is never granted. `src/Stubs.antt` (`MapsRegion`) allows that, `src/Proofs/Protocol.antt` has a step of MIR alone
for it (`spawns_nothing`), and `src/Proofs/Steps/Settle.antt` (`spawn_may_fail`: the language lets such a spawn fail),
`src/Proofs/Solo/Sequels.antt` and `src/Proofs/Solo/Routines.antt` (`too_large`: the stub releases the slots while MIR
waits, and MIR refuses as the stub returns) are copies.

By hand: no guard page. x86-64 keeps the top page of its user space free; AArch64 does not, so an address is below
2^48 and a range may end at 2^48. A stack still ends below 2^48, because the shadow of the stack starts above it
(`stack_ends`, `function/src/Agreement.antt`). `src/Proofs/Sharing/Space.antt`, `Pictured.antt` and `Actions.antt` hand
that fact on, and are copies.

By hand: a routine may finish a reply after the call returns. Linux writes AArch64's 128 bytes of `struct stat`, and the
routine turns them into x86-64's 144 (`fstat`, `newfstatat`), or writes the time that is left (`select`). `src/Completing.antt`
says what such a routine must do: `IsCompleted host kernel`, where `kernel` is the kernel with the replies finished.
`src/Theorem.antt` takes the layouts of that kernel's host, and concludes for the host itself; where no reply is
converted, `kernel` is the host's own. The proof is `src/Proofs/Completed/`:
- `Memory.antt`: which bytes a step leaves alone, `Chain.antt`: several steps in one, `Relation.antt`: how a thread
  stands to the one whose kernel finishes replies, `Flush.antt`: its stores land, `Steps.antt`: its own step,
  `Others.antt`: the other threads, `Sound.antt`: soundness carries over, `Forward.antt`: all of it together.
Copies for it:
- `src/Kernel.antt`: a transfer says how its reply shows in the trace (`shown`, `plainly` where it shows as it is).
- `src/Machine.antt`: while the kernel copies a reply, the call's own buffers may change in any way.
- `src/Runs.antt`, `src/Stubs.antt`: `MayRemap` says that no other thread uses the pages.
- `src/Start.antt`, `src/Proofs/Solo/{Booting,Boot,Beginning}.antt`: the layouts are of a served host.
- `src/Proofs/Forward.antt`: `follows` says when a reply is still to come, and `is_intact` that code and replies stay as
  they are; `src/Proofs/Steps/{Transfers,Services,Sound,Unveil,Outer,Moves,Background,User,Forward}.antt`,
  `src/Proofs/Rehost.antt` prove it.
- `src/Proofs/Endless/{Timeline,Ghost,Explain}.antt`: what the chain of steps uses is `pub`.
- `src/Lib.antt`, `src/Proofs.antt`, `src/Proofs/Theorem.antt`: the new modules.

By hand: a routine may read what its call sends, before the call. `openat2`, `poll` and `select` pass a structure that AArch64
lays out otherwise, so the routine builds its own from the program's. `src/Stubs.antt` (`RequestsLate`) lets it read the
bytes that the call sends: they hold what the program's memory holds, are bytes, and lie outside the routine's own stack.
`src/Proofs/Protocol.antt` and `src/Proofs/Solo/{Inside,Ranks,Stretches,Systems,Plans,Obeys}.antt` run such a routine.

By hand: a call may send bytes of the stack that it lends (`in_spare`, `src/Kernel.antt`): the kernel leaves those as they
are until it replies (`uses_stack`, `src/Machine.antt`). A routine that finishes the reply finds them as the kernel did
(`finishes`, `src/Completing.antt`), which `select` needs: Linux may leave the time as it was.
`src/Proofs/Steps/{Alone,Calling,Invariant}.antt` are copies for it.
