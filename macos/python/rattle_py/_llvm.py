# SPDX-License-Identifier: Apache-2.0
"""Opt-in Apple Silicon lowering of pure public u32 operations to a scalar subprocess."""
import importlib.util
import json
import re
from pathlib import Path
import platform
import subprocess

from . import SignatureError
from .runtime import PANIC_STATUS, panic_record

# Only this adapter knows about panic guards. The shared expression lowerer
# still accepts only pure and total bodies.
PANIC = re.compile(r'//[^\n]*|\bpanic\s*!\s*\(\s*"([A-Za-z0-9][A-Za-z0-9 _.-]{0,95})"\s*\)\s*;')
MARKER = "rp_guard_token_"


def mask_guards(text):
    if MARKER in text:
        raise SignatureError("reserved LLVM guard identifier")
    messages = {}

    def mask(found):
        if found[1] is None:  # line comment
            return found[0]
        marker = MARKER + str(len(messages))
        messages[marker] = found[1]
        return " " + marker + " "

    return PANIC.sub(mask, text), messages


def guarded(ir, index):
    symbol = f"@rp_panic_{index}"
    if ir.count("\nentry:\n") != 1:
        raise ValueError("unexpected LLVM entry block")
    branch = f"""
entry:
  %is_zero = icmp eq i32 %arg, 0
  br i1 %is_zero, label %stop, label %compute
stop:
  call void {symbol}()
  unreachable
compute:
"""
    return f"declare void {symbol}() noreturn\n" + ir.replace("\nentry:\n", branch)



def _lowerer():
    # Tooling wheels carry the checkout's exact implementation. When running
    # directly from the repository, load it by path without changing sys.path.
    from_wheel = Path(__file__).with_name("_llvm_lower.py")
    if from_wheel.is_file():
        from . import _llvm_lower
        return _llvm_lower
    folder = Path(__file__).resolve().parents[1]
    src = folder.parent / "llvm/lower.py"
    if not (folder / "backend.py").is_file() or not src.is_file():
        raise ValueError("install the bridge from a checkout including macos/llvm/lower.py")
    spec = importlib.util.spec_from_file_location("_rattle_llvm_lower", src)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def lower_module(raw, api):
    lower = _lowerer()
    if len(raw) > 32768:
        raise SignatureError("LLVM mode accepts at most 32 KiB of ASCII source")
    try:
        text, messages = mask_guards(lower.body(raw.decode("ascii")))
        words = lower.tokens(text)
    except ValueError as exc:
        raise SignatureError(f"LLVM mode: {exc}") from exc
    at, modules, guards = 0, [], {}
    for index, (name, (params, result)) in enumerate(api["functions"].items()):
        if len(params) != 1 or params[0][1] != "u32" or result != "u32":
            raise SignatureError(f"LLVM mode requires pub fn {name}(arg: u32) -> u32")
        arg = params[0][0]
        if name in lower.RESERVED or arg in lower.RESERVED:
            raise SignatureError(f"LLVM mode does not accept a reserved name in {name}")
        header = ["pub", "fn", name, "(", arg, ":", "u32", ")", "->", "u32", "{"]
        if words[at:at + len(header)] != header:
            raise SignatureError(f"expected only plain public u32 functions, starting at {name}")
        start = at = at + len(header)
        nesting = 1
        while at < len(words) and nesting:
            nesting += int(words[at] == "{") - int(words[at] == "}")
            at += 1
        if nesting:
            raise SignatureError(f"incomplete definition of {name}")
        # One leading zero guard may precede the pure expression.
        if (words[start:start + 5] == ["if", arg, "==", "0u32", "{"]
                and start + 7 < at and words[start + 5] in messages and words[start + 6] == "}"):
            guards[name] = messages.pop(words[start + 5])
            start += 7
        # Preserve every token of the remaining body and its argument name in
        # the name table. Only the single-function adapter signature changes.
        text = (lower.ATTRIBUTE + "\nfn evaluate(x: u32) -> u32 { "
                + " ".join(words[start:at - 1]) + " }")
        try:
            compiler = lower.Lower(text)
            compiler.names = {arg: "%arg"}
            ir = compiler.lower()
        except ValueError as exc:
            raise SignatureError(f"unsupported LLVM body in {name}: {exc}") from exc
        if ir.count("@rat_eval(") != 1:
            raise ValueError("unknown LLVM lowerer ABI")
        if name in guards:
            ir = guarded(ir, index)
        modules.append(ir.replace("@rat_eval(", f"@rp_{index}("))
    if messages:
        raise SignatureError("panic! must be in a single leading zero guard")
    if guards:
        api["panic_guards"] = guards
    if at != len(words) or not modules:
        raise SignatureError("LLVM mode supports only public u32 functions")
    return "\n".join(modules)


def dispatcher(api):
    # No expressions from the source go into C. Names have been restricted to
    # ASCII identifiers by the bridge and the manifest ID is a SHA-256 string.
    declarations, commands = [], []
    for index, name in enumerate(api["functions"]):
        if name in api.get("panic_guards", {}):
            record = panic_record(api, name).decode("ascii")
            declarations.extend([
                f"_Noreturn void rp_panic_{index}(void) {{",
                f"    if (fputs({json.dumps(record)}, stderr) == EOF || fflush(stderr)) _Exit(74);",
                f"    _Exit({PANIC_STATUS});",
                "}",
            ])
        declarations.append(f"extern uint32_t rp_{index}(uint32_t);")
        commands.append(f'    if (!strcmp(argv[1], "{name}")) return send_value(rp_{index}(x));')
    return "\n".join([
        "#include <inttypes.h>", "#include <stdio.h>", "#include <stdlib.h>",
        "#include <string.h>", *declarations,
        "static int send_value(uint32_t x) {",
        '    return printf("%" PRIu32 "\\n", x) < 0;',
        "}",
        "int main(int argc, char **argv) {",
        '    if (argc == 2 && !strcmp(argv[1], "--rattle-api"))',
        f'        return puts("{api["id"]}") < 0;',
        "    if (argc != 3 || !argv[2][0]) return 64;",
        "    for (char *s = argv[2]; *s; ++s) if (*s < '0' || *s > '9') return 64;",
        "    uintmax_t value = strtoumax(argv[2], NULL, 10);",
        "    if (value > UINT32_MAX) return 64;",
        "    uint32_t x = (uint32_t)value;",
        *commands, "    return 64;", "}", ""
    ])


def build(raw, api, work):
    ir = lower_module(raw, api)
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise ValueError("LLVM mode requires Apple Silicon macOS")
    obj, program = work / "functions.o", work / "module"
    clang = ["/usr/bin/clang", "-O3", "-arch", "arm64", "-mmacosx-version-min=15.0"]
    subprocess.run([*clang, "-Wno-override-module", "-x", "ir", "-c", "-", "-o", obj],
                   input=ir.encode("ascii"), check=True, timeout=120)
    source = work / "dispatch.c"
    source.write_text(dispatcher(api), encoding="ascii")
    subprocess.run([*clang, "-std=c11", source, obj, "-o", program],
                   stdin=subprocess.DEVNULL, check=True, timeout=120)
    return program
