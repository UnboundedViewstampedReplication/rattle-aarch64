# Where does a single frame store stop working?

Christopher Owen's [reach proof and tests](https://github.com/christopherowen/rattle-arm64/commit/528707c61f77866d48c2694de77add4d24a9acfb)
and [Homes.antt](https://github.com/christopherowen/rattle-arm64/blob/528707c61f77866d48c2694de77add4d24a9acfb/rattle/ports/arm64/tests/programs/Homes.antt)
inspired this question. Can a 64-bit store reach 256 bytes below the
frame pointer, and what happens one aligned slot farther down?

From the repository root on AArch64 Linux with Bash, GCC and GNU binutils,
run `bash community/stack/run.sh`. No Rattle build is needed.
For a container run, substitute your own local Linux ARM64 image
with those tools for `rattle-arm64:latest` below.

```sh
docker run --pull=never --rm --network none \
  --mount "type=bind,source=$PWD/community/stack,target=/stack,readonly" \
  --workdir /stack --entrypoint /bin/bash rattle-arm64:latest run.sh
```

## Observed in a Linux ARM64 VM

Linux 7.0.14-linuxkit, GNU binutils 2.42. The words below come from the
linked executable. Each run uses a fresh 48-slot scratch array with a
distinct guard value in every slot. The two leaf functions preserve the
caller's frame pointer and temporarily point X29 at slot 40.

| Offset | Sequence | Words | Result |
| --- | --- | --- | --- |
| −256 | `stur x1, [x29, #-256]` | `f81003a1` | Slot 8 written, 47 guards intact |
| −264 | `stur x1, [x29, #-264]` | None | GNU assembler rejected the offset, allowed range −256 through 255 |
| −264 | `sub x10, x29, #264` then `str x1, [x10]` | `d10423aa f9000141` | Slot 7 written, 47 guards intact |

This independent experiment checks the assembler's rejection and two
instruction sequences on one input each. It does not run Owen's compiler,
test its generated code or establish a proof.
