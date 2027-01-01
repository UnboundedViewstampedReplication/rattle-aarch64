# What the baseline program theorem covers

`coverage` walks the MIR of every function of every crate, called or not, and lists what keeps a
build out, each with its function and its reason, in two lists. `theorem` holds why AArch64's
baseline program theorem isn't about the build. `stricter` holds what the theorem's condition
allows and this report leaves out of its printing subset: a thread's start and a `pread`.

The contract is about the first list alone: if it is empty, the program meets the theorem's
condition on calls (`IsPlain`). It rests on `plain::unplain_call`, the filter that the build itself
uses.

```
bazel test --define=a64_logic=on //compiler/backend/aarch64/coverage:coverage_test //compiler/backend/aarch64/coverage/tests:coverage_tests_run
```

Limits:

- That the build is optimized, or has tables or foreign object files of its own, is what the caller
  says. The MIR doesn't show it.
- An empty list is not a proof about a Mac executable. No theorem speaks of its translation or of
  the macOS calls behind each Linux call.
- No command of the compiler calls this yet.
