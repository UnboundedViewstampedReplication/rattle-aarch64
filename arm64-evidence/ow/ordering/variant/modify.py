#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Edit only the copied generator crates in a new native harness."""
from pathlib import Path
import sys
import shutil

harness=Path(sys.argv[1]).resolve()
source=Path(sys.argv[2]).resolve()
if harness.is_relative_to(source) or not (harness/"runtime/helpers.rt").is_file():
    raise ValueError("use a fresh harness outside the checkout")
for name in ["virtual","lower"]:
    shutil.copytree(source/name/"src",harness/name)

def modify(name, changes):
    path=harness/name
    text=path.read_text()
    for before, after in changes:
        if text.count(before)!=1:
            raise ValueError(f"{name}: expected one occurrence of {before}")
        text=text.replace(before,after)
    path.write_text(text)

modify("limits/src/lib.rt",[("256 << 20","1 << 20")])
modify("runtime/linux.rt",[
    ("Instruction::{Mov, MovZero, Syscall,", "Instruction::{Barrier, Mov, MovZero, Syscall,"),
    ("asm.emit(Syscall);","asm.emit(Barrier);\n    asm.emit(Syscall);\n    asm.emit(Barrier);"),
    ("asm.emit(SyscallNamed(label));","asm.emit(Barrier);\n    asm.emit(SyscallNamed(label));\n    asm.emit(Barrier);")])
modify("runtime/slots.rt",[
    ("asm.emit(Atomic(AtomicOp::CompareSwap,","asm.emit(a64_assembler::Instruction::Relative(RelativeOp::BranchIfZero(X9), 4));\n    asm.emit(Atomic(AtomicOp::CompareSwap,")])
for name,expected in [("virtual/lower.rt","SCRATCH"),("lower/sync.rt","expected")]:
    match="asm.emit(A::Atomic(AtomicOp::CompareSwap, width, "+expected+","
    modify(name,[(match, "asm.emit(A::Relative(a64_assembler::RelativeOp::BranchIfZero("+expected+"), 4));\n            "+match)])
