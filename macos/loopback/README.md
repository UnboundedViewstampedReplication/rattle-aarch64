# Sockets on loopback, on macOS and Linux

[run.py](run.py) builds and runs [TCP](tcp.rt), [UDP](udp.rt),
[multicast](multicast.rt) and [Unix-domain](unix.rt) cases, and compares every
line that they print, the option values among them.

```sh
python3 -B macos/loopback/run.py MAC_KIT
python3 -B macos/loopback/run.py LINUX_COMPILER            # ARM64, with `build`
python3 -B macos/loopback/run.py MAC_KIT --control   # a wrong value is refused
```

Where the two systems differ:

| Line | macOS | Linux |
| --- | --- | --- |
| A multicast datagram with time to live 0 from `127.0.0.1`, to a member joined there | not received | received |
| A multicast send from `127.0.0.1` with time to live 1 | `AddrNotAvailable` | sent |
| A socket path of 106 bytes | `InvalidFilename`: the limit is 103 | bound: the limit is 107 |

* **Both columns were run**, [results.log](results.log): the macOS part on
  macOS 27.3 with the 0.4.0 kit, and the Linux part on ARM64 Linux 7.0.14 (a
  container's kernel) with a compiler of `deadc2a11` and that checkout's library
  sources. The reasons for the differences are not measured. That the Linux limit of a socket path is 107
  bytes, and the macOS one 103, is from each system's headers.
* A receive into no bytes, with no datagram waiting, not blocking, is
  `WouldBlock` on both. The 0.3.2 kit answered `Ok(0)`, a fault fixed in 0.4.0,
  so the run fails on that kit. The Linux part of the log still marks the line
  as differing, as the run did when it was made.
* Multicast is joined on the loopback interface only, and no datagram is meant
  to leave the machine.
* IPv6 is not covered.
* The programs are built without a proof.
