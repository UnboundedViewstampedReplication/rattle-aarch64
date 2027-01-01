# What differs from x86-64's text

The files of this package that are real files beside the x86-64 crate's, with the same relative paths. Each is a whole-file copy with only the named lines edited.

<!-- addresses.py: begin -->
- `specs/Builtins/Memory.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), 1 of them with more than the number (the fourth column of `addresses.tsv`), and no other line differs from x86-64's `codegen/common/tracking/specs/Builtins/Memory.antt`. <!-- sha256 228968c39c5c8d6da05fd8206859defd4e85ab85d62260baf1496a169469c6e0 -->
- `specs/Known.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), 1 of them with more than the number (the fourth column of `addresses.tsv`), and no other line differs from x86-64's `codegen/common/tracking/specs/Known.antt`. <!-- sha256 b4dd1ea401f8a80460839824fe7899bf1f3f8e56bbd8ec80ceef30f7a4ed7f3c -->
- `specs/Reading/Builtins/Finding.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), and no other line differs from x86-64's `codegen/common/tracking/specs/Reading/Builtins/Finding.antt`. <!-- sha256 726807275fe2d4b61e6433e6d4ae138dd655ac3e5bf7817c938ea6f161a4388a -->
<!-- addresses.py: end -->

Differences beyond the address bounds above:

- `specs/Shared/Wrapper.antt`: edited: the frame is made by `EnterFrame` and closed by `LeaveFrame`, since the
  return address is in the link register; `rsp` moves only to multiples of 16, so a buffer is rounded to 16
  (`buffer_size`, `TakeBuffer`), the storage's start is rounded down before `rsp` takes it (`TakeChain`) and
  `MakeRoom` takes two words at a time; the list is at `rsp - 16` of the entry. `Forward` is x86-64's and is
  right only with `EnterFrame`, which puts the entry's `rsp` at `rbp + 16`, where the first stack argument is.
