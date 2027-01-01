// SPDX-License-Identifier: Apache-2.0
//! Prints numbers in several ways, with and without buffers. `guest WAY COUNT [FILE]`.
//! check.py knows the right bytes and when each has to arrive. The same bytes go to Rattle and rustc.

use std::fs::File;
use std::io::{self, BufWriter, ErrorKind, Write};
use std::process;
use std::thread;
use std::time::Duration;

/// SplitMix64, as a function of the place in the sequence.
fn random(place: u64) -> u64 {
    let mut z = place.wrapping_add(1).wrapping_mul(0x9e37_79b9_7f4a_7c15);
    z = (z ^ z >> 30).wrapping_mul(0xbf58_476d_1ce4_e5b9);
    z = (z ^ z >> 27).wrapping_mul(0x94d0_49bb_1331_11eb);
    z ^ z >> 31
}

/// The numbers of one row. The first rows have the least and greatest of each kind.
struct Row {
    index: u64,
    bits: u64,
    more: u64,
    single: f32,
    double: f64,
    ratio: f64,
}

const DOUBLES: [f64; 16] = [
    0.0,
    -0.0,
    1.0,
    0.1,
    -2.5,
    0.125,
    1e15,
    1e16,
    123456789012345680.0,
    1e21,
    1e-7,
    f64::MAX,
    f64::MIN_POSITIVE,
    5e-324,
    f64::INFINITY,
    f64::NAN,
];

impl Row {
    fn new(index: u64) -> Row {
        let (bits, more) = match index {
            0 => (0, 0),
            1 => (u64::MAX, u64::MAX),
            2 => (0x8080_8000_8000_0000, 0),
            3 => (0x7fff_ffff_7fff_7f7f, u64::MAX),
            _ => (random(2 * index), random(2 * index + 1)),
        };
        let ratio = (more as i64 >> 20) as f64 / 1024.0;
        Row {
            index,
            bits,
            more,
            single: f32::from_bits(bits as u32),
            double: f64::from_bits(more),
            ratio: if (index as usize) < DOUBLES.len() { DOUBLES[index as usize] } else { ratio },
        }
    }

    fn wide(&self) -> u128 {
        (self.bits as u128) << 64 | self.more as u128
    }
}

/// One line with a number of each kind, passed to a macro that prints.
macro_rules! row {
    ($index:expr, $print:ident $(, $out:expr)?) => {{
        let r = Row::new($index);
        $print!(
            $($out,)?
            "{} {} {} {} {} {} {} {} {} {} {} {:x} {:#010X} {:o} {:016b} [{:>8}] [{:<6}] [{:^9}] {:+} {:e} {:e} {} {:?} {:.3} [{:12.2}]",
            r.index,
            r.bits as u8,
            r.bits as i8,
            r.bits as u16,
            r.bits as i16,
            r.bits as u32,
            r.bits as i32,
            r.bits,
            r.bits as i64,
            r.wide(),
            r.wide() as i128,
            r.bits,
            r.more as u32,
            r.more as u16,
            r.more as u16,
            r.bits as i16,
            r.bits as u8,
            r.more as i16,
            r.more as i32,
            r.single,
            r.double,
            r.ratio,
            r.ratio,
            r.ratio,
            r.ratio,
        )
    }};
}

fn text(index: u64) -> String {
    let mut line = row!(index, format);
    line.push('\n');
    line
}

fn rows(out: &mut impl Write, count: u64) -> io::Result<()> {
    for index in 0..count {
        row!(index, writeln, out)?;
    }
    Ok(())
}

/// `Stdout` has a `write_fmt` of its own, which generic code misses.
fn locked(count: u64) -> io::Result<()> {
    let mut out = io::stdout().lock();
    for index in 0..count {
        row!(index, writeln, out)?;
    }
    Ok(())
}

/// Numbers without any line break, which fill the line buffer.
fn joined(count: u64) {
    for index in 0..count {
        print!("{} ", random(index));
    }
}

