# SPDX-License-Identifier: Apache-2.0
"""A small AArch64 emulator for one thread of user code.

It knows the instructions that a compiler writes for integers, addresses,
branches and atomics, and stops with `Unknown` at any other. It says
nothing of memory order: it does one instruction at a time and tells the
caller which bytes each reads and writes.
"""

import functools

ONES = 2**64 - 1
XZR = 31


class Stop(Exception):
    """The program can't go on."""


class Unknown(Stop):
    pass


def bits(word, high, low):
    return word >> low & (1 << (high - low + 1)) - 1


def signed(value, width):
    return value - (1 << width) if value >> (width - 1) & 1 else value


def rotated(value, by, width):
    by %= width
    return (value >> by | value << (width - by)) & (1 << width) - 1


def mask_of(n, immr, imms, width):
    """The mask that a logical immediate or a bit field names, and a bit field's top mask."""
    length = (n << 6 | ~imms & 63).bit_length() - 1
    if length < 1:
        raise Unknown("a reserved immediate")
    element = 1 << length
    s, r = imms & element - 1, immr & element - 1
    one = rotated((1 << (s + 1)) - 1, r, element)
    top = (1 << ((s - r) % element + 1)) - 1
    whole = lambda part: sum(part << at for at in range(0, width, element))
    return whole(one), whole(top)


def extended(value, option, shift):
    width = 8 << (option & 3)
    value &= (1 << width) - 1
    if option & 4:
        value = signed(value, width)
    return value << shift & ONES


def shifted(value, kind, by, width):
    if kind == 0:
        return value << by & (1 << width) - 1
    if kind == 1:
        return value >> by
    if kind == 2:
        return signed(value, width) >> by & (1 << width) - 1
    return rotated(value, by, width)


class Machine:
    """`x[31]` is always 0, and `sp` is apart. `v` has the low 128 bits of each vector register."""

    def __init__(self):
        self.regions = []
        self.x, self.v = [0] * 32, [0] * 32
        self.sp = self.pc = 0
        self.nzcv = 0

    def add_region(self, start, data):
        self.regions.append((start, start + len(data), data))
        self.regions.sort(key=lambda it: it[0])

    def find(self, address, size):
        for start, end, data in self.regions:
            if start <= address and address + size <= end:
                return data, address - start
        raise Stop(f"no memory at {address:#x}, at the instruction {self.pc:#x}")

    def word(self, address, size):
        data, at = self.find(address, size)
        return int.from_bytes(data[at:at + size], "little")

    def put(self, address, size, value):
        data, at = self.find(address, size)
        data[at:at + size] = (value & (1 << 8 * size) - 1).to_bytes(size, "little")

    # A caller that traces overrides these two.
    def load(self, address, size):
        return self.word(address, size)

    def store(self, address, size, value):
        self.put(address, size, value)

    def before(self, word):
        """Is told of each instruction first."""

    def base(self, n):
        return self.sp if n == 31 else self.x[n]

    def put_base(self, n, value):
        if n == 31:
            self.sp = value & ONES
        else:
            self.x[n] = value & ONES

    def put_x(self, n, value):
        if n != XZR:
            self.x[n] = value

    def holds(self, condition):
        n, z, c, v = (self.nzcv >> i & 1 for i in (3, 2, 1, 0))
        it = [z, c, n, v, c and not z, n == v, n == v and not z, True][condition >> 1]
        return bool(it) != (condition & 1 and condition != 15)

    def added(self, a, b, carry, width):
        """The sum of two words, with its flags."""
        whole = a + b + carry
        result = whole & (1 << width) - 1
        overflows = signed(a, width) + signed(b, width) + carry != signed(result, width)
        flags = result >> (width - 1) << 3 | (result == 0) << 2 | (whole >> width) << 1 | overflows
        return result, flags

    def run(self, start, end, limit=1_000_000):
        self.pc = start
        for _ in range(limit):
            if self.pc == end:
                return
            word = self.word(self.pc, 4)
            self.before(word)
            here = self.pc
            decoded(word)(self)
            if self.pc == here:
                self.pc = here + 4
            elif self.pc is None:
                self.pc = here
        raise Stop("it does not end")

    def jump(self, to):
        # A jump to itself has to differ from no jump.
        self.pc = None if to == self.pc else to & ONES


