// SPDX-License-Identifier: Apache-2.0
fn main() {
    println!("cargo:rerun-if-env-changed=RATTLE_FFI");
    println!("cargo:rerun-if-env-changed=RATTLE_LINK");
    let dir = std::env::var("RATTLE_FFI").expect("absolute path to the bridge directory");
    let mode = std::env::var("RATTLE_LINK").unwrap_or("static".into());
    assert!(matches!(mode.as_str(), "static" | "dylib"));
    println!("cargo:rerun-if-changed={dir}/rattle.rs");
    println!("cargo:rerun-if-changed={dir}/librattleffi.a");
    println!("cargo:rerun-if-changed={dir}/librattleffi.dylib");
    if mode == "dylib" {
        println!("cargo:rustc-link-arg={dir}/librattleffi.dylib");
        println!("cargo:rustc-link-arg=-Xlinker");
        println!("cargo:rustc-link-arg=-rpath");
        println!("cargo:rustc-link-arg=-Xlinker");
        println!("cargo:rustc-link-arg={dir}");
    } else {
        // Darwin may select a same-named dylib for -l even in static mode.
        println!("cargo:rustc-link-arg={dir}/librattleffi.a");
    }
}
