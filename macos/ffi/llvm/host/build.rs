// SPDX-License-Identifier: Apache-2.0
use std::{env, fs, path::PathBuf};

fn main() {
    println!("cargo:rerun-if-env-changed=RATTLE_LIBRARY");
    let path = PathBuf::from(env::var_os("RATTLE_LIBRARY").expect("set RATTLE_LIBRARY"))
        .canonicalize().unwrap();
    let out = PathBuf::from(env::var_os("OUT_DIR").unwrap());
    for name in ["rattle.rs", "librattle.dylib"] {
        println!("cargo:rerun-if-changed={}", path.join(name).display());
    }
    fs::copy(path.join("rattle.rs"), out.join("rattle.rs")).unwrap();
    println!("cargo:rustc-link-search=native={}", path.display());
    println!("cargo:rustc-link-lib=dylib=rattle");
    println!("cargo:rustc-link-arg=-Wl,-rpath,{}", path.display());
}
