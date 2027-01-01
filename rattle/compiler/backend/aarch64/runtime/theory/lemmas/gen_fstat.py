# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
"""Writes Fstat.antt beside this file: the case splits of its proof are too many to keep by hand.

    python3 gen_fstat.py [OUT]

The table of moves is read from `../translate/src/Stat.antt`; `steps` below mirrors the routine's code.
Both are only guides to the proof: what is written is checked against the real table and code."""
import os, re, sys, textwrap
here = os.path.dirname(os.path.abspath(__file__))
out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, 'Fstat.antt')
table = open(os.path.join(here, '../translate/src/Stat.antt')).read()
moves = [tuple(map(int, m)) for m in
         re.findall(r'record \{ source = (\d+); target = (\d+); width = (\d+) \}', table)]
assert moves
head = r'''-- Made by `python3 gen_fstat.py` in this folder: change that file and run it, not this one.
-- Copyright 2026 Anthropic PBC
-- SPDX-License-Identifier: Apache-2.0

-- The routine of `fstat` hands Linux the right request, and turns Linux's answer into x86-64's
-- `struct stat`. Linux's part, between the two, is not here, and neither half puts `fstat` into the
-- theorem.
--
-- Whoever joins the two halves: between them Linux writes 128 bytes at `sp - 128`. That needs that
-- nothing of the program lives below its `sp` at the call. AArch64 Linux has no red zone
-- (`redZone = 0` in the model's `Signal/Frame`), and the generated code keeps `sp` where it is from
-- `Enter` to `Leave` (`o3/emit/README.md`).
--
-- That `x10` still holds the buffer after the call is the model's `Resumes.keeps_others`
-- (`refinement/linux`, `Lemmas/Services.antt`): a call changes `x0`, `x16`, `x17` and `x18` alone. For `svc #n` the runtime
-- states it as `IsNamedLinux.resumes`, which has not been shown of the model.

from A64.Base use load, stored, wrap
from A64Translate.Moves use Move, translate
from A64Translate.Stat use stat_moves
from A64Native.Chip64 use AllPass
from A64Small.Core64 use
    Core64, StackOk, byte_count, effective, read_zr, reg_field, register_number
from A64Small.Machine64 use execute64, shifted_word
from Prim.Native.Nat use suc, zero, ℕ, ◌%◌, ◌+◌, ◌-◌, ◌/◌, ◌<◌, ◌^◌, ◌≤◌
from Rattle.a64_assembler.specs.Assembler use Binds, Fragment, Is, Label, ◌▹◌
from Rattle.a64_assembler.specs.Instructions use
    Bits16, Bits32, Bits64, Bits8, Load, LoadPair, Mov, Offset, Register, Ret, Right, ShiftImm, Sp, Store, StorePair,
    SyscallNamed, Width, X0, X1, X10, X11, X12, X13, X8, X9, Zr
from Rattle.a64_assembler.specs.Sequences use AddNumber, offset_from
from Rattle.runtime.specs.Stat use ConvertsStat, FstatCode
from Rattle.runtime_theory.specs.Lemmas.Runs use
    Performs, Task, labeled, later, here, looking_ahead, operates_on, plainly, regroups, ◌◁◌
from Rattle.runtime_theory.specs.Lemmas.Runs use
    branches_if_nonzero, loads, loads_pair, passes, stores, stores_pair
from RattleIntegers.Integer use pos
from RattleLanguage.Bytes use range
from native.Bool use eqb, leb, ltb
from native.List use drop, get_or
from std.Bool use Bool, cond, false, true, ◌&&◌, ◌||◌
from native.Nat use add-zero
from std.List use List, [], ◌∷◌
from std.Path use ap, ap₂, refl, sym, ◌∙◌, ◌≡◌

-- ## The request

-- Linux's `fstat` is call 80. The descriptor stays in `x0`, `x1` is 128 bytes of the routine's own
-- stack, and the program's buffer waits in `x10`.
pub fstat_requests : {task : Task} {s : Core64}
    → 128 ≤ s.register Sp
    → s.register Sp < 2 ^ 48
    → s.register Sp % 16 ≡ 0
    → ((after : Core64)
          → after.register X0 ≡ s.register X0
          → after.register X1 ≡ s.register Sp - 128
          → after.register X8 ≡ 80
          → after.register X10 ≡ s.register X1
          → after.register Sp ≡ s.register Sp - 128
          → after.register Sp % 16 ≡ 0
          → after.bytes ≡ s.bytes
          → after.flags ≡ s.flags
          → ((r : Register)
                → eqb (register_number r) (register_number X1) ≡ false
                → eqb (register_number r) (register_number X8) ≡ false
                → eqb (register_number r) (register_number X10) ≡ false
                → eqb (register_number r) (register_number Sp) ≡ false
                → after.register r ≡ s.register r)
          → Performs task ((Is (SyscallNamed 5) ▹ Is (Mov X9 X0)) ▹ ConvertsStat) after)
    → Performs task (FstatCode 80) s
fstat_requests {s} fits low aligned next =
    let lowered : (s.register Sp + (2 ^ 64 - 128 % 2 ^ 64)) % 2 ^ 64 ≡ s.register Sp - 128 =
      omega only (fits, low) in
    let still : (s.register Sp - 128) % 16 ≡ 0 = omega only (fits, aligned) in
    plainly ◁ operates_on tt ◁ plainly ◁ regroups ◁ plainly ◁ next _
      refl lowered refl refl lowered
      (ap (λ n. n % 16) lowered ∙ still) refl refl
      (λ r one eight ten stack. grind_qf only (one, eight, ten, stack))

-- ## The answer

-- One store: `width` bytes at `target`, of which the first `known` are the bytes at `source` of what
-- Linux wrote and the rest are zero.
record Piece : Type 0 where
  target : ℕ
  width : ℕ
  source : ℕ
  known : ℕ

-- The memory once the pieces are stored, the last one first in the list.
painted : (memory : ℕ → ℕ) (stack buffer : ℕ) → List Piece → ℕ → ℕ
painted memory stack buffer [] a = memory a
painted memory stack buffer (p ∷ pieces) a =
    cond (leb (buffer + p.target) a && ltb a (buffer + p.target + p.width))
      (cond (ltb (a - (buffer + p.target)) p.known)
        (memory (stack + p.source + (a - (buffer + p.target))) % 256)
        0)
      (painted memory stack buffer pieces a)

abbrev Within : List Piece → Type 0
Within [] = Unit
Within (p ∷ pieces) = (p.target + p.width ≤ 144) × Within pieces

'''
open(out,'w').write(head)
body = r'''
-- A word that was loaded from `from`, stored at `to`.
stored_loaded : (count known to from : ℕ) (memory bytes : ℕ → ℕ) (a : ℕ)
    → stored count to (load known from memory) bytes a
      ≡ cond (leb to a && ltb a (to + count))
          (cond (ltb (a - to) known) (memory (from + (a - to)) % 256) 0)
          (bytes a)
unfolding stored load
stored_loaded zero known to from memory bytes a =
    let none : leb to a && ltb a (to + 0) ≡ false = grind_qf in
    rw none refl
stored_loaded (suc count) zero to from memory bytes a =
    by (eqb a to) refl (stored_loaded count zero (to + 1) (from + 1) memory bytes a)
  where
    by : (b : Bool) → eqb a to ≡ b
        → stored count (to + 1) (load zero (from + 1) memory) bytes a
          ≡ cond (leb (to + 1) a && ltb a (to + 1 + count))
              (cond (ltb (a - (to + 1)) zero) (memory (from + 1 + (a - (to + 1))) % 256) 0)
              (bytes a)
        → stored (suc count) to (load zero from memory) bytes a
          ≡ cond (leb to a && ltb a (to + suc count))
              (cond (ltb (a - to) zero) (memory (from + (a - to)) % 256) 0)
              (bytes a)
    by true same _ = grind_qf only same
    by false other rest = grind_qf only (other, rest)
stored_loaded (suc count) (suc known) to from memory bytes a =
    by (eqb a to) refl (stored_loaded count known (to + 1) (from + 1) memory bytes a)
  where
    low : load (suc known) from memory % 256 ≡ memory from % 256
    low = omega
    high : load (suc known) from memory / 256 ≡ load known (from + 1) memory
    high = omega
    by : (b : Bool) → eqb a to ≡ b
        → stored count (to + 1) (load known (from + 1) memory) bytes a
          ≡ cond (leb (to + 1) a && ltb a (to + 1 + count))
              (cond (ltb (a - (to + 1)) known) (memory (from + 1 + (a - (to + 1))) % 256) 0)
              (bytes a)
        → stored (suc count) to (load (suc known) from memory) bytes a
          ≡ cond (leb to a && ltb a (to + suc count))
              (cond (ltb (a - to) (suc known)) (memory (from + (a - to)) % 256) 0)
              (bytes a)
    by true same _ = grind_qf only (same, low)
    by false other rest = grind_qf only (other, high, rest)

load_same : (count at : ℕ) (one other : ℕ → ℕ)
    → ((i : ℕ) → i < count → one (at + i) ≡ other (at + i))
    → load count at one ≡ load count at other
unfolding load
load_same zero at one other same = refl
load_same (suc count) at one other same =
    let first : one at ≡ other at = rw (add-zero at) at (same 0 omega) in
    let rest = load_same count (at + 1) one other (λ i inside.
      let moved : at + suc i ≡ at + 1 + i = omega in
      rw moved at (same (suc i) (omega only inside))) in
    grind_qf only (first, rest)

high_half : (at : ℕ) (memory : ℕ → ℕ) → load 8 at memory / 2 ^ 32 ≡ load 4 (at + 4) memory
unfolding load
high_half at memory =
    let four : at + 1 + 1 + 1 + 1 ≡ at + 4 = omega in
    let five : at + 4 + 1 ≡ at + 1 + 1 + 1 + 1 + 1 = omega in
    let six : at + 4 + 1 + 1 ≡ at + 1 + 1 + 1 + 1 + 1 + 1 = omega in
    let seven : at + 4 + 1 + 1 + 1 ≡ at + 1 + 1 + 1 + 1 + 1 + 1 + 1 = omega in
    let b4 = ap memory four in
    let b5 = ap memory five in
    let b6 = ap memory six in
    let b7 = ap memory seven in
    omega only (b4, b5, b6, b7)

outside : (memory : ℕ → ℕ) (stack buffer : ℕ) (pieces : List Piece) → Within pieces
    → (a : ℕ) → leb buffer a && ltb a (buffer + 144) ≡ false
    → painted memory stack buffer pieces a ≡ memory a
unfolding painted
outside memory stack buffer [] _ a out = refl
outside memory stack buffer (p ∷ pieces) (fits, rest) a out =
    let miss : leb (buffer + p.target) a && ltb a (buffer + p.target + p.width) ≡ false =
      grind_qf only (out, fits) in
    rw miss (outside memory stack buffer pieces rest a out)

-- ## The routine's copy

-- What holds between two instructions of the copy.
record Holds (s : Core64) (stack buffer : ℕ) (pieces : List Piece) (t : Core64) : Type 0 where
  from_stack : t.register Sp ≡ stack
  to_buffer : t.register X10 ≡ buffer
  answer : t.register X9 ≡ s.register X0
  memory : (a : ℕ) → t.bytes a ≡ painted s.bytes stack buffer pieces a
  flags : t.flags ≡ s.flags
  within : Within pieces
  keeps : (r : Register)
      → eqb (register_number r) (register_number X9) ≡ false
      → eqb (register_number r) (register_number X11) ≡ false
      → eqb (register_number r) (register_number X12) ≡ false
      → eqb (register_number r) (register_number X13) ≡ false
      → t.register r ≡ s.register r

abbrev apart : (stack buffer : ℕ) → Type 0
apart stack buffer = leb (stack + 128) buffer || leb (buffer + 144) stack ≡ true

-- Linux's structure is still where it was.
unpainted : (memory : ℕ → ℕ) (stack buffer : ℕ) (pieces : List Piece) → Within pieces
    → apart stack buffer
    → (count at : ℕ) → at + count ≤ 128
    → load count (stack + at) (painted memory stack buffer pieces) ≡ load count (stack + at) memory
unpainted memory stack buffer pieces within far count at inside =
    load_same count (stack + at) _ _ λ i below.
      let out : leb buffer (stack + at + i) && ltb (stack + at + i) (buffer + 144) ≡ false =
        grind_qf only (far, inside, below) in
      outside memory stack buffer pieces within (stack + at + i) out

-- What the copy needs of the stack, the buffer and the task, which no instruction changes.
record Room (task : Task) (stack buffer : ℕ) : Type 0 where
  far : apart stack buffer
  aligned : stack % 16 ≡ 0
  low : stack + 128 ≤ 2 ^ 48
  high : buffer + 144 ≤ 2 ^ 48
  readable : (a : ℕ) → stack ≤ a → a < stack + 128 → task.readable a ≡ true
  writable : (a : ℕ) → buffer ≤ a → a < buffer + 144 → task.writable a ≡ true

mod _ {task : Task} {Rest : Fragment} {s t : Core64} {stack buffer : ℕ} {pieces : List Piece}
    (holds : Holds s stack buffer pieces t) (place : Room task stack buffer) where
  stack_bytes : (count at : ℕ) → at + count ≤ 128
      → load count (stack + at) t.bytes ≡ load count (stack + at) s.bytes
  stack_bytes count at inside =
      load_same count (stack + at) _ _ (λ i _. holds.memory (stack + at + i))
      ∙ unpainted s.bytes stack buffer pieces holds.within place.far count at inside

  may_load : (count at : ℕ) → at + count ≤ 128 → AllPass task.readable (range (stack + at) count)
  may_load count at inside = record {
    each = λ a above below. place.readable a (omega only above) (omega only (below, inside));
    is_low = omega only (inside, place.low);
  }

  may_store : (count at : ℕ) → at + count ≤ 144 → AllPass task.writable (range (buffer + at) count)
  may_store count at inside = record {
    each = λ a above below. place.writable a (omega only above) (omega only (below, inside));
    is_low = omega only (inside, place.high);
  }

  reads_at : (at : ℕ) → at + 16 ≤ 128 → wrap (stack + wrap at) ≡ stack + at
  reads_at at inside = omega only (inside, place.low)

  writes_at : (at : ℕ) → at + 8 ≤ 144 → wrap (buffer + wrap at) ≡ buffer + at
  writes_at at inside = omega only (inside, place.high)

  is_aligned : StackOk Sp t
  is_aligned = rw (← holds.from_stack) at place.aligned

  gets_pair : (at : ℕ) → at + 16 ≤ 128
      → ((u : Core64) → Holds s stack buffer pieces u
            → u.register X11 ≡ load 8 (stack + at) s.bytes
            → u.register X12 ≡ load 8 (stack + (at + 8)) s.bytes
            → Performs task Rest u)
      → Performs task (Is (LoadPair Offset X11 X12 (offset_from Sp (pos at))) ▹ Rest) t
  gets_pair at inside next =
      let where_ : effective (offset_from Sp (pos at)) t ≡ stack + at =
        ap (λ b. wrap (b + wrap at)) holds.from_stack ∙ reads_at at inside in
      let next_word : stack + at + 8 ≡ stack + (at + 8) = omega in
      loads_pair (is_aligned, ((λ same. cc only same), tt))
        (rw (← where_) at (may_load 16 at inside))
        ◁ next _ record {
            from_stack = holds.from_stack;
            to_buffer = holds.to_buffer;
            answer = holds.answer;
            memory = holds.memory;
            flags = holds.flags;
            within = holds.within;
            keeps = λ r nine eleven twelve thirteen.
                grind_qf only (eleven, twelve, holds.keeps r nine eleven twelve thirteen);
          }
          (ap (λ b. load 8 b t.bytes) where_ ∙ stack_bytes 8 at (omega only inside))
          (ap (λ b. load 8 (b + 8) t.bytes) where_
            ∙ ap (λ b. load 8 b t.bytes) next_word
            ∙ stack_bytes 8 (at + 8) (omega only inside))

  gets : (w : Width) (at : ℕ) → at + 16 ≤ 128
      → ((u : Core64) → Holds s stack buffer pieces u
            → u.register X11 ≡ load (byte_count w) (stack + at) s.bytes
            → Performs task Rest u)
      → Performs task (Is (Load w X11 (offset_from Sp (pos at))) ▹ Rest) t
  gets w at inside next =
      let short : byte_count w ≤ 8 = by_width w in
      let where_ : effective (offset_from Sp (pos at)) t ≡ stack + at =
        ap (λ b. wrap (b + wrap at)) holds.from_stack ∙ reads_at at inside in
      loads is_aligned
        (rw (← where_) at (may_load (byte_count w) at (omega only (inside, short))))
        ◁ next _ record {
            from_stack = holds.from_stack;
            to_buffer = holds.to_buffer;
            answer = holds.answer;
            memory = holds.memory;
            flags = holds.flags;
            within = holds.within;
            keeps = λ r nine eleven twelve thirteen.
                grind_qf only (eleven, holds.keeps r nine eleven twelve thirteen);
          }
          (ap (λ b. load (byte_count w) b t.bytes) where_
            ∙ stack_bytes (byte_count w) at (omega only (inside, short)))
    where
      by_width : (w : Width) → byte_count w ≤ 8
      by_width Bits8 = omega
      by_width Bits16 = omega
      by_width Bits32 = omega
      by_width Bits64 = omega

  -- The high half of a word that was loaded.
  halves : (source : Register) (at : ℕ)
      → t.register source ≡ load 8 (stack + at) s.bytes
      → eqb (reg_field source) 31 ≡ false
      → ((u : Core64) → Holds s stack buffer pieces u
            → u.register X13 ≡ load 4 (stack + (at + 4)) s.bytes
            → ((r : Register) → eqb (register_number r) (register_number X13) ≡ false
                  → u.register r ≡ t.register r)
            → Performs task Rest u)
      → Performs task (Is (ShiftImm Right X13 source 32) ▹ Rest) t
  halves source at loaded real next =
      let four : stack + at + 4 ≡ stack + (at + 4) = omega in
      let value : shifted_word 64 Right (read_zr source t) 32 ≡ load 4 (stack + (at + 4)) s.bytes =
        ap (λ b. cond b 0 (t.register source) / 2 ^ 32) real
        ∙ ap (λ v. v / 2 ^ 32) loaded
        ∙ high_half (stack + at) s.bytes
        ∙ ap (λ b. load 4 b s.bytes) four in
      plainly ◁ next _ record {
          from_stack = holds.from_stack;
          to_buffer = holds.to_buffer;
          answer = holds.answer;
          memory = holds.memory;
          flags = holds.flags;
          within = holds.within;
          keeps = λ r nine eleven twelve thirteen.
              grind_qf only (thirteen, holds.keeps r nine eleven twelve thirteen);
        }
        value
        (λ r thirteen. grind_qf only thirteen)

  -- One store of a register, or of the zero register, whose word is the `known` bytes at `source`.
  puts : (w : Width) (r : Register) (to source known : ℕ) → to + byte_count w ≤ 144 → to + 8 ≤ 144
      → read_zr r t ≡ load known (stack + source) s.bytes
      → ((u : Core64)
            → Holds s stack buffer
                (record { target = to; width = byte_count w; source = source; known = known }
                  ∷ pieces) u
            → ((other : Register) → u.register other ≡ t.register other)
            → Performs task Rest u)
      → Performs task (Is (Store w (offset_from X10 (pos to)) r) ▹ Rest) t
  unfolding painted
  puts w r to source known inside near value next =
      let where_ : effective (offset_from X10 (pos to)) t ≡ buffer + to =
        ap (λ b. wrap (b + wrap to)) holds.to_buffer ∙ writes_at to near in
      stores tt (rw (← where_) at (may_store (byte_count w) to inside))
        ◁ next _ record {
            from_stack = holds.from_stack;
            to_buffer = holds.to_buffer;
            answer = holds.answer;
            memory = λ a.
                ap₂ (λ b v. stored (byte_count w) b v t.bytes a) where_ value
                ∙ stored_loaded (byte_count w) known (buffer + to) (stack + source) s.bytes t.bytes a
                ∙ ap (cond (leb (buffer + to) a && ltb a (buffer + to + byte_count w))
                        (cond (ltb (a - (buffer + to)) known)
                          (s.bytes (stack + source + (a - (buffer + to))) % 256) 0))
                    (holds.memory a);
            flags = holds.flags;
            within = (inside, holds.within);
            keeps = holds.keeps;
          }
          (λ _. refl)

  puts_pair : (first second : Register) (to one two known : ℕ) → to + 16 ≤ 144
      → read_zr first t ≡ load known (stack + one) s.bytes
      → read_zr second t ≡ load known (stack + two) s.bytes
      → ((u : Core64)
            → Holds s stack buffer
                (record { target = to + 8; width = 8; source = two; known = known }
                  ∷ record { target = to; width = 8; source = one; known = known }
                  ∷ pieces) u
            → ((other : Register) → u.register other ≡ t.register other)
            → Performs task Rest u)
      → Performs task (Is (StorePair Offset first second (offset_from X10 (pos to))) ▹ Rest) t
  unfolding painted
  puts_pair first second to one two known inside value other_value next =
      let where_ : effective (offset_from X10 (pos to)) t ≡ buffer + to =
        ap (λ b. wrap (b + wrap to)) holds.to_buffer ∙ writes_at to (omega only inside) in
      let second_at : buffer + to + 8 ≡ buffer + (to + 8) = omega in
      let lower : (a : ℕ)
          → stored 8 (buffer + to) (read_zr first t) t.bytes a
            ≡ painted s.bytes stack buffer
                (record { target = to; width = 8; source = one; known = known } ∷ pieces) a =
        λ a.
          ap (λ v. stored 8 (buffer + to) v t.bytes a) value
          ∙ stored_loaded 8 known (buffer + to) (stack + one) s.bytes t.bytes a
          ∙ ap (cond (leb (buffer + to) a && ltb a (buffer + to + 8))
                  (cond (ltb (a - (buffer + to)) known)
                    (s.bytes (stack + one + (a - (buffer + to))) % 256) 0))
              (holds.memory a) in
      stores_pair (tt, tt) (rw (← where_) at (may_store 16 to inside))
        ◁ next _ record {
            from_stack = holds.from_stack;
            to_buffer = holds.to_buffer;
            answer = holds.answer;
            memory = λ a.
                ap (λ b. stored 8 (b + 8) (read_zr second t)
                            (stored 8 b (read_zr first t) t.bytes) a) where_
                ∙ ap₂ (λ b v. stored 8 b v (stored 8 (buffer + to) (read_zr first t) t.bytes) a)
                    second_at other_value
                ∙ stored_loaded 8 known (buffer + (to + 8)) (stack + two) s.bytes
                    (stored 8 (buffer + to) (read_zr first t) t.bytes) a
                ∙ ap (cond (leb (buffer + (to + 8)) a && ltb a (buffer + (to + 8) + 8))
                        (cond (ltb (a - (buffer + (to + 8))) known)
                          (s.bytes (stack + two + (a - (buffer + (to + 8)))) % 256) 0))
                    (lower a);
            flags = holds.flags;
            within = (omega only inside, (omega only inside, holds.within));
            keeps = holds.keeps;
          }
          (λ _. refl)
'''
open(out,'a').write(body)

