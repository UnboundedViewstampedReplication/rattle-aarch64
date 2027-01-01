# SPDX-License-Identifier: Apache-2.0
"""The complete runtime shipped inside each independent native wheel."""
import ctypes
import dataclasses
import inspect
import math
import operator
import os
import re
import selectors
import signal
import struct
import subprocess
import tempfile
import threading
import time
import weakref
from typing import Optional

TYPES = {"bool": bool}
RANGES = {}
for size in (8, 16, 32, 64):
    for signed in (True, False):
        name = ("i" if signed else "u") + str(size)
        TYPES[name] = int
        RANGES[name] = (-(1 << (size - 1)), (1 << (size - 1)) - 1) if signed else (0, (1 << size) - 1)
TYPES.update(f32=float, f64=float, char=str)
# Bytes and alignment of each scalar in a `#[repr(C)]` record.
SIZES = {name: (size := 1 if name == "bool" else 4 if name in ("char", "f32") else 8 if name == "f64" else int(name[1:]) // 8) for name in TYPES}
# A float crosses the process as the integer of its bits, so that it is exact.
FLOATS = {"f32": ("<f", "<I"), "f64": ("<d", "<Q")}


class RattleError(Exception):
    """The program could not complete a typed call."""


class RattlePanic(RattleError):
    """A native Rattle panic signal or a verified LLVM guard refusal."""


class RattleCrash(RattleError):
    """The program exited abnormally or received another fatal signal."""


class ProtocolError(RattleError):
    """The executable does not implement the expected scalar interface."""


class HandleError(RattleError):
    """A handle that is closed, moved, another library's or whose program ended."""


class PreconditionError(RattleError, ValueError):
    """The arguments don't meet a function's `requires`; nothing was run."""


COMPARE = {"<": operator.lt, "≤": operator.le, ">": operator.gt, "≥": operator.ge,
           "≡": operator.eq, "≢": operator.ne}


class CallTimeout(RattleError, TimeoutError):
    """The call exceeded its time budget."""


PANIC_STATUS = 86


def panic_record(manifest, name):
    message = manifest["panic_guards"][name]
    return f'rattle-py:panic-v1:{manifest["id"]}:{name}:{message}\n'.encode("ascii")


def _failed(status, out, err, *, rattle, panic):
    reason = err[:2048].decode("utf-8", "replace").strip()
    if rattle and status == -signal.SIGILL:
        raise RattlePanic(reason or "SIGILL at the Rattle panic boundary")
    if (not rattle and panic is not None and status == PANIC_STATUS
            and not out and bytes(err) == panic[0]):
        raise RattlePanic(panic[1])
    raise RattleCrash(f"program returned {status} {reason}".rstrip())


def execute(program, words, timeout, *, rattle=True, panic=None, data=b"", room=65536):
    if not isinstance(timeout, (float, int)) or not math.isfinite(timeout) or not 0 < timeout <= 86400:
        raise ValueError("timeout must be positive and at most one day")
    # The input is in a file, so that neither side can wait on the other.
    with tempfile.TemporaryFile() as given, selectors.DefaultSelector() as streams:
        given.write(data)
        given.seek(0)
        return _communicate(program, words, timeout, streams, given, room, rattle, panic)


def _communicate(program, words, timeout, streams, given, room, rattle, panic):
    with subprocess.Popen(
            [str(program), *words], stdin=given, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, start_new_session=True) as proc:
        out, err = bytearray(), bytearray()
        try:
            stop = time.monotonic() + timeout
            streams.register(proc.stdout, selectors.EVENT_READ, out)
            streams.register(proc.stderr, selectors.EVENT_READ, err)
            while streams.get_map():
                remaining = stop - time.monotonic()
                if remaining <= 0:
                    raise CallTimeout(f"call exceeded {timeout} seconds")
                for key, _ in streams.select(remaining):
                    block = os.read(key.fd, 16384)
                    if not block:
                        streams.unregister(key.fd)
                    elif len(out) + len(err) + len(block) > room:
                        raise ProtocolError(f"output exceeds {room} bytes")
                    else:
                        key.data.extend(block)
            status = proc.wait(timeout=max(0, stop - time.monotonic()))
        except BaseException as exc:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):  # macOS says EPERM for a group whose processes have ended.
                pass
            if isinstance(exc, subprocess.TimeoutExpired):
                raise CallTimeout(f"call exceeded {timeout} seconds") from exc
            raise
    if status:
        _failed(status, out, err, rattle=rattle, panic=panic)
    return bytes(out)


def scalar(value, kind):
    """The word that crosses to the program, or an error before it starts."""
    if type(value) is not TYPES[kind]:
        raise TypeError(f"expected {kind}, got {type(value).__name__}")
    if kind == "bool":
        return "true" if value else "false"
    if kind == "char":
        if len(value) != 1:
            raise TypeError(f"expected one character, got {len(value)}")
        if 0xd800 <= ord(value) <= 0xdfff:
            raise OverflowError("a surrogate is not a char")
        return str(ord(value))
    if kind in FLOATS:
        number, bits = FLOATS[kind]
        try:
            return str(struct.unpack(bits, struct.pack(number, value))[0])
        except OverflowError:
            raise OverflowError(f"float outside {kind} range") from None
    lower, upper = RANGES[kind]
    if not lower <= value <= upper:
        raise OverflowError(f"integer outside {kind} range")
    return str(value)


def value_of(word, kind):
    """The value of one word that the program printed."""
    if kind == "bool" and word in (b"true", b"false"):
        return word == b"true"
    if kind != "bool" and re.fullmatch(rb"-?(0|[1-9][0-9]{0,19})", word):
        value = int(word)
        if kind == "char" and (0 <= value <= 0xd7ff or 0xe000 <= value <= 0x10ffff):
            return chr(value)
        if kind in FLOATS:
            number, bits = FLOATS[kind]
            if 0 <= value < 1 << (8 * struct.calcsize(bits)):
                return struct.unpack(number, struct.pack(bits, value))[0]
        if kind in RANGES and RANGES[kind][0] <= value <= RANGES[kind][1]:
            return value
    raise ProtocolError(f"expected one {kind} value")


def layout(fields):
    """Size, alignment and field offsets of a `#[repr(C)]` record."""
    size, align, offsets = 0, 1, []
    for _, kind in fields:
        width = SIZES[kind]
        size = (size + width - 1) // width * width
        offsets.append(size)
        size, align = size + width, max(align, width)
    return [(size + align - 1) // align * align, align, *offsets]


def record_type(module, name, fields):
    made = dataclasses.make_dataclass(name, [(field, TYPES[kind]) for field, kind in fields])
    made.__module__ = module
    return made


def words_of(value, kind, records):
    """The words of an argument. A kind is a scalar, a record's name, or
    `opt:` and one of those."""
    if kind.startswith("opt:"):
        return ["0"] if value is None else ["1", *words_of(value, kind[4:], records)]
    if kind in records:
        made, fields = records[kind]
        if type(value) is not made:
            raise TypeError(f"expected the module's {kind}, got {type(value).__name__}")
        return [scalar(getattr(value, field), one) for field, one in fields]
    return [scalar(value, kind)]


def annotation(kind, records, handles={}):
    form, _, inner = kind.partition(":")
    if form in ("ref", "mutref", "own") or kind in handles:
        return handles[inner or kind]
    if kind == "()":
        return None
    form, _, inner = kind.partition(":")
    if form in ("slice", "mutslice"):
        return list[records[inner][0]] if inner in records else memoryview
    if form == "mut":
        return records[inner][0]
    if kind.startswith("opt:"):
        return Optional[annotation(kind[4:], records)]
    return records[kind][0] if kind in records else TYPES[kind]


def decode(raw, kind, records):
    if raw.endswith(b"\n") and raw.count(b"\n") == 1:
        words = raw[:-1].split(b" ")
        if kind in records:
            made, fields = records[kind]
            if len(words) == len(fields):
                return made(*(value_of(word, one) for word, (_, one) in zip(words, fields)))
        elif len(words) == 1:
            return value_of(words[0], kind)
    raise ProtocolError(f"expected one {kind} line")


def spelled(kind):
    form, _, inner = kind.partition(":")
    wraps = {"ref": "&{}", "mutref": "&mut {}", "own": "{}", "opt": "Option<&{}>", "slice": "&[{}]", "mutslice": "&mut [{}]", "mut": "&mut {}"}
    return wraps[form].format(inner) if inner else kind


# Buffers. The formats of the `struct` module that hold each element type.
FORMATS = {"bool": "?", "i8": "b", "u8": "B", "i16": "h", "u16": "H", "i32": "il", "u32": "IL",
           "i64": "ql", "u64": "QL", "f32": "f", "f64": "d"}
MOST_ELEMENTS = 1 << 20


class _Buffer(ctypes.Structure):
    _fields_ = [("buf", ctypes.c_void_p), ("obj", ctypes.c_void_p), ("len", ctypes.c_ssize_t),
                ("itemsize", ctypes.c_ssize_t), ("readonly", ctypes.c_int), ("ndim", ctypes.c_int),
                ("format", ctypes.c_char_p), ("shape", ctypes.c_void_p), ("strides", ctypes.c_void_p),
                ("suboffsets", ctypes.c_void_p), ("internal", ctypes.c_void_p)]


def _address(view):
    """Where a contiguous buffer's bytes are."""
    found = _Buffer()
    ctypes.pythonapi.PyObject_GetBuffer(ctypes.py_object(view), ctypes.byref(found), 0)
    try:
        return found.buf or 0
    finally:
        ctypes.pythonapi.PyBuffer_Release(ctypes.byref(found))


class Slice:
    """A checked buffer for `&[T]` or `&mut [T]`. It copies the elements out,
    and `write` copies new ones back into the caller's memory."""

    def __init__(self, value, kind, mutable):
        self.view = memoryview(value)
        view, size = self.view, SIZES[kind]
        code = view.format.lstrip("@=<")
        if len(code) != 1 or code not in FORMATS[kind] or view.itemsize != size:
            raise TypeError(f"expected a buffer of {kind}, got format {view.format!r} of {view.itemsize} bytes")
        if view.ndim != 1:
            raise TypeError("expected a buffer of one dimension")
        if not view.c_contiguous:
            raise ValueError("a strided buffer isn't a slice")
        if mutable and view.readonly:
            raise TypeError("a read-only buffer can't be written")
        if len(view) > MOST_ELEMENTS:
            raise OverflowError(f"a buffer of over {MOST_ELEMENTS} elements")
        self.start, self.length = _address(view) if view.nbytes else 0, view.nbytes
        if self.start % size:
            raise ValueError(f"the buffer isn't aligned to {size} bytes")
        self.kind, self.mutable = kind, mutable
        self.format = f"<{len(view)}{code if code not in 'lL' else 'qQ'['lL'.index(code)] if size == 8 else 'iI'['lL'.index(code)]}"

    def words(self):
        values = struct.unpack(self.format, self.view.tobytes())
        if self.kind == "bool":
            return [scalar(bool(x), "bool") for x in values]
        return [scalar(x, self.kind) for x in values]

    def overlaps(self, other):
        return bool(self.length and other.length and self.start < other.start + other.length
                    and other.start < self.start + self.length)

    def write(self, values):
        if self.length:
            ctypes.memmove(self.start, struct.pack(self.format, *values), self.length)


def _line(words):
    return (" ".join(words) + "\n").encode()


class Library:
    """The program of a module with handles, which keeps its objects."""

    def __init__(self, program, timeout):
        self.timeout, self.lock, self.pending, self.ended = timeout, threading.Lock(), [], False
        self.log = tempfile.TemporaryFile()
        self.process = subprocess.Popen([str(program), "serve"], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=self.log,
                                        start_new_session=True, bufsize=0)
        weakref.finalize(self, Library._end, self.process, self.log)

    @staticmethod
    def _end(process, log):
        try:
            process.stdin.close()
            process.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            process.kill()
            process.wait()
        process.stdout.close()
        log.close()

    def reports(self):
        """What the program wrote to standard error."""
        self.log.seek(0)
        return self.log.read()

    def _fail(self, error):
        self.ended = True
        self.process.kill()
        self.process.wait()
        raise error

    def _exchange(self, data, count, room):
        """Send one request and read its `count` reply lines."""
        if self.ended:
            raise HandleError("the module's program has ended and its objects are gone")
        stop, out, sent = time.monotonic() + self.timeout, bytearray(), memoryview(data)
        with selectors.DefaultSelector() as streams:
            streams.register(self.process.stdin, selectors.EVENT_WRITE)
            streams.register(self.process.stdout, selectors.EVENT_READ)
            try:
                while sent or out.count(b"\n") < count:
                    remaining = stop - time.monotonic()
                    if remaining <= 0:
                        self._fail(CallTimeout(f"call exceeded {self.timeout} seconds"))
                    for key, events in streams.select(remaining):
                        if events & selectors.EVENT_WRITE:
                            try:
                                sent = sent[os.write(key.fd, sent[:512]):]
                            except BrokenPipeError:
                                sent = sent[:0]
                            if not sent:
                                streams.unregister(self.process.stdin)
                            continue
                        block = os.read(key.fd, 16384)
                        if not block:
                            status = self.process.wait()
                            self.ended = True
                            _failed(status, b"", self.reports()[-2048:], rattle=True, panic=None)
                        out.extend(block)
                        if len(out) > room:
                            self._fail(ProtocolError(f"output exceeds {room} bytes"))
            except BaseException:
                if not self.ended:
                    self.ended = True
                    self.process.kill()
                    self.process.wait()
                raise
        return bytes(out)

    def request(self, data, count, room):
        with self.lock:
            out = self._exchange(data, count, room)
        self.drain()
        return out

    def drain(self):
        """Release what was collected while the program was busy."""
        while self.pending and not self.ended and self.lock.acquire(blocking=False):
            try:
                if self.pending:
                    kind, slot = self.pending.pop()
                    if self._exchange(_line(["rattle", f"--drop-{kind}", str(slot)]), 1, 64) != b"()\n":
                        self._fail(ProtocolError("the release wasn't confirmed"))
            finally:
                self.lock.release()


def _collected(library, kind, slot):
    # A collection can run at any point, also in the middle of a request.
    library.pending.append((kind, slot))
    try:
        library.drain()
    except RattleError:
        pass


class Handle:
    """An object that lives in the module's program. `close` releases it, and
    so do leaving a `with` block and collection, once between them."""

    def __init__(self, library, slot):
        self._library, self._slot = library, slot
        self._release = weakref.finalize(self, _collected, library, type(self).__name__, slot)
        self._release.atexit = False

    @property
    def closed(self):
        return not self._release.alive

    def close(self):
        if self._release.alive:
            self._release()

    def __enter__(self):
        if self.closed:
            raise HandleError(f"{type(self).__name__} is closed")
        return self

    def __exit__(self, *_):
        self.close()

    def __copy__(self):
        raise TypeError("a handle owns its object and can't be copied")

    __deepcopy__ = __reduce__ = __copy__


def call(program, name, params, result, timeout, records, values, *, library=None, handles={},
         requires=(), vote=None, **options):
    """One checked call. Nothing of the caller's is written unless the whole
    reply is well formed."""
    words, data, mutable, slices, written, moved = [name], b"", [], [], [], []
    borrows = {}
    output_fields = 0

    def borrow(item, key, exclusive):
        # Shared inputs can repeat, but a mutable record must be unique.
        if id(item) in borrows and (exclusive or borrows[id(item)]):
            raise ValueError(f"argument {key} overlaps a mutable argument")
        borrows[id(item)] = exclusive

    for (key, kind), value in zip(params, values):
        form, _, inner = kind.partition(":")
        if form in ("ref", "mutref", "own"):
            if type(value) is not handles[inner]:
                if isinstance(value, Handle) and type(value).__name__ == inner:
                    raise HandleError(f"argument {key} is another library's handle")
                raise TypeError(f"expected the module's {inner}, got {type(value).__name__}")
            if value.closed:
                raise HandleError(f"argument {key} is closed or was moved")
            if any(value is other for other in written):
                raise ValueError(f"argument {key} is the same handle twice")
            written.append(value)
            words.append(str(value._slot))
            if form == "own":
                moved.append(value)
        elif form in ("slice", "mutslice") and inner in records:
            if type(value) not in (list, tuple):
                raise TypeError(f"expected a list or tuple of {inner}")
            width = len(records[inner][1])
            if len(value) * width > MOST_ELEMENTS:
                raise OverflowError(f"a record slice of over {MOST_ELEMENTS} fields")
            items = tuple(value)
            fields = []
            for item in items:
                fields.extend(words_of(item, inner, records))
                borrow(item, key, form == "mutslice")
            data += _line(fields)
            if form == "mutslice":
                output_fields += len(fields)
                mutable.append((items, inner))
        elif form in ("slice", "mutslice"):
            buffer = Slice(value, inner, form == "mutslice")
            if any(buffer.overlaps(other) and (buffer.mutable or other.mutable) for other in slices):
                raise ValueError(f"argument {key} overlaps a mutable argument")
            slices.append(buffer)
            data += _line(buffer.words())
            if buffer.mutable:
                mutable.append((buffer, inner))
        elif form == "mut":
            borrow(value, key, True)
            words += words_of(value, inner, records)
            mutable.append((value, inner))
        else:
            words += words_of(value, kind, records)
    given = dict(zip([key for key, _ in params], values))
    for left, test, right in requires:
        if not COMPARE[test](given.get(left, left), given.get(right, right)):
            raise PreconditionError(f"{name} requires {left} {test} {right}")
    output_fields += sum(buffer.length // SIZES[buffer.kind] for buffer in slices if buffer.mutable)
    room = 65536 + 22 * output_fields
    guard = options.pop("panic", None)
    if library is None:
        def once():
            return execute(program, words, timeout, panic=guard if words[1:] == ["0"] else None,
                           data=data, room=room, **options)
        raw = once() if vote is None else vote(name, once)
    else:
        for value in moved:
            value._release.detach()
        raw = library.request(_line(["rattle", *words]) + data, len(mutable) + 1, room)
    lines = raw.split(b"\n")
    if len(lines) != len(mutable) + 2 or lines[-1]:
        raise ProtocolError("expected a result line and a line for each mutable argument")
    if result in handles:
        if not re.fullmatch(rb"0|[1-9][0-9]{0,8}", lines[0]):
            raise ProtocolError("expected a handle")
        answer = handles[result](library, int(lines[0]))
    else:
        answer = None if result == "()" else decode(lines[0] + b"\n", result, records)
    replies = []
    for (target, inner), line in zip(mutable, lines[1:]):
        found = line.split(b" ") if line else []
        if isinstance(target, Slice):
            if len(found) * SIZES[inner] != target.length:
                raise ProtocolError("a buffer came back with another length")
            replies.append([value_of(word, inner) for word in found])
        elif isinstance(target, tuple):
            made, fields = records[inner]
            if len(found) != len(target) * len(fields):
                raise ProtocolError("a record slice came back with another length")
            parts = iter(found)
            replies.append([made(*(value_of(next(parts), kind) for _, kind in fields)) for _ in target])
        else:
            replies.append(decode(line + b"\n", inner, records))
    for (target, inner), reply in zip(mutable, replies):
        if isinstance(target, Slice):
            target.write(reply)
        else:
            if not isinstance(target, tuple):
                target, reply = (target,), (reply,)
            for item, updated in zip(target, reply):
                for field, _ in records[inner][1]:
                    setattr(item, field, getattr(updated, field))
    return answer


def binding(module, program, name, params, result, timeout, records, *, rattle=True, panic=None, library=None, handles={},
            requires=()):
    signature = inspect.Signature(
        [inspect.Parameter(key, inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=annotation(kind, records, handles))
         for key, kind in params], return_annotation=annotation(result, records, handles))

    def run(vote, args, kwargs):
        bound = signature.bind(*args, **kwargs)
        return call(program, name, params, result, timeout, records,
                    [bound.arguments[key] for key, _ in params], rattle=rattle, panic=panic,
                    library=library, handles=handles, requires=requires, vote=vote)

    def invoke(*args, **kwargs):
        return run(None, args, kwargs)

    invoke.__name__ = invoke.__qualname__ = name
    invoke.__module__ = module
    invoke.__signature__ = signature
    if library is None:
        invoke.__rattle_run__ = run
    invoke.__annotations__ = {**{k: annotation(t, records, handles) for k, t in params},
                              "return": annotation(result, records, handles)}
    invoke.__doc__ = "pub fn " + name + "(" + ", ".join(f"{k}: {spelled(t)}" for k, t in params) + ") -> " + result
    for left, test, right in requires:
        invoke.__doc__ += f"\nrequires {left} {test} {right}"
    return invoke


class Disagreement(RattleError):
    """The copies of a redundant call didn't agree; nothing was written."""


class Redundant:
    """A call run in two separate processes, whose replies must be equal.

    When they differ, or a copy crashes, times out or answers wrongly, a third
    copy settles it if two of the three then agree. That is done at most
    `corrections` times; with 0 a difference is only detected."""

    def __init__(self, function, *, repeatable=False, corrections=0):
        if repeatable is not True:
            raise ValueError("pass repeatable=True for a call that may safely run more than once")
        run = getattr(function, "__rattle_run__", None)
        if run is None:
            raise TypeError("expected a module's function; one that uses handles can't be repeated")
        if type(corrections) is not int or corrections < 0:
            raise ValueError("corrections is a whole number")
        self.__wrapped__, self._run, self.limit = function, run, corrections
        #: Differences seen, and how many had a third copy run.
        self.disagreements = self.corrected = 0
        #: What the copies of the last differing call did.
        self.last = []
        self._lock = threading.Lock()

    def __call__(self, *args, **kwargs):
        return self._run(self._agree, args, kwargs)

    def _agree(self, name, once):
        def copy():
            try:
                return "reply", once()
            except RattlePanic as error:
                return "panic", str(error)
            except RattleError as error:
                return "failure", error

        def matching(one, other):
            return one[0] != "failure" and one == other

        def settled(outcome):
            if outcome[0] == "panic":
                raise RattlePanic(outcome[1])
            return outcome[1]

        first, second = copy(), copy()
        if matching(first, second):
            return settled(first)

        def told(outcomes):
            return "; ".join(f"{kind} {value!r}" for kind, value in outcomes)

        with self._lock:
            self.disagreements += 1
            self.last = [first, second]
            if self.corrected >= self.limit:
                raise Disagreement(f"{name}: two copies differ and {self.corrected} of {self.limit} "
                                   f"corrections are used: {told(self.last)}")
            self.corrected += 1
        third = copy()
        self.last = [first, second, third]
        for other in (first, second):
            if matching(third, other):
                return settled(third)
        raise Disagreement(f"{name}: no two of three copies agree: {told(self.last)}")


def populate(namespace, program, manifest, timeout):
    rattle = manifest.get("backend") != "llvm-u32"
    if not rattle:
        namespace["__rattle_backend__"] = "llvm-u32"
    declared = manifest.get("records", {})
    opaque = manifest.get("handles", [])
    # The program says how it laid out each record, after its id.
    expected = "".join(line + "\n" for line in [manifest["id"], *(
        " ".join([name, *map(str, layout(fields))]) for name, fields in declared.items())])
    library = Library(program, timeout) if opaque else None
    if library is None:
        answered = execute(program, ["--rattle-api"], timeout, rattle=rattle)
    else:
        answered = library.request(_line(["rattle", "--rattle-api"]), expected.count("\n"), 65536)
    if answered != expected.encode():
        raise ProtocolError("program and source signatures or record layouts do not match")
    records = {name: (record_type(namespace["__name__"], name, fields), fields) for name, fields in declared.items()}
    for name, (made, _) in records.items():
        namespace[name] = made
    handles = {name: type(name, (Handle,), {"__module__": namespace["__name__"]}) for name in opaque}
    namespace.update(handles)
    if library is not None:
        namespace["__rattle_library__"] = library
    if manifest.get("checked"):
        namespace["__rattle_checked__"] = True
    for name, (params, result) in manifest["functions"].items():
        panic = None
        if not rattle and name in manifest.get("panic_guards", {}):
            panic = panic_record(manifest, name), manifest["panic_guards"][name]
        namespace[name] = binding(namespace["__name__"], program, name, params, result,
                                  timeout, records, rattle=rattle, panic=panic,
                                  library=library, handles=handles,
                                  requires=manifest.get("requires", {}).get(name, ()))
    namespace["__all__"] = [*records, *handles, *manifest["functions"]]
