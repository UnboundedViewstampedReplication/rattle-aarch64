# SPDX-License-Identifier: Apache-2.0
"""Calls a Rattle library in this process, with every argument checked first.

`build.py` puts this file into each package that it makes."""
import ctypes
import hashlib
import json
from pathlib import Path
import struct

SCALARS = {"u8": ctypes.c_uint8, "u16": ctypes.c_uint16, "u32": ctypes.c_uint32,
           "u64": ctypes.c_uint64, "usize": ctypes.c_size_t, "i8": ctypes.c_int8,
           "i16": ctypes.c_int16, "i32": ctypes.c_int32, "i64": ctypes.c_int64,
           "isize": ctypes.c_ssize_t, "bool": ctypes.c_bool, "f32": ctypes.c_float,
           "f64": ctypes.c_double, "char": ctypes.c_uint32}


class View(ctypes.Structure):
    """Python's `Py_buffer`."""
    _fields_ = [("buf", ctypes.c_void_p), ("obj", ctypes.c_void_p), ("len", ctypes.c_ssize_t),
                ("itemsize", ctypes.c_ssize_t), ("readonly", ctypes.c_int), ("ndim", ctypes.c_int),
                ("format", ctypes.c_char_p), ("shape", ctypes.POINTER(ctypes.c_ssize_t)),
                ("strides", ctypes.POINTER(ctypes.c_ssize_t)), ("suboffsets", ctypes.c_void_p),
                ("internal", ctypes.c_void_p)]


# Not `ctypes.pythonapi`, whose functions this would change for all of Python.
python = ctypes.PyDLL(None)
get_buffer = python.PyObject_GetBuffer
get_buffer.argtypes = [ctypes.py_object, ctypes.POINTER(View), ctypes.c_int]
release_buffer = python.PyBuffer_Release
release_buffer.argtypes, release_buffer.restype = [ctypes.POINTER(View)], None
EVERY_FORM = 0x11C  # PyBUF_FULL_RO


def named(value):
    return type(value).__name__


def scalar(kind, value):
    """What crosses for a scalar argument."""
    if kind == "bool":
        if type(value) is not bool:
            raise TypeError(f"expected a bool, got {named(value)}")
        return value
    if kind == "char":
        if type(value) is not str or len(value) != 1:
            raise TypeError("expected a string of one character")
        if 0xD800 <= ord(value) <= 0xDFFF:
            raise ValueError("a surrogate is not a char")
        return ord(value)
    if kind in ("f32", "f64"):
        if type(value) is not float:
            raise TypeError(f"expected a float, got {named(value)}")
        if kind == "f32":
            struct.pack("<f", value)  # OverflowError outside its range
        return value
    if type(value) is not int:
        raise TypeError(f"expected an int, got {named(value)}")
    bits = 8 * ctypes.sizeof(SCALARS[kind])
    low, high = (0, 1 << bits) if kind[0] == "u" else (-1 << bits - 1, 1 << bits - 1)
    if not low <= value < high:
        raise OverflowError(f"{value} is outside {kind}")
    return value


class Record(ctypes.Structure):
    """A `#[repr(C)]` struct: `T()` is all zeros, else every field is given."""

    def __init__(self, *values, **others):
        super().__init__()
        names = list(self._kinds_)
        if len(values) > len(names) or set(others) & set(names[:len(values)]):
            raise TypeError(f"{named(self)} takes {', '.join(names)}")
        given = {**dict(zip(names, values)), **others}
        if given and set(given) != set(names):
            raise TypeError(f"{named(self)} takes {', '.join(names)}")
        for name, value in given.items():
            setattr(self, name, value)

    def __setattr__(self, name, value):
        kind = self._kinds_.get(name)
        if kind is None:
            raise AttributeError(f"{named(self)} has no field {name}")
        if kind in SCALARS:
            value = scalar(kind, value)
        elif type(value) is not dict(self._fields_)[name]:
            raise TypeError(f"expected a {kind}, got {named(value)}")
        super().__setattr__(name, value)

    def __getattribute__(self, name):
        value = super().__getattribute__(name)
        return chr(value) if type(self)._kinds_.get(name) == "char" else value

    def __eq__(self, other):
        return type(other) is type(self) and all(
            getattr(self, name) == getattr(other, name) for name in self._kinds_)

    __hash__ = None

    def __repr__(self):
        return f"{named(self)}({', '.join(f'{n}={getattr(self, n)!r}' for n in self._kinds_)})"


def picky(made, kind, at=0):
    """Where the value holds a scalar for which some bytes are no value."""
    if kind in ("bool", "char"):
        yield at, kind
    elif kind not in SCALARS:
        for name, inner in made._kinds_.items():
            field = getattr(made, name)
            yield from picky(dict(made._fields_)[name], inner, at + field.offset)


def check_bytes(address, made, kind, count=1):
    """Refuse memory that someone filled with bytes that are no value of its type."""
    size = ctypes.sizeof(made)
    for at, inner in picky(made, kind):
        for start in range(address + at, address + at + count * size, size):
            if inner == "bool":
                valid = ctypes.string_at(start, 1)[0] <= 1
            else:
                value = ctypes.c_uint32.from_address(start).value
                valid = value < 0xD800 or 0xE000 <= value < 0x110000
            if not valid:
                raise ValueError(f"the memory holds no {inner}")


