# SPDX-License-Identifier: Apache-2.0
"""OW03. Inductive obligations for Linux non-hosted find_top and record_bounds."""
from prove import ARM, anchor, prove, z

runtime = ARM / "runtime/src"
anchor(runtime / "launch.rt", "AluImm(AluOp::Add, X0, X19, 8, false)",
       "asm.emit(Mov(X4, X1)); skip_string(asm); asm.emit(Mov(X3, X1)); asm.emit(Mov(X6, X0));",
       "asm.emit(Mov(X1, X4)); keep_highest(asm); skip_string(asm); asm.emit(Mov(X4, X1));",
       "asm.emit(Select(Condition::Above, X1, X9, X1))",
       "BYTES_ABOVE_PATH: i32 = 9216;")
anchor(runtime / "inputs.rt", *(f"ops::at(X9, {8*i}), X{r}" for i, r in enumerate([2,3,4,5,6,0])))
anchor(runtime / "pages.rt", "ShiftImm(ShiftOp::Right, X1, X1, 12)",
       "ShiftImm(ShiftOp::Left, X1, X1, 12)")

# A valid initial Linux stack has argc >= 1, tightly packed C strings in
# pointer order, an optional environment, and a final executable path.
sp, n, m, start, middle, end, stop, top = z.Ints("sp n m start middle end stop top")
lo, reserve = z.Ints("lo reserve")
argv = sp + 8
envp = argv + 8*(n+1)
aux = envp + 8*(m+1)
valid = [lo >= 4096, reserve >= 0, lo+reserve+16 <= sp, sp % 16 == 0,
         n >= 1, m >= 0, aux <= start, middle >= start+n,
         z.If(m == 0, end == middle, end >= middle+m),
         end < stop, stop <= top, top % 4096 == 0, top <= stop+9216,
         stop+9216 < 2**48]
prove("OW03 stack, argument count and vector bounds", valid,
      sp < argv, argv < envp, envp < aux, aux <= start, start < top,
      (envp-argv)/8-1 == n, (aux-envp)/8-1 == m,
      sp % 16 == 0, (stop+9216)/4096*4096 >= top,
      lo+reserve <= sp-16, sp <= top)

# Induction on the number i of pointer words consumed. The list is
# [positive, strictly increasing addresses..., zero]. Its initial maximum
# is zero for argv, the last argument address for envp.
i, k, previous, current, string_end = z.Ints("i k previous current string_end")
for label, vector, count, bound in (("argv",argv,n,envp), ("envp",envp,m,aux)):
    here = vector+8*i
    prove("OW03 "+label+" base", valid, vector >= sp+8, vector+8 <= bound)
    prove("OW03 "+label+" pointer step", valid + [i >= 0, i < count,
          previous >= 0, previous < current, current < end], here >= sp,
          here+8 < bound, here+8 == vector+8*(i+1), count-i-1 < count-i,
          z.If(current > previous, current, previous) == current, current != 0)
    prove("OW03 "+label+" sentinel", valid+[i == count, previous >= 0],
          here+8 == bound, here >= sp, here+8 <= top,
          z.If(0 > previous, 0, previous) == previous)
# The last byte in each string is NUL and every earlier byte is nonzero.
# Each skip loop consumes exactly one more byte, including the terminator.
byte = z.Int("byte")
scan = valid+[start <= current, current < string_end, string_end <= stop,
              current <= k, k < string_end, byte >= 0, byte < 256,
              (byte == 0) == (k+1 == string_end)]
prove("OW03 C string step", scan+[byte != 0], k+1 < string_end, k+1 < top,
      string_end-(k+1) < string_end-k)
prove("OW03 C string terminal", scan+[byte == 0], k+1 == string_end, k < top)

# Instantiate the list induction twice. If there are no variables the
# second scan retains the last argument, and skips its string once more.
arg, var, arglen, varlen = z.Ints("arg var arglen varlen")
ends = valid+[arg >= start, arglen >= 0, arg+arglen+1 == middle,
              z.If(m == 0, z.And(var == arg,varlen == arglen),
                   z.And(var >= middle,varlen >= 0,var+varlen+1 == end))]
x3 = arg+arglen+1
x4 = z.If(var > arg,var+varlen+1,arg+arglen+1)
x6 = sp+8+8*n+8
x0 = x6+8*m+8
for condition, label in [(m==0,"empty"), (m>0,"nonempty")]:
    prove("OW03 "+label+" environment, recorded bounds", ends+[condition],
          x3 == middle, x4 == end, x6 == envp, x0 == aux, x4 < top,
          x3 <= x4, start < x3, (x6-(sp+8))/8-1 == n, (x0-x6)/8-1 == m)
# The stack available to main lies below the lists. Any byte write there
# preserves every initial input byte and pointer, including both sentinels.
mem = z.Array("mem", z.IntSort(), z.IntSort())
write, read = z.Ints("write read")
prove("OW03 stack write preserves input bytes", valid+[lo <= write, write < sp,
      sp <= read, read < top], z.Store(mem, write, byte)[read] == mem[read])