@functools.lru_cache(maxsize=None)
def decoded(w):
    for group in (immediates, branches, ordered, memory, registers, vectors):
        found = group(w)
        if found is not None:
            return found
    raise Unknown(f"the instruction {w:08x}")


def immediates(w):
    d, n, is_wide = w & 31, w >> 5 & 31, w >> 31
    width = 64 if is_wide else 32
    ones = (1 << width) - 1
    if w & 0x1F000000 == 0x10000000:
        offset = signed(bits(w, 23, 5) << 2 | bits(w, 30, 29), 21)
        if is_wide:
            return lambda m: m.put_x(d, (m.pc & ~0xFFF) + (offset << 12) & ONES)
        return lambda m: m.put_x(d, m.pc + offset & ONES)
    if w & 0x1F800000 == 0x11000000:
        value = bits(w, 21, 10) << 12 * bits(w, 22, 22)
        return add_or_subtract(w, lambda m: value, d, n, width, is_base=True)
    if w & 0x1F800000 == 0x12000000:
        if bits(w, 22, 22) > is_wide:
            return None
        value, _ = mask_of(bits(w, 22, 22), bits(w, 21, 16), bits(w, 15, 10), width)
        return logical(w, lambda m: value, d, n, width, is_base=True)
    if w & 0x1F800000 == 0x12800000:
        kind, by = bits(w, 30, 29), 16 * bits(w, 22, 21)
        if by >= width:
            return None
        value = bits(w, 20, 5) << by
        if kind == 0:
            return lambda m: m.put_x(d, ~value & ones)
        if kind == 2:
            return lambda m: m.put_x(d, value)
        if kind == 3:
            return lambda m: m.put_x(d, m.x[d] & ones & ~(0xFFFF << by) | value)
    if w & 0x1F800000 == 0x13000000:
        kind, r, s = bits(w, 30, 29), bits(w, 21, 16), bits(w, 15, 10)
        if bits(w, 22, 22) != is_wide or max(r, s) >= width:
            return None
        one, top = mask_of(bits(w, 22, 22), r, s, width)

        def field(m):
            source, old = m.x[n] & ones, m.x[d] & ones if kind == 1 else 0
            low = old & ~one | rotated(source, r, width) & one
            high = (ones if source >> s & 1 else 0) if kind == 0 else old
            m.put_x(d, high & ~top & ones | low & top)
        return field if kind < 3 else None
    if w & 0x1F800000 == 0x13800000:
        high, by = w >> 16 & 31, bits(w, 15, 10)
        if bits(w, 22, 21) != 2 * is_wide or bits(w, 30, 29) or by >= width:
            return None
        return lambda m: m.put_x(d, ((m.x[n] & ones) << width | m.x[high] & ones) >> by & ones)
    return None


def add_or_subtract(w, operand, d, n, width, is_base):
    """`is_base` says that register 31 is `sp`, and not zero, unless the flags are the result."""
    subtracts, sets = w >> 30 & 1, w >> 29 & 1
    ones = (1 << width) - 1

    def do(m):
        a = (m.base(n) if is_base else m.x[n]) & ones
        b = operand(m) & ones
        result, flags = m.added(a, b ^ ones if subtracts else b, subtracts, width)
        if sets:
            m.nzcv = flags
            m.put_x(d, result)
        elif is_base:
            m.put_base(d, result)
        else:
            m.put_x(d, result)
    return do


