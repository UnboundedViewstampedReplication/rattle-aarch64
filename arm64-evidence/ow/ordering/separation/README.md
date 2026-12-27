# OW17. Ordinary access separation

The [Linux pin theorem](../../theory/Pins.antt) covers reachable Linux
machine states. Ordinary user loads fall outside its read set. The proofs
here use the production AArch64 thread refinement to cover ordinary
actions, including instruction retirement. They import the existing
simulation invariant and permissions. No byte ownership certificate is
an input to the ordinary step proof.

| Part | Checked result |
| --- | --- |
| 17.1 | [Pins](../../theory/Pins.antt) excludes races on kernel pins according to the Linux machine's pin and yield rules. |
| 17.2 | [Ordinary.granted](src/Ordinary.antt) derives read and write authority from the ordinary action rule, including the image-only exit case. |
| 17.3 | [Ordinary.write_read](src/Ordinary.antt) forces the two thread IDs to coincide on a common written and read byte. |
| 17.4 | [Ordinary.write_write](src/Ordinary.antt) does the same for two writes. |
| 17.5 | [Retire.final_action](src/Retire.antt) recovers the actual permissions of the final action. An ordinary retirement gets the same access theorem. Any retiring read excludes a different ordinary writer. A retiring write excludes other readable locals or is an update leaving the observed byte unchanged. |
| 17.6 | [Wait](src/Wait.antt) excludes ordinary writes to any of the four futex bytes as the kernel checks them, and ordinary reads or writes to private timeout bytes at entry and during sleep. The shared futex word can change during sleep. |
| 17.7 | [Reach.reached](src/Reach.antt) constructs the simulation invariant for any nonended finite process prefix from safe, prepared main with empty initial buffers. It reconstructs the scheduling information along the path. |

The invariant in 17.7 is over the model's tidied state. It accounts for
kernel retries and can hide bytes being overwritten by a kernel service.
Relating that state to the actual actions and proving ownership across
reordering and reuse remain necessary for the full result.

## Check

Use the repository's AnTT checker on Linux from this directory.

```sh
for module in Ordinary Retire Wait Reach; do
  antt check -j 4 "src/$module.antt" || exit 1
done
```

[Check output](check.txt) records scoped checks with the normal cache
and native extensions enabled. The ordinary module was initially checked
as the project entry point and moved unchanged to Ordinary.antt.
The retirement and wait checks imported it under that name.
