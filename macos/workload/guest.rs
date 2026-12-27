// SPDX-License-Identifier: Apache-2.0
//! One process that uses files, threads, a large map and a lot of memory, and says what it found.
//! `guest FOLDER` does each part once, `guest FOLDER SECONDS` repeats small rounds in eight threads.
//! check.py knows the right answers. The same bytes go to Rattle and rustc.

use std::collections::HashMap;
use std::fs::{self, File};
use std::io::{self, Read, Seek, SeekFrom, Write};
use std::os::fd::AsRawFd;
use std::sync::{Arc, Barrier, Mutex};
use std::thread;
use std::time::{Duration, Instant};

const FOLDERS: &str = "Ζωή/данные/データ 1";
/// Composed, decomposed, right to left, outside the first plane, and 255 bytes long.
const NAMES: [&str; 8] = [
    "fișă nouă.txt",
    "Ελληνικά.txt",
    "한국어.txt",
    "עברית.txt",
    "A\u{30a}ngstro\u{308}m.txt",
    "👩‍🔬🦀.txt",
    "ß.txt",
    "界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界\
     界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界界",
];
const MOVED: &str = "переименован.txt";

const BIG: &str = "файл.bin";
const FILE_BYTES: usize = 3_000_000;
const THREADS: usize = 8;
const PART_BYTES: usize = FILE_BYTES / THREADS;
const ADDITIONS: u64 = 20_000;
const KEYS: usize = 100_000;
const MIB: usize = 1 << 20;
const BLOCKS: usize = 200;
const SLEEP: Duration = Duration::from_millis(50);

/// The byte at a place in the data numbered `seed`. It has no short period, so a moved piece shows.
fn byte(seed: u32, at: usize) -> u8 {
    ((at as u32).wrapping_add(seed).wrapping_mul(2_654_435_761) >> 24) as u8
}

fn data(seed: u32, length: usize) -> Vec<u8> {
    (0..length).map(|at| byte(seed, at)).collect()
}

/// FNV-1a.
fn digest(bytes: &[u8]) -> u64 {
    let mut hash = 0xcbf2_9ce4_8422_2325u64;
    for &b in bytes {
        hash = (hash ^ b as u64).wrapping_mul(0x100_0000_01b3);
    }
    hash
}

/// Writes in odd pieces, closes the file, opens it again by name and gives what it holds.
fn round_trip(path: &str, bytes: &[u8]) -> io::Result<Vec<u8>> {
    let mut file = File::create(path)?;
    for piece in bytes.chunks(65_521) {
        file.write_all(piece)?;
    }
    drop(file);
    let mut found = Vec::new();
    File::open(path)?.read_to_end(&mut found)?;
    Ok(found)
}

fn listing(folder: &str) -> io::Result<Vec<String>> {
    let mut names = Vec::new();
    for entry in fs::read_dir(folder)? {
        names.push(entry?.file_name().into_string().unwrap());
    }
    names.sort();
    Ok(names)
}

fn names(folder: &str) -> io::Result<()> {
    let inner = format!("{folder}/{FOLDERS}");
    fs::create_dir_all(&inner)?;
    for name in NAMES {
        let found = round_trip(&format!("{inner}/{name}"), name.as_bytes())?;
        assert!(found == name.as_bytes(), "the file {name} holds other bytes");
    }
    fs::rename(format!("{inner}/{}", NAMES[0]), format!("{inner}/{MOVED}"))?;
    assert!(File::open(format!("{inner}/{}", NAMES[0])).is_err(), "the old name is still there");
    for name in listing(&inner)? {
        println!("name {name}");
    }
    Ok(())
}

fn file(folder: &str) -> io::Result<()> {
    let (path, bytes) = (format!("{folder}/{BIG}"), data(0, FILE_BYTES));
    let found = round_trip(&path, &bytes)?;
    assert!(found == bytes, "the large file holds other bytes");
    File::open(&path)?.sync_all()?;
    println!("file {} {:016x}", found.len(), digest(&found));
    Ok(())
}

