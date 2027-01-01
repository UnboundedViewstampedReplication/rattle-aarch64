// SPDX-License-Identifier: Apache-2.0
//! Cargo build support for the installed Apple Silicon Rattle compiler.

use std::{env, fs, path::Path, process::Command};

/// Compile one trusted, self-contained library project in a subdirectory
/// of the Cargo package. Call this once from build.rs. Archive generation
/// skips proof checking. Panics on failure so Cargo cannot link old output.
pub fn compile_unproved(manifest: impl AsRef<Path>) {
    let output = env::var_os("OUT_DIR").expect("call compile_unproved from build.rs");
    let output = Path::new(&output).join("rattle");
    if output.exists() {
        fs::remove_dir_all(&output).expect("clear previous Rattle outputs");
    }
    assert_eq!(
        env::var("TARGET").as_deref(),
        Ok("aarch64-apple-darwin"),
        "rattle-mac-build needs an Apple Silicon Mac target"
    );
    let manifest = manifest
        .as_ref()
        .canonicalize()
        .expect("locate .crates file");
    let project = manifest.parent().unwrap();
    assert!(
        manifest.is_file() && manifest.extension().is_some_and(|s| s == "crates"),
        "expected the path of a Rattle .crates file"
    );
    println!("cargo::rerun-if-changed={}", project.display());
    println!("cargo::rerun-if-env-changed=PATH");
    let path = env::var_os("PATH").unwrap_or_default();
    let driver = env::split_paths(&path)
        .map(|dir| dir.join("rattle-mac"))
        .find(|file| file.is_file())
        .expect("install the Mac kit with rattle-mac staticlib on PATH");
    println!("cargo::rerun-if-changed={}", driver.display());
    let status = Command::new(driver)
        .arg("staticlib")
        .arg(manifest)
        .args(["--unproved", "--name", "host_rattle", "-o"])
        .arg(&output)
        .status()
        .expect("run the installed rattle-mac driver");
    assert!(
        status.success(),
        "Rattle build failed. Check that rattle-mac --help lists staticlib"
    );

    println!("cargo::rustc-link-search=native={}", output.display());
    println!("cargo::rustc-link-lib=static=host_rattle");
    let flags = fs::read_to_string(output.join("link-flags")).expect("read Mac linker arguments");
    for flag in flags.lines() {
        println!("cargo::rustc-link-arg={flag}");
    }
}
