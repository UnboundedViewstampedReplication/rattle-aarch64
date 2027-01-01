# Isolated OW28 and OW29 generator experiment

Use revision `9f6ebc0fe` to reproduce this historical experiment. Later
[production changes](../../services/proof/ordered.md) already include
these guards and barriers on the unproved paths.

On AArch64 Linux with LSE, Bash, GNU sed, GCC, Python 3.9+ and a staged
AArch64 Rattle compiler, run from the repository root with a fresh output path.

```sh
RATTLE=/absolute/path/to/rattle bash arm64-evidence/ow/ordering/variant/generate.sh /tmp/result
```

The recorded compiler SHA256 was
`7db757a71e92c2e44b09954efb5827debfb0a9edfbd365d146fdb1f56ce7b419`.
The native harness generates Linux and libc assembly from private copies of
the runtime crates. The experiment adds DMB ISH before and after each SVC
and CBZ on the expected register to the next instruction before CASAL.
It also sets the test table reservation to 1 MiB for the 64 MiB limit test.
The checker reads the emitted .inst words and rejects a missing barrier and
a mismatched branch register in each profile. The linked Linux test runs
the parent directory's thread suite. The libc output is inspected only.

The probe compiles copies of the virtual and sync lowering crates with
the same control branch and checks ordered operations at four widths.
It supplies explicit ordered inputs. It does not infer which accesses require
ordering or execute each probe instruction. The generator and probe use
`link --unproved`. Existing AnTT proofs have not been transferred to these
edited crates. This experiment makes no change to the production build.

For the second run, copy the output cases directory to a 64 KiB AArch64
Linux guest and run `sh run.sh` inside that directory. The LinuxKit 4 KiB
and QEMU 64 KiB logs record the same ELF SHA256. QEMU is emulation.
