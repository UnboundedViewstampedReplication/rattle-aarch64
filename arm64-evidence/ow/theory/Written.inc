
-- SPDX-License-Identifier: Apache-2.0
-- A syntactic, decidable fragment of WrittenSuffices.
from RattleMiniProof.Allowed use Strong, simulate
from RattleMiniProof.ARMSuffices use Fits, IsBytes
from RattleMiniProof.ARMOrder use Keeps, disciplined_never_clashes
from native.Nat use mod-lt
from std.Logic use inl, inr, ◌⊎◌
from std.Option use some-injective, none-ne-some
from std.Path use refl, ◌≡◌, subst, sym

abbrev pub Checked : List Instr → Type 0
Checked [] = Unit
Checked (load_to _ a _ ∷ more) = (a ≡ true) × Checked more
Checked (store_from r _ _ ∷ more) = (r ≡ true) × Checked more
Checked (_ ∷ more) = Checked more

abbrev All : Op → Type 0
All op = Fits op × ((op ≡ halt) ⊎ Strong op)

drop : (i : Instr) (code : List Instr) → Checked (i ∷ code) → Checked code
drop (load_to _ _ _) _ ok = ok.1
drop (store_from _ _ _) _ ok = ok.1
drop (compare_swap _ _ _ _) _ ok = ok
drop (skip_unless _ _ _) _ ok = ok
drop fence _ ok = ok

cas_byte : (b : Bool) (v w : ℕ) → cond b (some (v % 256)) none ≡ some w → w < 256
cas_byte true v w eq = subst (λ u. u < 256) (some-injective (v % 256) w eq) (mod-lt v omega)
cas_byte false v w impossible = absurd (none-ne-some w impossible)

pub checked_walk : (code : List Instr) (left : ℕ) (regs : ℕ → Held) (control : List ℕ)
    (done : ℕ) (seen : List ℕ) (count : ℕ)
    → Checked code → All (walk code left regs control done seen count)
unfolding walk
checked_walk [] _ _ _ _ _ _ _ = (tt, inl refl)
checked_walk (i ∷ code) (suc left) regs ctrl done seen k ok =
    checked_walk code left regs ctrl done seen k (drop i code ok)
checked_walk (skip_unless t v n ∷ code) zero regs ctrl done seen k ok =
    checked_walk code (cond (eqb (value_of regs t) v) 0 n) regs (ctrl ++ loads_of regs t)
        done seen k ok
checked_walk (load_to _ a _ ∷ _) zero regs _ zero _ _ ok = rw ok.0 (tt, inr refl)
checked_walk (load_to i _ at ∷ code) zero regs ctrl (suc d) seen k ok =
    checked_walk code 0
      (written_to regs i record { value = first seen; from_loads = k ∷ loads_of regs at })
      (ctrl ++ loads_of regs at) d (rest seen) (suc k) ok.1
checked_walk (store_from r _ val ∷ _) zero regs _ zero _ _ ok =
    rw ok.0 (mod-lt (value_of regs val) omega, inr refl)
checked_walk (store_from _ _ _ ∷ code) zero regs ctrl (suc d) seen k ok =
    checked_walk code 0 regs ctrl d seen k ok.1
checked_walk (compare_swap _ exp _ val ∷ _) zero regs _ zero _ _ _ =
    (λ old. cas_byte (eqb old (value_of regs exp)) (value_of regs val), inr tt)
checked_walk (compare_swap i exp at _ ∷ code) zero regs ctrl (suc d) seen k ok =
    checked_walk code 0
      (written_to regs i record {
        value = first seen;
        from_loads = k ∷ loads_of regs exp ++ loads_of regs at;
      })
      (ctrl ++ loads_of regs at) d (rest seen) (suc k) ok
checked_walk (fence ∷ _) zero _ _ zero _ _ _ = (tt, inr tt)
checked_walk (fence ∷ code) zero regs ctrl (suc d) seen k ok =
    checked_walk code 0 regs ctrl d seen k ok

kept : (t : ℕ) (op : Op) → All op → Keeps (λ _. none) t op
kept t (load _ order) (_, inl gone) = absurd (cc only gone)
kept t (load _ order) (_, inr mark) = inr (refl, mark)
kept t (store _ _ order _) (_, inl gone) = absurd (cc only gone)
kept t (store _ _ order _) (_, inr mark) = inr (refl, mark)
kept t (swap _ _ _) _ = inr (refl, refl)
kept t barrier _ = tt
kept t halt _ = tt

mod _ (code : ℕ → List Instr) (ordered : (t : ℕ) → Checked (code t)) where
  pub next_op : (t d : ℕ) (seen : List ℕ) → All (program_of code t d seen)
  next_op t d seen = checked_walk (code t) 0 (λ _. record { value = 0; from_loads = [] })
      [] d seen 0 (ordered t)

  pub safe : (start : ℕ → ℕ) → NeverClash (program_of code) start
  safe start = disciplined_never_clashes (program_of code) start record {
    owner = λ _. none;
    kept = λ t d seen. kept t (program_of code t d seen) (next_op t d seen);
  }

  pub written : (start : ℕ → ℕ) → ((at : ℕ) → start at < 256)
      → (x : Execution) → Follows (program_of code) x → IsAllowed start x
      → (c : Config) × SameAs (program_of code) start x c
  written start small x follows allowed =
      let bytes : IsBytes (program_of code) start = record {
        at_first = small;
        stored = λ t d seen. (next_op t d seen).0;
      } in
      simulate (program_of code) start x bytes follows allowed live
    where
      live : (k : ℕ) → k < x.count → Strong (x.does k)
      live k inside =
          let at = follows k inside in
          let all = subst All (sym at.0) (next_op (x.thread k)
                (RattleMiniProof.ARMSuffices.done_before x (x.thread k) k)
                (RattleMiniProof.ARMSuffices.loads_before x (x.thread k) k)) in
          elim all.1 [ inl stopped ↦ absurd (at.1 stopped) | inr ok ↦ ok ]

-- A branch on a load result, followed by CAS, fence and release.
abbrev pub example : List Instr
example = [ load_to 1 true (number 0), skip_unless (register 1) 7 1,
    compare_swap 2 (register 1) (number 0) (number 8), fence,
    store_from true (number 1) (register 2) ]

pub included : Checked example
included = (refl, (refl, tt))

pub refuse_plain : (r : ℕ) (p : Operand) (more : List Instr)
    → Checked (load_to r false p ∷ more) → ⊥
refuse_plain r p more ok = cc only ok.0
