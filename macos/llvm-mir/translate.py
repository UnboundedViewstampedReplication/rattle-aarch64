# SPDX-License-Identifier: Apache-2.0
"""Translate the MIR that one Rattle function reaches into LLVM IR.

The input is the text of `mir-text --layouts` (arm64-evidence/validate/dump): the compiler's saved
MIR and the layouts its own layout crate computes. Sizes, alignments, tags and field offsets are
read from that text and never worked out here. Whatever isn't handled is refused by name.
"""
import re

TOKEN = re.compile(r'"[^"]*"|\w+|[(){}\[\],:]')
WRAPPING = {"Add": "add", "Sub": "sub", "Mul": "mul"}


class Refused(Exception):
    pass


def parse(text):
    """A `Debug` text: a number, a word, a list, a dict, or (name, arguments)."""
    tokens = TOKEN.findall(text)

    def items(at, close):
        found = []
        while tokens[at] != close:
            value, at = one(at)
            found.append(value)
            at += tokens[at] == ","
        return found, at + 1

    def one(at):
        word = tokens[at]
        at += 1
        if word == "[":
            return items(at, "]")
        if word.isdigit():
            return int(word), at
        if at < len(tokens) and tokens[at] == "(":
            arguments, at = items(at + 1, ")")
            return (word, arguments), at
        if at < len(tokens) and tokens[at] == "{":
            fields = {}
            at += 1
            while tokens[at] != "}":
                key = tokens[at]
                fields[key], at = one(at + 2)
                at += tokens[at] == ","
            return (word, fields), at + 1
        return word, at

    value, end = one(0)
    if end != len(tokens):
        raise Refused(f"can't read {text!r}")
    return value


def name_of(value):
    return value[0] if isinstance(value, tuple) else str(value)


def show(value):
    """The `Debug` text of a type, as the layout lines spell it."""
    if isinstance(value, tuple):
        return f"{value[0]}({', '.join(show(v) for v in value[1])})"
    return str(value)


class Function:
    def __init__(self, number, name):
        self.number, self.name = number, name
        self.terms, self.layouts, self.lines = {}, {}, []


def read(text):
    functions, impls, here = {}, {}, None
    for line in text.splitlines():
        word, _, rest = line.partition(" ")
        if word == "function":
            number, _, name = rest.partition(" ")
            here = functions[int(number)] = Function(int(number), name.split('"')[1])
        elif word == "impl":
            found = re.match(r"(\d+) trait ItemId \{ hash: \d+ \} method (\d+) (\d+)$", rest)
            impl, index, function = map(int, found.groups())
            impls.setdefault(impl, {})[index] = function
        elif word == "generics":
            here.generics = int(rest)
        elif word == "parameters":
            here.parameters = parse(rest)
        elif word == "result":
            here.result = parse(rest)
        elif word == "variables":
            here.variables = parse(rest)
        elif word == "term":
            index, _, term = rest.partition(" ")
            here.terms[int(index)] = parse(term)
        elif word in ("layout", "tag", "variant", "field"):
            read_layout(here, word, rest)
        elif word.isdigit():
            here.lines.append(rest)
    return functions, impls


def read_layout(here, word, rest):
    found = re.match(r"(\S+?(?:\([^)]*\))?) (\S+) (.*)$", rest)
    ty, path, rest = found.groups()
    table = here.layouts.setdefault(ty, {})
    if rest == "unresolved":
        return
    words = rest.split()
    if word == "layout":
        table[path] = {"size": int(words[1]), "align": int(words[3]), "tag": (0, 0),
                       "variants": {}, "fields": {}}
    elif word == "tag":
        table[path]["tag"] = (int(words[1]), int(words[3]))
    elif word == "variant":
        number = re.match(r"(\d+) tag (?:None|Some\((\d+)\))$", rest)
        table[path]["variants"][int(number[1])] = None if number[2] is None else int(number[2])
    else:
        table[path]["fields"][int(words[0]), int(words[1])] = int(words[3])


class Type:
    """A node of a layout: the layouts of one type by path, and the path."""

    def __init__(self, text, table, path="-"):
        self.text, self.table, self.path = text, table, path
        entry = table[path]
        self.size, self.align, self.tag = entry["size"], entry["align"], entry["tag"]
        self.variants, self.fields = entry["variants"], entry["fields"]

    def field(self, variant, index, what):
        offset = self.fields.get((variant, index))
        path = f"{variant}:{index}" if self.path == "-" else f"{self.path}/{variant}:{index}"
        if offset is None or path not in self.table:
            raise Refused(f"{what}: no layout for field {variant}:{index} of {self.text}")
        inner = Type(f"{self.text} {path}", self.table, path)
        if offset + inner.size > self.size:
            raise Refused(f"{what}: field {variant}:{index} of {self.text} is at {offset}, "
                          f"outside its {self.size} bytes")
        return offset, inner


