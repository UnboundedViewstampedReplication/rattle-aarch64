# SPDX-License-Identifier: Apache-2.0
"""Load a single-file Rattle scalar API with a trusted compiler or existing executable."""
from contextlib import contextmanager
import hashlib
import importlib.abc
import importlib.util
import json
import keyword
import os
from pathlib import Path
import platform
import re
import struct
import subprocess
import sys
import tempfile
import types
import weakref

from .runtime import (TYPES, CallTimeout, ProtocolError, RattleCrash,
                      RattleError, RattlePanic, populate)


class SignatureError(ValueError):
    """The module is outside the supported Rattle interface subset."""


class _Lifetime:
    """Keep the compiled file alive until the last exported function is released."""


def _tokens(text):
    """Scan a small declaration subset without interpreting text inside literals."""
    i = 0
    while i < len(text):
        if text[i].isspace():
            i += 1
        elif text.startswith("//", i):
            end = text.find("\n", i)
            i = len(text) if end < 0 else end + 1
        elif text.startswith("/*", i):
            depth, i = 1, i + 2
            while depth and i < len(text):
                if text.startswith("/*", i):
                    depth, i = depth + 1, i + 2
                elif text.startswith("*/", i):
                    depth, i = depth - 1, i + 2
                else:
                    i += 1
            if depth:
                raise SignatureError("unterminated block comment")
        elif text[i] == '"' or text[i] == "'":
            delimiter = text[i]
            i += 1
            while i < len(text) and text[i] != delimiter:
                i += 2 if text[i] == "\\" else 1
            if i >= len(text):
                raise SignatureError("unsupported lifetime or unterminated literal")
            i += 1
            yield "literal"
        else:
            token = TOKEN.match(text, i)
            word = token.group()
            if word in ("r", "br") and token.end() < len(text) and text[token.end()] in '#"':
                raise SignatureError("raw strings and raw identifiers are unsupported")
            yield word
            i = token.end()


TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|->|.")
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")


def _identifier(name):
    if not NAME.fullmatch(name) or keyword.iskeyword(name):
        raise SignatureError(f"invalid exported name {name!r}")
    return name


def _exports(source):
    tokens = list(_tokens(source))
    exports = {}
    i = 0

    def take(expected=None):
        nonlocal i
        if i >= len(tokens) or (expected is not None and tokens[i] != expected):
            raise SignatureError(f"expected {expected or 'a name'} in public function signature")
        i += 1
        return tokens[i - 1]

    records = {}

    def scalar():
        value = take()
        if value not in TYPES:
            raise SignatureError(f"unsupported type {value!r}")
        return value

    def named():
        value = take()
        if value not in TYPES and value not in records:
            raise SignatureError(f"unsupported type {value!r}")
        return value

    def parameter():
        if tokens[i:i+1] == ["&"]:
            take()
            mutable = tokens[i:i+1] == ["mut"]
            if mutable:
                take()
            if tokens[i:i+1] == ["["]:
                take()
                kind = scalar()
                take("]")
                if kind == "char":
                    raise SignatureError("a buffer of char has no Python format")
                return ("mutslice:" if mutable else "slice:") + kind
            value = take()
            if not mutable or value not in records:
                raise SignatureError("a reference is a slice, or `&mut` of a record")
            return "mut:" + value
        if tokens[i:i+1] != ["Option"]:
            return named()
        take()
        take("<")
        take("&")
        kind = "opt:" + named()
        take(">")
        return kind

    def record():
        """`pub struct NAME { pub FIELD: SCALAR, ... }` after `#[repr(C)]`."""
        name = _identifier(take())
        if name in records or name in TYPES:
            raise SignatureError(f"duplicate record {name}")
        take("{")
        fields = []
        while tokens[i:i+1] != ["}"]:
            take("pub")
            key = _identifier(take())
            if key in dict(fields):
                raise SignatureError(f"duplicate field {key}")
            take(":")
            fields.append([key, scalar()])
            if tokens[i:i+1] != [","]:
                break
            take(",")
        take("}")
        if not fields:
            raise SignatureError(f"record {name} has no fields")
        records[name] = fields

    nesting = []
    end = {"(": ")", "[": "]", "{": "}"}
    while i < len(tokens):
        word = take()
        if word in end:
            nesting.append(end[word])
        elif word in end.values():
            if not nesting or nesting.pop() != word:
                raise SignatureError("unbalanced delimiters")
        elif not nesting and word == "pub" and tokens[i:i+1] == ["struct"]:
            if tokens[max(0, i-8):i-1] != ["#", "[", "repr", "(", "C", ")", "]"] and "repr" not in tokens[max(0, i-20):i-1]:
                raise SignatureError("a public struct needs #[repr(C)]")
            take("struct")
            record()
        elif not nesting and word == "pub":
            take("fn")
            name = _identifier(take())
            if name in exports:
                raise SignatureError(f"duplicate public function {name}")
            take("(")
            params = {}
            while tokens[i:i+1] != [")"]:
                key = _identifier(take())
                if key in params:
                    raise SignatureError(f"duplicate argument {key}")
                take(":")
                params[key] = parameter()
                if tokens[i:i+1] != [","]:
                    break
                take(",")
            take(")")
            result = "()"
            if tokens[i:i+1] == ["->"]:
                take()
                result = named()
            take("{")
            nesting.append("}")
            exports[name] = (list(params.items()), result)
    if nesting or not exports:
        raise SignatureError("expected complete top-level pub fn definitions")
    if set(records) & set(exports):
        raise SignatureError("a record and a function share a name")
    return exports, records


