// SPDX-License-Identifier: Apache-2.0

//! `link --relocatable`: a library as one relocatable AArch64 object. `compiler/backend/abi/relocatable`
//! writes it, or says that this compiler has no writer.

use crate::arguments::Arguments;
use hosted::Boundary;
use object::Object;

pub fn link(arguments: &Arguments<'_>, boundary: &Boundary, mut needed: Vec<Object>) -> Result<Vec<u8>, String> {
    use base::Name;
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

    relocatable_object::write(boundary, needed).map_err(String::from)
}