class Instance:
    """A function with what its caller gave for its generic parameters."""

    def __init__(self, function, arguments):
        self.function, self.arguments = function, arguments

    def type(self, value):
        """The layout of a type as this function's MIR names it."""
        function, text = self.function, show(value)
        if name_of(value) == "Term" and value[1][0] < function.generics:
            index = value[1][0]
            if index < len(self.arguments):
                return self.arguments[index]()
        elif function.layouts.get(text):
            return Type(text, function.layouts[text])
        raise Refused(f"{function.name}: type {text} is unresolved")

    def argument(self, value):
        """A generic argument of a call, looked up only if the callee needs it."""
        function = self.function
        if name_of(value) != "Known":
            raise Refused(f"{function.name}: unsupported generic argument {name_of(value)}")
        index = value[1][0]
        if index < function.generics:
            return lambda: self.type(("Term", [index]))
        term = function.terms[index - function.generics]
        if name_of(term) == "Type":
            return lambda: self.type(term[1][0])
        return lambda: self.type(("Term", [index]))

    def key(self):
        found = []
        for argument in self.arguments:
            try:
                ty = argument()
                found.append((ty.size, ty.align, repr(sorted(ty.table.items()))))
            except Refused:
                found.append(None)
        return self.function.number, tuple(found)


def block(lines, at=0):
    """Statements from `lines[at]` up to the word that closes them."""
    found = []
    while at < len(lines):
        word, _, rest = lines[at].partition(" ")
        head = word.partition("(")[0]
        if word in ("end", "else", "arm", "last"):
            return found, at
        if word == "cond":
            yes, at = block(lines, at + 1)
            no, at = block(lines, at + 1)
            found.append(("cond", parse(rest), yes, no))
        elif word == "switch":
            arms, at = [], at + 1
            while lines[at].startswith("arm "):
                keys = parse(lines[at][4:])
                body, at = block(lines, at + 1)
                arms.append((keys, body))
            last, at = block(lines, at + 1)
            found.append(("switch", parse(rest), arms, last))
        elif word in ("block", "loop", "witness", "storage"):
            body, at = block(lines, at + 1)
            found.append((word, rest, body))
        else:
            found.append((head, parse(lines[at])))
        at += 1
    return found, at


class Module:
    def __init__(self, functions, impls):
        self.functions, self.impls = functions, impls
        self.names, self.todo, self.tables, self.text = {}, [], {}, []

    def symbol(self, instance):
        key = instance.key()
        if key not in self.names:
            self.names[key] = f'@"{instance.function.name}.{len(self.names)}"'
            self.todo.append((self.names[key], instance))
        return self.names[key]

    def function(self, number, arguments, what):
        if number not in self.functions:
            raise Refused(f"{what}: no MIR for function {number}")
        return Instance(self.functions[number], arguments)

    def table(self, impl, what):
        if impl not in self.tables:
            methods = self.impls.get(impl)
            if not methods or sorted(methods) != list(range(len(methods))):
                raise Refused(f"{what}: no methods for impl {impl}")
            symbols = [self.symbol(self.function(methods[i], [], what)) for i in sorted(methods)]
            entries = ", ".join(f"ptr {s}" for s in symbols)
            self.tables[impl] = f"@table.{impl}"
            self.text.append(f"@table.{impl} = internal constant [{len(symbols)} x ptr] [{entries}]")
        return self.tables[impl]

    def translate(self, entry, export):
        """The IR of `entry` and all it reaches. `export` is the name C calls."""
        found = [f for f in self.functions.values() if f.name == entry]
        if len(found) != 1:
            raise Refused(f"there isn't one function named {entry}")
        first = Instance(found[0], [])
        first.type(found[0].result)
        if found[0].parameters:
            raise Refused(f"{entry}: the entry takes parameters")
        symbol = self.symbol(first)
        done = 0
        while done < len(self.todo):
            self.text.append(Body(self, *self.todo[done]).emit())
            done += 1
        self.text.append(f"define void @{export}(ptr %ret) {{\n  call void {symbol}(ptr %ret)\n  ret void\n}}")
        self.text.append("declare void @llvm.memcpy.p0.p0.i64(ptr, ptr, i64, i1)")
        return "\n\n".join(self.text) + "\n"


