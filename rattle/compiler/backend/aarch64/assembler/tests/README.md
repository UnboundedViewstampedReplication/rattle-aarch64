# Tests of the assembler's specs against an assembler

- Instruction encodings against the GNU assembler's: `encoding/check.sh` (needs `antt` or `ANTT`, and `as`, `ld`, `objcopy` for AArch64, or `AS`, `LD`, `OBJCOPY`).
- The linker's relocation fields against the encoding spec: `relocations/check.sh` (needs `antt` or `ANTT`).
