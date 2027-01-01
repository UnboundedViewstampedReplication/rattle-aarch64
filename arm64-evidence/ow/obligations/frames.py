# SPDX-License-Identifier: Apache-2.0
"""OW06. Frame induction for the small generator's internal call convention."""
from prove import MINI, anchor, prove, z

anchor(MINI/"backend/src/Statements/Calls.antt",
       "ltb index 6", "over Rsp (8 * (index - 6))",
       "above (16 + 8 * (index - 6))", "under Rsp (plan.size + 16)",
       "leb (plan.limit + 8 * (length passed - 6)) plan.size")
sp, limit, extent, parent, size, used, n, i = z.Ints("sp limit extent parent size used n i")
pre = [0 < limit, limit <= sp, sp <= parent, parent <= extent, extent < 2**48,
       sp % 16 == 0, 0 <= size, size % 16 == 0, size < 2**31]
fp = sp-16
new_sp = fp-size
fits = limit <= new_sp
# A fresh frame occupies [new_sp, sp). Thus an induction on calls retains
# disjoint ownership regardless of the identity or depth of the callee.
prove("OW06 push and reverse pop", pre+[fits], new_sp % 16 == 0,
      new_sp >= limit, new_sp <= fp, fp+16 <= parent, fp+16 == sp,
      new_sp+size+16 == sp, new_sp-limit <= sp-limit-16)
prove("OW06 exact fit", pre+[sp == limit+size+16], fits, new_sp == limit)
# The compare is signed 64 bit. Neither side overflows in these bounds.
# For an in-range integer, conversion to signed two's complement is the
# identity. Use its explicit arithmetic form to avoid mixed BV search.
u = new_sp % 2**64
decoded = z.If(u >= 2**63,u-2**64,u)
prove("OW06 exhaustion before a frame write", pre, decoded == new_sp,
      (decoded < limit) == (sp-limit < size+16))
# Extra words are reserved by the caller above its SP. They are read from
# the callee's FP, with the saved pair between the frame and arguments.
args = pre+[fits, used >= 0, n > 6, 6 <= i, i < n, used+8*(n-6) <= parent-sp]
outgoing = sp+8*(i-6)
incoming = fp+16+8*(i-6)
prove("OW06 outgoing and incoming words", args, incoming == outgoing,
      incoming >= sp, incoming+8 <= parent-used, incoming % 8 == 0)
# Deliberately omit the 16-byte saved pair when addressing the seventh
# argument. This reads the caller's saved frame pointer instead.
bad = z.Solver()
bad.add(*args, i == 6, n == 7, sp == 65536, fp+8*(i-6) != outgoing)
if bad.check() != z.sat:
    raise ValueError("wrong calling convention was not detected")
model = bad.model()
print("REJECT wrong seventh argument at", model.eval(fp), "expected", model.eval(outgoing))
