# What differs from x86-64's text

The files of this package that are real files beside the x86-64 crate's, with the same relative paths. Each is a whole-file copy with only the named lines edited.

<!-- addresses.py: begin -->
- `lemmas/Statics.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits, B.4), and no other line differs from x86-64's `codegen/common/linking/lemmas/Statics.antt`. <!-- sha256 845b72f38aedce128e2cdf0f212629d7dff337e641a560c15408212196293966 -->
- `lemmas/Values.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits, B.4), and no other line differs from x86-64's `codegen/common/linking/lemmas/Values.antt`. <!-- sha256 3636d140e1c51174ec18690184537b668afa00ed47340205fc503b177d368185 -->
<!-- addresses.py: end -->
