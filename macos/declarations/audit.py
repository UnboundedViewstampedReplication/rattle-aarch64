#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare darwin.tsv with the installed macOS SDK while compiling, never running.

darwin.tsv declares what the Mac layer takes for granted about Darwin: for each
supported call the functions behind it, their types, and the layouts and
numbers. This writes one compile-time check for each row, compiles them against
the SDK, and refuses a table that lacks something the layer's sources use.
"""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import tempfile
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RUNTIME = ROOT / "rattle/compiler/backend/aarch64/macos"
IDENTITY = ROOT / "macos/darwin/library/lib.rt"
TABLE = HERE / "darwin.tsv"
HEADER = ["kind", "name", "declared", "linux", "since"]
KINDS = "call", "type", "field", "constant", "function", "value", "macro", "unchecked"
# What is defined for shim.c: nothing for a program, and library/build.py's flags, so that each is on once.
BUILDS = (), ("RAT_LIBRARY",), ("RAT_LIBRARY", "RAT_CONTAIN", "RAT_EXPLICIT_START")
START, LIBRARY = "start", "library"  # the rows for what runs under no call number, in a program and in a library

# For --linux. These have the rows marked "same" on Linux with the GNU C library.
LINUX_HEADERS = """dirent.h errno.h fcntl.h netinet/in.h netinet/tcp.h poll.h sys/file.h sys/ioctl.h
    sys/mman.h sys/socket.h sys/stat.h sys/uio.h time.h unistd.h""".split()


class Row(NamedTuple):
    line: int
    kind: str
    name: str
    declared: str
    linux: str
    since: str


class Sdk(NamedTuple):
    """A compiler command that finds the headers, where they are, and their version."""
    compiler: tuple
    root: str
    version: tuple


class Uses(NamedTuple):
    """What the layer's sources take from the SDK, as the compiler sees them."""
    calls: dict       # "openat" and so on for each call number, START and LIBRARY
    names: set        # functions, macros, enumerators and types that the sources name
    fields: set       # "stat.st_size"
    passed: set       # error names whose number goes to the program as it is
    layouts: dict     # every field of each structure in the SDK
    errors: set       # every error number that the SDK names


def read(path=TABLE):
    lines = path.read_text().splitlines()
    if lines[0].split("\t") != HEADER:
        raise ValueError(f"{path.name}: invalid header")
    rows = []
    for number, line in enumerate(lines[1:], 2):
        cells = line.split("\t")
        if (len(cells) != len(HEADER) or not all(c and c == c.strip() for c in cells) or cells[0] not in KINDS
                or cells[3] not in ("same", "-") or not re.fullmatch(r"-|\d+\.\d+", cells[4])):
            raise ValueError(f"{path.name}:{number}: invalid row")
        rows.append(Row(number, *cells))
    if len({(r.kind == "call", r.name) for r in rows}) != len(rows):
        raise ValueError(f"{path.name}: a name occurs twice")
    return rows


def installed():
    """Apple's compiler and the SDK that it uses. SDKROOT selects another one, as for xcrun."""
    root = os.environ.get("SDKROOT") or subprocess.run(
        ["xcrun", "--show-sdk-path"], check=True, capture_output=True, text=True).stdout.strip()
    version = json.loads((Path(root) / "SDKSettings.json").read_text())["Version"]
    clang = "xcrun", "clang", "-arch", "arm64", "-isysroot", root, "-ferror-limit=0", "-fno-caret-diagnostics"
    return Sdk(clang, root, tuple(map(int, version.split("."))))


