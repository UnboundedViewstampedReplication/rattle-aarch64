# SPDX-License-Identifier: Apache-2.0
"""Which file services each method of a file, a shared file and a boxed file asks Darwin for."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import common
import empty
import hosted

LIBRARY = common.ROOT / "rattle/library/std/src"

# How each kind of file is made, from the path of a file that holds "abcdefgh".
FILES = {
    "File": 'File::options().read(true).write(true).open("data").unwrap()',
    "&File": '&shared',
    "Arc<File>": 'Arc::new(File::options().read(true).write(true).open("data").unwrap())',
    "Box<File>": 'Box::new(File::options().read(true).write(true).open("data").unwrap())',
}

# Each case: its method, the calls it may make and its code. A read with no room also asks
# getsockopt, to leave a socket's datagram, and a list of no buffers asks fcntl for the access mode,
# to answer as Linux does, instead of transferring.
CASES = {
    "read": ("read", "read", "let mut b = [0u8; 4]; f.read(&mut b).unwrap();"),
    "read/empty": ("read", "read getsockopt", "let mut b = [0u8; 0]; f.read(&mut b).unwrap();"),
    "read_vectored": ("read_vectored", "readv",
                      "let mut a = [0u8; 2]; let mut b = [0u8; 2]; f.read_vectored("
                      "&mut [IoSliceMut::new(&mut a), IoSliceMut::new(&mut b)]).unwrap();"),
    "read_vectored/none": ("read_vectored", "fcntl", "f.read_vectored(&mut []).unwrap();"),
    "read_vectored/empty": ("read_vectored", "readv getsockopt",
                            "let mut a = [0u8; 0]; "
                            "f.read_vectored(&mut [IoSliceMut::new(&mut a)]).unwrap();"),
    "read_to_end": ("read_to_end", "read fstat lseek",
                    "let mut v = Vec::new(); f.read_to_end(&mut v).unwrap();"),
    "read_to_string": ("read_to_string", "read fstat lseek",
                       "let mut s = String::new(); f.read_to_string(&mut s).unwrap();"),
    "read_exact": ("read_exact", "read",
                   "let mut b = [0u8; 4]; f.read_exact(&mut b).unwrap();"),
    "read_exact/empty": ("read_exact", "", "f.read_exact(&mut []).unwrap();"),
    "write": ("write", "write", 'f.write(b"xy").unwrap();'),
    "write_all": ("write_all", "write", 'f.write_all(b"xy").unwrap();'),
    "write_vectored": ("write_vectored", "writev",
                       'f.write_vectored(&[IoSlice::new(b"x"), IoSlice::new(b"y")]).unwrap();'),
    "write_vectored/none": ("write_vectored", "fcntl", "f.write_vectored(&[]).unwrap();"),
    "flush": ("flush", "", "f.flush().unwrap();"),
    "seek": ("seek", "lseek", "f.seek(SeekFrom::Start(0)).unwrap();"),
}
SERVICES = """read readv pread preadv write writev pwrite pwritev lseek fstat fstatat fcntl ioctl
    fsync ftruncate dup2 openat close getsockopt""".split()


def recorder():
    """C that is put into the program and writes down its own calls on files."""
    types = {
        "read": "ssize_t|int a, void *b, size_t c", "write": "ssize_t|int a, const void *b, size_t c",
        "readv": "ssize_t|int a, const struct iovec *b, int c",
        "writev": "ssize_t|int a, const struct iovec *b, int c",
        "pread": "ssize_t|int a, void *b, size_t c, off_t d",
        "pwrite": "ssize_t|int a, const void *b, size_t c, off_t d",
        "preadv": "ssize_t|int a, const struct iovec *b, int c, off_t d",
        "pwritev": "ssize_t|int a, const struct iovec *b, int c, off_t d",
        "lseek": "off_t|int a, off_t b, int c", "fstat": "int|int a, struct stat *b",
        "fstatat": "int|int a, const char *b, struct stat *c, int d",
        "fcntl": "int|int a, int b, void *c", "ioctl": "int|int a, unsigned long b, void *c",
        "fsync": "int|int a", "ftruncate": "int|int a, off_t b", "dup2": "int|int a, int b",
        "openat": "int|int a, const char *b, int c, int d", "close": "int|int a",
        "getsockopt": "int|int a, int b, int c, void *d, socklen_t *e",
    }
    lines = ["#include <crt_externs.h>", "#include <dlfcn.h>", "#include <fcntl.h>",
             "#include <stdio.h>", "#include <string.h>", "#include <sys/ioctl.h>",
             "#include <sys/socket.h>", "#include <sys/stat.h>", "#include <sys/uio.h>",
             "#include <unistd.h>",
             "static int ours(const void *from) { Dl_info i; return dladdr(from, &i) &&"
             " i.dli_fbase == (const void *)_NSGetMachExecuteHeader(); }"]
    swaps = []
    for name in SERVICES:
        result, parameters = types[name].split("|")
        names = ", ".join(p.split()[-1].lstrip("*") for p in parameters.split(","))
        body = f'if (ours(__builtin_return_address(0))) dprintf(2, "call {name}\\n"); '
        if name == "write":  # the program's marks go through the same call
            body = ('if (ours(__builtin_return_address(0))) { if (a == 2) return write(a, b, c);'
                    ' dprintf(2, "call write\\n"); } ')
        lines.append(f"static {result} on_{name}({parameters}) {{ {body}return {name}({names}); }}")
        swaps.append(f"{{(const void *)on_{name}, (const void *){name}}}")
    lines.append('__attribute__((used, section("__DATA,__interpose"))) static const void '
                 f"*swaps[][2] = {{{', '.join(swaps)}}};")
    return "\n".join(lines) + "\n"


def program():
    """One function for each case and kind of file, between two marks on standard error."""
    functions, calls = [], []
    for k, (kind, make) in enumerate(FILES.items()):
        for c, (case, (_, _, code)) in enumerate(CASES.items()):
            name = f"case_{k}_{c}"
            shared = 'let shared = File::options().read(true).write(true).open("data").unwrap(); ' \
                if kind == "&File" else ""
            functions.append(f"#[unconfined]\nfn {name}() {{\n    {shared}let mut f = {make};\n"
                             f"    mark(b\"@{kind} {case}\\n\");\n    {code}\n"
                             "    mark(b\"@end\\n\");\n}\n")
            calls.append(f"    {name}();\n")
    return ("use std::fs::File;\nuse std::io::{IoSlice, IoSliceMut, Read, Seek, SeekFrom, Write};\n"
            "use std::sync::Arc;\n\n#[unconfined]\nfn mark(text: &[u8]) {\n"
            "    std::io::stderr().write_all(text).unwrap();\n}\n\n" + "\n".join(functions)
            + "\n#[unconfined]\nfn main() -> u8 {\n" + "".join(calls) + "    0\n}\n")


def trace(prefix, folder, library=None):
    """Build the program, run it with the recorder and return each case's calls."""
    folder.mkdir()
    source, c = folder / "methods.rt", folder / "record.c"
    source.write_text(program())
    c.write_text(recorder())
    record = folder / "record.dylib"
    common.run("xcrun", "clang", "-arch", "arm64", "-O1", "-Wall", "-Werror", "-dynamiclib", c,
               "-o", record)
    binary = folder / "methods"
    if library is None:  # the compiler's own library, and the Mac runtime of this checkout
        binary = empty.program(prefix, empty.RUNTIME, folder / "native", source)
    else:  # a changed standard library has to be compiled from its source
        kit = folder / "kit"
        (kit / "bin").mkdir(parents=True)
        os.symlink(prefix / "bin/rattle-host", kit / "bin/rattle-host")
        (kit / "share/rattle").mkdir(parents=True)
        os.symlink(library, kit / "share/rattle/library")
        hosted.build(kit, source, folder / "methods.s", "baseline", "macos")
        hosted.link(folder / "methods.s", binary)
    (folder / "data").write_bytes(b"abcdefgh")
    done = subprocess.run([str(binary)], cwd=folder, capture_output=True, text=True, timeout=60,
                          env=dict(os.environ, DYLD_INSERT_LIBRARIES=str(record)))
    common.need(done.returncode == 0, f"the program ended with {done.returncode}: "
                f"{done.stderr[-500:]}")
    found, now = {}, None
    for line in done.stderr.splitlines():
        if line == "@end":
            now = None
        elif line.startswith("@"):
            now = found.setdefault(line[1:], [])
        elif now is not None and line.startswith("call "):
            now.append(line[5:])
    common.need(len(found) == len(FILES) * len(CASES), f"{len(found)} cases ran")
    return found


