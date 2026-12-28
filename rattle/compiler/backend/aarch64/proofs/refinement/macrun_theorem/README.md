# The Mac theorem

    bazel test --define=a64_logic=on --define=a64_assembler=on \
        //compiler/backend/aarch64/proofs/refinement/macrun_theorem:macrun_theorem_test

`specs/Exists.antt` shows that the premise about the launch is not empty. For an accepted image there is a
process of the model's `execve` that meets `MacLaunch` (`mac_launch_exists`), and its host and launch meet `IsHost`
for a source without AVX-512 (`host_is`). This is no launch that macOS was seen to make.

One premise is left beside the accepted build: the source takes no AVX-512 (`host_is`). Every arm64 build meets it,
since the command line refuses that processor for any target but x86-64.

`specs/Witness.antt` applies both to what a driver builds (`mac_witness_built`): for the file of an accepted O3 build,
one host, launch and process meet every premise about the launch. A witness is not an observed launch by macOS. A
placement under 4096 or past 2^47 has no `MacLaunch` (`specs/Launch.antt`).
