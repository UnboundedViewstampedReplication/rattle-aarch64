#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the same TCP, UDP, multicast and Unix-domain cases on macOS or Linux.

`compiler` is on macOS an installed Mac kit, and on ARM64 Linux a compiler with its `build` step,
which compiles the library from --sources with each case. Every line that a case prints is compared, so the option values of a
run are all in its output. A line that differs between the two systems has one value for each.
The programs use 127.0.0.1, a multicast group joined on it, and a new folder for their socket files.
"""
import argparse
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "linux-arm64/pages"))
import check  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import unproved  # noqa: E402


def both(text):
    return (text, text)


def differs(name, mac, linux):
    return (f"{name} {mac}", f"{name} {linux}")


# Each line as (on macOS, on Linux).
CASES = {
    "tcp": [both(line) for line in (
        "addresses_agree true", "nodelay_default false", "nodelay_set true", "ttl_default 64",
        "ttl_set 40", "listener_ttl_default 64", "read_timeout_default None",
        "read_timeout_set Some(200ms)", "read_with_nothing_sent Err(WouldBlock)",
        "server_read question", "client_read answer", "connect_after_close Err(ConnectionRefused)",
        "pending_error None")],
    "udp": [both(line) for line in (
        "broadcast_default false", "broadcast_set true", "ttl_default 64", "ttl_set 40",
        "read_timeout_set Some(200ms)", "sent 8", "peeked 8 true", "received_into_three 3",
        "after_truncation Err(WouldBlock)", "sent_connected 0", "received_empty 0")] + [
        differs("no_room_and_no_datagram", "Ok(0)", "Err(WouldBlock)")],
    "multicast": [both(line) for line in (
        "ttl_default 1", "loop_default true", "loop_set false", "join_twice Err(AddrInUse)",
        "leave_twice Err(AddrNotAvailable)", "ttl_set 0", "send_with_ttl_0 Ok(1)")] + [
        differs("member_on_loopback_receives", "Err(WouldBlock)", "Ok(1)"),
        differs("send_from_loopback", "Err(AddrNotAvailable)", "Ok(1)")],
    "unix": [both(line) for line in (
        "pair_read true", "client_unnamed true", 'server_path Some("stream")',
        "read_timeout_set Some(200ms)", "server_read text", "bind_again Err(AddrInUse)", "sent 8",
        "received 8 true")] + [
        differs("path_of_106", "Err(InvalidFilename)", "Ok(())")],
}


def fail(message):
    print("FAIL:", message)
    sys.exit(1)


def printed(compiler, sources, name, work):
    """Build one case in `work`, run it there, and return the lines that it prints."""
    program = work / name
    if platform.system() == "Linux":
        check.build(compiler, sources, name, HERE / f"{name}.rt", program)
    else:
        built = subprocess.run([compiler / "bin/rattle-mac", HERE / f"{name}.rt", "-o", program,
                                *unproved.words(compiler)], capture_output=True, text=True, timeout=900)
        if built.returncode:
            fail(f"{name} does not build\n{(built.stdout + built.stderr)[:2000]}")
    folder = work / f"{name}.files"
    folder.mkdir()
    done = subprocess.run([program], cwd=folder, capture_output=True, text=True, timeout=60)
    if done.returncode:
        fail(f"{name} ended with {done.returncode}\n{done.stderr[:2000]}")
    return done.stdout.splitlines()


def differences(expected, got):
    wrong = [f"printed `{g}`, not `{e}`" for e, g in zip(expected, got) if e != g]
    if len(expected) != len(got):
        wrong.append(f"printed {len(got)} lines, not {len(expected)}")
    return wrong


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", type=Path, help="an installed Mac kit, or a Linux compiler")
    parser.add_argument("--sources", type=Path, default=ROOT / "rattle/library",
                        help="the library's sources, for a Linux compiler")
    parser.add_argument("--control", action="store_true",
                        help="expect one wrong value, and pass when the run refuses it")
    args = parser.parse_args()
    system = platform.system()
    if system not in ("Darwin", "Linux"):
        fail(f"no expectations for {system}")
    if system == "Linux" and platform.machine() != "aarch64":
        fail("the Linux expectations are for ARM64")
    compiler, sources = args.compiler.resolve(), args.sources.resolve()
    column = 0 if system == "Darwin" else 1
    expected = {name: [line[column] for line in lines] for name, lines in CASES.items()}
    if args.control:
        at = expected["tcp"].index("ttl_set 40")
        expected["tcp"][at] = "ttl_set 41"
        expected = {"tcp": expected["tcp"]}
    print(f"{system} {platform.release()} {platform.machine()}")
    wrong = []
    with tempfile.TemporaryDirectory(prefix="rattle-loopback-") as folder:
        for name, lines in expected.items():
            got = printed(compiler, sources, name, Path(folder))
            for line, pair in zip(got, CASES[name]):
                note = "  (differs by system)" if pair[0] != pair[1] else ""
                print(f"{name}: {line}{note}")
            wrong += [f"{name}: {difference}" for difference in differences(lines, got)]
    if args.control:
        if wrong != ["tcp: printed `ttl_set 40`, not `ttl_set 41`"]:
            fail(f"the wrong expectation was not the one thing refused: {wrong}")
        print("PASS: the wrong expectation was refused")
        return
    if wrong:
        fail("\n".join(wrong))
    print(f"PASS: {sum(map(len, expected.values()))} lines as expected")


if __name__ == "__main__":
    main()
