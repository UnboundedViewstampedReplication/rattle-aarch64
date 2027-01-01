# Tagged Linux calls

This AnTT project links three flag adapters to MIR exchanges and the
descriptor table for one completed request and reply at a time.

| Routine | AArch64 call | svc tag | Adaptation |
| --- | ---: | ---: | --- |
| openat | 56 | 257 | Restore the flags in argument 2 |
| pipe2 | 59 | 293 | Restore the flags in argument 1 |
| fcntl_getfl | 25 | 72 | Require command 3 and convert a successful reply |

[Adapter](src/Adapter.antt) proves that exchanging the pairs at bits 14
through 17 is an involution and preserves unsigned 32-bit bounds. Its six
success and failure theorems identify the MIR exchange, check
`linux_calls` input and reply permissions, derive the actual operand
footprint and construct a `RattleLinuxDescriptors.Table.Runs` proof.
A successful open requires a legal path, mode and flags, and a fresh
descriptor. A successful pipe requires eight output bytes naming two
distinct fresh descriptors. Its proof takes both descriptor actions
between request and reply. The query and all three errno cases take
no descriptor actions. Raw errno values from −4095 through −1 pass
through unchanged.

[Witness](src/Witness.antt) uses the generated AArch64 Linux `Arg` type.
It checks the argument shapes and labels and connects them to the
adapter. The [instruction proofs](../README.md) separately check the
register values passed to the kernel. These local claims assume an
already formed argument list, ordinary completed replies, descriptor
freshness on allocation and the stated buffer permissions. They do
not derive these hypotheses from arbitrary machine executions.

## Production boundary

The `absent` theorem checks the unchanged production
[ReadBack](../../../../../rattle/compiler/backend/aarch64/proofs/refinement/linux/specs/ReadBack.antt).
For any arguments, calls 56, 59 and 25 with nonordinary arguments yield
`none`. Its only translation row is 48. In the production
[observer](../../../../../rattle/compiler/backend/aarch64/proofs/refinement/linux/specs/Observe.antt.patch)
the trailing label therefore remains in the list and fails the ordinary
argument check. The local adapter handles these cases separately.
Whole-process refinement for them remains outside `IsPlain`.

## Replay

From the repository root with Linux build tools, Python 3, GNU patch
and AnTT, run

```sh
ANTT=/path/to/antt arm64-evidence/ow/services/proof/adapter/check.sh
```

The runner verifies the locked model files and regenerates the AArch64
user model in a temporary directory. It mounts the unmodified readback
source and omits the unused CPU execution mount. It checks all project
modules without a cache. See [the recorded result](checked.txt).