def _read(source, *, llvm=False):
    path = Path(source).resolve(strict=True)
    if path.suffix != ".rt":
        raise SignatureError("expected a single .rt module")
    _identifier(path.stem)
    raw = path.read_bytes()
    if llvm and (len(raw) > 32768 or not raw.isascii()):
        raise SignatureError("LLVM mode accepts at most 32 KiB of ASCII source")
    functions, records = _exports(raw.decode("utf-8"))
    if llvm:
        if records:
            raise SignatureError("LLVM mode supports only public u32 functions")
        digest = hashlib.sha256(b"rattle-py:llvm-u32-v1\0" + raw).hexdigest()
        return path, raw, {"functions": functions, "id": digest, "backend": "llvm-u32"}
    digest = hashlib.sha256(b"rattle-py:scalar-v1\0" + raw).hexdigest()
    api = {"functions": functions, "id": digest}
    if records:
        api["records"] = records
    return path, raw, api


def _entrypoint(api):
    """The wrapper's `main`: words from the command line, one result line."""
    records = api.get("records", {})
    lines = ["#![dialect(Rust)]", "mod bindings;", "fn word(at: usize) -> String {",
             "    std::env::args().nth(at).unwrap()", "}", "fn main() -> u8 {",
             "    let command = word(1);",
             "    match command.as_str() {",
             '        "--rattle-api" => {', f'            println!("{api["id"]}");']
    for name, fields in records.items():
        path = f"bindings::{name}"
        values = [f"std::mem::size_of::<{path}>()", f"std::mem::align_of::<{path}>()",
                  *(f"std::mem::offset_of!({path}, {key})" for key, _ in fields)]
        lines.append(f'            println!("{name}{" {}" * len(values)}", {", ".join(values)});')
    lines.append("        },")

    def read(kind, at):
        """An expression for the value whose first word is at `at`."""
        if kind in records:
            fields = ", ".join(f"{key}: {read(one, f'{at} + {n}')}" for n, (key, one) in enumerate(records[kind]))
            return f"bindings::{kind} {{ {fields} }}"
        if kind == "bool":
            return f'word({at}).as_str() == "true"'
        if kind == "char":
            return f"char::from_u32(word({at}).parse::<u32>().unwrap()).unwrap()"
        if kind == "f32":
            return f"f32::from_bits(word({at}).parse::<u32>().unwrap())"
        if kind == "f64":
            return f"f64::from_bits(word({at}).parse::<u64>().unwrap())"
        return f"word({at}).parse::<{kind}>().unwrap()"

    def shown(kind, value):
        if kind in ("f32", "f64"):
            return f"{value}.to_bits()"
        return f"{value} as u32" if kind == "char" else value

    def typed(kind):
        return f"bindings::{kind}" if kind in records else kind

    def parsed(kind, word):
        """An expression for one element from the string `word`."""
        if kind == "bool":
            return f'{word} == "true"'
        if kind in ("f32", "f64"):
            return f"{kind}::from_bits({word}.parse::<u{kind[1:]}>().unwrap())"
        return f"{word}.parse::<{kind}>().unwrap()"

    def width(kind):
        return len(records[kind]) if kind in records else 1

    for name, (params, result) in api["functions"].items():
        lines.append('        "' + name + '" => {')
        lines.append("            let mut at: usize = 2;")
        args, back = [], []
        if any("slice:" in kind for _, kind in params):
            lines.extend(["            let mut given = String::new();",
                          "            std::io::Read::read_to_string(&mut std::io::stdin(), &mut given).unwrap();",
                          "            let mut rows = given.lines();"])
        for i, (_, kind) in enumerate(params):
            form, _, element = kind.partition(":")
            if form in ("slice", "mutslice"):
                lines.extend([f"            let mut arg{i}: Vec<{element}> = Vec::new();",
                              "            for item in rows.next().unwrap().split_whitespace() {",
                              f"                arg{i}.push({parsed(element, 'item')});",
                              "            }"])
                args.append(f"&mut arg{i}[..]" if form == "mutslice" else f"&arg{i}[..]")
                if form == "mutslice":
                    back.append((i, element, True))
            elif form == "mut":
                lines.extend([f"            let mut arg{i}: {typed(element)} = {read(element, 'at')};",
                              f"            at += {width(element)};"])
                args.append(f"&mut arg{i}")
                back.append((i, element, False))
            elif kind.startswith("opt:"):
                inner = kind[4:]
                lines.extend([
                    f"            let held{i}: Option<{typed(inner)}> = if word(at).as_str() == \"1\" {{",
                    f"                let value = {read(inner, 'at + 1')};",
                    f"                at += {1 + width(inner)};",
                    "                Some(value)",
                    "            } else {",
                    "                at += 1;",
                    "                None",
                    "            };"])
                args.append(f"held{i}.as_ref()")
            else:
                lines.extend([f"            let arg{i}: {typed(kind)} = {read(kind, 'at')};",
                              f"            at += {width(kind)};"])
                args.append(f"arg{i}")
        lines.append(f"            {'' if result == '()' else f'let value: {typed(result)} = '}bindings::{name}({', '.join(args)});")

        def show(kind, value):
            parts = [shown(one, f"{value}.{key}") for key, one in records[kind]] if kind in records else [shown(kind, value)]
            lines.append(f'            println!("{" ".join(["{}"] * len(parts))}", {", ".join(parts)});')

        if result == "()":
            lines.append('            println!("()");')
        else:
            show(result, "value")
        for i, element, is_slice in back:
            if is_slice:
                lines.extend([f"            for (index, item) in arg{i}.iter().enumerate() {{",
                              "                if index > 0 {",
                              '                    print!(" ");',
                              "                }",
                              f'                print!("{{}}", {shown(element, "(*item)")});',
                              "            }",
                              '            println!("");'])
            else:
                show(element, f"arg{i}")
        lines.append("        },")
    lines.extend(["        _ => return 64,", "    }", "    0", "}", ""])
    return "\n".join(lines)


