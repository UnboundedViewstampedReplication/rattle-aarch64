# A library as a static archive

`rattle link --unproved --relocatable` writes a library's code, its runtime and its tables as one relocatable AArch64 object. `ar` makes an archive of it, and the C compiler alone links a program against it.

On ARM64 Linux, with a compiler that has `--relocatable`:

    python3 -B rattle/compiler/backend/aarch64/hosted/archive/check.py --rattle RATTLE --library source

It builds [`sum.rt`](sum.rt), one exported function, at each level twice and compares object and archive byte by byte. It lists the object's relocations and refuses a kind that the writer doesn't write. It links [`main.c`](main.c), runs it, and reads the number of threads from `/proc/self/status` while the function runs: one, so the library starts no worker. Two controls fail: a call's relocation changed to another kind is found, and with the exported symbol made local `cc` doesn't link.

What is proved: the writer of the object, [`../src/relocatable.rt`](../src/relocatable.rt), can't overflow, index out of bounds or panic. It isn't proved that the ELF file it writes is right, or that it means what the linked program means. No theorem covers a library.

Limits: AArch64 Linux only, glibc, no image. The object needs `mprotect`, `exit` and six `pthread` functions of the C library. Its stacks and threads are the hosted runtime's, so a call from a thread that the library hasn't seen maps memory.
