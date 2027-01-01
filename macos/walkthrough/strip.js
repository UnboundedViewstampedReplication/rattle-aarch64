// SPDX-License-Identifier: Apache-2.0
// Render row 42 with three rows above and below it, using the browser's own
// compiler and presets. Requires Node, rsvg-convert and FFmpeg.
"use strict";
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const { runInNewContext } = require("node:vm");

const web = name => path.join(__dirname, "../web", name);
const read = name => fs.readFileSync(web(name), "utf8");
require(web("compiler.js"));

const html = read("index.html");
const value = html.match(/<textarea[^>]*id="source"[^>]*>([\s\S]+?)<\/textarea>/)[1];
const group = html.match(/<div id="examples"[^>]*>([\s\S]+?)<\/div>/)[1];
const names = [...group.matchAll(/<button[^>]*>([^<]+)<\/button>/g)].map(m => m[1]);
const declaration = read("app.js").match(/^const presets\s*=[\s\S]+?;$/m)[0];
const presets = runInNewContext(declaration + "\npresets", { source: { defaultValue: value } });
const expected = { Folds: 4128831, Weave: 4111693578, Stairs: 2795520 };
assert.deepEqual(names, Object.keys(expected));
assert.equal(presets.length, names.length);

const logo = read("rattle.svg").match(/<svg[^>]*>([\s\S]*?)<\/svg>/)[1];
const row = 42;
function strip(name, source) {
  const { run } = globalThis.rattleWasm.compile(source);
  const number = run(row);
  assert.equal(number, expected[name]);
  const svg = [
    '<svg xmlns="http://www.w3.org/2000/svg" width="920" height="220">',
    '<rect width="920" height="220" fill="#102578"/>',
    '<rect width="920" height="72" fill="#fafaf8"/>',
    `<g transform="translate(24 12) scale(3)">${logo}</g>`,
    '<text x="88" y="49" font-family="Helvetica Neue,Arial,sans-serif" font-weight="700" font-size="37" fill="#13171e">' +
      `Bit Loom <tspan fill="#1544dc">${name}</tspan></text>`,
    '<text x="893" y="48" text-anchor="end" font-family="Menlo,Consolas,monospace" font-size="32" fill="#13171e">' +
      `pattern(42) = <tspan font-weight="700" fill="#1544dc">${number}</tspan></text>`
  ];
  let y = 85;
  for (let input = row - 3; input <= row + 3; ++input) {
    const bits = run(input).toString(2).padStart(32, "0");
    const selected = input === row;
    const h = selected ? 36 : 11;
    for (let i = 0; i < 32; ++i) {
      const x = 27 + i * 26 + Math.floor(i / 8) * 12;
      const one = bits[i] === "1";
      const color = selected ? (one ? "#071947" : "white") : (one ? "#ffd04b" : "#2350d4");
      svg.push(`<rect x="${x}" y="${y}" width="24" height="${h}" fill="${color}"/>`);
      if (selected) {
        const glyph = one ? "M6.5 13L13 9V27M7 27H19" : "M6.5 14.5a5.5 5.5 0 0 1 11 0v7a5.5 5.5 0 0 1-11 0Z";
        svg.push(`<path transform="translate(${x} ${y})" d="${glyph}" stroke="${one ? "white" : "#102578"}" stroke-width="3" fill="none"/>`);
      }
    }
    y += h + (selected || input === row - 1 ? 4 : 3);
  }
  return svg.join("\n") + "</svg>";
}

// Finish on Weave, the same view as the still image.
const order = ["Folds", "Stairs", "Weave"];
const dir = fs.mkdtempSync(path.join(os.tmpdir(), "bit-loom-"));
try {
  order.forEach((name, i) => {
    const input = strip(name, presets[names.indexOf(name)]);
    execFileSync("rsvg-convert", ["-o", path.join(dir, i + ".png")], { input });
  });
  fs.copyFileSync(path.join(dir, "2.png"), web("bit-loom.png"));
  execFileSync("ffmpeg", [
    "-v", "error", "-nostdin", "-y", "-threads", "1", "-framerate", "5/8", "-i", path.join(dir, "%d.png"),
    "-filter_complex_threads", "1", "-filter_complex", "split[a][b];[a]palettegen[p];[b][p]paletteuse=dither=none",
    "-loop", "-1", "-final_delay", "160", web("bit-loom.gif")
  ]);
} finally {
  fs.rmSync(dir, { recursive: true, force: true });
}
