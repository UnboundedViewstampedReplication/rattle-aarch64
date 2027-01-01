pub fn run() -> u8 {
    let kept;
    {
        let local = 7;
        kept = &local;
    }
    *kept
}