def logical(w, operand, d, n, width, is_base):
    kind = bits(w, 30, 29)
    ones = (1 << width) - 1

    def do(m):
        a, b = m.x[n] & ones, operand(m) & ones
        result = (a & b, a | b, a ^ b, a & b)[kind]
        if kind == 3:
            m.nzcv = (result >> (width - 1)) << 3 | (result == 0) << 2
            m.put_x(d, result)
        elif is_base:
            m.put_base(d, result)
        else:
            m.put_x(d, result)
    return do


def branches(w):
    n = w >> 5 & 31
    if w & 0x7C000000 == 0x14000000:
        offset, links = signed(bits(w, 25, 0), 26) * 4, w >> 31

        def go(m):
            if links:
                m.x[30] = m.pc + 4
            m.jump(m.pc + offset)
        return go
    if w & 0xFF000010 == 0x54000000:
        offset, condition = signed(bits(w, 23, 5), 19) * 4, w & 15
        return lambda m: m.jump(m.pc + offset) if m.holds(condition) else None
    if w & 0x7E000000 == 0x34000000:
        offset, wants, ones = signed(bits(w, 23, 5), 19) * 4, w >> 24 & 1, ONES if w >> 31 else 2**32 - 1
        t = w & 31
        return lambda m: m.jump(m.pc + offset) if (m.x[t] & ones != 0) == wants else None
    if w & 0x7E000000 == 0x36000000:
        offset, wants, t = signed(bits(w, 18, 5), 14) * 4, w >> 24 & 1, w & 31
        bit = w >> 31 << 5 | bits(w, 23, 19)
        return lambda m: m.jump(m.pc + offset) if m.x[t] >> bit & 1 == wants else None
    if w & 0xFF9FFC1F == 0xD61F0000 and bits(w, 22, 21) < 3:
        links = bits(w, 22, 21) == 1

        def leave(m):
            to = m.x[n]
            if links:
                m.x[30] = m.pc + 4
            m.jump(to)
        return leave
    if w & 0xFFFFF01F == 0xD503201F or w & 0xFFFFF01F == 0xD503301F:  # hints and barriers
        return lambda m: None
    return None


def ordered(w):
    """`ldar`, `stlr`, `cas`, and the atomic instructions of ARMv8.1. Each has a bare base."""
    size, n, t, s = 1 << (w >> 30), w >> 5 & 31, w & 31, w >> 16 & 31
    if w & 0x3FA08000 == 0x08808000 and w >> 15 & 1:
        if w >> 22 & 1:
            return lambda m: m.put_x(t, m.load(m.base(n), size))
        return lambda m: m.store(m.base(n), size, m.x[t])
    if w & 0x3FA07C00 == 0x08A07C00:
        def compare(m):
            old = m.load(m.base(n), size)
            if old == m.x[s] & (1 << 8 * size) - 1:
                m.store(m.base(n), size, m.x[t])
            m.put_x(s, old)
        return compare
    if w & 0x3F200C00 == 0x38200000:
        which, width = bits(w, 15, 12), 8 * size
        if which == 12:
            return lambda m: m.put_x(t, m.load(m.base(n), size))
        step = {0: lambda a, b: a + b, 1: lambda a, b: a & ~b, 2: lambda a, b: a ^ b, 3: lambda a, b: a | b,
                4: lambda a, b: max(a, b, key=lambda it: signed(it, width)),
                5: lambda a, b: min(a, b, key=lambda it: signed(it, width)), 6: max, 7: min,
                8: lambda a, b: b}.get(which)
        if step is None:
            return None

        def update(m):
            old, given = m.load(m.base(n), size), m.x[s] & (1 << width) - 1
            m.store(m.base(n), size, step(old, given))
            m.put_x(t, old)
        return update
    return None


