#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Observe completed driver steps, including the point just before cache publication."""
from pathlib import Path
import os
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bootstrap"))
import build

INTERRUPTED = 73


def compile_one(prefix, source, output, cache, trace, mode):
    original_run = build.run

    def observe(*command, **kwargs):
        result = original_run(*command, **kwargs)
        if Path(command[0]).name != "rattle-bootstrap":
            return result
        name = command[command.index("--crate-name") + 1]
        step = command[1]
        with trace.open("a") as log:
            log.write(f"{name} {step}\n")
        if mode == "interrupt" and (name, step) == ("app", "codegen-interface"):
            # Abruptly end only this test process. The real compiler just exited
            # successfully and the driver has not yet written the app object.
            os._exit(INTERRUPTED)
        if mode == "race" and (name, step) == ("rates", "object"):
            # Neither writer can publish this crate until both compiled it.
            gate = trace.parent
            (gate / (trace.name + ".ready")).touch(exist_ok=False)
            deadline = time.monotonic() + 180
            while len(list(gate.glob("*.ready"))) < 2:
                if time.monotonic() > deadline:
                    raise RuntimeError("concurrent writer did not reach the barrier")
                time.sleep(0.05)
        return result

    build.run = observe
    try:
        build.build(prefix, source, output, cache_dir=cache)
    finally:
        build.run = original_run


if __name__ == "__main__":
    prefix, source, output, directory, trace, mode = sys.argv[1:]
    compile_one(Path(prefix), Path(source), Path(output), Path(directory) if directory else None,
                Path(trace), mode)
