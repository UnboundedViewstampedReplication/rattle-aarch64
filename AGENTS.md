# Working with this repository

Use `main` for both Linux and macOS integration. Fetch the latest remote
commit before pushing. Preserve any concurrent changes and never force push.
Before a push, `python3 -B check-arm64.py` must pass. It takes seconds and compiles nothing.

Rattle is a Rust-like language whose contracts and proofs are written in AnTT, a proof assistant. Neither is Rust, Lean or Agda, so read the matching skill before you write any.

| To write | Read |
|---|---|
| Rattle code, contracts or proofs (`.rt` files, `specs/`, `proofs/`) | [skills/rattle/SKILL.md](skills/rattle/SKILL.md), then the one below |
| AnTT definitions or proofs (`.antt` files) | [skills/antt/SKILL.md](skills/antt/SKILL.md) |
| Anything on the ARM64 port: its commands, failures, a new system call | [skills/port/SKILL.md](skills/port/SKILL.md) |

The compiler has to be [built from source](rattle/README.md#building-from-source) first, which takes hours. Check for `rattle/build/rattle` before you start that.
