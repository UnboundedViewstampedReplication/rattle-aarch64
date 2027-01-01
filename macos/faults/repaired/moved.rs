struct Token(u8);

fn spend(token: Token) -> u8 {
    let Token(n) = token;
    n
}

pub fn run() -> u8 {
    let token = Token(7);
    let first = spend(token);
    let second = first;
    second
}