def memory(w):
    n, t, is_vector = w >> 5 & 31, w & 31, w >> 26 & 1
    if w & 0x3A000000 == 0x28000000:
        kind, mode, loads, other = w >> 30, bits(w, 24, 23), w >> 22 & 1, bits(w, 14, 10)
        size = 4 << kind if is_vector else 8 if kind == 2 else 4
        if kind == 3 or mode == 0 or kind == 1 and not is_vector:
            return None
        return access([t, other], size, is_vector, loads, None, address(n, signed(bits(w, 21, 15), 7) * size, mode))
    if w & 0x3A000000 != 0x38000000:
        return None
    scale, kind = w >> 30, bits(w, 23, 22)
    if is_vector:
        scale += 4 * (kind >> 1)
        loads, sign = kind & 1, None
        if scale > 4:
            return None
    else:
        loads = kind != 0
        sign = {2: 64, 3: 32}.get(kind)
        if scale == 3 and kind > 1 or scale == 2 and kind == 3:
            return None
    size = 1 << scale
    if w >> 24 & 1:
        where = address(n, bits(w, 21, 10) * size, 2)
    elif w >> 21 & 1:
        if bits(w, 11, 10) != 2:
            return None
        index, option, by = w >> 16 & 31, bits(w, 15, 13), scale * (w >> 12 & 1)
        if not option & 2:
            return None
        where = lambda m: m.base(n) + extended(m.x[index], option, by) & ONES
    else:
        where = address(n, signed(bits(w, 20, 12), 9), {0: 2, 1: 1, 3: 3}.get(bits(w, 11, 10)))
        if bits(w, 11, 10) == 2:
            return None
    return access([t], size, is_vector, loads, sign, where)


def address(n, offset, mode):
    """`mode` is 1 to change the base after the access, 3 before it, and 2 to keep it."""
    def where(m):
        old = m.base(n)
        new = old + offset & ONES
        if mode != 2:
            m.put_base(n, new)
        return old if mode == 1 else new
    return where


def access(registers, size, is_vector, loads, sign, where):
    def do(m):
        # The registers are read before the base changes.
        values = [(m.v if is_vector else m.x)[t] for t in registers]
        at = where(m)
        for i, t in enumerate(registers):
            if not loads:
                m.store(at + i * size, size, values[i] & (1 << 8 * size) - 1)
                continue
            value = m.load(at + i * size, size)
            if is_vector:
                m.v[t] = value
            else:
                m.put_x(t, signed(value, 8 * size) & (1 << sign) - 1 if sign else value)
    return do


