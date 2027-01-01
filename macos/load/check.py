#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Hold 200 requests open at once against a Rattle server on 127.0.0.1, and check every reply.

This is a load test of one build on one Mac. It proves nothing about the server.
"""
import argparse
from pathlib import Path
import select
import socket
import subprocess
import tempfile
import threading
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import unproved  # noqa: E402

HERE = Path(__file__).resolve().parent
WORKERS = 200  # as in server.rt


class Wrong(Exception):
    pass


def need(holds, message):
    if not holds:
        raise Wrong(message)


def send(port, path, body=""):
    stream = socket.create_connection(("127.0.0.1", port), timeout=60)
    stream.sendall(f"POST {path} HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: {len(body)}\r\n\r\n{body}".encode())
    return stream


def reply(stream):
    """The whole response, up to the server's close."""
    data = b""
    while part := stream.recv(4096):
        data += part
    stream.close()
    head, _, body = data.partition(b"\r\n\r\n")
    need(head.startswith(b"HTTP/1.1 200 OK\r\n"), f"no response: {data[:200]!r}")
    need(f"\r\nContent-Length: {len(body)}\r\n".encode() in head, f"another length: {data[:200]!r}")
    return body.decode()


def threads(pid):
    return len(subprocess.run(["ps", "-M", str(pid)], capture_output=True, text=True).stdout.splitlines()) - 1


def sockets(pid):
    found = subprocess.run(["lsof", "-a", "-p", str(pid), "-d", "0-9999"], capture_output=True, text=True,
                           timeout=60).stdout.splitlines()
    need(len(found) > 1, "lsof lists nothing")
    return [line for line in found[1:] if line.split()[4] in ("IPv4", "IPv6", "unix")]


def load(server):
    port = int(server.stdout.readline())
    bodies = [f"request {number} of {WORKERS}: " + "x" * (number % 97) for number in range(WORKERS)]
    open_ones = [send(port, "/work", body) for body in bodies[:-1]]
    early = select.select(open_ones, [], [], 1)[0]
    need(not early, f"{len(early)} replies before the last request was sent")
    open_ones.append(send(port, "/work", bodies[-1]))
    for number, (stream, body) in enumerate(zip(open_ones, bodies)):
        got = reply(stream)
        need(got == body[::-1], f"request {number} got {got[:80]!r}")
    need(reply(send(port, "/health")) == "ok", "the health request failed")
    need(reply(send(port, "/shutdown")) == "closing", "the shutdown request failed")
    need(server.stdout.readline() == f"answered {WORKERS} of {WORKERS}\n", "not every worker sent its reply")
    need(server.stdout.readline() == "closed\n", "the server didn't close")
    left, running = sockets(server.pid), threads(server.pid)
    need(not left, f"sockets left: {left}")
    need(running == 1, f"{running} threads left")
    try:
        socket.create_connection(("127.0.0.1", port), timeout=5).close()
    except ConnectionRefusedError:
        pass
    else:
        raise Wrong("the port still takes connections")
    server.stdin.write("\n")
    server.stdin.close()
    status = server.wait(60)
    need(status == 0, f"the server ended with status {status}")


def run(kit, source):
    with tempfile.TemporaryDirectory(prefix="rattle-load-") as folder:
        program = Path(folder) / "server"
        subprocess.run([kit / "bin/rattle-mac", source, "-o", program, *unproved.words(kit)], check=True, timeout=600,
                       stdin=subprocess.DEVNULL)
        server = subprocess.Popen([program], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        # A server that stops answering must not leave the check waiting for a line.
        limit = threading.Timer(300, server.kill)
        limit.start()
        try:
            load(server)
        finally:
            limit.cancel()
            if server.poll() is None:
                server.kill()
                server.wait()


def control(kit):
    """A server that answers one request wrongly has to fail."""
    text = (HERE / "server.rt").read_text()
    right = "answer(&mut stream, &reply).is_ok()"
    need(text.count(right) == 1, "the control's text is gone")
    with tempfile.TemporaryDirectory(prefix="rattle-load-") as folder:
        source = Path(folder) / "server.rt"
        source.write_text(text.replace(
            right, 'answer(&mut stream, if reply.contains(" :002 fo 731 ") { "no" } else { &reply }).is_ok()'))
        try:
            run(kit, source)
        except Wrong as error:
            need(str(error).startswith("request 137 got 'no'"), f"the control failed another way: {error}")
            print(f"PASS control: {error}")
        else:
            raise SystemExit("the wrong server passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path, help="an installed Mac kit")
    parser.add_argument("--control", action="store_true", help="a server with one wrong reply has to fail")
    args = parser.parse_args()
    kit = args.kit.resolve(strict=True)
    if args.control:
        return control(kit)
    run(kit, HERE / "server.rt")
    print(f"PASS: {WORKERS} requests open at once, each reply right, then health, shutdown, status 0")


if __name__ == "__main__":
    main()
