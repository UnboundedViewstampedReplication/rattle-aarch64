# Replaying a bounded program from its ELF bytes

```sh
python3 -B arm64-evidence/replay/certify.py "$PREFIX" arm64-evidence/replay/sum.rt OUT
python3 -B arm64-evidence/replay/check.py OUT/certificate.json OUT/program.elf
```

`certify.py` builds the program with an installed kit and writes a certificate: the SHA-256 of the
linked ELF image, its launch facts (type, entry, loaded segments and their rights) and the exit byte,
taken from the program's MIR run on its constants. [check.py](check.py) takes the certificate and the
file alone. It refuses a file with another hash, other launch facts, an interpreter, relocations other
than relative ones or a segment that is both writable and executable. Then it runs the words from
`app::main` on its own model of the instructions up to `exit_group`, and compares the byte. It shares no
code with the front end, code generator, assembler or linker.

`sum.rt` exits with 76 and [chain.rt](../validate/chain.rt) with 114. Refused for each: a changed word,
a changed constant with a renewed hash, another exit byte and writable code.

Limits. A test of one run of one file, not a proof: `check.py`'s model of the instructions is trusted by
it and proved against nothing. It starts at `app::main`, so the program's start-up isn't run. Stack that
was never written is filled in two ways, which must give the same byte. The certificate's byte comes from
the MIR reader of [validate.py](../validate/validate.py), which has no loops and no division.