def _write(raw, api, folder):
    folder.mkdir()
    (folder / "bindings.rt").write_bytes(raw)
    (folder / "main.rt").write_text(_entrypoint(api), encoding="utf-8")
    return folder / "main.rt"


def wrapper(source, directory):
    """Write compiler inputs for a separate, trusted cross.py build."""
    _, raw, api = _read(source)
    return _write(raw, api, Path(directory))


def _build(raw, api, work, prefix, driver):
    if api.get("backend") == "llvm-u32":
        from . import _llvm
        return _llvm.build(raw, api, work)
    prefix = prefix or os.getenv("RATTLE_PY_NATIVE")
    if not prefix:
        raise ValueError("supply prefix or set RATTLE_PY_NATIVE to a native bootstrap installation")
    driver = driver or os.getenv("RATTLE_PY_DRIVER")
    if not driver:
        driver = Path(__file__).resolve().parents[2] / "bootstrap/build.py"
    if not Path(driver).is_file():
        raise ValueError("supply driver or set RATTLE_PY_DRIVER to this checkout's macos/bootstrap/build.py")
    root = _write(raw, api, work / "sources")
    program = work / "module"
    subprocess.run([sys.executable, "-B", str(driver), str(prefix), str(root), "-o", str(program)],
                   stdin=subprocess.DEVNULL, check=True, timeout=1800)
    return program


def _mode(llvm, prefix, driver, executable):
    if not isinstance(llvm, bool):
        raise TypeError("llvm must be True or False")
    if llvm and any(x is not None for x in (prefix, driver, executable)):
        raise ValueError("LLVM mode cannot use a bootstrap prefix, driver or executable")
    if executable is not None and (prefix is not None or driver is not None):
        raise ValueError("choose a compiler or a prelinked program")


