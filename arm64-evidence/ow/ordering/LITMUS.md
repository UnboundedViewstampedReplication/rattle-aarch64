# ARM ordering probes (OW30)

Run from this directory with herdtools7 7.59 on the path.

```sh
python3 litmus.py --dir /tmp/rattle-arm-cases > observations
diff -u herd.txt observations
```

Use a new empty directory. Each row lists the test name, the model's
classification of the final condition, and SHA-256 of the entire generated
input. The 7.59 source tag tarball from
[herdtools7](https://github.com/herd/herdtools7/releases/tag/7.59) had
SHA-256 `b66037448dbab4e63499e63ca73db0e7697b6aebd9bd1077174d887daa148626`.
It was built from source on Ubuntu 24.04 with OCaml 4.14.1. The shipped
`aarch64.cat` had SHA-256
`c5040e8b7de20a68d9e0ee67e950013d85c1747fd63983faf9ce830651cfef1b`.

[32 probes](herd.txt) gave **15 Sometimes** (allowed) and **17 Never**
(forbidden). The barrier matrix repeats two cases from the store matrix
under different names. The model starts the named words at zero.

* SB asks whether both threads can store one then read zero from the other
  word. Plain stores allow it. STLR with LDAR, DMB ISH after both stores,
  and SWPAL, LDADDAL or successful CASAL on both sides exclude it.
* MP asks whether a reader sees the flag but misses earlier data. LDAR
  with a plain writer still allows it. LDAR with release, the named RMWs
  or a writer barrier excludes it. In MPDmbXY, X is a writer DMB ISH and
  Y is a reader DMB ISH. Only 11 excludes it. Omitting either fence
  reopens the observation.
* LB asks whether both loads can read one from the other thread's later
  store. LDR allows it and LDAR excludes it.
* CASFail asks whether both loads can read one while CASAL fails on an
  independent zero word. The first thread saves its expected operand
  before CASAL overwrites it. In CASFail1 an extra CBZ of that operand
  targets the next instruction. Without it herd7 permits the cycle.
  With it herd7 forbids the cycle.

These are independent model experiments on aligned words. They do not
establish a kernel handoff, the behavior of a particular processor, or
a simulation of all programs. In particular CASFail1 describes a control
to compare against the port's current unguarded CASAL.