/// Each thread copies its part of the large file to a file of its own, and all of them add to one number.
fn threads(folder: &str) -> io::Result<()> {
    let total = Arc::new(Mutex::new(0u64));
    let meeting = Arc::new(Barrier::new(THREADS));
    let mut workers = Vec::new();
    for n in 0..THREADS {
        let (total, meeting, folder) = (Arc::clone(&total), Arc::clone(&meeting), String::from(folder));
        workers.push(thread::spawn(move || -> io::Result<(usize, u64)> {
            let mut part = vec![0u8; PART_BYTES];
            let mut whole = File::open(format!("{folder}/{BIG}"))?;
            whole.seek(SeekFrom::Start((n * PART_BYTES) as u64))?;
            meeting.wait(); // none goes on before all eight run
            whole.read_exact(&mut part)?;
            let found = round_trip(&format!("{folder}/часть {n}.bin"), &part)?;
            for _ in 0..ADDITIONS {
                *total.lock().unwrap() += n as u64 + 1;
            }
            Ok((n, digest(&found)))
        }));
    }
    for worker in workers {
        let (n, sum) = worker.join().unwrap()?;
        println!("joined {n} {sum:016x}");
    }
    println!("total {}", *total.lock().unwrap());
    Ok(())
}

fn key(n: usize) -> String {
    format!("κλειδί {n}")
}

fn map() {
    let mut map: HashMap<String, usize> = HashMap::new();
    for n in 0..KEYS {
        assert!(map.insert(key(n), n).is_none(), "key {n} was there already");
    }
    println!("map {}", map.len());
    for n in 0..KEYS {
        assert!(map.get(&key(n)) == Some(&n), "key {n} has another value");
    }
    assert!(map.get(&key(KEYS)).is_none(), "a key that was never put in");
    let mut sum = 0u64;
    for (name, &n) in &map {
        sum = sum.wrapping_add(digest(name.as_bytes()).wrapping_mul(n as u64 + 1));
    }
    println!("entries {sum:016x}");
    for n in (0..KEYS).step_by(3) {
        assert!(map.remove(&key(n)) == Some(n), "key {n} could not be removed");
    }
    for n in 0..KEYS {
        assert!(map.contains_key(&key(n)) == (n % 3 != 0), "key {n} after the removal");
    }
    println!("left {}", map.len());
}

/// One block of 200 MiB beside 200 blocks of 1 MiB, all in use at once.
fn memory() {
    let mut large = vec![0u8; BLOCKS * MIB];
    assert!(large.iter().all(|&b| b == 0), "new memory is not zero");
    let mut blocks: Vec<Vec<u8>> = (0..BLOCKS).map(|n| vec![n as u8; MIB]).collect();
    for page in 0..large.len() / 4096 {
        large[page * 4096 + page % 4096] = byte(1, page) | 1;
        blocks[page / 256][page % 256 * 4096] = byte(2, page);
    }
    let (mut touched, mut sum) = (0u64, 0u64);
    for (at, &b) in large.iter().enumerate() {
        if b != 0 {
            assert!(at % 4096 == at / 4096 % 4096 && b == byte(1, at / 4096) | 1, "byte {at} changed");
            touched += 1;
        }
    }
    for (n, block) in blocks.iter().enumerate() {
        for (at, &b) in block.iter().enumerate() {
            let right = if at % 4096 == 0 { byte(2, n * 256 + at / 4096) } else { n as u8 };
            assert!(b == right, "byte {at} of block {n} changed");
        }
        sum += block.len() as u64;
    }
    println!("memory {} {touched} {sum}", large.len());
}

/// Runs a part and says how many microseconds it took.
fn timed<T>(name: &str, part: impl FnOnce() -> T) -> T {
    let start = Instant::now();
    let result = part();
    println!("time {name} {}", start.elapsed().as_micros());
    result
}

