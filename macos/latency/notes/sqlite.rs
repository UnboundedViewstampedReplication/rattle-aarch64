// SPDX-License-Identifier: Apache-2.0
//! The dependency of the notes program: the calls of SQLite's C interface that it needs.

use std::ffi::{CStr, CString, c_char, c_int, c_void};
use std::ptr;

unsafe extern "C" {
    fn sqlite3_open_v2(name: *const c_char, out: *mut *mut c_void, flags: c_int, system: *const c_char) -> c_int;
    fn sqlite3_close(database: *mut c_void) -> c_int;
    fn sqlite3_prepare_v2(
        database: *mut c_void, text: *const c_char, size: c_int, out: *mut *mut c_void, rest: *mut *const c_char,
    ) -> c_int;
    fn sqlite3_step(statement: *mut c_void) -> c_int;
    fn sqlite3_finalize(statement: *mut c_void) -> c_int;
    fn sqlite3_bind_text(statement: *mut c_void, at: c_int, text: *const c_char, size: c_int, drop: isize) -> c_int;
    fn sqlite3_bind_int64(statement: *mut c_void, at: c_int, value: i64) -> c_int;
    fn sqlite3_column_text(statement: *mut c_void, at: c_int) -> *const c_char;
    fn sqlite3_column_int64(statement: *mut c_void, at: c_int) -> i64;
    fn sqlite3_errmsg(database: *mut c_void) -> *const c_char;
    fn sqlite3_changes(database: *mut c_void) -> c_int;
    fn sqlite3_last_insert_rowid(database: *mut c_void) -> i64;
}

const ROW: c_int = 100;
const DONE: c_int = 101;
/// May read and write, and creates the file.
const FLAGS: c_int = 0x2 | 0x4;
/// SQLite copies the text before the call returns.
const COPIES: isize = -1;

/// How many rows one query may give.
pub const MOST_ROWS: usize = 4;
pub static MISSING: &str = "-";

pub enum Value<'a> {
    Text(&'a str),
    Number(i64),
}

#[derive(Clone, Copy)]
pub struct Change {
    pub rows: u32,
    pub last: i64,
}

pub struct Database {
    handle: *mut c_void,
}

struct Statement {
    handle: *mut c_void,
}

impl Drop for Statement {
    fn drop(&mut self) {
        unsafe { sqlite3_finalize(self.handle) };
    }
}

impl Drop for Database {
    fn drop(&mut self) {
        unsafe { sqlite3_close(self.handle) };
    }
}

impl Statement {
    fn bind(&self, values: &[Value<'_>]) -> bool {
        let mut at = 0;
        for value in values {
            at += 1;
            let code = match value {
                Value::Number(number) => unsafe { sqlite3_bind_int64(self.handle, at, *number) },
                Value::Text(text) => {
                    let start = text.as_ptr() as *const c_char;
                    unsafe { sqlite3_bind_text(self.handle, at, start, text.len() as c_int, COPIES) }
                }
            };
            if code != 0 {
                return false;
            }
        }
        true
    }

    fn text(&self, at: c_int) -> String {
        let start = unsafe { sqlite3_column_text(self.handle, at) };
        if start.is_null() {
            return String::from(MISSING);
        }
        owned(start)
    }
}

/// `start` has to be a C string.
fn owned(start: *const c_char) -> String {
    let bytes = unsafe { CStr::from_ptr(start) }.to_bytes();
    String::from_utf8(bytes.to_vec()).unwrap_or_default()
}

/// One row, whose columns are read on demand.
pub struct Row<'a> {
    statement: &'a Statement,
}

impl Row<'_> {
    pub fn text(&self, at: usize) -> String {
        self.statement.text(at as c_int)
    }

    pub fn number(&self, at: usize) -> i64 {
        unsafe { sqlite3_column_int64(self.statement.handle, at as c_int) }
    }
}

impl Database {
    pub fn open(name: &str) -> Result<Database, String> {
        let name = CString::new(name).map_err(|_| String::from("the name has a zero byte"))?;
        let mut handle = ptr::null_mut();
        let code = unsafe { sqlite3_open_v2(name.as_ptr(), &mut handle, FLAGS, ptr::null()) };
        let database = Database { handle };
        if code == 0 { Ok(database) } else { Err(database.error()) }
    }

    fn error(&self) -> String {
        format!("sqlite: {}", owned(unsafe { sqlite3_errmsg(self.handle) }))
    }

    fn prepare(&self, text: &str, values: &[Value<'_>]) -> Result<Statement, String> {
        let start = text.as_ptr() as *const c_char;
        let mut handle = ptr::null_mut();
        let size = text.len() as c_int;
        let code = unsafe { sqlite3_prepare_v2(self.handle, start, size, &mut handle, ptr::null_mut()) };
        if code != 0 {
            return Err(self.error());
        }
        let statement = Statement { handle };
        if statement.bind(values) { Ok(statement) } else { Err(self.error()) }
    }

    /// Runs one statement that gives no row.
    pub fn run(&self, text: &str, values: &[Value<'_>]) -> Result<Change, String> {
        let statement = self.prepare(text, values)?;
        if unsafe { sqlite3_step(statement.handle) } != DONE {
            return Err(self.error());
        }
        let (rows, last) = unsafe { (sqlite3_changes(self.handle), sqlite3_last_insert_rowid(self.handle)) };
        Ok(Change { rows: rows as u32, last })
    }

    /// What `read` makes of each row. It is generic, so each caller has a copy of its own.
    pub fn query<T, F: Fn(&Row<'_>) -> T>(&self, text: &str, values: &[Value<'_>], read: F) -> Result<Vec<T>, String> {
        let statement = self.prepare(text, values)?;
        let mut rows = Vec::new();
        loop {
            match unsafe { sqlite3_step(statement.handle) } {
                ROW if rows.len() < MOST_ROWS => rows.push(read(&Row { statement: &statement })),
                ROW | DONE => return Ok(rows),
                _ => return Err(self.error()),
            }
        }
    }
}

/// Makes a pattern for `LIKE` that matches this text anywhere.
pub fn pattern(word: &str) -> String {
    let mut out = String::from("%");
    for c in word.chars() {
        if c == '%' || c == '_' || c == '\\' {
            out.push('\\');
        }
        out.push(c);
    }
    out.push('%');
    out
}

/// How much room a change takes, which the program prints.
pub fn width() -> usize {
    std::mem::size_of::<Change>()
}
