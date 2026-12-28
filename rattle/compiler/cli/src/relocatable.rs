// SPDX-License-Identifier: Apache-2.0

//! `link --relocatable`: a library as one relocatable AArch64 object. `compiler/backend/aarch64/hosted`
//! writes it.

use crate::arguments::Arguments;
use hosted::Boundary;
use object::Object;

#[cfg(target_arch = "aarch64")]
pub fn link(arguments: &Arguments<'_>, boundary: &Boundary, mut needed: Vec<Object>) -> Result<Vec<u8>, String> {
    use base::Name;
    use hosted::RelocatableError;
    use object::{Contents, Declaration, Definition, Runtime, Symbol};
    use runtime::{Calls, Fills, Starter};

    if arguments.foreign_stack > i32::MAX as u64 {
        return Err(String::from("error: `--foreign-stack` is too large"));
    }
    let reserve = tables::stack_reserve().max(arguments.foreign_stack as u32);
    let config = arguments.runtime();

    // The runtime, as the hosted link has it, with the routines that codegen adds.
    let routine = |symbol: Runtime, name: &str, code| {
        Definition::new(
            Declaration::new(Symbol::Runtime(symbol), Name::new(name), Vec::new()),
            Contents::Code(code),
        )
    };
    let routines = vec![
        routine(Runtime::Copy, "rattle_copy", x64_backend::copy_routine()),
        routine(Runtime::Fill, "rattle_fill", x64_backend::fill_routine()),
        routine(Runtime::Compare, "rattle_compare", x64_backend::compare_routine()),
        routine(Runtime::Remainder, "rattle_remainder", x64_backend::remainder_routine()),
    ];
    let standalone = vec![
        runtime::unproved_object(
            hosted::entry(),
            Starter::Libc,
            &Calls::all(),
            &Fills::new(),
            config,
            reserve,
        ),
        tables::object(arguments.limits),
        Object::new(routines, Vec::new()),
    ];
    needed.append(&mut hosted::library_runtime(&standalone, config, reserve as i32));

    hosted::relocatable(boundary, needed).map_err(|error| {
        let reason = match error {
            RelocatableError::NotALibrary => "only a library can be written so: exports and no `main`",
            RelocatableError::Undefined(_) => "no object defines a symbol that is referred to",
            RelocatableError::Duplicate(_) => "an item is defined twice",
            RelocatableError::TableInStatic(_) => "a static holds a table, which nothing would fill",
            RelocatableError::Unsupported(_) => "a reference has no relocation here",
            RelocatableError::Alignment(_) => "a thread local's alignment is over 64 KiB",
        };
        String::from("error: can't write a relocatable object: ") + reason
    })
}

#[cfg(not(target_arch = "aarch64"))]
pub fn link(_: &Arguments<'_>, _: &Boundary, _: Vec<Object>) -> Result<Vec<u8>, String> {
    Err(String::from("error: `--relocatable` needs a compiler that writes AArch64 Linux code"))
}