fn once(folder: &str) -> io::Result<()> {
    timed("names", || names(folder))?;
    timed("file", || file(folder))?;
    timed("threads", || threads(folder))?;
    timed("map", map);
    timed("memory", memory);
    timed("sleep", || thread::sleep(SLEEP));
    Ok(())
}

/// A small round of every part. Gives the size of its file, which check.py works out again.
fn round(folder: &str, worker: usize, number: usize) -> io::Result<u64> {
    let seed = (worker * 1_000_003 + number) as u32;
    let size = seed.wrapping_mul(2_654_435_761) as usize % 200_001;
    let bytes = data(seed, size);
    let own = format!("{folder}/работник {worker}");
    let (draft, last) = (format!("{own}/черновик 📝"), format!("{own}/итог {}", number % 3));
    assert!(round_trip(&draft, &bytes)? == bytes, "worker {worker} read other bytes in round {number}");
    fs::rename(&draft, &last)?;
    assert!(listing(&own)? == [format!("итог {}", number % 3)], "worker {worker} sees other files in round {number}");
    assert!(fs::metadata(&last)?.len() == size as u64, "worker {worker} sees another size in round {number}");

    let shared = Arc::new(bytes);
    let few: Vec<_> = (0..4)
        .map(|n| {
            let shared = Arc::clone(&shared);
            thread::spawn(move || digest(&shared[n * shared.len() / 4..(n + 1) * shared.len() / 4]))
        })
        .collect();
    for (n, thread) in few.into_iter().enumerate() {
        let part = &shared[n * size / 4..(n + 1) * size / 4];
        assert!(thread.join().unwrap() == digest(part), "worker {worker} joined another result in round {number}");
    }

    let mut map: HashMap<String, usize> = HashMap::new();
    for n in 0..2_000 {
        map.insert(key(seed as usize + n), n);
    }
    for n in (0..2_000).step_by(2) {
        assert!(map.remove(&key(seed as usize + n)) == Some(n), "worker {worker} lost a key in round {number}");
    }
    assert!(map.len() == 1_000, "worker {worker} has another map in round {number}");

    let blocks: Vec<Vec<u8>> = (0..8).map(|n| vec![n as u8; (size + 1) * (n + 1)]).collect();
    for (n, block) in blocks.iter().enumerate() {
        assert!(block.iter().all(|&b| b == n as u8), "worker {worker} has other memory in round {number}");
    }
    fs::remove_file(&last)?;
    Ok(size as u64)
}

/// The lowest free descriptor. It stays the same if every file is closed.
fn descriptor(folder: &str) -> io::Result<i32> {
    Ok(File::open(folder)?.as_raw_fd())
}

fn sustained(folder: &str, seconds: u64) -> io::Result<()> {
    let start = Instant::now();
    let before = descriptor(folder)?;
    let mut workers = Vec::new();
    for worker in 0..THREADS {
        let folder = String::from(folder);
        workers.push(thread::spawn(move || -> io::Result<(usize, u64)> {
            fs::create_dir(format!("{folder}/работник {worker}"))?;
            let (mut rounds, mut bytes) = (0, 0);
            while start.elapsed().as_secs() < seconds {
                bytes += round(&folder, worker, rounds)?;
                rounds += 1;
            }
            Ok((rounds, bytes))
        }));
    }
    for (worker, thread) in workers.into_iter().enumerate() {
        let (rounds, bytes) = thread.join().unwrap()?;
        println!("rounds {worker} {rounds} {bytes}");
    }
    println!("descriptors {before} {}", descriptor(folder)?);
    Ok(())
}

fn main() -> io::Result<()> {
    let arguments: Vec<String> = std::env::args().collect();
    let folder = arguments[1].as_str();
    timed("all", || match arguments.get(2) {
        Some(seconds) => sustained(folder, seconds.parse::<u64>().unwrap()),
        None => once(folder),
    })?;
    println!("done");
    Ok(())
}
