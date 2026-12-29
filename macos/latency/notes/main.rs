// SPDX-License-Identifier: Apache-2.0
//! Keeps notes in an SQLite database, by one command for each line of its input. The database is in
//! memory, unless the first argument names a file.

use sqlite::{Database, Row, Value};

const SCHEMA: [&str; 3] = [
    "CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, text TEXT NOT NULL, stars INTEGER NOT NULL, done INTEGER NOT NULL)",
    "CREATE TABLE IF NOT EXISTS tags (note INTEGER NOT NULL, name TEXT NOT NULL, UNIQUE (note, name))",
    "CREATE INDEX IF NOT EXISTS by_name ON tags (name)",
];
const COLUMNS: &str = "SELECT id, text, stars, done, (SELECT group_concat(name, ' ') FROM tags WHERE note = id) FROM notes";
const MOST_STARS: i64 = 5;

struct Note {
    id: i64,
    text: String,
    stars: i64,
    is_done: bool,
    tags: String,
}

struct Notes {
    database: Database,
    changes: u32,
}

fn read(row: &Row<'_>) -> Note {
    Note { id: row.number(0), text: row.text(1), stars: row.number(2), is_done: row.number(3) != 0, tags: row.text(4) }
}

fn show(note: &Note) -> String {
    let mark = if note.is_done { 'x' } else { ' ' };
    let mut stars = String::new();
    for _ in 0..note.stars {
        stars.push('*');
    }
    format!("[{mark}] {} {} {stars} ({})", note.id, note.text, note.tags)
}

fn lines(notes: &[Note]) -> String {
    let mut out = format!("{} notes", notes.len());
    for note in notes {
        out.push_str("\n  ");
        out.push_str(&show(note));
    }
    out
}

fn number(word: &str) -> Result<i64, String> {
    word.parse::<i64>().map_err(|_| format!("`{word}` is not a number"))
}

impl Notes {
    fn open(name: &str) -> Result<Notes, String> {
        let database = Database::open(name)?;
        for text in SCHEMA {
            database.run(text, &[])?;
        }
        Ok(Notes { database, changes: 0 })
    }

    fn change(&mut self, text: &str, values: &[Value<'_>]) -> Result<i64, String> {
        let change = self.database.run(text, values)?;
        if change.rows == 0 {
            return Err(String::from("no such note"));
        }
        self.changes += change.rows;
        Ok(change.last)
    }

    fn add(&mut self, text: &str) -> Result<String, String> {
        if text.is_empty() {
            return Err(String::from("a note needs a text"));
        }
        let stars = text.matches('!').count() as i64;
        let values = [Value::Text(text), Value::Number(stars.min(MOST_STARS))];
        let id = self.change("INSERT INTO notes (text, stars, done) VALUES (?1, ?2, 0)", &values)?;
        Ok(format!("added {id}"))
    }

    fn tag(&mut self, rest: &str) -> Result<String, String> {
        let (id, name) = rest.split_once(' ').ok_or("usage: tag ID NAME")?;
        let id = number(id)?;
        self.change("INSERT INTO tags (note, name) SELECT id, ?2 FROM notes WHERE id = ?1",
                    &[Value::Number(id), Value::Text(name)])?;
        Ok(format!("tagged {id} as {name}"))
    }

    fn done(&mut self, word: &str) -> Result<String, String> {
        let id = number(word)?;
        self.change("UPDATE notes SET done = 1 WHERE id = ?1", &[Value::Number(id)])?;
        Ok(format!("finished {id}"))
    }

    fn star(&mut self, word: &str) -> Result<String, String> {
        let id = number(word)?;
        self.change("UPDATE notes SET stars = min(stars + 1, ?2) WHERE id = ?1",
                    &[Value::Number(id), Value::Number(MOST_STARS)])?;
        Ok(format!("starred {id}"))
    }

    fn remove(&mut self, word: &str) -> Result<String, String> {
        let id = number(word)?;
        self.change("DELETE FROM notes WHERE id = ?1", &[Value::Number(id)])?;
        self.database.run("DELETE FROM tags WHERE note = ?1", &[Value::Number(id)])?;
        Ok(format!("removed {id}"))
    }

    fn list(&self) -> Result<String, String> {
        let text = format!("{COLUMNS} ORDER BY stars DESC, id");
        Ok(lines(&self.database.query(&text, &[], read)?))
    }

    fn find(&self, word: &str) -> Result<String, String> {
        let text = format!("{COLUMNS} WHERE text LIKE ?1 ESCAPE '\\' ORDER BY id");
        let pattern = sqlite::pattern(word);
        Ok(lines(&self.database.query(&text, &[Value::Text(&pattern)], read)?))
    }

    fn tagged(&self, name: &str) -> Result<String, String> {
        let text = format!("{COLUMNS} WHERE id IN (SELECT note FROM tags WHERE name = ?1) ORDER BY id");
        Ok(lines(&self.database.query(&text, &[Value::Text(name)], read)?))
    }

    fn count(&self) -> Result<String, String> {
        let text = "SELECT count(*), coalesce(sum(done), 0), coalesce(sum(length(text)), 0) FROM notes";
        let rows = self.database.query(text, &[], |row| (row.number(0), row.number(1), row.number(2)))?;
        let (all, done, letters) = rows[0];
        Ok(format!("{all} notes, {done} done, {letters} letters, {} changes, {} bytes each", self.changes, sqlite::width()))
    }

    fn answer(&mut self, line: &str) -> Result<String, String> {
        let (command, rest) = line.split_once(' ').unwrap_or((line, ""));
        match command {
            "add" => self.add(rest),
            "tag" => self.tag(rest),
            "done" => self.done(rest),
            "star" => self.star(rest),
            "remove" => self.remove(rest),
            "list" => self.list(),
            "find" => self.find(rest),
            "tagged" => self.tagged(rest),
            "count" => self.count(),
            "sql" => self.database.run(rest, &[]).map(|_| String::from("done")),
            _ => Err(format!("unknown command `{command}`")),
        }
    }
}

fn main() {
    let name = std::env::args().nth(1).unwrap_or(String::from(":memory:"));
    let mut notes = Notes::open(&name).unwrap();
    let mut line = String::new();
    println!("notes are open");
    while std::io::stdin().read_line(&mut line).unwrap() > 0 {
        match notes.answer(line.trim()) {
            Ok(text) => println!("{text}"),
            Err(text) => println!("error: {text}"),
        }
        line.clear();
    }
}
