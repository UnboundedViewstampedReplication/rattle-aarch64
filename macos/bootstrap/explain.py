# SPDX-License-Identifier: Apache-2.0
"""Record actual object restores and proof diagnostics, separate from input diffs."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

from cache import Cache, identity


def first_change(before, after):
    return next((k for k in sorted(before.keys() | after.keys())
                 if before.get(k) != after.get(k)), None)


class Report:
    def __init__(self, path, prior, source, units, mode):
        self.path = path
        self.mode = mode
        self.rows = {}
        self.previous = {}
        self.verdict = False
        if prior:
            data = json.loads(prior.read_text())
            if not isinstance(data, dict) or data.get("format") != 1 or data.get("mode") != mode:
                raise ValueError("--since needs a version 1 explanation from the same mode")
            self.previous = data.get("crates")
            if not isinstance(self.previous, dict) or not all(
                    isinstance(row, dict) and isinstance(row.get("inputs"), dict)
                    for row in self.previous.values()):
                raise ValueError("invalid explanation")
        for name, root, deps in units:
            inputs = {"root": str(root), "dependencies": deps}
            if mode == "checked":
                # These are observed files, not a reconstruction of the verifier's key.
                path = source.parent / root
                inputs["source/" + str(root)] = hashlib.sha256(path.read_bytes()).hexdigest()
                if root.parent.name == "src":
                    for folder in ("specs", "proofs"):
                        here = path.parent.parent / folder
                        if here.is_dir() and here.resolve().is_relative_to(source.parent):
                            for file in sorted(here.rglob("*.antt")):
                                if file.is_file() and not file.is_symlink():
                                    key = "source/" + str(file.relative_to(source.parent))
                                    inputs[key] = hashlib.sha256(file.read_bytes()).hexdigest()
            self.rows[name] = dict(inputs=inputs, reuse="unreported")

    def cache_type(self):
        rows = self.rows

        class Observed(Cache):
            def key(self, name, root, deps, flags):
                key = super().key(name, root, deps, flags)
                row = rows[name]
                row["key"] = key
                row["inputs"].update({"toolchain": self.tool_id, "options": identity(flags)})
                row["inputs"].update({"dependency/" + d: self.keys[d] for d in deps if d in self.keys})
                folder = Path("src") / root.parent
                row["inputs"].update({k: v for k, v in self.inputs.items() if folder in Path(k).parents})
                return key

            def restore(self, key, outputs):
                hit = super().restore(key, outputs)
                row = next(r for r in rows.values() if r["key"] == key)
                row["reuse"] = "hit" if hit else "miss"
                return hit

        return Observed

    def observe(self, line):
        match = re.fullmatch(r"Proof cache (hit|miss|rejected|skipped) (\w+)(?: (.*))?", line.strip())
        if match:
            event, name, detail = match.groups()
            row = self.rows.setdefault(name, dict(inputs={}, reuse="unreported"))
            row.setdefault("events", []).append(dict(event=event, detail=detail))
            if event in ("hit", "miss"):
                row["reuse"] = event
        step = re.fullmatch(r"Rattle (interface|contracts|typing|theorem|verdict) (\w+)(?:, .*?)?", line.strip())
        if step and step[2] in self.rows:
            self.rows[step[2]].setdefault("steps", []).append(step[1])
            if step[1] == "verdict":
                self.verdict = True
                self.rows[step[2]]["reuse"] = "program-always-checked"

    def checked(self, cmd, env):
        with subprocess.Popen(cmd, env=env, stderr=subprocess.PIPE) as proc:
            for line in proc.stderr:
                sys.stderr.buffer.write(line)
                sys.stderr.buffer.flush()
                self.observe(line.decode(errors="replace"))
            if proc.wait():
                raise subprocess.CalledProcessError(proc.returncode, cmd)

    def write(self, complete):
        for name, row in self.rows.items():
            previous = self.previous.get(name)
            row["first_changed_input"] = first_change(previous["inputs"], row["inputs"]) if previous else None
            if row["reuse"] == "miss" and self.mode == "checked":
                row["reason"] = next((e["detail"] for e in row["events"] if e["event"] == "rejected"),
                                     "no accepted record")
            if row["reuse"] == "miss" and self.mode == "baseline":
                row["reason"] = ("entry missing or invalid" if not previous or previous.get("key") == row.get("key")
                                 else "key changed")
        report = dict(format=1, mode=self.mode, complete=complete, crates=self.rows,
                      program_verdict_started=self.verdict, linked=True if complete else None,
                      whole_program_optimization=False)
        with self.path.open("x") as stream:
            json.dump(report, stream, indent=2, sort_keys=True)
            stream.write("\n")
