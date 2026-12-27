# SPDX-License-Identifier: Apache-2.0
"""OW08. Bytewise simulation of the private, anonymous map/discard/unmap path."""
from prove import ARM, anchor, prove, z

anchor(ARM/"runtime/src/pages.rt",
       "LANGUAGE_BYTES: u64 = (1 << 47) - 8192", "FEWEST_DISCARDED_BYTES: u64 = 0x4_0000",
       "at_least_one_byte(&mut asm)", "call_mmap(&mut asm, MAP_PRIVATE_ANONYMOUS)",
       "BranchIfZero(X1), to_done", "linux::raw_call(&mut asm, SYS_MADVISE)",
       "linux::call(&mut asm, SYS_MUNMAP)")
# A live region owns whole pages. An integer owner names one mapping
# generation. 0 = free, -1 = mapped but no longer accessible to MIR.
def valid(owner, mapped, can_access, value):
    return z.And(owner >= -1, mapped == (owner != 0),
                 can_access == (owner > 0), 0 <= value, value < 256)


def check(p):
    who, old, size, base, a, byte = z.Ints("who old size base a byte")
    mapped, access, grant, advice_ok, unmap_ok = z.Bools("mapped access grant advice_ok unmap_ok")
    request = z.If(size == 0,1,size)
    rounded = ((request+p-1)/p)*p
    requested = request <= 2**47-8192
    success = z.And(requested,grant)
    inside = z.And(base <= a,a < base+rounded)
    common = [who > 0, 0 <= a, a < 2**48, size >= 0, size < 2**64,
              valid(old,mapped,access,byte)]
    fit = z.And(base >= p, base % p == 0, base+rounded <= 2**48)
    # Successful mmap returns a fresh, aligned region for the full length.
    alloc = common+[z.Implies(success, z.And(fit,z.Implies(inside,z.Not(mapped))))]
    take = z.And(success,inside)
    current = z.If(take,who,old)
    out_byte = z.If(take,0,byte)
    tag = f"OW08 {p} "
    prove(tag+"map and refusal",alloc,
          valid(current,z.Or(take,mapped),z.Or(take,access),out_byte),
          z.Implies(old != 0,z.And(current == old,out_byte == byte)),
          z.Implies(z.Not(success),z.And(current == old,out_byte == byte)),
          z.Implies(take,z.And(current == who,out_byte == 0)),
          z.Implies(success,z.And(rounded >= request,rounded < request+p,
                                  rounded % p == 0,base+size <= 2**48)))
    # Locate every byte in the rounded page range and exclude neighbors.
    prove(tag+"page ownership",common+[fit,requested],
          inside == z.And(a/p >= base/p,a/p < (base+rounded)/p),
          z.Implies(z.And(a >= base,a < base+size),inside),
          z.Implies(size == 0,rounded == p))
    # Start with exclusive ownership and the same base and logical size.
    # MIR has relinquished this block and the kernel has no borrowed buffers.
    borrowed = z.Bool("borrowed")
    release = common+[fit,requested,z.Implies(inside,z.And(old == who,z.Not(borrowed)))]
    discard = z.And(inside,size >= 0x40000,advice_ok)
    cleared = z.If(discard,0,byte)
    prove(tag+"discard on successful advice",release,
          valid(old,mapped,access,cleared), z.Implies(discard,cleared == 0),
          z.Implies(z.Or(borrowed,old != who,z.Not(advice_ok)),cleared == byte))
    # A refused unmap and an empty unmap may leak, but can't become free.
    removed = z.And(inside,size != 0,unmap_ok)
    next_owner = z.If(inside,z.If(removed,0,-1),old)
    still_mapped = z.And(mapped,z.Not(removed))
    rights = z.And(access,z.Not(inside))
    prove(tag+"release and leaks",release,
          valid(next_owner,still_mapped,rights,cleared),
          z.Implies(inside,z.And(z.Not(rights),next_owner <= 0)),
          z.Implies(z.And(inside,z.Not(removed)),still_mapped),
          z.Implies(removed,z.And(next_owner == 0,z.Not(still_mapped))),
          z.Implies(z.Not(inside),z.And(next_owner == old,cleared == byte,
                    still_mapped == mapped, rights == access)))
    # A future successful map can only take unmapped pages.
    prove(tag+"reuse excludes a leak",release+[inside,z.Not(still_mapped)],
          size != 0,unmap_ok,next_owner == 0)


if __name__ == "__main__":
    for granule in (4096,65536):
        check(granule)
