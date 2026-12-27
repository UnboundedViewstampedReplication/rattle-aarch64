#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Render a silent, captioned walkthrough using fresh WebAssembly results."""
import html
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PAPER, INK, BLUE, LIME = "#f4f7ff", "#071947", "#1234b8", "#dbff41"
mono = "Menlo,DejaVu Sans Mono,monospace"
sans = "Helvetica Neue,DejaVu Sans,sans-serif"


def text(x, y, value, size=28, fill=INK, face=sans, weight=400):
    return (f'<text x="{x}" y="{y}" font-family="{face}" '
            f'font-size="{size}" fill="{fill}" font-weight="{weight}">'
            f'{html.escape(value)}</text>')


def box(x, y, width, height, fill):
    return f'<rect x="{x}" y="{y}" width="{width}" height="{height}" fill="{fill}"/>'


def programs():
    script = r"""
require("./compiler.js");
const start = require("node:fs").readFileSync("index.html", "utf8")
  .match(/<textarea[^>]*>([\s\S]+?)<\/textarea>/)[1];
const next = start.slice(0, start.indexOf("    (x")) +
  "    x.wrapping_mul(2654435761)\n        ^ x.rotate_left(14)\n}";
console.log(JSON.stringify([start, next].map(source => {
  const wasm = rattleWasm.compile(source);
  return {source, bytes:wasm.bytes.length, results:Array.from({length:64}, (_,x) => wasm.run(x))};
})));
"""
    raw = subprocess.check_output(["node", "-e", script], cwd=ROOT / "web", timeout=10)
    a, b = json.loads(raw)
    if a["results"][42] != 4128831 or b["results"][42] != 4111693578:
        raise ValueError("unexpected example, update walkthrough")
    return a, b


def render(p, title, caption, row, step, highlight=""):
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720">',
             box(0, 0, 1280, 720, PAPER),
             text(48, 52, "Rattle / ARM64", 27, weight=700),
             text(292, 52, "Bit loom", 27),
             text(825, 52, "parasxos.github.io/rattle-arm64/", 21, BLUE, mono),
             box(48, 75, 1184, 2, INK),
             text(48, 160, title, 46, weight=700),
             box(48, 204, 630, 323, INK)]
    for i, line in enumerate(p["source"].splitlines()):
        parts.append(text(72 + 13*(len(line)-len(line.lstrip())), 245 + i*37, line.lstrip(), 23,
                          LIME if i in (3, 4) and highlight == "code" else PAPER, mono))
    parts.extend([box(72, 457, 234, 48, LIME if highlight == "compile" else PAPER),
                  text(88, 489, "Compile and run", 23, weight=700),
                  text(458, 489, "Save .wasm", 23, LIME if highlight == "save" else PAPER),
                  text(48, 577, f'{p["bytes"]} bytes    x = {row}    pattern(x) = {p["results"][row]}',
                       22, BLUE, mono),
                  box(733, 100, 498, 498, BLUE)])
    for y, value in enumerate(p["results"]):
        for bit in range(32):
            on = value & (1 << (31-bit))
            color = (INK if on else "white") if y == row else (LIME if on else "#254bc4")
            parts.append(box(743+bit*15, 110+y*7.5, 13, 6, color))
    parts.extend([box(0, 622, 1280, 98, INK), text(47, 682, caption, 29, PAPER),
                  box(0, 712, round(1280*step/7), 8, LIME), "</svg>"])
    return "".join(parts).encode()


def main(output):
    a, b = programs()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        timeline = []
        def scene(seconds, *args):
            name = f"step{len(timeline)}.png"
            subprocess.run(["rsvg-convert", "-o", folder / name],
                           input=render(*args), check=True, timeout=15)
            timeline.append(f"file {name}\nduration {seconds}\n")
        scene(6, a, "Run your first function", "Open Bit loom. It compiles a small subset of Rattle’s Rust dialect.", 42, 1)
        scene(6, a, "One input, 32 bits", "Each row shows a different input. A lit square means the output bit is one.", 42, 2)
        caption = "Move the slider to change x. The highlighted row follows your input."
        for n in range(42, 10, -2):
            scene(.16, a, "Read the output", caption, n, 3)
        scene(4, a, "Read the output", caption, 10, 3)
        scene(6, a, "Choose Folds", "At x = 42, the function returns 4,128,831. Two halves repeat the same bits.", 42, 4)
        scene(7, b, "Try Weave", "Change the expression or choose Weave. The multiplication wraps at 32 bits.", 42, 5, "code")
        scene(6, b, "Compile and run", "The browser compiles again. At x = 42, the new value is 4,111,693,578.", 42, 6, "compile")
        scene(7, b, "Keep the module", "Save the .wasm file to reuse pattern. The demo runs locally without proof checking.", 42, 7, "save")
        (folder / "timeline.txt").write_text("".join(timeline) + timeline[-1].splitlines()[0] + "\n")
        subprocess.run(["ffmpeg", "-v", "error", "-n", "-f", "concat", "-i", "timeline.txt",
                        "-vf", "fps=25", "-c:v", "libx264", "-threads", "3", "-crf", "19", "-g", "600", "-sc_threshold", "0",
                        "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", output],
                       cwd=folder, check=True, timeout=180)


if __name__ == "__main__":
    main(Path(sys.argv[1]).absolute())
