#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The Mac runtime answers fchownat and fchown: a file is given the owner and group that it has, through a path,
through a symbolic link, followed or not, and through a descriptor. Another owner is refused.

  python3 -B macos/library/test_owner.py PREFIX
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
PROGRAM = """#![dialect(Rust)]

use std::env;
use std::fs::{self, File};
use std::io;
use std::os::unix::fs::{MetadataExt, chown, fchown, lchown, symlink};

fn main() -> io::Result<()> {
    env::set_current_dir(env::args().nth(1).unwrap())?;
    File::create("file")?;
    symlink("file", "link")?;
    symlink("nothing", "broken")?;
    let status = fs::metadata("file")?;
    let (user, group) = (Some(status.uid()), Some(status.gid()));
    println!("path {:?}", chown("file", user, group).map_err(|error| error.kind()));
    println!("kept {:?}", chown("file", None, None).map_err(|error| error.kind()));
    println!("followed {:?}", chown("link", user, group).map_err(|error| error.kind()));
    println!("not followed {:?}", lchown("link", user, group).map_err(|error| error.kind()));
    println!("broken, followed {:?}", chown("broken", user, group).map_err(|error| error.kind()));
    println!("broken, not followed {:?}", lchown("broken", user, group).map_err(|error| error.kind()));
    println!("descriptor {:?}", fchown(&File::open("file")?, user, group).map_err(|error| error.kind()));
    println!("another owner {:?}", chown("file", Some(0), None).map_err(|error| error.raw_os_error()));
    println!("another owner, descriptor {:?}", fchown(&File::open("file")?, Some(0), None)
        .map_err(|error| error.raw_os_error()));
    let after = fs::metadata("file")?;
    println!("same {}", (after.uid(), after.gid()) == (status.uid(), status.gid()));
    Ok(())
}
"""
EXPECTED = """path Ok(())
kept Ok(())
followed Ok(())
not followed Ok(())
broken, followed Err(NotFound)
broken, not followed Ok(())
descriptor Ok(())
another owner Err(Some(1))
another owner, descriptor Err(Some(1))
same true
"""


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    if os.geteuid() == 0:
        sys.exit("run as an ordinary user: root may give a file to anyone")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp).resolve()
        (tmp / "owner.rt").write_text(PROGRAM)
        (tmp / "run").mkdir()
        # Apple's tools, so that the runtime is this checkout's and not the one inside the kit's linker.
        subprocess.run([sys.executable, "-B", HERE.parent / "bootstrap/build.py", sys.argv[1], tmp / "owner.rt",
                        "-o", tmp / "owner", "--apple-link"], check=True, timeout=1800)
        done = subprocess.run([tmp / "owner", tmp / "run"], capture_output=True, text=True, timeout=30)
        if done.returncode or done.stdout != EXPECTED:
            sys.exit(f"status {done.returncode}\n{done.stdout}{done.stderr}")
        print(done.stdout + "PASS owners and groups, and another owner refused with EPERM")


if __name__ == "__main__":
    main()
