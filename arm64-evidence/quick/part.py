# SPDX-License-Identifier: Apache-2.0
"""What the classes of operations share: a list of functions, and how each is run."""

BITS = {"i8": 8, "i16": 16, "i32": 32, "i64": 64, "isize": 64, "i128": 128,
        "u8": 8, "u16": 16, "u32": 32, "u64": 64, "usize": 64, "u128": 128}
SIGNED = [t for t in BITS if t[0] == "i"]
UNSIGNED = [t for t in BITS if t[0] == "u"]


def least(t):
    return -2 ** (BITS[t] - 1) if t in SIGNED else 0


def most(t):
    return 2 ** (BITS[t] - 1) - 1 if t in SIGNED else 2 ** BITS[t] - 1


def literal(t, value):
    if value == least(t) and t in SIGNED:
        return f"{t}::MIN"
    return f"{value}{t}" if value >= 0 else f"({value}{t})"


def edges(t):
    """The values where an operation on this type is likely to go wrong."""
    bits, low, high = BITS[t], least(t), most(t)
    half = 1 << (bits // 2)
    values = [0, 1, 2, 3, 5, 10, half - 1, half, half + 1, half // 2, high // 2, high // 2 + 1, high - 2, high - 1, high,
              high // 3, high // 3 * 2, 127, 128, 255, 256, 32767, 32768, 65535, 65536, 2**31 - 1, 2**31, 2**32 - 1, 2**32]
    if t in SIGNED:
        values += [-it for it in values] + [low, low + 1, low + 2, low // 2, low // 2 - 1]
    return sorted({it for it in values if low <= it <= high})


class Base:
    about = ""

    def __init__(self):
        self.items, self.runs, self.names, self.traps = [], [], [], []

    def item(self, text):
        self.items.append(text)

    def function(self, name, signature, body):
        """`signature` is `(a: T) -> R`. The name has to be new."""
        assert name not in self.names, name
        self.names.append(name)
        self.items.append(f"#[inline(never)]\nfn {name}{signature} {{\n    {body}\n}}\n")

    def run(self, text):
        self.runs.append(text)

    def trap(self, label, code):
        self.traps.append((label, code))