def undeclared(found):
    """The calls outside their method's allowance."""
    faults = []
    for key, calls in found.items():
        allowed = set(CASES[key.split(" ")[1]][1].split())
        faults += [f"{key}: {call}" for call in sorted(set(calls) - allowed)]
    return faults


def methods_of(file, trait):
    """The names of a trait's methods."""
    text = (LIBRARY / file).read_text()
    body = text[text.index(f"pub trait {trait} "):]
    body = body[:body.index("\n}\n")]
    return re.findall(r"^    (?:unsafe )?fn (\w+)", body, re.M)


def check(arguments):
    prefix = common.kit(arguments.kit)
    all_methods = (methods_of("io/read.rt", "Read") + methods_of("io/output.rt", "Write")
                   + methods_of("io/seek.rt", "Seek"))
    traced = {method for method, *_ in CASES.values()}
    unresolved = [m for m in all_methods if m not in traced]
    with common.scratch() as folder:
        found = trace(prefix, folder / "kit")
        for key, calls in found.items():
            print(f"{key}: {' '.join(calls) or 'no call'}")
        faults = undeclared(found)
        common.need(not faults, "; ".join(faults))
        print(f"{len(found)} cases of {len(FILES)} kinds of file within their allowances")
        print(f"{len(traced)} of {len(all_methods)} methods of Read, Write and Seek traced; "
              f"{len(unresolved)} unresolved on each kind: {', '.join(unresolved)}")

        # Control: a shared file's vectored read also asks for the file's status.
        planted = folder / "library"
        shutil.copytree(prefix / "share/rattle/library", planted)
        source = planted / "std/src/fs/file/shared.rt"
        text = source.read_text()
        line = "io::described(io::read_vectored(self.descriptor(), buffers))"
        common.need(line in text, "nothing to plant in shared.rt")
        source.write_text(text.replace(
            line, "let mut status = [0; 144];\n        let _ = unsafe { crate::intrinsics::fstat("
            "self.descriptor(), status.as_mut_ptr()) };\n        " + line, 1))
        faults = undeclared(trace(prefix, folder / "planted", planted))
        common.need(faults and all(re.fullmatch(r"&File read_vectored\S*: fstat", f)
                                   for f in faults), f"the planted call: {faults}")
        print(f"control: the planted call is refused, {faults[0]} and {len(faults) - 1} more")
