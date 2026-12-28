# SPDX-License-Identifier: Apache-2.0
"""The complete runtime shipped inside each independent native wheel."""
import dataclasses
import inspect
import math
import os
import re
import selectors
import signal
import struct
import subprocess
import time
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


def execute(program, words, timeout, *, rattle=True, panic=None):
    if not isinstance(timeout, (float, int)) or not math.isfinite(timeout) or not 0 < timeout <= 86400:
        raise ValueError("timeout must be positive and at most one day")
    with selectors.DefaultSelector() as streams, subprocess.Popen(
            [str(program), *words], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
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
                    elif len(out) + len(err) + len(block) > 65536:
                        raise ProtocolError("output exceeds 64 KiB")
                    else:
                        key.data.extend(block)
            status = proc.wait(timeout=max(0, stop - time.monotonic()))
        except BaseException as exc:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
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


def annotation(kind, records):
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
    return f"Option<&{kind[4:]}>" if kind.startswith("opt:") else kind


def binding(module, program, name, params, result, timeout, records, *, rattle=True, panic=None):
    signature = inspect.Signature(
        [inspect.Parameter(key, inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=annotation(kind, records))
         for key, kind in params], return_annotation=annotation(result, records))

    def invoke(*args, **kwargs):
        bound = signature.bind(*args, **kwargs)
        words = [name]
        for key, kind in params:
            words += words_of(bound.arguments[key], kind, records)
        guard = panic if words[1:] == ["0"] else None
        return decode(execute(program, words, timeout, rattle=rattle, panic=guard), result, records)

    invoke.__name__ = invoke.__qualname__ = name
    invoke.__module__ = module
    invoke.__signature__ = signature
    invoke.__annotations__ = {**{k: annotation(t, records) for k, t in params}, "return": annotation(result, records)}
    invoke.__doc__ = "pub fn " + name + "(" + ", ".join(f"{k}: {spelled(t)}" for k, t in params) + ") -> " + result
    return invoke


def populate(namespace, program, manifest, timeout):
    rattle = manifest.get("backend") != "llvm-u32"
    if not rattle:
        namespace["__rattle_backend__"] = "llvm-u32"
    declared = manifest.get("records", {})
    # The program says how it laid out each record, after its id.
    expected = "".join(line + "\n" for line in [manifest["id"], *(
        " ".join([name, *map(str, layout(fields))]) for name, fields in declared.items())])
    if execute(program, ["--rattle-api"], timeout, rattle=rattle) != expected.encode():
        raise ProtocolError("program and source signatures or record layouts do not match")
    records = {name: (record_type(namespace["__name__"], name, fields), fields) for name, fields in declared.items()}
    for name, (made, _) in records.items():
        namespace[name] = made
    for name, (params, result) in manifest["functions"].items():
        panic = None
        if not rattle and name in manifest.get("panic_guards", {}):
            panic = panic_record(manifest, name), manifest["panic_guards"][name]
        namespace[name] = binding(namespace["__name__"], program, name, params, result,
                                  timeout, records, rattle=rattle, panic=panic)
    namespace["__all__"] = [*records, *manifest["functions"]]