# (kind, data) in the routine's order
steps = [('pair',0),('putpair',('X11','X12',0,0,8,8)),('pair',16),('high',('X11',16)),
 ('put',('Bits64','X13',16,20,4)),('put',('Bits32','X11',24,16,8)),('put',('Bits32','X12',28,24,8)),
 ('high',('X12',24)),('put',('Bits32','X13',32,28,4)),('put',('Bits32','Zr',36,0,0)),
 ('get',('Bits64',32)),('put',('Bits64','X11',40,32,8)),('get',('Bits64',48)),('put',('Bits64','X11',48,48,8)),
 ('get',('Bits32',56)),('put',('Bits64','X11',56,56,4)),
 ('pair',64),('putpair',('X11','X12',64,64,72,8)),('pair',80),('putpair',('X11','X12',80,80,88,8)),
 ('pair',96),('putpair',('X11','X12',96,96,104,8)),('get',('Bits64',112)),('put',('Bits64','X11',112,112,8)),
 ('putpair',('Zr','Zr',120,0,0,0)),('put',('Bits64','Zr',136,0,0))]
bytes_of={'Bits32':4,'Bits64':8}
pieces=[]  # newest first: (target,width,source,known)
def piece(p): return 'piece_%d'%p[0]
# the copy
lines=[]
reg={}   # register -> proof term about the current state
n=0
cur='(execute64 (Mov X9 X0) 0 0 s)'; h='start'
ind='      '
def within(ps): return ''.join('(omega, ' for _ in ps) + 'tt' + ')'*len(ps)
opened=0
for kind,d in steps:
    n+=1
    ctx='%s place'%h
    u='u%d'%n; nh='h%d'%n
    if kind=='pair':
        lines.append('gets_pair %s %d omega λ %s %s x11_%d x12_%d.'%(ctx,d,u,nh,n,n))
        reg['X11']='x11_%d'%n; reg['X12']='x12_%d'%n
    elif kind=='get':
        w,at=d
        lines.append('gets %s %s %d omega λ %s %s x11_%d.'%(ctx,w,at,u,nh,n))
        reg['X11']='x11_%d'%n
    elif kind=='high':
        src,at=d
        lines.append('halves %s %s %d (%s) refl λ %s %s x13_%d same%d.'%(ctx,src,at,reg[src],u,nh,n,n))
        reg={k:'same%d %s refl ∙ %s'%(n,k,v) for k,v in reg.items() if k!='X13'}
        reg['X13']='x13_%d'%n
    elif kind=='put':
        w,r,to,src,known=d
        val = reg[r] if r!='Zr' else '(zero_register s.bytes stack %s)'%cur
        lines.append('puts %s %s %s %d %d %d omega omega (%s) λ %s %s same%d.'%(ctx,w,r,to,src,known,val,u,nh,n))
        pieces.insert(0,(to,bytes_of[w],src,known))
        reg={k:'same%d %s ∙ %s'%(n,k,v) for k,v in reg.items()}
    else:
        a,b,to,one,two,known=d
        va = reg[a] if a!='Zr' else '(zero_register s.bytes stack %s)'%cur
        vb = reg[b] if b!='Zr' else '(zero_register s.bytes stack %s)'%cur
        lines.append('puts_pair %s %s %s %d %d %d %d omega (%s) (%s) λ %s %s same%d.'%(ctx,a,b,to,one,two,known,va,vb,u,nh,n))
        pieces.insert(0,(to+8,8,two,known)) if False else None
        pieces.insert(0,(to,8,one,known)); pieces.insert(0,(to+8,8,two,known))
        reg={k:'same%d %s ∙ %s'%(n,k,v) for k,v in reg.items()}
    cur=u; h=nh
