// SPDX-License-Identifier: Apache-2.0
pub mod bridge {
    include!(concat!(env!("RATTLE_FFI"), "/rattle.rs"));
}

fn main() {
    let path = std::env::args().nth(1).expect("absolute path to guest");
    let guest = std::ffi::CString::new(path).unwrap();
    // An unwinding Rust callback panic must stop at the adapter.
    let hook = std::panic::take_hook();
    std::panic::set_hook(Box::new(|_| {}));
    let failure = bridge::call(&guest, 19, 5000, |_| panic!("callback panic"));
    std::panic::set_hook(hook);
    assert_eq!(failure, Err(bridge::RAT_CALLBACK));
    assert_eq!(bridge::call(&guest, 19, 5000, arithmetic::twice), Ok(42));
    assert_eq!(bridge::call(&guest, u64::MAX, 5000, arithmetic::twice), Ok(2));
    println!("PASS Rust callback panic containment, local Cargo dependency and generated bindings");
}