def command(sdk, *args):
    return subprocess.run([*sdk.compiler, "-std=gnu11", *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)


# What the sources use


def sources(runtime=RUNTIME):
    """shim.c and the headers of its folder, without comments and strings."""
    found, waiting = {}, ["shim.c"]
    while waiting:
        name = waiting.pop()
        if name not in found:
            text = (runtime / name).read_text()
            waiting += re.findall(r'(?m)^#include "(.*)"$', text)
            found[name] = re.sub(r"""/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'""", " ", text, flags=re.S)
    return found


def headers(runtime=RUNTIME):
    found = [h for text in sources(runtime).values() for h in re.findall(r"(?m)^#include <(.*)>$", text)]
    return list(dict.fromkeys(found))


def body(function):
    """Its block, which attributes can follow, or None for a declaration."""
    return next((n for n in function.get("inner", ()) if n["kind"] == "CompoundStmt"), None)


def nodes(tree):
    stack = [tree]
    while stack:
        node = stack.pop()
        yield node
        stack += [n for n in reversed(node.get("inner", ())) if n]


class Reach:
    """The functions of the SDK that one call number can get to.

    Follows the syntax tree from rat_linux_call. Where a condition or a switch depends only on the
    number in x[8], or on arguments that do, just the branch for that number counts. Every other
    condition counts both ways, so the result can be too large but not too small.
    """

    def __init__(self, functions, enumerators):
        self.functions, self.enumerators = functions, enumerators
        self.assigned, self.known, self.changed, self.body = {}, {}, set(), None
        self.entry = None

    def of(self, name, number=None):
        self.number, self.found, self.active = number, set(), set()
        self.enter(name, [])
        return self.found

    def enter(self, name, arguments):
        key = name, tuple(arguments)
        if key in self.active:
            return
        self.active.add(key)
        function = self.functions[name]
        if name not in self.assigned:
            changed = set()
            for node in nodes(function):
                if (node["kind"] == "CompoundAssignOperator" or node.get("opcode") in ("=", "++", "--", "&")) and (
                        target := self.plain(node["inner"][0]))["kind"] == "DeclRefExpr":
                    changed.add(target["referencedDecl"]["id"])
            self.assigned[name] = changed
        outer = self.known, self.changed, self.body, self.entry
        self.entry = key
        parameters = [n for n in function["inner"] if n["kind"] == "ParmVarDecl"]
        self.known = {p["id"]: v for p, v in zip(parameters, arguments) if v is not None}
        self.changed, self.body = self.assigned[name], body(function)
        self.visit(self.body)
        self.known, self.changed, self.body, self.entry = outer

    @staticmethod
    def plain(node):
        while node["kind"] in ("ParenExpr", "ImplicitCastExpr", "CStyleCastExpr", "ConstantExpr"):
            node = node["inner"][-1]
        return node

    def value(self, node):
        node = self.plain(node)
        kind, inner = node["kind"], node.get("inner", [])
        if kind in ("IntegerLiteral", "CharacterLiteral"):
            return int(node["value"])
        if kind == "ArraySubscriptExpr":
            base, index = self.plain(inner[0]), self.plain(inner[1])
            if base.get("referencedDecl", {}).get("name") == "x" and index.get("value") == "8":
                return self.number
        if kind == "DeclRefExpr":
            decl = node["referencedDecl"]
            if decl["kind"] == "EnumConstantDecl":
                return self.enumerators.get(decl["id"])
            return None if decl["id"] in self.changed else self.known.get(decl["id"])
        if kind == "UnaryOperator" and node["opcode"] in ("!", "-"):
            value = self.value(inner[0])
            return value if value is None else int(not value) if node["opcode"] == "!" else -value
        if kind == "BinaryOperator":
            left, right = map(self.value, inner)
            operator = node["opcode"]
            if operator in ("&&", "||"):
                decisive = operator == "||"
                if any(v is not None and bool(v) == decisive for v in (left, right)):
                    return int(decisive)
                return None if None in (left, right) else int(not decisive)
            if None not in (left, right) and operator in ("==", "!=", "<", ">", "<=", ">="):
                return int({"==": left == right, "!=": left != right, "<": left < right, ">": left > right,
                            "<=": left <= right, ">=": left >= right}[operator])
        return None

    def run(self, statements, start):
        """Follows statements from the first one that start accepts. Returns how control leaves them, if it must."""
        running = False
        for labels, node in statements:
            running = running or start(labels)
            if running and (left := self.visit(node)):
                return left
        return None

    def labelled(self, body):
        """The statements of a block, each with its case values and labels."""
        found = []
        for node in body.get("inner", ()):
            labels = []
            while node["kind"] in ("CaseStmt", "DefaultStmt", "LabelStmt"):
                labels.append({"CaseStmt": lambda n: self.value(n["inner"][0]), "DefaultStmt": lambda n: "default",
                               "LabelStmt": lambda n: n["declId"]}[node["kind"]](node))
                node = node["inner"][-1]
            found.append((labels, node))
        return found

    def visit(self, node):
        """Adds what a statement or expression can reach. Returns "break" or "leave" if nothing after it runs."""
        kind, inner = node["kind"], [n for n in node.get("inner", ()) if n]
        if kind == "CompoundStmt":
            return self.run(self.labelled(node), lambda labels: True)
        if kind == "SwitchStmt":
            statements, value = self.labelled(inner[-1]), self.value(inner[-2])
            self.visit(inner[-2])
            if value is None:
                for _, n in statements:
                    self.visit(n)
                return None
            wanted = value if any(value in labels for labels, _ in statements) else "default"
            left = self.run(statements, lambda labels: wanted in labels)
            return left if left == "leave" else None
        if kind in ("IfStmt", "ConditionalOperator") and (value := self.value(inner[0])) is not None:
            self.visit(inner[0])
            taken = inner[1:2] if value else inner[2:3]
            return self.visit(taken[0]) if taken else None
        if kind == "IfStmt":
            left = [self.visit(n) for n in inner]
            return left[1] if len(left) == 3 and left[1] == left[2] else None
        if kind == "GotoStmt":
            target = node["targetLabelDeclId"]
            if (target, self.entry) not in self.active:
                self.active.add((target, self.entry))
                block = next(n for n in nodes(self.body) if n["kind"] == "CompoundStmt"
                             and any(target in labels for labels, _ in self.labelled(n)))
                self.run(self.labelled(block), lambda labels: target in labels)
            return "leave"
        if kind == "BreakStmt":
            return "break"
        if kind == "BinaryOperator" and node["opcode"] in ("&&", "||"):
            left = self.value(inner[0])
            if left is not None and bool(left) == (node["opcode"] == "||"):
                return None
        if kind == "VarDecl" and inner and node["id"] not in self.changed:
            self.known[node["id"]] = self.value(inner[-1])
        if kind == "CallExpr":
            callee = self.plain(inner[0]).get("referencedDecl", {})
            for n in inner[1:]:
                self.visit(n)
            if callee.get("name") in self.functions:
                self.enter(callee["name"], [self.value(n) for n in inner[1:]])
            else:
                self.visit(inner[0])
            return "leave" if "noreturn" in callee.get("type", {}).get("qualType", "") else None
        if kind == "DeclRefExpr" and node["referencedDecl"]["kind"] == "FunctionDecl":
            name = node["referencedDecl"]["name"]
            if name in self.functions:
                self.enter(name, [])
            else:
                self.found.add(name)
        for n in inner:
            self.visit(n)
        return "leave" if kind == "ReturnStmt" else None


def used(sdk, runtime=RUNTIME):
    """What the builds of the layer use together. A call has the functions that it uses in any of them."""
    texts = sources(runtime)
    flags = set(re.findall(r"\bRAT_\w+", " ".join(re.findall(r"(?m)^#(?:el)?if.*$", "\n".join(texts.values())))))
    if missed := flags - {f for build in BUILDS for f in build}:
        raise ValueError(f"no build in BUILDS defines {', '.join(sorted(missed))}")
    uses, *others = [built(sdk, runtime, texts, build) for build in BUILDS]
    for other in others:
        uses.names.update(other.names)
        uses.fields.update(other.fields)
        for number, found in other.calls.items():
            uses.calls.setdefault(number, set()).update(found)
    return uses


def built(sdk, runtime, texts, build):
    """Reads one build of the layer's sources with the compiler's own preprocessor and parser."""
    words = {w for t in texts.values() for w in re.findall(r"[A-Za-z_]\w*", re.sub(r"(?m)^#include.*$", "", t))}
    shim = runtime / "shim.c"
    # Without fortified copies, so that memcpy keeps its name.
    options = "-D_FORTIFY_SOURCE=0", *(f"-D{flag}" for flag in build), "-I", str(runtime), str(shim)
    listing = command(sdk, "-E", "-dD", *options)
    parsed = command(sdk, "-fsyntax-only", "-Xclang", "-ast-dump=json", *options)
    for result in listing, parsed:
        if result.returncode:
            raise ValueError(f"the SDK refuses shim.c {' '.join(build)}\n{result.stderr}")
    names, errors, theirs, paths, where = set(), set(), set(), {}, ""
    for line in listing.stdout.splitlines():
        if marker := re.match(r'# \d+ "(.*)"', line):
            where = marker[1]
        elif where.startswith(sdk.root):
            if (path := re.fullmatch(r"#define (\w+) (\w+)\.(\w+)", line)) and path[1] in words:
                paths[path[2], path[3]] = path[1]  # sa_handler, a field that is a macro
            elif macro := re.match(r"#define (\w+)", line):
                names.add(macro[1])
                if where.endswith("/sys/errno.h") and re.match(r"#define E(?!LAST)\w+\s+\(?\d", line):
                    errors.add(macro[1])
            else:
                theirs.update(re.findall(r"\w+", line))
    tree = json.loads(parsed.stdout)["inner"]
    functions, records, enumerators = {}, {}, {}
    for node in tree:
        name, inner = node.get("name", ""), node.get("inner", ())
        if node["kind"] == "FunctionDecl" and body(node) and name in words:
            functions[name] = node
        if node["kind"] == "TypedefDecl" and not node.get("isImplicit") and name in theirs:
            names.add(name)
        if node["kind"] == "EnumDecl":
            for item in inner:
                if item["kind"] == "EnumConstantDecl":
                    enumerators[item["id"]] = item
        for record in nodes(node) if node["kind"] == "RecordDecl" else ():
            if record["kind"] == "RecordDecl" and record.get("completeDefinition"):
                for item in record["inner"]:
                    if item["kind"] == "FieldDecl":
                        records[item["id"]] = record.get("name", ""), item.get("name", "")
    layouts = {}
    for record, item in records.values():
        layouts.setdefault(record, []).extend([macro for (outer, _), macro in paths.items() if outer == item] or [item])
    ours = {m for t in texts.values() for m in re.findall(r"\bstruct\s+(\w+)\s*\{", t)} | {""}
    own = {n for i in enumerators.values() for n in [i["name"]]
           if any(re.search(rf"enum[^;{{]*\{{[^}}]*\b{n}\b", t) for t in texts.values())}
    names |= {i["name"] for i in enumerators.values()} - own
    names |= {f"struct {n}" for n in layouts if n not in ours}
    fields, called, inside = set(), set(), set()
    for function in functions.values():
        for node in nodes(function):
            if node["kind"] == "MemberExpr" and id(node) not in inside:
                record, item = records.get(node["referencedMemberDecl"], ("", ""))
                base, outer = records.get(node["inner"][0].get("referencedMemberDecl"), ("", ""))
                if (outer, item) in paths:
                    record, item = base, paths[outer, item]
                    inside.add(id(node["inner"][0]))
                if record not in ours:
                    fields.add(f"{record}.{item}")
            elif node["kind"] == "DeclRefExpr" and node["referencedDecl"]["kind"] == "FunctionDecl":
                called.add(node["referencedDecl"]["name"])
    # The tree has no names for { .l_type = ... }.
    for name in {n for t in texts.values() for n in re.findall(r"[{,]\s*\.(\w+)\s*=", t)}:
        fields |= {f"{r}.{name}" for r, items in layouts.items() if r in words - ours and name in items}
    gate, *others = [(runtime / name).read_text() for name in ("gate.s", "library.s", "contain.s")]
    defined = functions.keys() | set(re.findall(r"\.globl _(\w+)", "\n".join([gate, *others])))
    called -= defined
    words |= {f"struct {n}" for t in texts.values() for n in re.findall(r"\bstruct\s+(\w+)", t)}
    words -= {n for n in ours if n}
    values = {k: int(v) for k, i in enumerators.items() for v in re.findall(r"'value': '(-?\d+)'", str(i))[:1]}
    reach = Reach(functions, values)
    outside = lambda found: {n for n in found if n in words} & called
    calls = {str(n): outside(reach.of("rat_linux_call", n)) for n in answered(functions["rat_linux_call"], reach)}
    for number, label in re.findall(r"cmp x8, #(\d+)\s+b\.eq (L_\w+)", gate):
        calls[number] = set(re.findall(rf"{label}:\s+bl _(\w+)", gate))
    entries = [n for n, f in functions.items() if n != "rat_linux_call" and (
        f.get("storageClass") != "static" or any(i["kind"] == "ConstructorAttr" for i in f["inner"]))]
    calls[LIBRARY if build else START] = set().union(*(outside(reach.of(n)) for n in entries))
    if build:
        calls[LIBRARY] |= set(re.findall(r"\bbl _(\w+)", "\n".join(others))) - defined
    names -= {"NULL"}  # C's own, and the compiler has a header for it too
    names = (names & words) | (called & words) | set().union(*calls.values())
    group = re.search(r"switch \(errno\) \{(.*?)return -errno;", texts["linux-error.h"], re.S)
    return Uses(calls, names, fields, set(re.findall(r"case (\w+):", group[1])),
                {n: f for n, f in layouts.items() if n not in ours}, errors)


def answered(function, reach):
    """The numbers with a case in rat_linux_call."""
    top = next(n for n in nodes(function) if n["kind"] == "SwitchStmt")
    numbers, waiting = [], list(top["inner"][-1]["inner"])
    while waiting:
        node = waiting.pop()
        if node["kind"] == "CaseStmt":
            numbers.append(reach.value(node["inner"][0]))
            waiting.append(node["inner"][-1])
    return numbers


def available(row, sdk):
    return row.since == "-" or sdk.version >= tuple(map(int, row.since.split(".")))


def gaps(rows, uses, sdk):
    """Where the table and the sources differ. Each line names one thing to add, correct or remove."""
    found = []
    later = {r.name for r in rows if not available(r, sdk)}
    declared = {r.name.split()[0]: set(r.declared.split()) - {"-"} - later for r in rows if r.kind == "call"}
    for number in sorted(uses.calls.keys() | declared.keys()):
        if number not in declared:
            found.append(f"call {number} has no row")
        elif number not in uses.calls:
            found.append(f"call {number} is not answered by the layer")
        elif declared[number] != uses.calls[number]:
            found.append(f"call {number} uses {' '.join(sorted(uses.calls[number])) or '-'}")
    table = {r.name.removesuffix("()"): r for r in rows if r.kind != "call"}
    here = uses.names | uses.fields
    found += [f"{name} is used and has no row" for name in sorted(here - table.keys())]
    for name, row in table.items():
        if name in here:
            if name in later:
                found.append(f"{name} is already in SDK {'.'.join(map(str, sdk.version))}")
        elif (row.linux != "same" and name not in later
              and not {f"struct {name.split('.')[0]}", name.split(".")[0]} & uses.names):
            found.append(f"{name} has a row and is not used")
        if name in uses.passed and row.linux != "same":
            found.append(f"{name} goes to the program as it is and is not marked same")
    return found


# The checks


def condition(row):
    """An expression in C that is true if the headers agree with the row."""
    if row.kind in ("function", "value"):
        return f"__builtin_types_compatible_p(__typeof__({row.name}), {row.declared})"
    if row.kind == "type":
        if size := re.fullmatch(r"(\d+) bytes, aligned to (\d+)", row.declared):
            return f"sizeof({row.name}) == {size[1]} && _Alignof({row.name}) == {size[2]}"
        return f"__builtin_types_compatible_p({row.name}, {row.declared})"
    if row.kind == "field":
        record, field = row.name.split(".")
        offset, declared = re.fullmatch(r"at (\d+), (.+)", row.declared).groups()
        return (f"__builtin_offsetof(struct {record}, {field}) == {offset} && "
                f"__builtin_types_compatible_p(__typeof__(((struct {record} *)0)->{field}), {declared})")
    if row.kind == "constant":
        # As 128-bit numbers, so that -1 is not the largest unsigned number.
        return f"(__int128)({row.name}) == (__int128)({row.declared})"
    return row.declared


def program(rows, includes):
    """One check for each row, on a line that errors report as the table's own."""
    text = [f"#include <{h}>" for h in includes]
    for row in rows:
        if row.kind == "macro":
            # Needs the optimizer: the call has to disappear, or its error attribute stops the build.
            text += [f'__attribute__((error("{row.name} differs"))) void row_{row.line}(void);',
                     f"void check_{row.line}(void) {{", f'#line {row.line} "{TABLE.name}"',
                     f"if (!({condition(row)})) row_{row.line}();", "}"]
        else:
            text += [f'#line {row.line} "{TABLE.name}"', f'_Static_assert({condition(row)}, "{row.name} differs");']
    return "\n".join(text) + "\n"


def identity(path=IDENTITY):
    """The gate keeps 32 bits of six results, and lib.rt gives each of them a type."""
    width = {"u32": 4, "i32": 4, "u64": 8, "i64": 8, "usize": 8, "isize": 8}
    text = []
    for number, line in enumerate(path.read_text().splitlines(), 1):
        if item := re.match(r"pub fn (\w+)\(\) -> (\w+)", line):
            text += [f'#line {number} "{path.name}"',
                     f'_Static_assert(sizeof({item[1]}()) == {width[item[2]]}, "{item[1]} differs");']
    return "\n".join(text) + "\n"


def compile_checks(sdk, text, optimize=False):
    """The lines that fail, as "file:line", with the compiler's messages."""
    with tempfile.TemporaryDirectory(prefix="rattle declarations ") as temp:
        path = Path(temp) / "checks.c"
        path.write_text(text)
        action = ("-O1", "-S", "-o", str(Path(temp) / "checks.s")) if optimize else ("-fsyntax-only",)
        result = command(sdk, *action, str(path))
    failed = {}
    for where, kind, message in re.findall(r"(?m)^([^:\n]+:\d+):(?:\d+:)? (?:fatal )?(error|note): (.*)$", result.stderr):
        if kind == "error":
            failed.setdefault(where, message)
        elif where in failed and message.startswith("expression evaluates"):
            failed[where] += f", {message}"
    if bool(result.returncode) != bool(failed):
        raise RuntimeError(f"the compiler ended with {result.returncode}\n{result.stderr[-4000:]}")
    return failed


def failures(sdk, rows, includes, extra=""):
    """What differs between the rows and the headers."""
    rows = [r for r in rows if r.kind not in ("call", "unchecked") and available(r, sdk)]
    plain, macros = [r for r in rows if r.kind != "macro"], [r for r in rows if r.kind == "macro"]
    failed = compile_checks(sdk, program(plain, includes) + extra)
    if macros:
        failed |= compile_checks(sdk, program(macros, includes), optimize=True)
    return failed


# What stays open


def unchecked(rows, uses, sdk):
    """The properties of the SDK that no check covers, as far as a list can name them."""
    found = [f"{r.name}: {r.declared}" for r in rows if r.kind == "unchecked"]
    found += [f"{r.name}: this SDK is older than {r.since}" for r in rows if not available(r, sdk)]
    checked = {r.name for r in rows if r.kind == "field"}
    for record in sorted({n.split(".")[0] for n in checked}):
        if rest := [f for f in uses.layouts.get(record, []) if f"{record}.{f}" not in checked]:
            found.append(f"struct {record}: the layer does not use {', '.join(rest)}")
    open_ended = [r.name for r in rows if r.kind == "function" and "..." in r.declared]
    found.append(f"{', '.join(open_ended)}: the types of the arguments after the named ones")
    generic = [r.name for r in rows if r.kind == "function" and "void *" in r.declared]
    found.append(f"{', '.join(generic)}: what a void pointer has to point to")
    known = {r.name for r in rows if r.kind == "constant"}
    found.append(f"errors that the layer reports as EIO: {', '.join(sorted(uses.errors - known))}")
    return found


def linux(rows):
    """Compares the rows that the layer passes on unchanged with this machine's Linux headers."""
    same = [r._replace(since="-") for r in rows if r.linux == "same"]
    return len(same), failures(Sdk(("cc",), "/", (0,)), same, LINUX_HEADERS)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--unchecked", action="store_true", help="also list what no check covers")
    parser.add_argument("--linux", action="store_true", help="on Linux, compare the rows marked same with its headers")
    parser.add_argument("--source", type=Path, help="write the generated checks to this new file and stop")
    opts = parser.parse_args()
    rows = read()
    if opts.source:
        checks = [r for r in rows if r.kind not in ("call", "unchecked")]
        with opts.source.open("x") as out:
            out.write(program(checks, headers()) + identity())
        return 0
    if opts.linux:
        if platform.system() != "Linux":
            parser.error("--linux needs Linux and its C headers")
        count, failed = linux(rows)
        print(f"{count} rows are the same on this Linux" if not failed else "\n".join(map(": ".join, failed.items())))
        return int(bool(failed))
    if platform.system() != "Darwin":
        parser.error("this needs a Mac with the Xcode command line tools")
    sdk = installed()
    uses = used(sdk)
    failed = failures(sdk, rows, headers(), extra=identity())
    wrong = [f"{where}: {message}" for where, message in failed.items()] + gaps(rows, uses, sdk)
    print("\n".join(wrong), end="\n" if wrong else "")
    count = {k: sum(r.kind == k and available(r, sdk) for r in rows) for k in KINDS}
    print(f"SDK {'.'.join(map(str, sdk.version))}: " + ", ".join(f"{n} {k}" for k, n in count.items()) + " rows")
    if opts.unchecked:
        print("\n".join(["Not checked:", *unchecked(rows, uses, sdk)]))
    return int(bool(wrong))


if __name__ == "__main__":
    raise SystemExit(main())
