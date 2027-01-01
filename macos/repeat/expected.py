# SPDX-License-Identifier: Apache-2.0
"""What guest.rs has to print for a seed, worked out without threads or sockets."""
from functools import reduce
import random

M64 = (1 << 64) - 1
SIGNALS = {"Hangup": "SIGHUP", "Interrupt": "SIGINT", "Quit": "SIGQUIT", "User1": "SIGUSR1", "User2": "SIGUSR2",
           "WindowChange": "SIGWINCH"}


class Random:
    """SplitMix64, as in guest.rs."""

    def __init__(self, seed, part):
        self.state = seed ^ part * 0xd6e8feb86659fd93 & M64

    def next(self):
        self.state = value = self.state + 0x9e3779b97f4a7c15 & M64
        value = (value ^ value >> 30) * 0xbf58476d1ce4e5b9 & M64
        value = (value ^ value >> 27) * 0x94d049bb133111eb & M64
        return value ^ value >> 31

    def within(self, low, high):
        return low + self.next() % (high - low + 1)

    def bytes(self, length):
        return bytes([self.next() & 255 for _ in range(length)])


def mix(total, value):
    return (total ^ value) * 0x100000001b3 & M64


def chain(values, start=0):
    return reduce(mix, values, start)


def digest(data):
    return chain(data, 0xcbf29ce484222325)


def total(count):
    """The sum over the numbers below `count`, in any order."""
    return sum(mix(0, n) for n in range(count)) & M64


def guest(seed):
    lines = []

    def part(number, *ranges):
        chosen = Random(seed, number)
        return [chosen.within(*it) for it in ranges], chosen

    (producers, _, _, items), _ = part(1, (1, 4), (1, 4), (1, 8), (100, 1000))
    lines.append(f"queue {producers * items} {total(producers * items):016x}")

    (threads, rounds), _ = part(2, (2, 6), (20, 200))
    lines.append(f"ring {threads * rounds} {chain(n % threads + 1 for n in range(threads * rounds)):016x}")

    (threads, rounds), _ = part(3, (2, 6), (10, 60))
    added = rounds * threads * (threads + 1) // 2
    lines.append(f"readers {added} {3 * added} {rounds}")

    (senders, _, messages), _ = part(4, (1, 5), (0, 8), (50, 400))
    lines += [f"channel {own} {messages} {chain(range(1, messages + 1)):016x}" for own in range(senders)]

    (rounds,), _ = part(5, (50, 500))
    lines.append(f"parking {2 * rounds}")

    (waves, threads), _ = part(6, (5, 20), (2, 12))
    results = chain(wave + 1 for wave in range(waves) for own in range(threads) for _ in range(own + 1))
    lines.append(f"waves {sum(range(waves * threads))} {results:016x}")

    (_, tasks, steps), _ = part(7, (1, 4), (2, 20), (1, 30))
    steps = chain(step * step + 1 for step in range(steps))
    lines.append(f"futures {reduce(lambda value, _: mix(value, steps), range(tasks), 1):016x}")

    (clients,), _ = part(100, (1, 6))
    for own in range(clients):
        (messages,), chosen = part(101 + own, (1, 12))
        answers = chain(digest(chosen.bytes(chosen.within(1, 8_000))[::-1]) for _ in range(messages))
        lines.append(f"tcp {own} {answers:016x}")

    (clients, rounds), _ = part(200, (1, 4), (5, 50))
    for own in range(clients):
        _, chosen = part(201 + own)
        answers = chain(digest(chosen.bytes(chosen.within(1, 1400))[::-1]) for _ in range(rounds))
        lines.append(f"udp {own} {answers:016x}")

    lengths, chosen = part(8, (1, 100_000), (1, 100_000))
    left, right = map(chosen.bytes, lengths)
    lines.append(f"unix {digest(right):016x} {digest(left):016x}")

    (writers, records), _ = part(9, (1, 5), (100, 2000))
    lines.append(f"pipe {8 * writers * records} {total(writers * records):016x}")
    return "".join(f"{line}\n" for line in [*lines, f"done {seed}"])


def signals(seed):
    """The signals to send to signals.rt, one after the answer to another, before the last SIGTERM."""
    chosen = random.Random(seed)
    return chosen.choices(sorted(SIGNALS), k=chosen.randint(10, 40))
