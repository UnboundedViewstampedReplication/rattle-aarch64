# SPDX-License-Identifier: Apache-2.0
# Sourced in the native harness so the crate function and its library graph match.
crate machine "$SOURCE/../x86/machine/src/lib.rt" "${std[@]}"
crate x64 "$SOURCE/../x86/inst/src/lib.rt" "${std[@]}" machine
crate assembler "$work/harness/virtual/lib.rt" "${std[@]}" object base limits a64_assembler
crate x64_lower "$work/harness/lower/lib.rt" "${std[@]}" a64_assembler assembler machine x64
crate probe "$CHECKS/probe.rt" "${std[@]}" a64_assembler assembler machine x64 x64_lower object
"$compiler" link --unproved --library-crates core,os,access,heap,global,alloc,std --crate-name probe \
  --output "$work/probe" "$work"/crates/{core,os,access,global,alloc,heap,std,base,limits,object,a64_assembler,machine,x64,assembler,x64_lower,probe}.object
"$work/probe" > "$work/words"
cat "$work/words"