final=list(pieces)
names=''.join('abbrev piece_%d : Piece\npiece_%d = record { target = %d; width = %d; source = %d; known = %d }\n\n'%(p[0],p[0],*p) for p in reversed(final))
final_text='[\n' + ',\n'.join('  '+piece(p) for p in final) + '\n]'
copy_code='\n'.join('      '+l for l in lines)

# boundaries for the comparison
cuts={0,144}
for t,w,src,k in final: cuts|={t,t+w,t+min(k,w)}
for src,t,w in moves: cuts|={t,t+w}
cuts=sorted(cuts)
def tail_list(i): return '(drop %d final_pieces)'%i
def leaf(lo,hi):
    facts='from_, below'
    # painted side
    chain=[]
    for i,(t,w,src,k) in enumerate(final):
        if t<=lo and hi<=t+w:
            known = lo < t+k
            assert (hi<=t+k) or lo>=t+k
            break
        assert hi<=t or lo>=t+w
        chain.append('skips memory stack buffer %s %s a (grind_qf only (%s))'%(piece((t,w,src,k)),'_',facts))
    else: raise Exception('no piece %d'%lo)
    if known:
        chain.append('shows memory stack buffer %s _ a (grind_qf only (%s)) (grind_qf only (%s))'%(piece((t,w,src,k)),facts,facts))
        chain.append('byte (memory (stack + %d + (a - (buffer + %d)))) (small _)'%(src,t))
    else:
        chain.append('zeroes memory stack buffer %s _ a (grind_qf only (%s)) (grind_qf only (%s))'%(piece((t,w,src,k)),facts,facts))
    # translate side
    tchain=[]
    hit=None
    for idx,(src2,t2,w2) in enumerate(moves):
        rest='(drop %d stat_moves)'%(idx+1)
        m='(get_or stat_moves %d no_move)'%idx
        if t2<=lo and hi<=t2+w2:
            tchain.append('moves_here %s\n                  %s\n                  (λ i. memory (stack + i)) (a - buffer) (grind_qf only (%s))'%(m,rest,facts)); hit=(src2,t2); break
        assert hi<=t2 or lo>=t2+w2
        tchain.append('passes_by %s\n                  %s\n                  (λ i. memory (stack + i)) (a - buffer) (grind_qf only (%s))'%(m,rest,facts))
    else: tchain.append('refl')
    assert (hit is not None)==known, (lo,hi)
    if known:
        src2,t2=hit
        assert src2-t2==src-t, (lo,src,t,src2,t2)
        chain.append('at_same memory (stack + %d + (a - (buffer + %d)))\n              (stack + (%d + (a - buffer - %d))) (omega only (%s))'%(src,t,src2,t2,facts))
    return '\n          ∙ '.join(chain) + '\n          ∙ sym (' + '\n              ∙ '.join(tchain) + ')'
