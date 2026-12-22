# Tests of what the runtime's theory assumes, on AArch64 Linux

- What the specs ask of Linux: `d=$(mktemp -d) && gcc -O1 linux_facts.c -o "$d/linux_facts" && "$d/linux_facts"`
- What they say of a linked program's settings: `python3 -B built_facts.py PROGRAM [clock | calls]` (its docstring says which program).
