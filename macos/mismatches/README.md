# Where a Mac differs from Linux

[run.py](run.py) shows each difference that the [proved run](../proved/README.md)
and the [unproved builds](../levels/README.md) saw, with a small program here
and a predicate that asks the running system whether to expect it.

```sh
python3 -B macos/mismatches/run.py "$kit"
python3 -B macos/mismatches/run.py "$kit" --control
```

| Case | Program | Linux | On the Mac | Expected where |
|---|---|---|---|---|
| chown | [chown.rt](chown.rt) | `true true` | stops at Linux call 54 | the 0.3.2 kit |
| name | [name.rt](name.rt) | `made` | error 84 | a name that isn't UTF-8 is refused |
| multicast | [multicast.rt](multicast.rt) | `true` | `false` | a send from 127.0.0.1 to a group gives `EADDRNOTAVAIL` |
| empty | [empty.rt](empty.rt) | `WouldBlock` | `received 0` | the 0.3.2 kit, where the system returns a receive of no bytes with nothing there |
| device | [device.rt](device.rt) | `259` | `770` | `/dev/null` is not device 1, 3 |
| dense | [dense.rt](dense.rt) | `true` | `false` | a new mapping goes above the last one |
| stubs | device.rt, `rattle-baseline` | builds | no room for the stubs after the code | the 0.3.2 kit |
| gate | device.rt, `rattle-mac` | builds | no room for gate stubs | the 0.3.2 kit |

The run fails if a difference that is expected no longer happens, and if a
program differs while no predicate holds. `--control` does each once.

* The Linux column is what Linux documents and what the upstream tests give
  there. These programs were not run on Linux.
* All predicates also ask for macOS. The kit is known by the digest of its
  `rattle-host`, since it names no version.
* The predicate of `dense` tells the systems apart. That the order of the
  mappings is the cause is not shown.
* `stubs` stands for the five programs that the 0.3.2 emitter refused: the same
  message, from a program that hits it in the same kit. `gate` is the native
  linker's refusal of that program, which the two runs didn't meet.
* Nothing here is proved. The programs are built without a proof.
