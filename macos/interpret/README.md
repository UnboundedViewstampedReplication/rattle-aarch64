# Interpreted MIR against native Mac runs

```sh
python3 -B macos/interpret/check.py "$PREFIX" --record result.json
```

`$PREFIX` is an installed kit with the hosted compiler. For each test program of
`rattle/tests` that is one file, uses the standard library and reads no input, the
check writes the MIR of the library and the program, interprets it, and builds and
runs it natively. A run that returns, exits or aborts must give the same output
and status as the native one. The record lists the interpreter's host calls, taken
from its source, and each program's result.

A call that the interpreter doesn't have stops the run, and the trace under the
message names the function that made it. A program that asks for its process id
checks this.

On macOS 27.3 (M2 Max), 41 programs: 40 the same and 1 stopped (it opens a file).
The interpreter does `read`, `write`, `report`, `clock_gettime`, `nanosleep` and
`exit_group`, on standard streams only: no files, processes or sockets. It
simulates the Linux calls that the Mac runtime translates, not libSystem itself.
