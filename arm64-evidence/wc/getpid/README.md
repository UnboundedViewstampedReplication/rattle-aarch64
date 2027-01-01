# A modeled Mac process through `getpid` and exit

The process asks for its process ID and exits with status 0. The MIR program
is `fn main() -> u8 { getpid(); exit_group(0) }`, written with the two system
calls as MIR's intrinsic. This is a proof about a model on the repository's
A64 decoder and MIR semantics. Nothing here ran on a Mac.

| Theorem | Statement |
| --- | --- |
| [`getpid_then_exit`](../src/GetpidAllowed.antt) | Every run of the process in which the system answers is a behavior that MIR allows. |
| [`exits_0`](../src/GetpidAllowed.antt) | From some time on such a run has ended with status 0, having made the one request and got the one reply. |
| [`example_allowed`](../src/GetpidCases.antt) | The premises hold together: an image with the words, a gate that keeps the rules and a run that gets the reply 7. |

The premises, by name:

| Premise | Says |
| --- | --- |
| `Entered` | The image has the seven fetched words from the address where `main` starts, the code ends below 2^64 and SP is a multiple of 16. |
| `Rules.asks` | At the first `svc` place, with 172 in X8, the gate takes the request. |
| `Rules.answers` | Until it replies, it waits. It goes back to the next word with the reply, a signed word, in X0, and X30 and SP as they were. |
| `Rules.quits` | At the second place, with 94 in X8, the process ends with the low byte of X0. |
| `Responds` | At some time the reply has come. |

The rules are in [SystemGate](../src/SystemGate.antt). They stand for the
branch that the Mac file has in place of each `svc`, its stub, the host's gate
and libSystem. Nothing about those is proved. A reply changes nothing that
the rules don't name, but the model lets the gate change every other register
and memory, and this program reads neither.

Words from the compiler are those that Rattle links for
`std::os::linux::getpid` and `exit_group`: `mov x8, #172`, `svc #0`,
`mov x9, x0`, `ret` and `mov x8, #94`, `svc #0`. The three words of `main`,
`bl`, `mov x0, #0` and `bl`, were written by hand: the compiler's `main` has a
frame and calls the two functions through their frames, which this does not
cover. The words are listed in the proof, not read from a built file.

From the view described in [the parent README](../README.md), with a built
checker:

```sh
ANTT=/path/to/antt bash ../arm64-evidence/wc/getpid/check.sh
```

It checks from an empty cache, then that the checker refuses a run that ends
with status 1, a MIR program that exits with 1 and a word that sets the status
to 1.