def registers(w):
    d, n, s = w & 31, w >> 5 & 31, w >> 16 & 31
    width = 64 if w >> 31 else 32
    ones = (1 << width) - 1
    if w & 0x1F000000 == 0x0A000000:
        kind, by, inverts = bits(w, 23, 22), bits(w, 15, 10), w >> 21 & 1
        if by >= width:
            return None
        return logical(w, lambda m: shifted(m.x[s] & ones, kind, by, width) ^ (ones if inverts else 0), d, n, width, False)
    if w & 0x1F200000 == 0x0B000000:
        kind, by = bits(w, 23, 22), bits(w, 15, 10)
        if by >= width or kind == 3:
            return None
        return add_or_subtract(w, lambda m: shifted(m.x[s] & ones, kind, by, width), d, n, width, False)
    if w & 0x1FE00000 == 0x0B200000:
        option, by = bits(w, 15, 13), bits(w, 12, 10)
        if by > 4:
            return None
        return add_or_subtract(w, lambda m: extended(m.x[s], option, by), d, n, width, True)
    if w & 0x1FE0FC00 == 0x1A000000:
        subtracts, sets = w >> 30 & 1, w >> 29 & 1

        def carried(m):
            b = m.x[s] & ones
            result, flags = m.added(m.x[n] & ones, b ^ ones if subtracts else b, m.nzcv >> 1 & 1, width)
            m.nzcv = flags if sets else m.nzcv
            m.put_x(d, result)
        return carried
    if w & 0x3FE00410 == 0x3A400000:
        subtracts, condition, is_number = w >> 30 & 1, bits(w, 15, 12), w >> 11 & 1

        def compare(m):
            if not m.holds(condition):
                m.nzcv = w & 15
                return
            b = s if is_number else m.x[s] & ones
            _, m.nzcv = m.added(m.x[n] & ones, b ^ ones if subtracts else b, subtracts, width)
        return compare
    if w & 0x3FE00800 == 0x1A800000:
        inverts, condition, adds = w >> 30 & 1, bits(w, 15, 12), w >> 10 & 1

        def select(m):
            if m.holds(condition):
                return m.put_x(d, m.x[n] & ones)
            m.put_x(d, (m.x[s] ^ (ONES if inverts else 0)) + adds & ones)
        return select
    if w & 0x7FE00000 == 0x1AC00000:
        which = bits(w, 15, 10)
        if which in (2, 3):
            def divide(m):
                a, b = m.x[n] & ones, m.x[s] & ones
                if which == 3:
                    a, b = signed(a, width), signed(b, width)
                size = abs(a) // abs(b) if b else 0
                m.put_x(d, (-size if (a < 0) != (b < 0) else size) & ones)
            return divide
        if 8 <= which <= 11:
            return lambda m: m.put_x(d, shifted(m.x[n] & ones, which - 8, m.x[s] % width, width))
    if w & 0x7FFF0000 == 0x5AC00000:
        which = bits(w, 15, 10)
        if which == 0:
            return lambda m: m.put_x(d, int(f"{m.x[n] & ones:0{width}b}"[::-1], 2))
        if which == 4:
            return lambda m: m.put_x(d, width - (m.x[n] & ones).bit_length())
    if w & 0x7F000000 == 0x1B000000:
        which, a, subtracts = bits(w, 23, 21), bits(w, 14, 10), w >> 15 & 1
        if which == 0:
            return lambda m: m.put_x(d, m.x[a] + (-1 if subtracts else 1) * m.x[n] * m.x[s] & ones)
        if width == 64 and which in (1, 5):
            part = (lambda it: signed(it & 2**32 - 1, 32)) if which == 1 else lambda it: it & 2**32 - 1
            return lambda m: m.put_x(d, m.x[a] + (-1 if subtracts else 1) * part(m.x[n]) * part(m.x[s]) & ONES)
        if width == 64 and which in (2, 6):
            part = (lambda it: signed(it, 64)) if which == 2 else lambda it: it
            return lambda m: m.put_x(d, part(m.x[n]) * part(m.x[s]) >> 64 & ONES)
    return None


def vectors(w):
    """Only what moves whole registers: `fmov` between the two files, a vector set to 0, and bitwise operations."""
    d, n = w & 31, w >> 5 & 31
    top = w & 0xFFFFFC00
    if top in (0x9E670000, 0x1E270000):
        ones = ONES if w >> 31 else 2**32 - 1
        return lambda m: m.v.__setitem__(d, m.x[n] & ones)
    if top in (0x9E660000, 0x1E260000):
        ones = ONES if w >> 31 else 2**32 - 1
        return lambda m: m.put_x(d, m.v[n] & ones)
    if w & 0xFFFFFFE0 in (0x6F00E400, 0x2F00E400, 0x4F000400, 0x0F000400):
        return lambda m: m.v.__setitem__(d, 0)
    if w & 0x9F20FC00 == 0x0E201C00:
        ones = 2**128 - 1 if w >> 30 else ONES
        both = {0: lambda a, b: a & b, 1: lambda a, b: a & ~b, 2: lambda a, b: a | b, 3: lambda a, b: a | ~b,
                4: lambda a, b: a ^ b}.get(w >> 27 & 4 | w >> 22 & 3)
        if both:
            return lambda m: m.v.__setitem__(d, both(m.v[n], m.v[w >> 16 & 31]) & ones)
    return None
