#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build examples/zlib with rustc instead of Rattle, as an independent source of its streams.

The sources are Rust once their contracts, ghost code and machine code are left out. Each `asm fn`
keeps its ordinary body. No Rattle compiler, code generator or library takes part, so equal streams
say that both compilers gave the same program the same meaning on these inputs. It proves nothing.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

from build import CRATES, PROGRAMS, root

# What the sources use of Rattle's library that Rust's lacks.
SHIM = """
pub trait Model {}

pub fn chunk_at_mut<T, const N: usize>(slice: &mut [T], start: usize) -> &mut [T; N] {
    (&mut slice[start..start + N]).try_into().unwrap()
}

pub trait Zeroable: Copy { const ZERO: Self; }
impl Zeroable for u8 { const ZERO: u8 = 0; }
impl Zeroable for u16 { const ZERO: u16 = 0; }
impl Zeroable for u32 { const ZERO: u32 = 0; }
impl Zeroable for u64 { const ZERO: u64 = 0; }

pub trait Zeroed { fn zeroed(len: usize) -> Self; fn extend_zeroed(&mut self, more: usize); }
impl<T: Zeroable> Zeroed for Vec<T> {
    fn zeroed(len: usize) -> Self { vec![T::ZERO; len] }
    // As in Rattle, new pages stay untouched.
    fn extend_zeroed(&mut self, more: usize) {
        let mut longer = vec![T::ZERO; self.len() + more];
        longer[..self.len()].copy_from_slice(self);
        *self = longer;
    }
}

pub mod io {
    use std::fs::File;
    use std::io::{Read, Result, Write};
    use std::mem::ManuallyDrop;
    use std::os::fd::FromRawFd;
    fn file(fd: u32) -> ManuallyDrop<File> { ManuallyDrop::new(unsafe { File::from_raw_fd(fd as i32) }) }
    pub fn read(fd: u32, buffer: &mut [u8]) -> Result<usize> { file(fd).read(buffer) }
    pub fn write(fd: u32, bytes: &[u8]) -> Result<usize> { file(fd).write(bytes) }
}

pub struct Args(std::env::ArgsOs);
pub fn args() -> Args { Args(std::env::args_os()) }
impl Args {
    pub fn next_bytes(&mut self) -> Option<&'static [u8]> {
        self.0.next().map(|it| &*it.into_encoded_bytes().leak())
    }
}
"""

TOKEN = re.compile(r"""
    (?P<keep> //[^\n]* | b?"(?:\\.|[^"\\])*" | b?'(?:\\.[^']*|[^'\\])' )
  | (?P<attribute> \#!?\[(?:total|never_panics|derive\(Drop\)|(?:dialect|targets)\([^\]]*\))\] )
  | (?P<clause> \b(?:ghost(?:\s+\w+\s*[:=])? | prove! | (?:requires|ensures|always)(?:\s+\w+)? | for\s+"x86[^"]*")\s*\{ )
  | (?P<asm> \basm\s+(?=fn\b) )
""", re.VERBOSE)
INNER = re.compile(r'--[^\n]*|"(?:\\.|[^"\\])*"|[{}]')
RENAMED = {
    "core::slice::chunk_at_mut": "shim::chunk_at_mut",
    "core::marker::Model": "shim::Model",
    "std::vec::Zeroable": "shim::Zeroable",
    "use std::io;": "use shim::io;",
    "std::env::args()": "shim::args()",
    "fn main() -> u8": "fn program() -> u8",
}


def block_end(text, at):
    """Where the AnTT block ends whose first brace is just before `at`."""
    depth = 1
    for found in INNER.finditer(text, at):
        depth += {"{": 1, "}": -1}.get(found[0], 0)
        if depth == 0:
            return found.end()
    raise ValueError("an AnTT block without an end")


def rust(text):
    """Leave out what only Rattle reads."""
    out, at = [], 0
    while found := TOKEN.search(text, at):
        out.append(text[at:found.start()])
        at = found.end()
        if found["keep"]:
            out.append(found[0])
        elif found["clause"]:
            at = block_end(text, at)
            if found[0].startswith(("ghost", "prove")) and text[at:at + 1] in (";", ","):
                at += 1
    text = "".join(out) + text[at:]
    for old, new in RENAMED.items():
        text = text.replace(old, new)
    return text + "\n#[allow(unused_imports)] use {shim::Zeroed as _, core::simd::prelude::*};\n"


def translate(root, target):
    for source in root.rglob("*.rt"):
        path = target / source.relative_to(root).with_suffix(".rs")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(rust(source.read_text(encoding="utf-8")), encoding="utf-8")


def build(destination, rustc="rustc"):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        # The feature is for core::simd. A sum that Rattle proves in range stops the program here if it isn't.
        flags = ["--edition=2024", "-O", "-Coverflow-checks=on", "-Zcrate-attr=feature(portable_simd)",
                 "--cap-lints=allow", f"--remap-path-prefix={work}=.", f"-L{work}", f"--out-dir={work}"]
        env = {**os.environ, "RUSTC_BOOTSTRAP": "1"}

        def compile_one(name, kind, source, deps):
            externs = [f"--extern={it}={work}/lib{it}.rlib" for it in deps]
            subprocess.run([rustc, *flags, f"--crate-name={name}", f"--crate-type={kind}", *externs, source],
                           env=env, check=True, timeout=600)

        (work / "shim.rs").write_text(SHIM)
        compile_one("shim", "rlib", work / "shim.rs", ())
        for name, (_, deps) in CRATES.items():
            translate(root(name).parent, work / "sources" / name)
            source = work / "sources" / name / root(name).with_suffix(".rs").name
            if name in PROGRAMS:
                with source.open("a") as f:
                    f.write("fn main() { std::process::exit(program().into()) }\n")
            compile_one(name, "bin" if name in PROGRAMS else "rlib", source, ("shim", *deps))
        destination.mkdir()
        for name in PROGRAMS:
            (work / name).rename(destination / name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new folder for compress, decompress and reference")
    parser.add_argument("--rustc", default="rustc")
    args = parser.parse_args()
    try:
        build(args.output, args.rustc)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"rust build: {error}\n")


if __name__ == "__main__":
    main()
