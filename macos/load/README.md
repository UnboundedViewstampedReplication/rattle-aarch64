# 200 requests at once

[check.py](check.py) builds [server.rt](server.rt) with an installed kit and
loads it over 127.0.0.1, on a port that the system picks.

```sh
python3 -B macos/load/check.py "$kit"
python3 -B macos/load/check.py "$kit" --control
```

* 200 requests are open at once. The server answers none until all of them have
  arrived, and the check sees no reply before it has sent the last. Each reply
  is its own request's body, reversed.
* Then a health request and a shutdown request. When the server has closed, the
  check finds no socket and one thread in the process, the port refuses
  connections, and the server ends with status 0.
* `--control` changes one of the 200 replies, and the check fails on it.

This is a load test, not a proof. The server is built without one, and the
result is about one build on one Mac.
