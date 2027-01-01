# The words of the macOS writer's stubs

`rattle-native` puts a branch to a stub in place of each system call, and the stub keeps where to go on and
branches to `_rat_gate` ([guest.h](../../macos/native/guest.h), [gate.s](../../rattle/compiler/backend/aarch64/macos/gate.s)).
[specs/Stubs.antt](specs/Stubs.antt) states the words that the writer computes, and
[proofs/Stubs.antt](proofs/Stubs.antt) that they are the words of the assembler's specification for the same
instructions, and the assembler's round trip has the A64 model decode those back to them:

- the branch, at every offset forward and back that it reaches, and that the writer refuses one that it doesn't;
- `adrp`, for every distance in pages that it has a word for, which holds every address within 1 GiB, the bound that
  the writer puts on an image. Beyond its reach the specification has no word, and the writer itself does not test;
- the `add` and the load of an address's low 12 bits, and the three words of a stub that hold no address;
- a stub is ten words, 40 bytes; the gate's entry, up to where it is on the host's stack, is 40 instructions.

## Check it

```sh
KIT=/path/to/kit arm64-evidence/darwin-stubs/check.sh
```

The folder is a crate with `specs` and `proofs`. [checker.py](checker.py) checks them with the compiler of the kit,
on the assembler's specification of its encoder, which [mount.sh](mount.sh) stages. The script then builds
`macos/hello.rt` with the kit's `rattle-native`, has the same checker compare each word of its stubs, of the
branches to them and of the gate's entry with the statements above, and changes one bit of one word, which
has to be reported by its name. The logic that the statements are checked with is the kit's, which can be older
than the tree's. The assembler's proofs, its round trip among them, aren't checked by this command.

## What this does not say

- That `guest.h` computes these words for every image: the functions are a second writing of it. The comparison is of
  the words of the programs that it is run on.
- Anything about `mrs x16, tpidrro_el0`, `and x16, x16, #~7`, `mrs x17, nzcv` or the gate's stores of vector
  pairs: the specification has no instruction for them, so they are compared as numbers.
- That macOS loads the file and runs these words as the processor's model says. The gate's part in C is trusted.
- Anything about the writer that goes through Apple's assembler ([macos.rt](../../rattle/compiler/cli/src/macos.rt)).
