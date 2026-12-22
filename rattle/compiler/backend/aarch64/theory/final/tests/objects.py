#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
"""Reads the compiler's object files, as `object/specs/Formats` gives their format."""

import struct

FUNCTION, STATIC, THREAD_LOCAL, RUNTIME, MARKER, RECIPE, THUNK, DESCRIPTORS, SHORTCUT = range(9)
RUNTIME_NAMES = ["Start", "Overflow", "MapPages", "UnmapPages", "Spawn", "Wait", "Wake", "Copy",
                 "Settings", "SystemCall", "Table", "IgnoreAction", "Panic", "Fill", "Compare",
                 "RemapPages", "Remainder"]
FIELDS = ["Near", "FarLow", "FarHigh", "WordLow", "WordHigh", "Address", "NearOrStub",
          "AddressOrStub", "Branch26", "Page21", "Low12"]


class Reader:
    def __init__(self, data):
        self.data, self.at = data, 0

    def take(self, n):
        out = self.data[self.at:self.at + n]
        assert len(out) == n, "the file is short"
        self.at += n
        return out

    def u8(self):
        return self.take(1)[0]

    def u32(self):
        return struct.unpack("<I", self.take(4))[0]

    def u64(self):
        return struct.unpack("<Q", self.take(8))[0]

    def count(self):
        n = self.u8()
        return self.u32() if n == 255 else n

    def list(self, item):
        return [item() for _ in range(self.count())]

    def short_bytes(self):
        return self.take(self.count())

    def symbol(self):
        tag = self.u8()
        if tag == RUNTIME:
            name = RUNTIME_NAMES[self.u8()]
            argument = self.u64() if name == "SystemCall" else self.u8() if name == "Table" else None
            return (tag, name, argument)
        if tag == MARKER:
            return (tag, self.u8(), None)
        return (tag, self.u64(), None)

    def declaration(self):
        symbol = self.symbol()
        name = self.short_bytes().decode()
        self.take(self.u32())  # interface
        return symbol, name

    def relocation(self):
        offset = self.u32()
        field = FIELDS[self.u8()]
        if field == "Address":
            self.u8()
        elif field in ("NearOrStub", "AddressOrStub"):
            self.u32()
        return offset, field, self.symbol()

    def rope(self):
        def run():
            data = self.take(self.u64())
            return data + bytes(self.u64())
        return b"".join(self.list(run))

    def pointer(self):
        return self.u64(), self.symbol(), self.u64()

    def definition(self):
        symbol, name = self.declaration()
        kind = ["Code", "Constant", "Variable", "Zeroed", "ThreadLocal", "Cache"][self.u8()]
        it = {"symbol": symbol, "name": name, "kind": kind, "relocations": [], "pointers": []}
        if kind == "Code":
            it["bytes"] = self.take(self.u32())
            it["relocations"] = self.list(self.relocation)
            it["size"], it["align"] = len(it["bytes"]), 1
        elif kind in ("Constant", "Variable"):
            it["bytes"] = self.rope()
            it["pointers"] = self.list(self.pointer)
            it["align"] = self.u64()
            it["size"] = len(it["bytes"])
        else:
            it["size"], it["align"] = self.u64(), self.u64()
        return it


def definitions(path):
    """The definitions of the object file at `path`, or of the file that runtime.sh writes (`.defs`)."""
    if path.endswith(".defs"):
        data, out = Reader(open(path, "rb").read()), []
        while data.at < len(data.data):
            one = Reader(data.take(data.u64()))
            out.append(dict(one.definition(), runtime=True))
            assert one.at == len(one.data) - 8, "bytes are left after a definition"
        return out
    data = open(path, "rb").read()
    # A header, the object, then a listing of its blocks, whose length the last 24 bytes have.
    data = data[:-24 - struct.unpack("<I", data[-12:-8])[0]]
    rest, footer = data[:-12], data[-12:]
    index_length = struct.unpack("<I", footer[:4])[0]
    index = Reader(rest[-index_length:-8])
    index.list(index.declaration)
    lengths = [n for (n,) in struct.iter_unpack("<Q", index.take(index.u32()))]
    blocks = rest[:-index_length]
    out, at = [], len(blocks) - sum(lengths)
    for length in lengths:
        block = Reader(blocks[at:at + length - 8])
        out += block.list(block.definition)
        assert block.at == len(block.data), "bytes are left in a block"
        at += length
    return out
