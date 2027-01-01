// SPDX-License-Identifier: Apache-2.0
//! The dependency of the router: patterns of paths, and what a request says.

use std::collections::BTreeMap;

/// How many parts a path may have.
pub const MOST_PARTS: usize = 6;
pub static SERVER: &str = "router/1";

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Method {
    Get,
    Post,
    Put,
    Delete,
}

impl Method {
    pub fn parse(word: &str) -> Option<Method> {
        match word {
            "GET" => Some(Method::Get),
            "POST" => Some(Method::Post),
            "PUT" => Some(Method::Put),
            "DELETE" => Some(Method::Delete),
            _ => None,
        }
    }

    pub fn has_body(self) -> bool {
        matches!(self, Method::Post | Method::Put)
    }
}

/// What a client gets, with the size that its log line shows.
#[derive(Clone, Copy)]
pub struct Status {
    pub code: u16,
    pub weight: u16,
}

pub const OK: Status = Status { code: 200, weight: 1 };
pub const CREATED: Status = Status { code: 201, weight: 2 };
pub const BAD_REQUEST: Status = Status { code: 400, weight: 3 };
pub const NOT_FOUND: Status = Status { code: 404, weight: 4 };
pub const NOT_ALLOWED: Status = Status { code: 405, weight: 5 };
pub const TOO_LONG: Status = Status { code: 414, weight: 6 };

impl Status {
    pub fn reason(self) -> &'static str {
        match self.code {
            200 => "OK",
            201 => "Created",
            400 => "Bad Request",
            404 => "Not Found",
            405 => "Method Not Allowed",
            414 => "URI Too Long",
            _ => "Unknown",
        }
    }

    pub fn size() -> usize {
        std::mem::size_of::<Status>()
    }
}

enum Part {
    Fixed(String),
    Named(String),
    Rest,
}

pub struct Route {
    method: Method,
    parts: Vec<Part>,
    pub handler: usize,
}

pub struct Request {
    pub method: Method,
    pub path: Vec<String>,
    pub query: BTreeMap<String, String>,
    pub body: BTreeMap<String, String>,
}

pub struct Found {
    pub handler: usize,
    pub named: BTreeMap<String, String>,
}

pub struct Router {
    routes: Vec<Route>,
}

impl Router {
    pub fn new() -> Router {
        Router { routes: Vec::new() }
    }

    /// A pattern has fixed parts, `:name` for any one part and `*` for all that are left.
    pub fn add(&mut self, method: Method, pattern: &str, handler: usize) {
        let mut parts = Vec::new();
        for part in split(pattern) {
            if part == "*" {
                parts.push(Part::Rest);
            } else if let Some(name) = part.strip_prefix(':') {
                parts.push(Part::Named(String::from(name)));
            } else {
                parts.push(Part::Fixed(String::from(part)));
            }
        }
        self.routes.push(Route { method, parts, handler });
    }

    /// The first route that fits. A path that only another method has is not allowed.
    pub fn find(&self, request: &Request) -> Result<Found, Status> {
        let mut is_known = false;
        for route in &self.routes {
            if let Some(named) = fit(&route.parts, &request.path) {
                if route.method == request.method {
                    return Ok(Found { handler: route.handler, named });
                }
                is_known = true;
            }
        }
        Err(if is_known { NOT_ALLOWED } else { NOT_FOUND })
    }

    pub fn len(&self) -> usize {
        self.routes.len()
    }
}

fn split(path: &str) -> Vec<&str> {
    let mut parts = Vec::new();
    for part in path.split('/') {
        if !part.is_empty() {
            parts.push(part);
        }
    }
    parts
}

fn fit(parts: &[Part], path: &[String]) -> Option<BTreeMap<String, String>> {
    let mut named = BTreeMap::new();
    let mut at = 0;
    for part in parts {
        match part {
            Part::Rest => {
                named.insert(String::from("rest"), path[at..].join("/"));
                return Some(named);
            }
            Part::Fixed(text) => {
                if path.get(at)? != text {
                    return None;
                }
            }
            Part::Named(name) => {
                named.insert(name.clone(), path.get(at)?.clone());
            }
        }
        at += 1;
    }
    if at == path.len() { Some(named) } else { None }
}

fn digit(byte: u8) -> Option<u8> {
    match byte {
        b'0'..=b'9' => Some(byte - b'0'),
        b'a'..=b'f' => Some(byte - b'a' + 10),
        b'A'..=b'F' => Some(byte - b'A' + 10),
        _ => None,
    }
}

/// Undoes `%41` and `+`. Anything malformed stays as it is.
pub fn decode(text: &str) -> String {
    let bytes = text.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut at = 0;
    while at < bytes.len() {
        let mut byte = if bytes[at] == b'+' { b' ' } else { bytes[at] };
        if byte == b'%' && at + 2 < bytes.len() {
            if let (Some(high), Some(low)) = (digit(bytes[at + 1]), digit(bytes[at + 2])) {
                byte = high * 16 + low;
                at += 2;
            }
        }
        out.push(byte);
        at += 1;
    }
    String::from_utf8(out).unwrap_or_default()
}

/// Reads `a=1&b=2`.
pub fn pairs(text: &str) -> BTreeMap<String, String> {
    let mut found = BTreeMap::new();
    for pair in text.split('&') {
        if let Some((name, value)) = pair.split_once('=') {
            found.insert(decode(name), decode(value));
        }
    }
    found
}

/// Reads a line such as `POST /users?quiet=1 name=ann`.
pub fn request(line: &str) -> Result<Request, Status> {
    let mut words = line.split_whitespace();
    let method = words.next().and_then(Method::parse).ok_or(BAD_REQUEST)?;
    let target = words.next().ok_or(BAD_REQUEST)?;
    let (path, query) = target.split_once('?').unwrap_or((target, ""));
    if !path.starts_with('/') {
        return Err(BAD_REQUEST);
    }
    let mut parts = Vec::new();
    for part in split(path) {
        parts.push(decode(part));
    }
    if parts.len() > MOST_PARTS {
        return Err(TOO_LONG);
    }
    let body = words.next().unwrap_or("");
    if method.has_body() && body.is_empty() {
        return Err(BAD_REQUEST);
    }
    Ok(Request { method, path: parts, query: pairs(query), body: pairs(body) })
}

/// The entry with the largest key. It is generic, so each caller has a copy of its own.
pub fn largest<T, K: PartialOrd, F: Fn(&T) -> K>(items: &[T], key: F) -> Option<&T> {
    let mut best: Option<&T> = None;
    for item in items {
        let is_better = match best {
            Some(old) => key(item) > key(old),
            None => true,
        };
        if is_better {
            best = Some(item);
        }
    }
    best
}

/// A short tag of a body, so that a client can tell whether it has changed.
pub fn tag(body: &str) -> u32 {
    let mut sum = 0x811c_9dc5u32;
    for &byte in body.as_bytes() {
        sum = (sum ^ byte as u32).wrapping_mul(0x0100_0193);
    }
    sum
}
