<a id="rattle-arm64"></a>
[![Rattle ARM64. Native compilers for Apple Silicon and Linux.](macos/web/share.png)](https://parasxos.github.io/rattle-arm64/)

**Rattle ARM64** brings [Rattle](UPSTREAM.md), a Rust-like language with machine-checked contracts, to Apple Silicon and ARM64 Linux.
On a Mac, [change a running app and keep its state](https://parasxos.github.io/rattle-arm64/scorekeeper.html). On Linux, [inspect the proof for a compiled program](https://parasxos.github.io/rattle-arm64/proof.html).

<a id="linux-and-apple-silicon"></a>
<a id="apple-silicon"></a>

## Run your first program

**On Apple Silicon**, use macOS 26 or newer, Homebrew and the Xcode Command Line Tools.

```sh
brew install parasxos/tap/rattle-arm64
sample="$(brew --prefix rattle-arm64)/libexec/examples/hello.rt"
rattle-mac "$sample" -o "$(mktemp -d)/hello" --run
```

Look for `Program MIR checked` and `Hello from ARM64`. [Version 0.4.2](https://github.com/parasxos/rattle-arm64/releases/tag/v0.4.2) checks the program’s intermediate representation by default. [See a proof pass and a test fail on the same program](community/mac-comparison/first-build.md).

[Try it on a live app](https://parasxos.github.io/rattle-arm64/scorekeeper.html#play). Change a win from 10 points to 20, rebuild, then undo. Your score survives both changes.

**On ARM64 Linux**, [build and run hello](ARM64.md#build-the-compiler-and-run-hello) or [reuse a pinned compiler](community/reuse/README.md).

[What did you build?](https://github.com/parasxos/rattle-arm64/issues/new?template=build.yml) A working command or the first error helps us reproduce your result.

[Run it in GitHub Actions](setup-rattle/README.md) · [Run `rattle-mac test` in a Maraca starter](community/maraca/README.md) · [Call Rattle from Python on Linux](community/fibonacci/README.md)

| Platform | Start here | Try next |
| --- | --- | --- |
| Apple Silicon | [Mac guide](macos/package/dev/README.md) | [Change a live scorekeeper](macos/package/dev/live/README.md) |
| ARM64 Linux | [Explore the backend](rattle/compiler/backend/aarch64/PORT.md) | [Check the proof for `cat`](ARM64.md#the-proof-about-one-executable) |
| Any browser with WebAssembly | [Change a function](https://parasxos.github.io/rattle-arm64/#demo) | [See how the demo works](macos/web/README.md) |

Use trusted code only. Rattle has not been security audited. [Proofs for specific Linux executables](arm64-evidence/dr/cases/README.md) do not cover arbitrary builds or Mac binaries.

## Try Rattle in your browser

[Edit a Rattle function](https://parasxos.github.io/rattle-arm64/#demo) and see its output for 64 inputs. Bit Loom compiles a subset of the language to WebAssembly without checking proofs.

[52-second demo](https://parasxos.github.io/rattle-arm64/bit-loom.mp4) · [Meetup kit](https://parasxos.github.io/rattle-arm64/meetup.html) · [Contribute](CONTRIBUTING.md)

<a href="https://parasxos.github.io/rattle-arm64/#demo">
  <picture>
    <source media="(prefers-reduced-motion: no-preference)" srcset="macos/web/bit-loom.gif">
    <img src="macos/web/bit-loom.png" alt="Try Bit Loom. At input 42, switch among Folds, Stairs and Weave to see each result in binary.">
  </picture>
</a>

## Bring a result

[Have a Raspberry Pi 4?](https://parasxos.github.io/rattle-arm64/compare.html#hardware) · Help Morten and Paris compare memory ordering on one board. The first check needs 64 bit Linux and a C compiler.

[Eight bytes too far](https://parasxos.github.io/rattle-arm64/slots.html) · Move one ARM64 store from −256 to −264 bytes. Compare the instructions with [Christopher Owen’s compiler](https://github.com/parasxos/rattle-arm64/issues/33).

[Which 7 wins?](https://parasxos.github.io/rattle-arm64/seven.html) · [Run seven comparisons with Rattle](https://parasxos.github.io/rattle-arm64/seven.html#rattle) and change one operator to make the first test fail.

[Where will it return?](https://parasxos.github.io/rattle-arm64/return.html) · Shift the saved return address in a copy of [cmdaniel’s M4 Max recording](community/m4-max/README.md). Does the jump change?

[Compare hardware results](https://parasxos.github.io/rattle-arm64/compare.html#hardware) · [Share a result](https://github.com/parasxos/rattle-arm64/issues/new?template=result.yml) · [Compare 35 saved cases](community/README.md#try-it) · [Propose an experiment](https://github.com/parasxos/rattle-arm64/issues/new?template=proposal.yml)

---

An independent [Rattle](https://github.com/anthropics/rattle) community founded and led by [Paris Moschovakos](https://github.com/parasxos). [Platform guides](PLATFORMS.md) · [Integration](INTEGRATION.md) · [Apache 2.0](LICENSE) · [Notices](NOTICE)

<a id="original-rattle-documentation"></a>
<a id="overview"></a><a id="demos"></a><a id="rattle"></a><a id="antt"></a><a id="the-formal-x86-processor-model"></a>
<a id="getting-started"></a><a id="security-considerations"></a><a id="open-questions"></a><a id="acknowledgments"></a><a id="license"></a>

[Original x86-64 documentation](UPSTREAM.md) · [Security considerations](UPSTREAM.md#security-considerations) · [Acknowledgments](UPSTREAM.md#acknowledgments)