class Call:
    """The memory that one call lends to the library."""

    def __init__(self):
        self.lent, self.views, self.kept = [], [], []

    def lend(self, name, address, size, mutable):
        for other, start, length, changed in self.lent:
            if (mutable or changed) and address < start + length and start < address + size:
                raise ValueError(f"{name} overlaps {other}, and one of them is mutable")
        self.lent.append((name, address, size, mutable))

    def reference(self, name, kind, made, mutable, value):
        if kind not in SCALARS:
            if type(value) is not made:
                raise TypeError(f"{name}: expected a {kind}, got {named(value)}")
        elif not mutable:
            value = made(scalar(kind, value))
        elif type(value) is not made:
            raise TypeError(f"{name}: expected a ctypes.{made.__name__}, got {named(value)}")
        address = ctypes.addressof(value)
        if address % ctypes.alignment(made):
            raise ValueError(f"{name}: misaligned for {kind}")
        check_bytes(address, made, kind)
        self.lend(name, address, ctypes.sizeof(made), mutable)
        self.kept.append(value)
        return address

    def slice(self, name, kind, made, mutable, value):
        """The address and the length of a one-dimensional buffer of the element type."""
        if kind not in SCALARS and not (isinstance(value, ctypes.Array) and value._type_ is made):
            raise TypeError(f"{name}: expected a ctypes array of {kind}")
        view = View()
        get_buffer(value, ctypes.byref(view), EVERY_FORM)
        self.views.append(view)
        size, align = ctypes.sizeof(made), ctypes.alignment(made)
        if kind in SCALARS:
            form = (view.format or b"B").decode()
            letters = {"b": "?", "f": "fd", "i": "bhilqn", "u": "BHILQN"}[kind[0]]
            if len(form.lstrip("@=<")) != 1 or form[-1] not in letters or view.itemsize != size:
                raise TypeError(f"{name}: expected elements of {kind}, got the format {form!r}")
        if view.ndim != 1 or view.suboffsets or (
                view.shape[0] > 1 and view.strides and view.strides[0] != size):
            raise ValueError(f"{name}: the buffer is not contiguous in one dimension")
        if mutable and view.readonly:
            raise TypeError(f"{name}: the buffer is read-only")
        count = view.shape[0]
        if count == 0:
            return align, 0
        if view.buf % align:
            raise ValueError(f"{name}: misaligned for {kind}")
        check_bytes(view.buf, made, kind, count)
        self.lend(name, view.buf, count * size, mutable)
        return view.buf, count

    def end(self):
        for view in self.views:
            release_buffer(ctypes.byref(view))


def function(library, name, parameters, result, types):
    lends = any(form != "value" for _, form, _, _ in parameters)
    # The interpreter's lock stays held while the library uses Python's memory, so that no other
    # thread changes it.
    native = getattr(library[lends], name)
    native.restype = types.get(result)
    native.argtypes = [one for _, form, _, kind in parameters for one in (
        [types[kind]] if form == "value" else
        [ctypes.c_void_p] + [ctypes.c_size_t] * (form == "slice"))]

    def call(*values):
        if len(values) != len(parameters):
            raise TypeError(f"{name} takes {len(parameters)} arguments, got {len(values)}")
        lent, words = Call(), []
        try:
            for (label, form, mutable, kind), value in zip(parameters, values):
                made = types[kind]
                if form == "slice":
                    words += lent.slice(label, kind, made, mutable, value)
                elif form == "option" and value is None:
                    words.append(None)
                elif form in ("option", "reference"):
                    words.append(lent.reference(label, kind, made, mutable, value))
                elif kind in SCALARS:
                    words.append(scalar(kind, value))
                elif type(value) is made:
                    check_bytes(ctypes.addressof(value), made, kind)
                    words.append(value)
                else:
                    raise TypeError(f"{label}: expected a {kind}, got {named(value)}")
            returned = native(*words)
        finally:
            lent.end()
        return chr(returned) if result == "char" else returned

    call.__name__ = call.__qualname__ = name
    return call


def record(name, fields, types):
    kinds = dict(fields)
    return type(name, (Record,), {"_kinds_": kinds,
                                  "_fields_": [(label, types[kind]) for label, kind in fields]})


def bind(namespace):
    folder = Path(namespace["__file__"]).resolve().parent
    api = json.loads((folder / "api.json").read_text(encoding="utf-8"))
    path = folder / api["library"]
    if hashlib.sha256(path.read_bytes()).hexdigest() != api["sha256"]:
        raise ImportError(f"{path} is not the library that this package was made with")
    library = (ctypes.CDLL(path), ctypes.PyDLL(path))
    types = dict(SCALARS)
    for name, fields in api["records"]:
        types[name] = namespace[name] = record(name, fields, types)
    for name, parameters, result in api["functions"]:
        made = function(library, name, parameters, result, types)
        made.__module__, made.__doc__ = namespace["__name__"], api["signatures"][name]
        namespace[name] = made
    namespace["__all__"] = [name for name, *_ in api["records"] + api["functions"]]
