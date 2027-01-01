# SPDX-License-Identifier: Apache-2.0
"""The atomic operations under test, and what each has to do.

A cell is one function: an operation on one type in one form of storage,
with one ordering. `apply` is the reference for its result. It is written
from the definitions of the operations and shares no code with a compiler.
"""

from typing import NamedTuple

INTEGERS = {"u8": 8, "u16": 16, "u32": 32, "u64": 64, "usize": 64,
            "i8": 8, "i16": 16, "i32": 32, "i64": 64, "isize": 64}
WIDTHS = {**INTEGERS, "bool": 8, "ptr": 64}
ATOMIC = {t: "Atomic" + t.capitalize() for t in INTEGERS} | {"bool": "AtomicBool", "ptr": "AtomicPtr<u8>"}
RUST = {**{t: t for t in INTEGERS}, "bool": "bool", "ptr": "*mut u8"}

FORMS = ("pointer", "static", "slice", "field", "local", "private")
ORDERS = ("rlx", "ra", "sc")
EVERY = ("load", "store", "swap", "compare_exchange", "compare_exchange_weak", "fetch_update")
BITS = ("fetch_and", "fetch_nand", "fetch_or", "fetch_xor")
OPERATIONS = {**{t: (*EVERY, "fetch_add", "fetch_sub", *BITS, "fetch_max", "fetch_min") for t in INTEGERS},
              "bool": (*EVERY, *BITS, "fetch_not"), "ptr": EVERY}

MASK = 2**64 - 1


class Cell(NamedTuple):
    form: str
    type: str
    operation: str
    order: str

    @property
    def name(self):
        return f"{self.type}_{self.operation}_{self.order}"


def cells(form):
    return [Cell(form, t, op, order) for t in WIDTHS for op in OPERATIONS[t] for order in ORDERS]


def is_signed(t):
    return t.startswith("i")


def wrap(t, value):
    """The value of `t` with the low bits of `value`."""
    value &= 2 ** WIDTHS[t] - 1
    return value - 2 ** WIDTHS[t] if is_signed(t) and value >> (WIDTHS[t] - 1) else value


def word(value):
    """What `value as u64` gives."""
    return int(value) & MASK


def edges(t):
    if t == "bool":
        return [0, 1]
    if t == "ptr":
        return [0, 8, 4096, 2**47 - 1, 2**64 - 1, 2**64 - 6]
    low = -2 ** (WIDTHS[t] - 1) if is_signed(t) else 0
    return [0, 1, 37, low + 2 ** WIDTHS[t] - 1, low, wrap(t, ~5)]


def inputs(t):
    """The first value, the operand (or the expected value), and the new value."""
    if t == "bool":
        return [(start, a, b) for start in (0, 1) for a in (0, 1) for b in (0, 1)]
    e = edges(t)
    return [(start, a, e[(i + j + 1) % len(e)]) for i, start in enumerate(e) for j, a in enumerate(e)]


def apply(t, operation, old, a, b):
    """What memory holds after the operation, what it returns, and whether it writes."""
    both = {
        "swap": lambda: a,
        "fetch_add": lambda: old + a,
        "fetch_sub": lambda: old - a,
        "fetch_and": lambda: old & a,
        "fetch_nand": lambda: 1 - (old & a) if t == "bool" else ~(old & a),
        "fetch_or": lambda: old | a,
        "fetch_xor": lambda: old ^ a,
        "fetch_max": lambda: max(old, a),
        "fetch_min": lambda: min(old, a),
        "fetch_not": lambda: 1 - old,
    }
    if operation == "load":
        return old, word(old), False
    if operation == "store":
        return a, 99, True
    if operation in both:
        return wrap(t, both[operation]()), word(old), True
    # These say whether they wrote: twice the old value, and one more if they did not.
    is_written = old != a if operation == "fetch_update" else old == a
    return b if is_written else old, (2 * word(old) + (not is_written)) & MASK, is_written


# ---- The guards: plain words that the function reads and writes on either side of the operation.
GUARDS = (5, 7, 11, 13)


def finished(result):
    """What the function leaves in the guards, and what it returns."""
    return (6, 7, 11, result), (7 * 3 + 11) & MASK


def digest(values):
    total = 0
    for value in values:
        total = (total * 31 + word(value)) & MASK
    return total


def expected(cell):
    """The digest that the program prints for the cell."""
    seen = []
    for start, a, b in inputs(cell.type):
        last, result, _ = apply(cell.type, cell.operation, start, a, b)
        guards, returned = finished(result)
        seen += [returned, guards[0], guards[3], last]
        if cell.form in ("slice", "field"):
            seen += [1, 1]
    return digest(seen)
