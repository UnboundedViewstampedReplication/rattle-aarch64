# Contributing to Rattle ARM64

You can contribute a measurement, a counterexample, a proof or a change to
the compiler. A result from another implementation is welcome. Keep the
code in your own repository if you prefer.

## Choose a first contribution

[Share a build or a blocker](https://github.com/parasxos/rattle-arm64/issues/new?template=build.yml).
Tell us which command worked on your project or where you got stuck.
If you try another commit, add the second result in the same issue.

[Two builds chose the second input on a tie](https://github.com/parasxos/rattle-arm64/issues/82).
Can [your compiler](community/maximum/README.md#try-another-compiler) choose the first?
One command runs all seven cases. You can contribute the output without
building Rattle or writing code.

[cmdaniel’s M4 Max recording](community/m4-max/README.md) agreed with
the M2 Max in all 34 steps after accounting for address changes. On a
different Apple chip, [record the same instructions](community/README.md#apple-silicon)
and share the first difference or the two output files.

| If you have | Try | What to share |
| --- | --- | --- |
| A compiler | [Run seven maximum cases](community/maximum/README.md#try-another-compiler) | The instructions that pick the result, including when both inputs are equal |
| Python and a model or emulator | [Compare a prediction](community/README.md#compare-another-model) | How many cases ran, which were skipped and the first difference |
| A Linux ARM64 machine | [Record 35 instructions twice](community/README.md#record-on-linux-arm64) | CPU, kernel, both recordings and whether they agree |
| An Apple Silicon Mac | [Repeat the Mac experiment](community/README.md#apple-silicon) | Chip, macOS version, observed outputs and any discrepancy |
| A benchmark or a proof | [Propose a collaboration](https://github.com/parasxos/rattle-arm64/issues/new?template=proposal.yml) | Inputs, assumptions, what counts as success and a way to reproduce it |

[Report a result](https://github.com/parasxos/rattle-arm64/issues/new?template=result.yml)
even if your run failed. A single reproducible disagreement is useful.
Include a public link to the exact revision and commands. Remove credentials,
machine names and private paths from logs before posting.

### Contribute from your own repository

A measurement, model result or proof does not need a fork or pull request.
Publish the exact revision in your own repository, then open a result issue
that links it and gives the smallest command needed to reproduce the claim.
Your project keeps its own maintainers, release process and technical
decisions. Linking a result here gives credit and comparability; it does not
transfer ownership, assign a role or imply endorsement.

For code changes, link a focused commit or patch from
[an issue](https://github.com/parasxos/rattle-arm64/issues/new/choose).
Describe the behavior before and after the change and include the smallest
check that distinguishes them. Keep third party notices and identify any
new dependencies. See the [license](LICENSE) and [notices](NOTICE).
Maintainers integrate directly on [main](INTEGRATION.md).

## How decisions and credit work

[Paris Moschovakos](https://github.com/parasxos) founded the Rattle ARM64
community and leads technical decisions for this repository. Technical
leadership of the Apple Silicon and formal verification efforts is open
to collaborators. Anyone interested can start with one reproducible result
and [propose the work they want to lead](https://github.com/parasxos/rattle-arm64/issues/new?template=proposal.yml).

Propose shared tests in public. State the question, fix the inputs and
agree on what to measure before comparing results. Each project controls
its implementation and releases. A shared specification changes by agreement
of its participating maintainers. If implementations need different rules,
publish the differences and give each variant its own version.

Link the original work and credit the people who designed the cases, ran
the experiment and checked the result using their preferred public names.
Distinguish a proposal from an agreed role. Publishing a result here does
not imply affiliation or endorsement.
