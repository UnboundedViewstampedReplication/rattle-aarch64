# The Mac theorem for a Quick build

    bazel test --define=a64_logic=on --define=a64_assembler=on \
        //compiler/backend/aarch64/proofs/refinement/macquick:macquick_test

`specs/Quick.antt` carries the Mac theorem to the objects that a Quick build links for a single-threaded
program. `HasQuickForm` names what it takes of one build: the objects, what the driver ensures of them
(`AreBuiltFast`), the source that the specialized program was made from (`built.specializes`), and what `link`
ensures of the file (`can_link`, `linked`). The lemmas for the Mac turns are the ones for O3.

- `mac_follows_quick`: every finite run of the Mac turns keeps soundness and shows a run. A finite run is
  related to the specialized program; that this one stands in for the source as written is proved for whole
  fair behaviours only.
- `mac_fair_quick`: a fair run does only what the source as written may do. Fairness is a premise, the calls
  that may block are `may_hang`, and neither termination nor the existence of such a run is claimed.
- `mac_witness_quick`: one host, launch and process of the model meet the premises about the launch. It is no
  launch that macOS was seen to make.

## The optimizing generator's builds

`specs/BuiltBeside.antt` has `mac_follows_beside`: the same Mac lemma for a build at `-O3`, whatever copies it
made. It takes the `HasCompiledFormBeside` and the stand-in of the program that the MIR optimizer was given,
both of which the source of the compiler's `build` ensures (`HasForm`). Its premises about safety and the host
are of that program. `mac_follows_built_beside` takes them from `HasForm`, and `mac_fair_built_beside` says of
the same build that a whole fair run is a behaviour of that program.

## Premises

The finite prefix theorem takes, of the source as written and of one build:

- the source: closed (`IsClosed`), plain (`IsPlain`) and safe (`IsSafe`, a theorem about it, not about the file);
- the host: it suits the source (`IsHost`) and has no vDSO;
- the loader: the process, host and launch are a `MacLaunch` of the file's words, with all that
  [the O3 theorem's README](../macrun_theorem/README.md) assumes of the loader, the writer of the Mac file, the
  operating system and the CPU;
- table space: the tables lead to the instances that `AreBuiltFast` declares (`are_instances`,
  `keeps_declared`), and no more is assumed of the space that holds them;
- statics: no premise of their own, they are what `AreBuiltFast` says the objects hold;
- foreign code: only the `foreign` declarations that `AreBuiltFast` takes. Nothing is claimed of code that
  the file does not hold.

`mac_fair_quick` takes the same, and its run is fair (`FairMacRun`).

## Not claimed

Nothing about a finite run's relation to the source as written. Nothing about the Mac file: what is proved of
it is a separate theorem, `IsMacFile` in `../../../macos/writer`, for that writer's files only. No driver publishes a `HasQuickForm`: that its parts hold of a given build is taken.
