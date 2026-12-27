-- SPDX-License-Identifier: Apache-2.0
-- A one-instruction oracle for a fixed scalar subset. Addresses and
-- registers are unsigned words. The four memory words begin at X4.
import Std

namespace DarwinOracle

structure Cpu where
  pc : Nat
  x0 : Nat
  x1 : Nat
  x2 : Nat
  x3 : Nat
  x4 : Nat
  x5 : Nat
  x30 : Nat
  nzcv : Nat
  mem0 : Nat
  mem1 : Nat
  mem2 : Nat
  mem3 : Nat

def modulus : Nat := 2 ^ 64

def wrap (x : Nat) : Nat := x % modulus

def sub64 (a b : Nat) : Nat := wrap (a + modulus - b)

-- N is the sign bit, Z tests zero, C indicates no borrow, and V
-- detects opposite operand signs with the result sign changed.
def subFlags (a b r : Nat) : Nat :=
  let sa := a >>> 63
  let sb := b >>> 63
  let sr := r >>> 63
  8 * sr + (if r = 0 then 4 else 0) + (if b ≤ a then 2 else 0) +
    (if sa ≠ sb ∧ sr ≠ sa then 1 else 0)

def replaceBits (old value offset width : Nat) : Nat :=
  let mask := (1 <<< width) - 1
  let field := (old >>> offset) &&& mask
  old - (field <<< offset) + ((value &&& mask) <<< offset)

-- Construct the instruction from its operand fields, independently of
-- the input word. Each case returns that encoding and the entire state.
def evaluate (name : String) (s : Cpu) : Option (Nat × Cpu) :=
  let next := { s with pc := wrap (s.pc + 4) }
  let x0 := fun n => { next with x0 := wrap n }
  let distance := 12
  let target := wrap (s.pc + distance)
  let delta := distance / 4
  let branch := fun pc => { s with pc := pc }
  let call := fun pc => { s with pc := pc, x30 := next.pc }
  let wide := fun (op imm half : Nat) => op ||| (half <<< 21) ||| (imm <<< 5)
  let immediate := fun (op : Nat) => op ||| (37 <<< 10) ||| (1 <<< 5)
  let regs := fun (op : Nat) => op ||| (2 <<< 16) ||| (1 <<< 5)
  let mem := fun (op bytes scale : Nat) => op ||| ((bytes / scale) <<< 10) ||| (4 <<< 5)
  let pair := fun (op : Nat) => op ||| ((16 / 8) <<< 15) ||| (1 <<< 10) ||| (4 <<< 5)
  match name with
  | "movz" => some (wide 0xd2800000 0x1234 1, x0 (0x1234 <<< 16))
  | "movk" => some (wide 0xf2800000 0xabcd 2, x0 (replaceBits s.x0 0xabcd 32 16))
  | "addi" => some (immediate 0x91000000, x0 (s.x1 + 37))
  | "subi" => some (immediate 0xd1000000, x0 (sub64 s.x1 37))
  | "add" => some (regs 0x8b000000, x0 (s.x1 + s.x2))
  | "sub" => some (regs 0xcb000000, x0 (sub64 s.x1 s.x2))
  | "subs" =>
    let r := sub64 s.x1 s.x2
    some (regs 0xeb000000, { next with x0 := r, nzcv := subFlags s.x1 s.x2 r })
  | "mul" => some (regs (0x9b000000 ||| (31 <<< 10)), x0 (s.x1 * s.x2))
  | "and" => some (regs 0x8a000000, x0 (s.x1 &&& s.x2))
  | "orr" => some (regs 0xaa000000, x0 (s.x1 ||| s.x2))
  | "eor" => some (regs 0xca000000, x0 (s.x1 ^^^ s.x2))
  | "ldr" => some (mem 0xf9400000 8 8, x0 s.mem1)
  | "str" => some (mem 0xf9000000 8 8, { next with mem1 := s.x0 })
  | "ldrb" => some (mem 0x39400000 3 1, x0 ((s.mem0 >>> 24) &&& 255))
  | "strb" => some (mem 0x39000000 3 1, { next with mem0 := replaceBits s.mem0 s.x0 24 8 })
  | "stp" => some (pair 0xa9000000, { next with mem2 := s.x0, mem3 := s.x1 })
  | "ldp" => some (pair 0xa9400000, { next with x0 := s.mem2, x1 := s.mem3 })
  | "adrp" =>
    let pages : Nat := 3
    let bits := ((pages % 4) <<< 29) ||| ((pages / 4) <<< 5)
    some (0x90000000 ||| bits, x0 ((s.pc / 4096 + pages) * 4096))
  | "b" => some (0x14000000 ||| delta, branch target)
  | "beq" => some (0x54000000 ||| (delta <<< 5), if s.nzcv &&& 4 = 4 then branch target else next)
  | "cbz" => some (0xb4000000 ||| (delta <<< 5) ||| 1, if s.x1 = 0 then branch target else next)
  | "cbnz" => some (0xb5000000 ||| (delta <<< 5) ||| 1, if s.x1 ≠ 0 then branch target else next)
  | "bl" => some (0x94000000 ||| delta, call target)
  | "blr" => some (0xd63f0000 ||| (5 <<< 5), call s.x5)
  | "ret" => some (0xd65f0000 ||| (30 <<< 5), branch s.x30)
  | "nop" => some (0xd503201f, next)
  | _ => none

def fields (s : Cpu) : List Nat :=
  [s.pc, s.x0, s.x1, s.x2, s.x3, s.x4, s.x5, s.x30, s.nzcv, s.mem0, s.mem1, s.mem2, s.mem3]

def row (name : String) (tokens : List String) : Except String String := do
  let some values := tokens.mapM String.toNat? | throw "expected decimal numbers"
  let [op, pc, x0, x1, x2, x3, x4, x5, x30, nzcv, mem0, mem1, mem2, mem3] := values
    | throw "expected an instruction word and 13 state fields"
  let before : Cpu := ⟨pc, x0, x1, x2, x3, x4, x5, x30, nzcv, mem0, mem1, mem2, mem3⟩
  if nzcv ≥ 16 || (fields before).any (· ≥ modulus) then throw "invalid register or flags"
  let some (expected, after) := evaluate name before | throw "unknown instruction"
  if op ≠ expected then throw s!"expected word {expected}, got {op}"
  return String.intercalate " " (name :: (op :: fields after).map toString)

end DarwinOracle

def main (args : List String) : IO Unit := do
  let [input] := args | throw (IO.userError "usage: lean --run Model.lean INPUT")
  let text ← IO.FS.readFile input
  for line in text.splitOn "\n" do
    let spaced := (line.replace "\r" " ").replace "\t" " "
    let parts := (spaced.splitOn " ").filter (· != "")
    if let name :: tokens := parts then
      match DarwinOracle.row name tokens with
      | .ok result => IO.println result
      | .error msg => throw (IO.userError s!"{name}: {msg}")
