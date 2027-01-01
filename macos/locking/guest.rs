// SPDX-License-Identifier: Apache-2.0
//! Opens, locks and renames files as check.py asks. Each line of input is one command and gets one line back:
//! `ok` with a value if there is one, `busy` if a lock is taken, or `error` with the error's number.
//! The same bytes go to Rattle and rustc.

use std::fs::{self, File, OpenOptions, TryLockError};
use std::io::{self, Read, Seek, SeekFrom, Write};
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};

/// The flags of x86-64 Linux, which Rattle's library takes on every target.
const O_DIRECTORY: i32 = 0o200000;
const O_NOFOLLOW: i32 = 0o400000;

/// A record repeats its number, so that a mix of two records shows.
const COPIES: usize = 512;

fn record(number: u32) -> String {
    format!("{number:08}\n").repeat(COPIES)
}

fn number(text: &str) -> io::Result<u32> {
    let first = text.lines().next().unwrap_or("");
    match first.parse::<u32>() {
        Ok(number) if text == record(number) => Ok(number),
        _ => Err(io::Error::from(io::ErrorKind::InvalidData)),
    }
}

fn open(path: &str, how: &str) -> io::Result<File> {
    let has = |letter: &str| how.contains(letter);
    let flags = if has("n") { O_NOFOLLOW } else { 0 } + if has("d") { O_DIRECTORY } else { 0 };
    OpenOptions::new()
        .read(has("r"))
        .write(has("w"))
        .truncate(has("t"))
        .create(has("c"))
        .create_new(has("x"))
        .custom_flags(flags)
        .open(path)
}

fn answer(attempt: Result<(), TryLockError>) -> io::Result<String> {
    match attempt {
        Ok(()) => Ok(String::from("ok")),
        Err(TryLockError::WouldBlock) => Ok(String::from("busy")),
        Err(TryLockError::Error(error)) => Err(error),
    }
}

fn read(mut file: &File) -> io::Result<String> {
    let mut text = String::new();
    file.seek(SeekFrom::Start(0))?;
    file.read_to_string(&mut text)?;
    Ok(text)
}

fn write(mut file: &File, text: &str) -> io::Result<()> {
    file.seek(SeekFrom::Start(0))?;
    file.write_all(text.as_bytes())
}

/// Adds one to a record `rounds` times, and says how often the lock was taken.
fn race(lock: &File, rounds: u32, locking: &str, update: &str, draft: &str) -> io::Result<String> {
    let mut busy = 0u64;
    for _ in 0..rounds {
        match locking {
            "wait" => lock.lock()?,
            "try" => {
                while answer(lock.try_lock())? == "busy" {
                    busy += 1;
                }
            }
            _ => {}
        }
        if update == "replace" {
            let next = number(&fs::read_to_string("state")?)? + 1;
            fs::write(draft, record(next))?;
            fs::rename(draft, "state")?;
        } else {
            let next = number(&read(lock)?)? + 1;
            write(lock, &record(next))?;
        }
        if locking != "none" {
            lock.unlock()?;
        }
    }
    Ok(format!("ok {busy}"))
}

fn obey(files: &mut Vec<Option<File>>, words: &[&str]) -> io::Result<String> {
    let done = Ok(String::from("ok"));
    if words[0] == "rename" {
        fs::rename(words[1], words[2])?;
        return done;
    }
    let slot = words[1].parse::<usize>().unwrap();
    if words[0] == "open" {
        files[slot] = None;
        files[slot] = Some(open(words[3], words[2])?);
        return done;
    }
    if words[0] == "close" {
        files[slot] = None;
        return done;
    }
    let file = files[slot].as_ref().unwrap();
    match words[0] {
        "lock" => file.lock()?,
        "share" => file.lock_shared()?,
        "unlock" => file.unlock()?,
        "try" => return answer(file.try_lock()),
        "try-share" => return answer(file.try_lock_shared()),
        "id" => {
            let status = file.metadata()?;
            return Ok(format!("ok {}:{}", status.dev(), status.ino()));
        }
        "read" => return Ok(format!("ok {}", read(file)?)),
        "write" => {
            file.set_len(0)?;
            write(file, words[2])?;
        }
        "race" => return race(file, words[2].parse::<u32>().unwrap(), words[3], words[4], words[5]),
        _ => panic!("unknown command"),
    }
    done
}

fn main() {
    let mut files: Vec<Option<File>> = Vec::new();
    for _ in 0..4 {
        files.push(None);
    }
    let mut line = String::new();
    while io::stdin().read_line(&mut line).unwrap() > 0 {
        let words: Vec<&str> = line.split_whitespace().collect();
        let reply = match obey(&mut files, &words) {
            Ok(text) => text,
            Err(error) => match error.raw_os_error() {
                Some(code) => format!("error {code}"),
                None => format!("error {:?}", error.kind()),
            },
        };
        println!("{reply}");
        line.clear();
    }
}
