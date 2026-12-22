# What differs from x86-64's text

The files of this package that are real files beside the x86-64 crate's, with the same relative paths. Each is a whole-file copy with only the named lines edited.

<!-- addresses.py: begin -->
- `src/Encoding.antt`: generated: `2 ^ 47` is `2 ^ 48` on 3 lines (an address bound: user space is 48 bits, B.4), and no other line differs from x86-64's `abi/tables/model/src/Encoding.antt`. <!-- sha256 9ba78f8906f58e085c36981e8bf97ee4e7c2457be907ec360f9befdbb86cfd33 -->
- `src/Executable.antt`: generated: `2 ^ 47` is `2 ^ 48` on 3 lines (an address bound: user space is 48 bits, B.4), and no other line differs from x86-64's `abi/tables/model/src/Executable.antt`. <!-- sha256 f413d30ba686d515e86cc3b6960a6da92f014cee385c06c9e38c0fa2a49cdf61 -->
- `src/Proofs/Numbers.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits, B.4), and no other line differs from x86-64's `abi/tables/model/src/Proofs/Numbers.antt`. <!-- sha256 dee99f2dd1f34ff47cb5789d2a3c5d58adc47f6678bafc5645b78b7515aa728b -->
- `src/Reads.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits, B.4), and no other line differs from x86-64's `abi/tables/model/src/Reads.antt`. <!-- sha256 d626ec53450e9022f1c0f5f3a8c434dc30b22666e05a573fe89521e8c5460e6f -->
<!-- addresses.py: end -->
