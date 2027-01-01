#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Stage a Linux-only runtime adapter for Rattle. Leave the Foundation checkout and server tests unchanged."""
import argparse
import hashlib
from pathlib import Path
import shutil

# stack/runtime/src/reactor.rs at 3e22653e6810e6b75ae012f654f33dd083a10882.
REACTOR = "ee9af3f928d4020da04193e5def432865e967001eeb1c9d5b7376518176a1110"
WAIT = """    // Both Linux targets use little-endian pollfd fields. As in std's
    // process/child.rt, poll returns a negative errno directly on error.
    pub(crate) fn wait(fds: &mut [PollFd], timeout_ms: i32) -> io::Result<()> {
        let count = u32::try_from(fds.len()).map_err(|_| io::Error::other("too many sockets"))?;
        let mut table = Vec::with_capacity(fds.len() * 8);
        for entry in fds.iter() {
            table.extend_from_slice(&entry.fd.to_le_bytes());
            table.extend_from_slice(&entry.events.to_le_bytes());
            table.extend_from_slice(&[0u8, 0]);
        }
        let result = std::os::linux::poll(&mut table, count, timeout_ms as u32);
        if result < 0 {
            let error = io::Error::from_raw_os_error((-result) as i32);
            if error.kind() != io::ErrorKind::Interrupted {
                return Err(error);
            }
            return Ok(());
        }
        for (i, entry) in fds.iter_mut().enumerate() {
            entry.revents = i16::from_le_bytes([table[8 * i + 6], table[8 * i + 7]]);
        }
        Ok(())
    }

"""


def prepare(destination):
    source = Path("stack/runtime/src")
    data = (source / "reactor.rs").read_bytes()
    if hashlib.sha256(data).hexdigest() != REACTOR:
        raise ValueError("unexpected Foundation reactor.rs, review the poll adapter against this revision")
    text = data.decode("utf-8")
    start = text.index('    #[cfg(any(target_os = "linux", target_os = "android"))]')
    end = text.index('    /// A pipe a waker', start)
    staged = destination / "src"
    shutil.copytree(source, staged)
    (staged / "reactor.rs").write_text(text[:start] + WAIT + text[end:], encoding="utf-8")


def prepare_server(destination):
    """Stage only Rattle's copy. Sleep is Unpin, so each poll can pin its mutable borrow."""
    source = Path("stack/server/src")
    data = (source / "asynch.rs").read_bytes()
    if hashlib.sha256(data).hexdigest() != "9283c24ee836d51dafed3c21e8d40852d0fb1c957634f5d167276fc843f639ff":
        raise ValueError("unexpected Foundation asynch.rs, review the timer adapter against this revision")
    replacements = (
        (b"let mut timer = std::pin::pin!(until.map(runtime::sleep_until));",
         b"let mut timer = until.map(runtime::sleep_until);"),
        (b"if let Some(timer) = timer.as_mut().as_pin_mut() {",
         b"if let Some(timer) = timer.as_mut() {"),
        (b"if timer.poll(cx).is_ready() {",
         b"if std::pin::Pin::new(timer).poll(cx).is_ready() {"),
    )
    for original, replacement in replacements:
        if data.count(original) != 1:
            raise ValueError("unexpected Foundation timer projection")
        data = data.replace(original, replacement)
    drain = (source / "tests/drain.rs").read_bytes()
    if hashlib.sha256(drain).hexdigest() != "9f6046cbdd7aae1a359b4a467e97b1054fe19db72121523ed0ddc68831465e14":
        raise ValueError("unexpected Foundation drain.rs, review the spawn adapter against this revision")
    closure = b"""    let spawn = |job: Box<dyn FnOnce() + Send>| {
        std::thread::spawn(job);
        Ok(())
    };"""
    function = b"""    fn spawn(job: Box<dyn FnOnce() + Send>) -> io::Result<()> {
        std::thread::spawn(job);
        Ok(())
    }"""
    if drain.count(closure) != 1:
        raise ValueError("unexpected Foundation spawn closure")
    staged = Path(destination) / "src"
    shutil.copytree(source, staged)
    (staged / "asynch.rs").write_bytes(data)
    (staged / "tests/drain.rs").write_bytes(drain.replace(closure, function))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    prepare(parser.parse_args().destination)