class Body:
    def __init__(self, module, symbol, instance):
        self.module, self.symbol, self.instance = module, symbol, instance
        function = instance.function
        self.name = function.name
        self.locals = list(function.parameters) + list(function.variables)
        self.allocas, self.lines, self.used, self.count, self.dead = [], [], {}, 0, False

    def refuse(self, what):
        raise Refused(f"{self.name}: {what}")

    def new(self, stem="v"):
        self.count += 1
        return f"%{stem}{self.count}"

    def put(self, line):
        if self.dead:
            self.label(self.new("dead")[1:])
        self.lines.append(f"  {line}")

    def end(self, line):
        self.put(line)
        self.dead = True

    def label(self, name):
        self.lines.append(f"{name}:")
        self.dead = False

    def value(self, line):
        name = self.new()
        self.put(f"{name} = {line}")
        return name

    def alloca(self, size, align):
        name = self.new("s")
        self.allocas.append(f"  {name} = alloca [{size} x i8], align {align}")
        return name

    def local(self, index):
        """The address and the layout of a local."""
        if index not in self.used:
            ty = self.instance.type(self.locals[index])
            self.used[index] = (self.alloca(ty.size, ty.align), ty)
        return self.used[index]

    def operand(self, operand):
        kind, words = operand
        if kind == "Copy":
            return self.local(words[0])
        if kind != "Constant":
            self.refuse(f"unsupported operand {kind}")
        ty = self.instance.type(words[0])
        address = self.alloca(ty.size, ty.align)
        if ty.size:
            self.put(f"store i{8 * ty.size} {words[1]}, ptr {address}")
        return address, ty

    def at(self, address, offset):
        return self.value(f"getelementptr inbounds i8, ptr {address}, i64 {offset}")

    def copy(self, to, source, size):
        if size:
            self.put(f"call void @llvm.memcpy.p0.p0.i64(ptr {to}, ptr {source}, i64 {size}, i1 false)")

    def move(self, to, into, source, ty):
        if into.size != ty.size:
            self.refuse(f"{ty.text} of {ty.size} bytes goes into {into.text} of {into.size}")
        self.copy(to, source, ty.size)

    def number(self, operand):
        address, ty = self.operand(operand)
        kind = f"i{8 * ty.size}"
        return kind, self.value(f"load {kind}, ptr {address}")

    def pointer(self, operand):
        return self.value(f"load ptr, ptr {self.operand(operand)[0]}")

    def place(self, place):
        words = place[1]
        ty = self.instance.type(words["ty"])
        address = self.pointer(words["pointer"])
        for projection in words["projections"]:
            if name_of(projection) != "Field":
                self.refuse(f"unsupported projection {name_of(projection)}")
            offset, ty = ty.field(*projection[1], self.name)
            address = self.at(address, offset)
        return address, ty

    def variant(self, address, ty):
        """The index of the variant that the value at `address` holds."""
        offset, size = ty.tag
        untagged = [v for v, number in ty.variants.items() if number is None]
        found = str(untagged[0] if untagged else 0)
        if not size:
            return found
        tag = self.value(f"load i{8 * size}, ptr {self.at(address, offset)}")
        for variant, number in ty.variants.items():
            if number is not None:
                same = self.value(f"icmp eq i{8 * size} {tag}, {number}")
                found = self.value(f"select i1 {same}, i32 {variant}, i32 {found}")
        return found

    def assign(self, index, rvalue):
        to, into = self.local(index)
        kind, words = rvalue
        if kind == "Operand":
            self.move(to, into, *self.operand(words[0]))
        elif kind == "Cast":
            source, target = words[0], words[1]
            if name_of(source) != "Int" or name_of(target) != "Int":
                self.refuse(f"unsupported cast from {show(source)} to {show(target)}")
            small, value = self.number(words[2])
            large = f"i{8 * into.size}"
            if small != large:
                widen = "sext" if source[1][0].startswith("I") else "zext"
                op = widen if int(small[1:]) < int(large[1:]) else "trunc"
                value = self.value(f"{op} {small} {value} to {large}")
            self.put(f"store {large} {value}, ptr {to}")
        elif kind == "Binary":
            op = words[0]
            if name_of(op) not in WRAPPING or op[1:] != (["Wrapping"],):
                self.refuse(f"unsupported operation {show(op)}")
            size, left = self.number(words[2])
            _, right = self.number(words[3])
            value = self.value(f"{WRAPPING[op[0]]} {size} {left}, {right}")
            self.put(f"store {size} {value}, ptr {to}")
        elif kind == "Construct":
            ty, variant, operands = self.instance.type(words[0]), words[1], words[2]
            if ty.size != into.size:
                self.refuse(f"{ty.text} is built into {into.text}")
            offset, size = ty.tag
            if size and ty.variants.get(variant) is not None:
                self.put(f"store i{8 * size} {ty.variants[variant]}, ptr {self.at(to, offset)}")
            for index, operand in enumerate(operands):
                source, given = self.operand(operand)
                offset, inner = ty.field(variant, index, self.name)
                self.move(self.at(to, offset), inner, source, given)
        elif kind == "Extract":
            address, ty = self.operand(words[0])
            offset, inner = ty.field(words[1], words[2], self.name)
            self.move(to, into, self.at(address, offset), inner)
        elif kind == "Load":
            self.move(to, into, *self.place(words[0]))
        elif kind == "AddressOf":
            address, _ = self.place(words[0])
            self.put(f"store ptr {address}, ptr {to}")
        elif kind in ("VariantAt", "VariantOf"):
            of = self.place if kind == "VariantAt" else self.operand
            value = self.variant(*of(words[0]))
            self.put(f"store i{8 * into.size} {value}, ptr {to}")
        elif kind == "TablePointer":
            term = self.instance.function.terms.get(words[0] - self.instance.function.generics)
            if not term or term[0] != "Impl" or term[1][1]:
                self.refuse("unsupported table: not an impl without parameters")
            table = self.module.table(term[1][0][1]["hash"], self.name)
            self.put(f"store ptr {table}, ptr {to}")
        else:
            self.refuse(f"unsupported value {kind}")

    def call(self, index, function, operands):
        arguments = [self.local(index)[0], *(self.operand(o)[0] for o in operands)]
        kind, words = function
        if kind == "Function":
            number, given = words[0][1]["hash"], [self.instance.argument(a) for a in words[1]]
            callee = self.module.symbol(self.module.function(number, given, self.name))
        elif kind == "Method" and words[0][0] == "FromTable" and not words[3]:
            table = self.pointer(words[0][1][0])
            slot = self.value(f"getelementptr inbounds ptr, ptr {table}, i64 {words[2]}")
            callee = self.value(f"load ptr, ptr {slot}")
        else:
            self.refuse(f"unsupported callee {kind}")
        self.put(f"call void {callee}({', '.join(f'ptr {a}' for a in arguments)})")

    def statements(self, body):
        for statement in body:
            kind = statement[0]
            if kind == "Assign":
                self.assign(*statement[1][1])
            elif kind == "Store":
                place, operand = statement[1][1]
                address, ty = self.place(place)
                self.move(address, ty, *self.operand(operand))
            elif kind == "Call":
                self.call(*statement[1][1])
            elif kind == "Return":
                address, ty = self.operand(statement[1][1][0])
                self.move("%ret", self.instance.type(self.instance.function.result), address, ty)
                self.end("ret void")
            elif kind == "Unreachable":
                self.end("unreachable")
            elif kind == "block":
                self.statements(statement[2])
            elif kind == "storage":
                index, _, ty = statement[1].partition(" ")
                ty = self.instance.type(parse(ty))
                self.put(f"store ptr {self.alloca(ty.size, ty.align)}, ptr {self.local(int(index))[0]}")
                self.statements(statement[2])
            elif kind == "cond":
                _, value = self.number(statement[1])
                bit = self.value(f"trunc i8 {value} to i1")
                yes, no, join = (self.new(s) for s in ("yes", "no", "join"))
                self.end(f"br i1 {bit}, label {yes}, label {no}")
                for label, inner in ((yes, statement[2]), (no, statement[3])):
                    self.label(label[1:])
                    self.statements(inner)
                    if not self.dead:
                        self.end(f"br label {join}")
                self.label(join[1:])
            elif kind == "switch":
                size, value = self.number(statement[1])
                labels = [self.new("arm") for _ in statement[2]]
                last, join = self.new("last"), self.new("join")
                cases = " ".join(f"{size} {key}, label {label}"
                                 for label, (keys, _) in zip(labels, statement[2]) for key in keys)
                self.end(f"switch {size} {value}, label {last} [ {cases} ]")
                for label, inner in [*zip(labels, (b for _, b in statement[2])), (last, statement[3])]:
                    self.label(label[1:])
                    self.statements(inner)
                    if not self.dead:
                        self.end(f"br label {join}")
                self.label(join[1:])
            else:
                self.refuse(f"unsupported statement {kind}")

    def emit(self):
        function = self.instance.function
        given = [f"ptr %a{i}" for i in range(len(function.parameters))]
        for index in range(len(function.parameters)):
            address, ty = self.local(index)
            self.copy(address, f"%a{index}", ty.size)
        body, end = block(function.lines)
        if end != len(function.lines):
            self.refuse("can't read the body")
        self.statements(body)
        if not self.dead:
            self.end("unreachable")
        head = f"define internal void {self.symbol}({', '.join(['ptr %ret', *given])}) {{"
        return "\n".join([head, "entry:", *self.allocas, *self.lines, "}"])


def translate(text, entry, export):
    functions, impls = read(text)
    return Module(functions, impls).translate(entry, export)