/// Goes on after `WouldBlock`, which leaves every byte either written or in the buffer.
fn insist(mut step: impl FnMut() -> io::Result<()>) -> io::Result<()> {
    loop {
        match step() {
            Err(error) if error.kind() == ErrorKind::WouldBlock => thread::sleep(Duration::from_micros(200)),
            result => return result,
        }
    }
}

fn insisting(count: u64) -> io::Result<()> {
    let mut out = BufWriter::new(io::stdout().lock());
    for index in 0..count {
        let line = text(index);
        insist(|| out.write_all(line.as_bytes()))?;
    }
    insist(|| out.flush())
}

/// Prints rows until a write fails, and says how. What is left in the buffer isn't written again.
fn failing<W: Write>(inner: W, count: u64) {
    let mut out = BufWriter::new(inner);
    let mut result = Ok(());
    for index in 0..count {
        result = out.write_all(text(index).as_bytes());
        if result.is_err() {
            break;
        }
    }
    if result.is_ok() {
        result = out.flush();
    }
    let (_inner, left) = out.into_parts();
    let left = left.unwrap().len();
    match result {
        Ok(()) => eprintln!("no error"),
        Err(error) => eprintln!("{:?} {:?} {left}", error.kind(), error.raw_os_error()),
    }
}

/// Says that a step is over, and waits until check.py has looked at what arrived.
fn pause() {
    eprintln!("@");
    let mut answer = String::new();
    io::stdin().read_line(&mut answer).unwrap();
}

fn steps() -> io::Result<()> {
    print!("{}", 12);
    pause();
    println!(" {}", 34);
    pause();
    print!("{}\n{}\n{}", 5, 6, 7);
    pause();
    io::stdout().flush()?;
    pause();
    print!("{}", 8);
    eprint!("{}", 9);
    pause();
    println!();
    for number in 1000000000..1000000102u32 {
        let digits = number.to_string();
        print!("{digits}");
    }
    pause();
    print!("{}", 1234);
    pause();
    print!("{}", 1);
    pause();
    println!();

    let mut out = BufWriter::new(io::stdout().lock());
    for number in 100000000..100000819u32 {
        let line = format!("{number}\n");
        out.write_all(line.as_bytes())?;
    }
    pause();
    out.write_all(b"3\n")?;
    pause();
    out.write_all(b"4\n")?;
    pause();
    out.flush()?;
    pause();
    writeln!(out, "{}", 0.5)?;
    pause();
    drop(out);
    pause();

    let mut out = BufWriter::with_capacity(8, io::stdout().lock());
    out.write_all(b"1234\n")?;
    pause();
    out.write_all(b"123456789\n")?;
    pause();
    out.write_all(b"12\n")?;
    drop(out);
    print!("{}", 99);
    pause();
    Ok(())
}

fn main() -> io::Result<()> {
    let arguments: Vec<String> = std::env::args().collect();
    let count = arguments[2].parse::<u64>().unwrap();
    let file = || File::create(arguments[3].as_str());
    match arguments[1].as_str() {
        "print" => {
            for index in 0..count {
                row!(index, println);
            }
        }
        "locked" => locked(count)?,
        "joined" => joined(count),
        "buffered" => rows(&mut BufWriter::new(io::stdout().lock()), count)?,
        "small" => rows(&mut BufWriter::with_capacity(64, io::stdout().lock()), count)?,
        "whole" => {
            let mut all = String::new();
            for index in 0..count {
                all.push_str(&text(index));
            }
            io::stdout().write_all(all.as_bytes())?;
        }
        "file" => rows(&mut BufWriter::new(file()?), count)?,
        "unbuffered" => rows(&mut file()?, count)?,
        "insisting" => insisting(count)?,
        "failing" => failing(io::stdout().lock(), count),
        "limited" => failing(file()?, count),
        "steps" => steps()?,
        "leaving" => {
            print!("{}", 42);
            process::exit(3);
        }
        way => panic!("no way called {way}"),
    }
    Ok(())
}
