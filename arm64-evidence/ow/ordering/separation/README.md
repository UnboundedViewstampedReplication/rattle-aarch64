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
| 17.8 | [Buffered](src/Buffered.antt) covers pending stores at any queue position across arbitrary finite prefixes. [Handover](src/Handover.antt) derives drainage, exclusion and reuse at changed region bytes. [Transfer](../../theory/bridge/Transfer.antt) proves ordering for chains of actual release/acquire observations in the ARM byte model. |
| 17.9 | [linked_prefix](../apart/README.md) combines reachability, actual next actions and kernel waits from [the linked start](src/Prepared.antt). [Enabled](src/Enabled.antt) and [Waiting](src/Waiting.antt) transport the invariant to the original process, including retry and hidden kernel fill cases. |

## Boundaries

The production thread model uses store buffers. Its invariant applies at
every live finite prefix, with no fairness or termination claim. A
pending store can be touched by a different thread only with nonplain
rights. Region release and reuse use the production handover protocol.

The separate ARM execution theorem takes a nonempty chain in which each
acquire reads the release of a different thread. It derives the order
of the data accesses on either side. A new read sees the published
write or one later in coherence. A new write cannot precede it. The
result also covers returns to the same thread. It does not derive
a signal from an arbitrary syscall or an unsynchronized region change.
Relating every compiled weak execution to the verified process is the
separate simulation obligation in OW35.

## Check

Use the repository's AnTT checker on Linux from this directory.

```sh
for module in Ordinary Retire Wait Reach Enabled Waiting Buffered Handover Prepared; do
  antt check -j 4 "src/$module.antt" || exit 1
done
```

[Check output](check.txt) records scoped checks with the normal cache
and native extensions enabled. The ordinary module was initially checked
as the project entry point and moved unchanged to Ordinary.antt.
The retirement and wait checks imported it under that name.

For the [ARM transfer check](../../theory/bridge/transfer.txt) use the
[ordered proof view](../../theory/allowed.sh) with its ARMSuffices
module. Copy Transfer.antt next to ARMSuffices.antt under
`bootstrap/proof/src`, add `pub mod Transfer` to that directory's
Lib.antt and run `antt check -j 3 bootstrap/proof/src/Transfer.antt`
from the view's rattle directory. The transfer proof uses only that
production specification with its module prefix adapted.