def _populate(module, source, *, prefix=None, driver=None, executable=None, timeout=5, llvm=False):
    _mode(llvm, prefix, driver, executable)
    path, raw, api = _read(source, llvm=llvm)
    work = tempfile.TemporaryDirectory(prefix="rattle-py-")
    try:
        if executable is None:
            program = _build(raw, api, Path(work.name), prefix, driver)
        else:
            program = Path(work.name) / "module"
            program.write_bytes(Path(executable).read_bytes())
            program.chmod(0o700)
        if llvm:
            _platform(program)
        populate(module.__dict__, program, api, timeout)
        lifetime = _Lifetime()
        weakref.finalize(lifetime, work.cleanup)
        # A caller may retain a function after releasing the module.
        for name in api["functions"]:
            module.__dict__[name].__rattle_work__ = lifetime
        module.__file__ = str(path)
        return module
    except BaseException:
        work.cleanup()
        raise


def load(source, **options):
    """Return a Python module backed by isolated native program calls."""
    return _populate(types.ModuleType(Path(source).stem), source, **options)


class _RattleModules(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def __init__(self, path, options):
        self.path, self.options = Path(path).resolve(strict=True), options

    def find_spec(self, fullname, path, target=None):
        if path is not None or not NAME.fullmatch(fullname):
            return None
        file = self.path / (fullname + ".rt")
        if file.is_file() and not file.is_symlink():
            return importlib.util.spec_from_loader(fullname, self, origin=str(file))
        return None

    def exec_module(self, module):
        _populate(module, module.__spec__.origin, **self.options)


@contextmanager
def imports(directory, **options):
    """Enable .rt imports from this one trusted directory after normal Python resolution."""
    loader = _RattleModules(directory, options)
    sys.meta_path.append(loader)
    try:
        yield
    finally:
        sys.meta_path.remove(loader)


def _platform(program):
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise ValueError("native wheels require Apple Silicon")
    with program.open("rb") as source:
        header = source.read(32)
        if len(header) != 32:
            raise ValueError("missing Mach-O header")
        magic, cpu, _, kind, count, size, _, _ = struct.unpack("<8I", header)
        if (magic, cpu, kind) != (0xfeedfacf, 0x100000c, 2):
            raise ValueError("expected a thin arm64 Mach-O executable")
        if size > 16 * 1024 * 1024:
            raise ValueError("oversized load commands")
        commands = source.read(size)
    at, version = 0, None
    for _ in range(count):
        if at + 8 > len(commands):
            raise ValueError("truncated load commands")
        cmd, length = struct.unpack_from("<II", commands, at)
        if length < 8 or at + length > len(commands):
            raise ValueError("malformed load command")
        if cmd == 0x32 and length >= 24:
            target, version = struct.unpack_from("<II", commands, at + 8)
            if target != 1:
                raise ValueError("expected a macOS executable")
        at += length
    if not version or at != size:
        raise ValueError("missing deployment target")
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", str(program)], check=True)
    deps = subprocess.check_output(["/usr/bin/otool", "-L", str(program)], text=True)
    for dep in deps.splitlines()[1:]:
        if not dep.strip().startswith(("/usr/lib/", "/System/Library/")):
            raise ValueError("native wheel has a non-system library dependency")
    major = version >> 16
    if version & 65535:
        # pip's macOS 11+ compatibility tags use major versions only.
        major += 1
    return f"macosx_{max(11, major)}_0_arm64"


def wheel(source, output, *, executable=None, prefix=None, driver=None, timeout=5, llvm=False):
    """Build an independent arm64 wheel using bootstrap, prelinked or explicit LLVM mode."""
    from ._wheel import write_wheel
    _mode(llvm, prefix, driver, executable)
    path, raw, api = _read(source, llvm=llvm)
    package = path.stem
    if not re.fullmatch(r"[a-z][a-z0-9_]*", package) or package.endswith("_") or "__" in package:
        raise SignatureError("use a lowercase Python module name with single internal underscores")
    with tempfile.TemporaryDirectory(prefix="rattle-wheel-") as tmp:
        if executable is None:
            program = _build(raw, api, Path(tmp), prefix, driver)
        else:
            program = Path(tmp) / "module"
            program.write_bytes(Path(executable).read_bytes())
            program.chmod(0o755)
        tag = _platform(program)
        populate({"__name__": package}, program, api, timeout)
        init = ('from pathlib import Path as _Path\n'
                'from .runtime import populate as _populate\n'
                f'_populate(globals(), _Path(__file__).with_name("_program"), {api!r}, {timeout!r})\n')
        files = {
            f"{package}/__init__.py": (init.encode(), 0o644),
            f"{package}/runtime.py": (Path(__file__).with_name("runtime.py").read_bytes(), 0o644),
            f"{package}/_program": (program.read_bytes(), 0o755),
        }
        return write_wheel(output, package, tag, files)
