//! Makes the library of `rattle/` and links it. Cargo runs this again only when a Rattle source, or
//! what makes the library, changes.
//!
//! `RATTLE_LIBRARY` is the folder `macos/library` of Rattle. `RATTLE_COMPILE` says which compiler to
//! run, as one of `build.py`'s options: `--image=MY_IMAGE`, `--compiler=PATH` or `--compile-with=CMD`.

use std::{env, fs, path::PathBuf, process::Command};

fn main() {
    let library = PathBuf::from(env::var_os("RATTLE_LIBRARY").expect("set RATTLE_LIBRARY"));
    let compile = env::var("RATTLE_COMPILE").expect("set RATTLE_COMPILE");
    println!("cargo::rerun-if-env-changed=RATTLE_LIBRARY");
    println!("cargo::rerun-if-env-changed=RATTLE_COMPILE");
    println!("cargo::rerun-if-changed=rattle");
    println!("cargo::rerun-if-changed={}", library.join("build.py").display());

    let output = PathBuf::from(env::var_os("OUT_DIR").unwrap()).join("rattle");
    // A failed build leaves nothing of an earlier one to link.
    if output.exists() {
        fs::remove_dir_all(&output).unwrap();
    }
    let status = Command::new("python3")
        .arg("-B")
        .arg(library.join("build.py"))
        .arg(compile)
        .args(["rattle/app.crates", "--name", "host_rattle", "-o"])
        .arg(&output)
        .status()
        .expect("python3");
    assert!(status.success(), "the Rattle library was not built");

    println!("cargo::rustc-link-search=native={}", output.display());
    println!("cargo::rustc-link-lib=static=host_rattle");
    for flag in fs::read_to_string(output.join("link-flags")).unwrap().lines() {
        println!("cargo::rustc-link-arg={flag}");
    }
}
