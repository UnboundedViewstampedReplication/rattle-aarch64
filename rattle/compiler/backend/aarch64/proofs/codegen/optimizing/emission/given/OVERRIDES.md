# What differs from x86-64's `emission/given`

AArch64's emission theory gives where the pool is and how the loaded code behaves (`IsAssembled.pool`, `.lies`), where
x86-64's reads both from `o3_bytes`' `Relocated`.

- `lemmas/Theorem.antt`: `assembled_provides` stands for `relocated_provides`; the pool ends below 2^48.
- `lemmas/Joined.antt`: takes the pool's place and the provision from `IsAssembled`.