def tree(i):
    lo,hi=cuts[i],cuts[i+1]
    name='b%d'%i
    if i==len(cuts)-2:
        return 'let below : a < buffer + %d = inside in\n        %s'%(hi,leaf(lo,hi))
    return ('splits (ltb a (buffer + %d))\n        (λ yes.\n          let below : a < buffer + %d = grind_qf only yes in\n          %s)\n        (λ no.\n          let from_ : buffer + %d ≤ a = grind_qf only no in\n          %s)'
            %(hi,hi,leaf(lo,hi),hi,tree(i+1)))

body2 = r'''
zero_register : (memory : ℕ → ℕ) (at : ℕ) (u : Core64) → read_zr Zr u ≡ load 0 (at + 0) memory
unfolding load
zero_register memory at u = refl

splits : {A : Type 0} (b : Bool) → (b ≡ true → A) → (b ≡ false → A) → A
splits true then _ = then refl
splits false _ other = other refl

skips : (memory : ℕ → ℕ) (stack buffer : ℕ) (p : Piece) (pieces : List Piece) (a : ℕ)
    → leb (buffer + p.target) a && ltb a (buffer + p.target + p.width) ≡ false
    → painted memory stack buffer (p ∷ pieces) a ≡ painted memory stack buffer pieces a
unfolding painted
skips memory stack buffer p pieces a out = rw out refl

shows : (memory : ℕ → ℕ) (stack buffer : ℕ) (p : Piece) (pieces : List Piece) (a : ℕ)
    → leb (buffer + p.target) a && ltb a (buffer + p.target + p.width) ≡ true
    → ltb (a - (buffer + p.target)) p.known ≡ true
    → painted memory stack buffer (p ∷ pieces) a
      ≡ memory (stack + p.source + (a - (buffer + p.target))) % 256
unfolding painted
shows memory stack buffer p pieces a inside known = rw (inside, known) refl

zeroes : (memory : ℕ → ℕ) (stack buffer : ℕ) (p : Piece) (pieces : List Piece) (a : ℕ)
    → leb (buffer + p.target) a && ltb a (buffer + p.target + p.width) ≡ true
    → ltb (a - (buffer + p.target)) p.known ≡ false
    → painted memory stack buffer (p ∷ pieces) a ≡ 0
unfolding painted
zeroes memory stack buffer p pieces a inside unknown = rw (inside, unknown) refl

byte : (b : ℕ) → b < 256 → b % 256 ≡ b
byte b small = omega only small

at_same : (memory : ℕ → ℕ) (x y : ℕ) → x ≡ y → memory x ≡ memory y
at_same memory x y same = ap memory same

moves_here : (move : Move) (moves : List Move) (kernel : ℕ → ℕ) (i : ℕ)
    → ltb i (move.target + move.width) && leb move.target i ≡ true
    → translate (move ∷ moves) kernel i ≡ kernel (move.source + (i - move.target))
unfolding translate
moves_here move moves kernel i inside = rw inside refl

passes_by : (move : Move) (moves : List Move) (kernel : ℕ → ℕ) (i : ℕ)
    → ltb i (move.target + move.width) && leb move.target i ≡ false
    → translate (move ∷ moves) kernel i ≡ translate moves kernel i
unfolding translate
passes_by move moves kernel i out = rw out refl

-- What `get_or` gives past the end of the table, which no proof here reaches.
abbrev no_move : Move
no_move = record { source = 0; target = 0; width = 0 }

PIECES-- The pieces that the routine stores, the last one first.
abbrev final_pieces : List Piece
final_pieces = FINAL

inside_agrees : (memory : ℕ → ℕ) (stack buffer a : ℕ)
    → ((x : ℕ) → memory x < 256)
    → buffer ≤ a
    → a < buffer + 144
    → painted memory stack buffer final_pieces a
      ≡ translate stat_moves (λ i. memory (stack + i)) (a - buffer)
unfolding translate
inside_agrees memory stack buffer a small from_ inside =
    TREE

-- The routine after the structure is copied, or not.
ends : {task : Task} {s t : Core64} {stack buffer : ℕ} {pieces : List Piece}
    → Holds s stack buffer pieces t
    → stack + 128 ≤ 2 ^ 48
    → ((after : Core64)
          → after.register X9 ≡ s.register X0
          → after.register Sp ≡ stack + 128
          → ((a : ℕ) → after.bytes a ≡ painted s.bytes stack buffer pieces a)
          → after.flags ≡ s.flags
          → ((r : Register)
                → eqb (register_number r) (register_number X9) ≡ false
                → eqb (register_number r) (register_number X11) ≡ false
                → eqb (register_number r) (register_number X12) ≡ false
                → eqb (register_number r) (register_number X13) ≡ false
                → eqb (register_number r) (register_number Sp) ≡ false
                → after.register r ≡ s.register r)
          → Performs task (Is Ret) after)
    → Performs task (AddNumber Sp Sp (pos 128) ▹ Is Ret) t
ends {t = t} {stack = stack} holds low next =
    let back : (stack + 128) % 2 ^ 64 ≡ stack + 128 = omega only low in
    let raised : (t.register Sp + 128) % 2 ^ 64 ≡ stack + 128 =
      ap (λ b. (b + 128) % 2 ^ 64) holds.from_stack ∙ back in
    operates_on tt
      ◁ next _ holds.answer raised holds.memory holds.flags
          (λ r nine eleven twelve thirteen sp.
            grind_qf only (sp, holds.keeps r nine eleven twelve thirteen))

-- What the copy leaves, against what it means to do.
whole : (worked memory_word : ℕ) (memory : ℕ → ℕ) (stack buffer : ℕ) → ((x : ℕ) → memory x < 256)
    → eqb worked memory_word ≡ true
    → (a : ℕ)
    → painted memory stack buffer final_pieces a
      ≡ cond (eqb worked memory_word && (leb buffer a && ltb a (buffer + 144)))
          (translate stat_moves (λ i. memory (stack + i)) (a - buffer))
          (memory a)
whole answer zero_word memory stack buffer small worked a =
    rw worked (by (leb buffer a && ltb a (buffer + 144)) refl)
  where
    by : (b : Bool) → leb buffer a && ltb a (buffer + 144) ≡ b
        → painted memory stack buffer final_pieces a
          ≡ cond b (translate stat_moves (λ i. memory (stack + i)) (a - buffer)) (memory a)
    by true is =
        inside_agrees memory stack buffer a small (grind_qf only is) (grind_qf only is)
    by false is = outside memory stack buffer final_pieces (WITHIN) a is

-- If Linux gave 0, the program's buffer gets x86-64's structure, made of what Linux wrote at `sp`.
-- If it did not, no byte changes. In both cases the routine reaches `ret` with Linux's answer in
-- `x9`, and besides `x9` and `sp` it changes `x11`, `x12` and `x13` only.
pub fstat_returns : {task : Task} {s : Core64} {stack buffer : ℕ}
    → s.register Sp ≡ stack
    → s.register X10 ≡ buffer
    → stack % 16 ≡ 0
    → stack + 128 ≤ 2 ^ 48
    → buffer + 144 ≤ 2 ^ 48
    → leb (stack + 128) buffer || leb (buffer + 144) stack ≡ true
    → ((a : ℕ) → stack ≤ a → a < stack + 128 → task.readable a ≡ true)
    → ((a : ℕ) → buffer ≤ a → a < buffer + 144 → task.writable a ≡ true)
    → ((a : ℕ) → s.bytes a < 256)
    → ((after : Core64)
          → after.register X9 ≡ s.register X0
          → after.register Sp ≡ stack + 128
          → ((a : ℕ) → after.bytes a
                ≡ cond (eqb (s.register X0) 0 && (leb buffer a && ltb a (buffer + 144)))
                    (translate stat_moves (λ i. s.bytes (stack + i)) (a - buffer))
                    (s.bytes a))
          → after.flags ≡ s.flags
          → ((r : Register)
                → eqb (register_number r) (register_number X9) ≡ false
                → eqb (register_number r) (register_number X11) ≡ false
                → eqb (register_number r) (register_number X12) ≡ false
                → eqb (register_number r) (register_number X13) ≡ false
                → eqb (register_number r) (register_number Sp) ≡ false
                → after.register r ≡ s.register r)
          → Performs task (Is Ret) after)
    → Performs task (Is (Mov X9 X0) ▹ ConvertsStat) s
unfolding painted
fstat_returns {task} {s} {stack} {buffer} is_stack is_buffer aligned low room far readable writable small
    next =
    plainly ◁ labeled λ done.
      looking_ahead (LATER) λ there.
        branches_if_nonzero done
          (λ failed. there _ (ends start low
            λ after answer raised memory flags keeps.
              next after answer raised
                (λ a. memory a ∙ sym (ap (λ b. cond (b && (leb buffer a && ltb a (buffer + 144)))
                    (translate stat_moves (λ i. s.bytes (stack + i)) (a - buffer)) (s.bytes a))
                  failed))
                flags keeps))
          (λ worked. body done worked)
  where
    start : Holds s stack buffer [] (execute64 (Mov X9 X0) 0 0 s)
    start = record {
      from_stack = is_stack;
      to_buffer = is_buffer;
      answer = refl;
      memory = λ _. refl;
      flags = refl;
      within = tt;
      keeps = λ r nine _ _ _. grind_qf only nine;
    }
    body : (done : Label) (worked : eqb (s.register X0) 0 ≡ true)
        → Performs task (COPYFRAGMENT ▹ Binds done ▹ AddNumber Sp Sp (pos 128) ▹ Is Ret)
            (execute64 (Mov X9 X0) 0 0 s)
    body done worked =
      let place : Room task stack buffer = record {
          far = far; aligned = aligned; low = low; high = room;
          readable = readable; writable = writable;
        } in
COPY
      passes done
        ◁ ends h26 low λ after answer raised memory flags keeps.
            next after answer raised
              (λ a. memory a ∙ whole (s.register X0) 0 s.bytes stack buffer small worked a)
              flags keeps

-- A call that failed leaves the program's memory as it was.
pub fstat_failed_keeps : {s after : Core64} {stack buffer : ℕ}
    → ((a : ℕ) → after.bytes a
          ≡ cond (eqb (s.register X0) 0 && (leb buffer a && ltb a (buffer + 144)))
              (translate stat_moves (λ i. s.bytes (stack + i)) (a - buffer))
              (s.bytes a))
    → eqb (s.register X0) 0 ≡ false
    → (a : ℕ) → after.bytes a ≡ s.bytes a
fstat_failed_keeps {s} {stack} {buffer} given failed a =
    given a ∙ ap (λ b. cond (b && (leb buffer a && ltb a (buffer + 144)))
        (translate stat_moves (λ i. s.bytes (stack + i)) (a - buffer)) (s.bytes a))
      failed
'''
def frag():
    out=[]
    for kind,d in steps:
        if kind=='pair': out.append('Is (LoadPair Offset X11 X12 (offset_from Sp (pos %d)))'%d)
        elif kind=='get': out.append('Is (Load %s X11 (offset_from Sp (pos %d)))'%d)
        elif kind=='high': out.append('Is (ShiftImm Right X13 %s 32)'%d[0])
        elif kind=='put': out.append('Is (Store %s (offset_from X10 (pos %d)) %s)'%(d[0],d[2],d[1]))
        else: out.append('Is (StorePair Offset %s %s (offset_from X10 (pos %d)))'%(d[0],d[1],d[2]))
    return '\n            ▹ '.join(out)
later='here'
for _ in range(len(steps)+1): later='later (%s)'%later
body2=body2.replace('PIECES',names).replace('FINAL',final_text).replace('TREE',tree(0)).replace('LATER',later).replace('COPYFRAGMENT',frag()).replace('COPY\n',copy_code.replace('start far','start far')+'\n').replace('(WITHIN)',within(final))
body2=body2.replace('%s', '%s')
open(out,'a').write(body2)

# keep lines short where a break at a space is inside brackets or a continuation
lines=[]
for l in open(out).read().split('\n'):
    if len(l)>120 and ('looking_ahead (later' in l or 'by false is = outside' in l):
        ind=len(l)-len(l.lstrip())
        lines+=textwrap.wrap(l.lstrip(),width=116,initial_indent=' '*ind,subsequent_indent=' '*(ind+4),break_long_words=False,break_on_hyphens=False)
    else: lines.append(l)
open(out,'w').write('\n'.join(lines))
