#[link(name = "rattle_exports", kind = "static")]
extern "C" {
    fn dep_add(a: u64, b: u64) -> u64;
    fn app_total(bytes: *const u8, length: usize) -> u64;
}

fn main() {
    println!("add {}", unsafe { dep_add(19, 23) });
    let from_thread = std::thread::spawn(|| unsafe { app_total(b"abc".as_ptr(), 3) });
    println!("{}", from_thread.join().unwrap());
    // A panic of the host's still unwinds past the library.
    std::panic::set_hook(Box::new(|_| {}));
    println!("caught {}", std::panic::catch_unwind(|| panic!()).is_err());
}
