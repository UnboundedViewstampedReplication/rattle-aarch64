# SPDX-License-Identifier: Apache-2.0
"""The complete runtime shipped inside each independent native wheel."""
import inspect
import math
import os
import re
import selectors
import signal
import subprocess
import time

TYPES = {"bool": bool}
RANGES = {}
for size in (8, 16, 32, 64):
    for signed in (True, False):
        name = ("i" if signed else "u") + str(size)
        TYPES[name] = int
        RANGES[name] = (-(1 << (size - 1)), (1 << (size - 1)) - 1) if signed else (0, (1 << size) - 1)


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
    if type(value) is not TYPES[kind]:
        raise TypeError(f"expected {kind}, got {type(value).__name__}")
    if kind == "bool":
        return "true" if value else "false"
    lower, upper = RANGES[kind]
    if not lower <= value <= upper:
        raise OverflowError(f"integer outside {kind} range")
    return str(value)


def decode(raw, kind):
    if kind == "bool" and raw in (b"true\n", b"false\n"):
        return raw == b"true\n"
    if kind != "bool" and re.fullmatch(rb"-?(0|[1-9][0-9]{0,19})\n", raw):
        value = int(raw)
        lo, hi = RANGES[kind]
        if lo <= value <= hi:
            return value
    raise ProtocolError(f"expected one {kind} line")


def binding(module, program, name, params, result, timeout, *, rattle=True, panic=None):
    signature = inspect.Signature(
        [inspect.Parameter(key, inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=TYPES[kind])
         for key, kind in params], return_annotation=TYPES[result])

    def invoke(*args, **kwargs):
        bound = signature.bind(*args, **kwargs)
        words = [name, *(scalar(bound.arguments[key], kind) for key, kind in params)]
        guard = panic if words[1:] == ["0"] else None
        return decode(execute(program, words, timeout, rattle=rattle, panic=guard), result)

    invoke.__name__ = invoke.__qualname__ = name
    invoke.__module__ = module
    invoke.__signature__ = signature
    invoke.__annotations__ = {**{k: TYPES[t] for k, t in params}, "return": TYPES[result]}
    invoke.__doc__ = "pub fn " + name + "(" + ", ".join(f"{k}: {t}" for k, t in params) + ") -> " + result
    return invoke


def populate(namespace, program, manifest, timeout):
    rattle = manifest.get("backend") != "llvm-u32"
    if not rattle:
        namespace["__rattle_backend__"] = "llvm-u32"
    if execute(program, ["--rattle-api"], timeout, rattle=rattle) != (manifest["id"] + "\n").encode():
        raise ProtocolError("program and source signatures do not match")
    for name, (params, result) in manifest["functions"].items():
        panic = None
        if not rattle and name in manifest.get("panic_guards", {}):
            panic = panic_record(manifest, name), manifest["panic_guards"][name]
        namespace[name] = binding(namespace["__name__"], program, name, params, result,
                                  timeout, rattle=rattle, panic=panic)
    namespace["__all__"] = list(manifest["functions"])
