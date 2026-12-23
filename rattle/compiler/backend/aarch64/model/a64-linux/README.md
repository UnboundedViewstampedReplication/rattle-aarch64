# The model of an AArch64 Linux process

This is x86-64's model (`refinement/model`, `x86-user`) with AArch64's registers, instructions and kernel
interface. `generate.py` writes it; OVERRIDES.md says what differs.

## Memory: what the theorem assumes

The memory is that of x86-64's machine (TSO): a thread's stores may be seen late by other threads. A real
AArch64 processor may also reorder other accesses. So the theorem holds for a program with one thread as it
stands, and for a program with several threads only under the assumption that the processor shows no more
than TSO, which is not true of AArch64 in general.

That is a limit of the theorem, not of the compiler: the generated code uses load-acquire, store-release,
fences and the start code's `dmb`. Lifting it needs a weaker memory in place of the machine's (`Machine/Memory`,
which `Isa` asks), and a refinement that does not rest on the order that TSO's store buffer keeps.

This assumes less than a sequentially consistent memory would.

## What a reader has to trust, and how to read it

The model that the theorem speaks of is not a folder of files: `generate.py` writes it from x86-64's generated model
(`build/x86-model`), so what has to be trusted is that model as x86-64 trusts it, and what aarch64 changes in it. The
changes are of two kinds. A file under `chip/` replaces x86-64's module of the same path whole, and is read as
ordinary text; `chip/Isa.antt` takes what one instruction does from `model/a64`, which has to be trusted with it.
A file under `user/` is a unified diff, `X.antt.patch`, of x86-64's `x86-user` module `X.antt`: a `-` line is x86-64's
text, a `+` line replaces it, and every line that no hunk shows is x86-64's, word for word. A patch has to apply
with no fuzz, or `generate.py` stops, so a change of x86-64's text cannot slip under it. Read `OVERRIDES.md` for what
each file is for, then the hunks. The patches of `user/{Abi,Exec,Linux,Machine}` change definitions and are trusted;
those of `user/Proofs/`, and `chip/Proofs/`, only change proofs, which are checked. `generate.py` also leaves modules
out (the `KEEP`, `LEFT_OUT` and `ROOTS` lists at its top, and `OVERRIDES.md`), and with them x86-64's
`SubsetSuffices`. That the theorems over this model are not empty for want of a host is `Theorems.ValidHostExists`,
which `Proofs/ValidHost.antt` proves. What it writes can be read directly: `python3 generate.py OUT`.
