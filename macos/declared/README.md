# Declared C functions

[declarations.rt](declarations.rt) is the one list of C functions that the Mac checks of declared
builds use, with [callee.c](callee.c) as their C side. `getpgid` is libSystem's. A contract in the
list is an assumption: nothing proves that C keeps it.
