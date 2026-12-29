// SPDX-License-Identifier: Apache-2.0
//! Answers one request for each line of its input, from a small store of users and pages, and ends
//! with a summary. No clock and no order of a hash table shows in what it prints.

use routes::{Found, Method, Request, Router, Status};
use std::collections::BTreeMap;
use std::fmt::Write;

const USERS: usize = 0;
const USER: usize = 1;
const ADD_USER: usize = 2;
const CHANGE_USER: usize = 3;
const REMOVE_USER: usize = 4;
const PAGE: usize = 5;
const HEALTH: usize = 6;
const SEARCH: usize = 7;

const PAGE_SIZE: usize = 3;

#[derive(Clone)]
struct User {
    id: u32,
    name: String,
    role: String,
    visits: u32,
}

struct Reply {
    status: Status,
    body: String,
}

struct Entry {
    line: usize,
    code: u16,
    bytes: usize,
}

struct App {
    router: Router,
    users: BTreeMap<u32, User>,
    pages: BTreeMap<String, String>,
    log: Vec<Entry>,
}

fn quoted(text: &str) -> String {
    let mut out = String::from("\"");
    for c in text.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            c if (c as u32) < 32 => write!(out, "\\u{:04x}", c as u32).unwrap(),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

fn show(user: &User) -> String {
    format!(
        "{{\"id\":{},\"name\":{},\"role\":{},\"visits\":{}}}",
        user.id, quoted(&user.name), quoted(&user.role), user.visits
    )
}

fn list(users: &[&User]) -> String {
    let mut out = String::from("[");
    for (at, user) in users.iter().enumerate() {
        if at > 0 {
            out.push(',');
        }
        out.push_str(&show(user));
    }
    out.push(']');
    out
}

fn ok(body: String) -> Reply {
    Reply { status: routes::OK, body }
}

fn refuse(status: Status) -> Reply {
    Reply { status, body: format!("{{\"error\":{}}}", quoted(status.reason())) }
}

impl App {
    fn new() -> App {
        let mut router = Router::new();
        router.add(Method::Get, "/users", USERS);
        router.add(Method::Get, "/users/:id", USER);
        router.add(Method::Post, "/users", ADD_USER);
        router.add(Method::Put, "/users/:id", CHANGE_USER);
        router.add(Method::Delete, "/users/:id", REMOVE_USER);
        router.add(Method::Get, "/pages/*", PAGE);
        router.add(Method::Get, "/health", HEALTH);
        router.add(Method::Get, "/search/:word", SEARCH);
        let mut app = App { router, users: BTreeMap::new(), pages: BTreeMap::new(), log: Vec::new() };
        for (name, role) in [("ann", "admin"), ("bob", "guest"), ("cid", "guest"), ("dee", "editor")] {
            app.insert(name, role);
        }
        app.pages.insert(String::from("home"), String::from("Welcome"));
        app.pages.insert(String::from("docs/start"), String::from("Read this first"));
        app
    }

    fn insert(&mut self, name: &str, role: &str) -> u32 {
        let id = self.users.last_key_value().map_or(0, |(id, _)| *id) + 1;
        let user = User { id, name: String::from(name), role: String::from(role), visits: 0 };
        self.users.insert(id, user);
        id
    }

    fn users(&self, request: &Request) -> Reply {
        let role = request.query.get("role");
        let page = request.query.get("page").and_then(|it| it.parse::<usize>().ok()).unwrap_or(0);
        let mut chosen = Vec::new();
        for user in self.users.values() {
            if role.is_none_or(|it| *it == user.role) {
                chosen.push(user);
            }
        }
        let start = (page * PAGE_SIZE).min(chosen.len());
        let end = (start + PAGE_SIZE).min(chosen.len());
        ok(format!("{{\"total\":{},\"users\":{}}}", chosen.len(), list(&chosen[start..end])))
    }

    fn user(&mut self, id: Option<u32>) -> Reply {
        match id.and_then(|id| self.users.get_mut(&id)) {
            Some(user) => {
                user.visits += 1;
                ok(show(user))
            }
            None => refuse(routes::NOT_FOUND),
        }
    }

    fn add_user(&mut self, request: &Request) -> Reply {
        let Some(name) = request.body.get("name") else {
            return refuse(routes::BAD_REQUEST);
        };
        let role = request.body.get("role").map_or("guest", |it| it.as_str());
        let id = self.insert(name, role);
        Reply { status: routes::CREATED, body: show(&self.users[&id]) }
    }

    fn change_user(&mut self, id: Option<u32>, request: &Request) -> Reply {
        let Some(user) = id.and_then(|id| self.users.get_mut(&id)) else {
            return refuse(routes::NOT_FOUND);
        };
        if let Some(name) = request.body.get("name") {
            user.name = name.clone();
        }
        if let Some(role) = request.body.get("role") {
            user.role = role.clone();
        }
        ok(show(user))
    }

    fn remove_user(&mut self, id: Option<u32>) -> Reply {
        match id.and_then(|id| self.users.remove(&id)) {
            Some(user) => ok(show(&user)),
            None => refuse(routes::NOT_FOUND),
        }
    }

    fn page(&self, name: &str) -> Reply {
        match self.pages.get(name) {
            Some(text) => ok(format!("{{\"page\":{},\"text\":{}}}", quoted(name), quoted(text))),
            None => refuse(routes::NOT_FOUND),
        }
    }

    fn search(&self, word: &str) -> Reply {
        let mut hits = Vec::new();
        for user in self.users.values() {
            if user.name.contains(word) || user.role.contains(word) {
                hits.push(user);
            }
        }
        hits.sort_by(|a, b| a.name.cmp(&b.name));
        ok(list(&hits))
    }

    fn health(&self) -> Reply {
        let busiest = self.users.values().cloned().collect::<Vec<_>>();
        let name = routes::largest(&busiest, |it| it.visits).map_or("nobody", |it| it.name.as_str());
        ok(format!("{{\"routes\":{},\"busiest\":{}}}", self.router.len(), quoted(name)))
    }

    fn answer(&mut self, line: &str) -> Reply {
        let request = match routes::request(line) {
            Ok(request) => request,
            Err(status) => return refuse(status),
        };
        let Found { handler, named } = match self.router.find(&request) {
            Ok(found) => found,
            Err(status) => return refuse(status),
        };
        let id = named.get("id").and_then(|it| it.parse::<u32>().ok());
        match handler {
            USERS => self.users(&request),
            USER => self.user(id),
            ADD_USER => self.add_user(&request),
            CHANGE_USER => self.change_user(id, &request),
            REMOVE_USER => self.remove_user(id),
            PAGE => self.page(&named["rest"]),
            SEARCH => self.search(&named["word"]),
            _ => self.health(),
        }
    }

    fn summary(&self) {
        let mut codes: BTreeMap<u16, (usize, usize)> = BTreeMap::new();
        for entry in &self.log {
            let sum = codes.entry(entry.code).or_insert((0, 0));
            sum.0 += 1;
            sum.1 += entry.bytes;
        }
        for (code, (count, bytes)) in &codes {
            println!("{code}: {count} replies, {bytes} bytes");
        }
        if let Some(entry) = routes::largest(&self.log, |it| it.bytes) {
            println!("largest: line {} with {} bytes", entry.line, entry.bytes);
        }
    }
}

fn main() {
    let mut app = App::new();
    let mut line = String::new();
    let mut count = 0;
    println!("{} is ready", routes::SERVER);
    while std::io::stdin().read_line(&mut line).unwrap() > 0 {
        count += 1;
        let reply = app.answer(line.trim());
        let (code, weight) = (reply.status.code, reply.status.weight);
        println!("{count} {code} {} {:08x} {}", weight as usize * Status::size(), routes::tag(&reply.body), reply.body);
        app.log.push(Entry { line: count, code, bytes: reply.body.len() });
        line.clear();
    }
    app.summary();
}
