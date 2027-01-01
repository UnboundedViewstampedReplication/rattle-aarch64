// SPDX-License-Identifier: Apache-2.0
//! `guest SEED` runs threads, locks, channels, futures and loopback sockets, whose numbers all come from the seed.
//! What it prints doesn't depend on how the threads were scheduled. expected.py works the same lines out alone.

use std::cell::RefCell;
use std::collections::VecDeque;
use std::future::Future;
use std::io::{self, Read, Write};
use std::net::{Shutdown, TcpListener, TcpStream, UdpSocket};
use std::os::unix::net::UnixStream;
use std::pin::Pin;
use std::sync::atomic::{AtomicU64, AtomicUsize, Ordering::SeqCst};
use std::sync::mpsc;
use std::sync::{Arc, Barrier, Condvar, Mutex, RwLock};
use std::task::{Context, Poll, Wake, Waker};
use std::thread;

/// SplitMix64.
struct Random(u64);

impl Random {
    /// The numbers of one part, or of one thread in it.
    fn of(seed: u64, part: u64) -> Random {
        Random(seed ^ part.wrapping_mul(0xd6e8_feb8_6659_fd93))
    }

    fn next(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9e37_79b9_7f4a_7c15);
        let mut value = self.0;
        value = (value ^ (value >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
        value = (value ^ (value >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
        value ^ (value >> 31)
    }

    /// From `low` up to and with `high`.
    fn within(&mut self, low: usize, high: usize) -> usize {
        low + (self.next() % (high - low + 1) as u64) as usize
    }

    fn bytes(&mut self, length: usize) -> Vec<u8> {
        (0..length).map(|_| self.next() as u8).collect()
    }
}

/// A step of FNV-1a over whole numbers. The order counts.
fn mix(total: u64, value: u64) -> u64 {
    (total ^ value).wrapping_mul(0x100_0000_01b3)
}

fn digest(bytes: &[u8]) -> u64 {
    bytes.iter().fold(0xcbf2_9ce4_8422_2325, |total, &byte| mix(total, byte as u64))
}

struct Shelf {
    items: VecDeque<u64>,
    producers: usize,
}

/// Producers and consumers share a queue with little room, under one lock and two condition variables.
fn queue(mut random: Random) {
    let (producers, consumers) = (random.within(1, 4), random.within(1, 4));
    let (room, items) = (random.within(1, 8), random.within(100, 1000));
    let shelf = Mutex::new(Shelf { items: VecDeque::new(), producers });
    let (filled, emptied) = (Condvar::new(), Condvar::new());
    let (count, sum) = (AtomicUsize::new(0), AtomicU64::new(0));
    thread::scope(|scope| {
        for producer in 0..producers {
            let (shelf, filled, emptied) = (&shelf, &filled, &emptied);
            scope.spawn(move || {
                for item in producer * items..(producer + 1) * items {
                    let free = |it: &mut Shelf| it.items.len() >= room;
                    let mut it = emptied.wait_while(shelf.lock().unwrap(), free).unwrap();
                    it.items.push_back(item as u64);
                    drop(it);
                    filled.notify_one();
                }
                shelf.lock().unwrap().producers -= 1;
                filled.notify_all();
            });
        }
        for _ in 0..consumers {
            scope.spawn(|| loop {
                let none = |it: &mut Shelf| it.items.is_empty() && it.producers > 0;
                let mut it = filled.wait_while(shelf.lock().unwrap(), none).unwrap();
                let Some(item) = it.items.pop_front() else { break };
                drop(it);
                emptied.notify_one();
                count.fetch_add(1, SeqCst);
                sum.fetch_add(mix(0, item), SeqCst);
            });
        }
    });
    println!("queue {} {:016x}", count.load(SeqCst), sum.load(SeqCst));
}

/// The threads take turns in a fixed order.
fn ring(mut random: Random) {
    let (threads, rounds) = (random.within(2, 6), random.within(20, 200));
    let (state, changed) = (Mutex::new((0usize, 0u64)), Condvar::new());
    thread::scope(|scope| {
        for own in 0..threads {
            let (state, changed) = (&state, &changed);
            scope.spawn(move || {
                for _ in 0..rounds {
                    let mut it = changed.wait_while(state.lock().unwrap(), |it| it.0 % threads != own).unwrap();
                    it.1 = mix(it.1, own as u64 + 1);
                    it.0 += 1;
                    drop(it);
                    changed.notify_all();
                }
            });
        }
    });
    let (turns, token) = state.into_inner().unwrap();
    println!("ring {turns} {token:016x}");
}

/// A reader never sees half of a write, and a barrier lets nobody through early.
fn readers(mut random: Random) {
    let (threads, rounds) = (random.within(2, 6), random.within(10, 60));
    let (pair, barrier) = (RwLock::new((0u64, 0u64)), Barrier::new(threads));
    let (arrived, leaders) = (AtomicUsize::new(0), AtomicUsize::new(0));
    thread::scope(|scope| {
        for own in 0..threads {
            let (pair, barrier, arrived, leaders) = (&pair, &barrier, &arrived, &leaders);
            scope.spawn(move || {
                for round in 1..=rounds {
                    let mut it = pair.write().unwrap();
                    it.0 += own as u64 + 1;
                    it.1 += 3 * (own as u64 + 1);
                    drop(it);
                    for _ in 0..4 {
                        let it = pair.read().unwrap();
                        assert!(it.0 * 3 == it.1, "a reader saw half of a write");
                    }
                    arrived.fetch_add(1, SeqCst);
                    if barrier.wait().is_leader() {
                        leaders.fetch_add(1, SeqCst);
                    }
                    assert!(arrived.load(SeqCst) >= threads * round, "the barrier opened early");
                }
            });
        }
    });
    let (one, three) = pair.into_inner().unwrap();
    println!("readers {one} {three} {}", leaders.load(SeqCst));
}

/// Each sender's messages arrive in order, through a channel that holds few of them or none.
fn channels(mut random: Random) {
    let (senders, room, messages) = (random.within(1, 5), random.within(0, 8), random.within(50, 400));
    let (sender, receiver) = mpsc::sync_channel(room);
    let mut threads = Vec::new();
    for own in 0..senders {
        let sender = sender.clone();
        threads.push(thread::spawn(move || {
            for number in 0..messages {
                sender.send((own, number)).unwrap();
            }
        }));
    }
    drop(sender);
    let mut chains = vec![(0usize, 0u64); senders];
    for (own, number) in receiver {
        let chain: &mut (usize, u64) = &mut chains[own];
        chain.0 += 1;
        chain.1 = mix(chain.1, number as u64 + 1);
    }
    for thread in threads {
        thread.join().unwrap();
    }
    for (own, (count, chain)) in chains.iter().enumerate() {
        println!("channel {own} {count} {chain:016x}");
    }
}

/// Two threads wake each other by turns. A lost wake leaves both asleep.
fn parking(mut random: Random) {
    let rounds = random.within(50, 500);
    let turn = Arc::new(AtomicUsize::new(0));
    let (main, theirs) = (thread::current(), Arc::clone(&turn));
    let other = thread::spawn(move || {
        for round in 0..rounds {
            while theirs.load(SeqCst) != 2 * round + 1 {
                thread::park();
            }
            theirs.store(2 * round + 2, SeqCst);
            main.unpark();
        }
    });
    for round in 0..rounds {
        turn.store(2 * round + 1, SeqCst);
        other.thread().unpark();
        while turn.load(SeqCst) != 2 * round + 2 {
            thread::park();
        }
    }
    other.join().unwrap();
    println!("parking {}", turn.load(SeqCst));
}

static ENDED: AtomicU64 = AtomicU64::new(0);

/// Adds what its thread counted once the thread ends.
struct Tally(RefCell<u64>);

impl Drop for Tally {
    fn drop(&mut self) {
        ENDED.fetch_add(*self.0.borrow(), SeqCst);
    }
}

thread_local! {
    static TALLY: Tally = Tally(RefCell::new(0));
}

/// Many short threads, whose results come through `join` and whose locals are dropped before it returns.
fn waves(mut random: Random) {
    let (waves, threads) = (random.within(5, 20), random.within(2, 12));
    let mut chain = 0;
    for wave in 0..waves {
        let started: Vec<_> = (0..threads)
            .map(|own| {
                thread::spawn(move || {
                    TALLY.with(|it| *it.0.borrow_mut() += (wave * threads + own) as u64);
                    vec![wave as u64; own + 1]
                })
            })
            .collect();
        for thread in started {
            chain = thread.join().unwrap().iter().fold(chain, |chain, &value| mix(chain, value + 1));
        }
    }
    println!("waves {} {chain:016x}", ENDED.load(SeqCst));
}

type Task = Pin<Box<dyn Future<Output = ()> + Send>>;

/// The jobs that can go on, and how many haven't ended.
struct Ready {
    state: Mutex<(VecDeque<Arc<Job>>, usize)>,
    changed: Condvar,
}

struct Job {
    task: Mutex<Option<Task>>,
    ready: Arc<Ready>,
}

impl Wake for Job {
    fn wake(self: Arc<Self>) {
        let ready = Arc::clone(&self.ready);
        ready.state.lock().unwrap().0.push_back(self);
        ready.changed.notify_one();
    }
}

fn work(ready: &Ready) {
    loop {
        let waiting = ready.state.lock().unwrap();
        let mut state = ready.changed.wait_while(waiting, |it| it.0.is_empty() && it.1 > 0).unwrap();
        let Some(job) = state.0.pop_front() else { return };
        drop(state);

        let waker = Waker::from(Arc::clone(&job));
        let mut slot = job.task.lock().unwrap();
        let has_ended = match slot.as_mut() {
            Some(task) => task.as_mut().poll(&mut Context::from_waker(&waker)).is_ready(),
            None => false,
        };
        if has_ended {
            *slot = None;
            ready.state.lock().unwrap().1 -= 1;
            ready.changed.notify_all();
        }
    }
}

/// A value that one side gives and the other awaits.
struct Promise(Mutex<(Option<u64>, Option<Waker>)>);

impl Promise {
    fn give(&self, value: u64) {
        let mut state = self.0.lock().unwrap();
        state.0 = Some(value);
        let waker = state.1.take();
        drop(state);
        if let Some(waker) = waker {
            waker.wake();
        }
    }
}

struct Awaited(Arc<Promise>);

impl Future for Awaited {
    type Output = u64;

    fn poll(self: Pin<&mut Self>, context: &mut Context<'_>) -> Poll<u64> {
        let mut state = self.0.0.lock().unwrap();
        match state.0.take() {
            Some(value) => Poll::Ready(value),
            None => {
                state.1 = Some(context.waker().clone());
                Poll::Pending
            }
        }
    }
}

fn promise() -> Arc<Promise> {
    Arc::new(Promise(Mutex::new((None, None))))
}

/// Asks the helper thread for each step, and passes the result on to the next task.
async fn relay(before: Arc<Promise>, after: Arc<Promise>, steps: usize, helper: mpsc::Sender<(u64, Arc<Promise>)>) {
    let mut chain = 0;
    for step in 0..steps {
        let answer = promise();
        helper.send((step as u64, Arc::clone(&answer))).unwrap();
        chain = mix(chain, Awaited(answer).await);
    }
    after.give(mix(Awaited(before).await, chain));
}

/// Tasks on several threads. Another thread wakes them, sometimes before they sleep.
fn futures(mut random: Random) {
    let (workers, tasks, steps) = (random.within(1, 4), random.within(2, 20), random.within(1, 30));
    let ready = Arc::new(Ready { state: Mutex::new((VecDeque::new(), tasks)), changed: Condvar::new() });
    let (helper, asked) = mpsc::channel::<(u64, Arc<Promise>)>();
    let answering = thread::spawn(move || {
        for (value, answer) in asked {
            if value % 3 == 0 {
                thread::yield_now();
            }
            answer.give(value * value + 1);
        }
    });
    let first = promise();
    let mut last = Arc::clone(&first);
    for _ in 0..tasks {
        let next = promise();
        let task: Task = Box::pin(relay(last, Arc::clone(&next), steps, helper.clone()));
        Arc::new(Job { task: Mutex::new(Some(task)), ready: Arc::clone(&ready) }).wake();
        last = next;
    }
    drop(helper);
    thread::scope(|scope| {
        for _ in 0..workers {
            scope.spawn(|| work(&ready));
        }
        first.give(1);
    });
    answering.join().unwrap();
    let result = last.0.lock().unwrap().0.take();
    println!("futures {:016x}", result.unwrap());
}

/// Sends each message with its length, and digests the answers.
fn client(address: std::net::SocketAddr, mut random: Random) -> io::Result<u64> {
    let mut stream = TcpStream::connect(address)?;
    stream.set_nodelay(true)?;
    let mut total = 0;
    for _ in 0..random.within(1, 12) {
        let length = random.within(1, 8_000);
        let message = random.bytes(length);
        stream.write_all(&(length as u32).to_le_bytes())?;
        stream.write_all(&message)?;
        let mut answer = vec![0; length];
        stream.read_exact(&mut answer)?;
        total = mix(total, digest(&answer));
    }
    stream.shutdown(Shutdown::Write)?;
    assert!(stream.read(&mut [0; 1])? == 0, "the server said more");
    Ok(total)
}

/// Turns each message around until the client is done.
fn serve(mut stream: TcpStream) -> io::Result<()> {
    let mut size = [0; 4];
    while stream.read(&mut size[..1])? == 1 {
        stream.read_exact(&mut size[1..])?;
        let mut message = vec![0; u32::from_le_bytes(size) as usize];
        stream.read_exact(&mut message)?;
        message.reverse();
        stream.write_all(&message)?;
    }
    Ok(())
}

fn tcp(seed: u64) -> io::Result<()> {
    let clients = Random::of(seed, 100).within(1, 6);
    let listener = TcpListener::bind("127.0.0.1:0")?;
    let address = listener.local_addr()?;
    let totals: Vec<io::Result<u64>> = thread::scope(|scope| {
        scope.spawn(|| {
            for _ in 0..clients {
                let (stream, _) = listener.accept().unwrap();
                scope.spawn(move || serve(stream).unwrap());
            }
        });
        let threads: Vec<_> = (0..clients)
            .map(|own| scope.spawn(move || client(address, Random::of(seed, 101 + own as u64))))
            .collect();
        threads.into_iter().map(|thread| thread.join().unwrap()).collect()
    });
    for (own, total) in totals.into_iter().enumerate() {
        println!("tcp {own} {:016x}", total?);
    }
    Ok(())
}

/// Each client has one datagram on its way at a time, so none is dropped for want of room.
fn udp(seed: u64) -> io::Result<()> {
    let mut random = Random::of(seed, 200);
    let (clients, rounds) = (random.within(1, 4), random.within(5, 50));
    let server = UdpSocket::bind("127.0.0.1:0")?;
    let address = server.local_addr()?;
    let totals: Vec<io::Result<u64>> = thread::scope(|scope| {
        scope.spawn(|| {
            let mut buffer = [0; 2000];
            for _ in 0..clients * rounds {
                let (length, from) = server.recv_from(&mut buffer).unwrap();
                buffer[..length].reverse();
                server.send_to(&buffer[..length], from).unwrap();
            }
        });
        let threads: Vec<_> = (0..clients)
            .map(|own| {
                scope.spawn(move || -> io::Result<u64> {
                    let mut random = Random::of(seed, 201 + own as u64);
                    let socket = UdpSocket::bind("127.0.0.1:0")?;
                    socket.connect(address)?;
                    let (mut total, mut buffer) = (0, [0; 2000]);
                    for _ in 0..rounds {
                        let length = random.within(1, 1400);
                        socket.send(&random.bytes(length))?;
                        let length = socket.recv(&mut buffer)?;
                        total = mix(total, digest(&buffer[..length]));
                    }
                    Ok(total)
                })
            })
            .collect();
        threads.into_iter().map(|thread| thread.join().unwrap()).collect()
    });
    for (own, total) in totals.into_iter().enumerate() {
        println!("udp {own} {:016x}", total?);
    }
    Ok(())
}

fn send_and_receive(stream: &UnixStream, bytes: &[u8]) -> io::Result<u64> {
    thread::scope(|scope| {
        // An error has to end the program here, since the other end would wait for the rest.
        scope.spawn(move || {
            (&*stream).write_all(bytes).expect("a write to a Unix stream");
            stream.shutdown(Shutdown::Write).expect("the end of a Unix stream");
        });
        let mut found = Vec::new();
        (&*stream).read_to_end(&mut found)?;
        Ok(digest(&found))
    })
}

/// Both ends send more than a socket holds, at the same time.
fn unix(mut random: Random) -> io::Result<()> {
    let (one, other) = UnixStream::pair()?;
    let (left, right) = (random.within(1, 100_000), random.within(1, 100_000));
    let (left, right) = (random.bytes(left), random.bytes(right));
    let (first, second) = thread::scope(|scope| {
        let first = scope.spawn(|| send_and_receive(&one, &left));
        let second = send_and_receive(&other, &right);
        (first.join().unwrap(), second)
    });
    println!("unix {:016x} {:016x}", first?, second?);
    Ok(())
}

/// Writers share a pipe. None of their short records is torn or lost.
fn pipe(mut random: Random) -> io::Result<()> {
    let (writers, records) = (random.within(1, 5), random.within(100, 2000));
    let (mut reader, writer) = io::pipe()?;
    let mut found = Vec::new();
    thread::scope(|scope| -> io::Result<()> {
        for own in 0..writers {
            let mut writer = writer.try_clone()?;
            scope.spawn(move || {
                for record in 0..records {
                    writer.write_all(&((own * records + record) as u64).to_le_bytes()).unwrap();
                }
            });
        }
        drop(writer);
        reader.read_to_end(&mut found)?;
        Ok(())
    })?;
    let mut sum = 0u64;
    for record in found.chunks(8) {
        let mut bytes = [0; 8];
        bytes[..record.len()].copy_from_slice(record);
        sum = sum.wrapping_add(mix(0, u64::from_le_bytes(bytes)));
    }
    println!("pipe {} {sum:016x}", found.len());
    Ok(())
}

fn main() -> io::Result<()> {
    let seed = std::env::args().nth(1).unwrap().parse::<u64>().unwrap();
    queue(Random::of(seed, 1));
    ring(Random::of(seed, 2));
    readers(Random::of(seed, 3));
    channels(Random::of(seed, 4));
    parking(Random::of(seed, 5));
    waves(Random::of(seed, 6));
    futures(Random::of(seed, 7));
    tcp(seed)?;
    udp(seed)?;
    unix(Random::of(seed, 8))?;
    pipe(Random::of(seed, 9))?;
    println!("done {seed}");
    Ok(())
}
