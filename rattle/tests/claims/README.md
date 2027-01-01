# Claims that rest on the library's contracts

Each program states what its result is, and proves it from the library's proved contracts: a proof of the program's
contract, not a theorem about the executable.
`NAME_wrong` is the same program with one planted mistake, which the proof has to refuse with the line in its
`expected.txt`.

| Program | Contract used | What is claimed | Planted mistake | Refused with |
|---|---|---|---|---|
| sorting | `sort_unstable` | the first element is at most the last | the comparison reversed | `goal returns, line 11 : ⟦result ≡ true⟧` |
| searching | `sort_unstable`, `binary_search` | the found index holds the value | reads index 0 instead | `goal returns, line 14 : ⟦result ≡ true⟧` |
| parsing | `parse::<u16>` | "8080" reads as 8080 | expects 8088 | `it.parse.result` = `Ok 8080` |
| copying | `clone_from_slice` | the copy holds the source's bytes | compares with the wrong byte | `goal returns, line 11 : ⟦result ≡ true⟧` |
| mapping | `HashMap` | a key keeps its value after another is inserted | the two keys may be equal | `goal returns, line 17 : ⟦result ≡ 42⟧` |

Only parsing needs a proof by hand (`proofs/Lib.antt`).

`bazel test //tests/claims/...` proves and runs the five; `bazel build //tests/claims/NAME_wrong:NAME` has to fail.
`check.sh` runs the `theorem` step only, against contracts that are already built: the library isn't proved again,
and there is no verdict, so this says nothing about an executable. On aarch64-linux, a verdict's theorem is about
the program's MIR.

    LIB=WORKSPACE/rattle/bazel-bin nice -n 19 bash check.sh

`WORKSPACE/rattle` is a tree where Bazel has built the library's contracts and `//bazel:checked_linux_logic`.
