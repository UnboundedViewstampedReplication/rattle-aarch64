// SPDX-License-Identifier: Apache-2.0
"use strict";
require("./compiler.js");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const cp = require("node:child_process");
const os = require("node:os");
const src = fs.readFileSync(path.join(__dirname, "index.html"), "utf8")
  .match(/<textarea[^>]*>([\s\S]+?)<\/textarea>/)[1];
const pattern = expr => "pub fn pattern(x: u32) -> u32 { " + expr + " }";
const inputs = [...Array(64).keys(), 0x7fffffff, 0x80000000, 0xffffffff];
const sources = [src, ...[
  "x.wrapping_mul(2654435761) ^ x.rotate_left(14)",
  "(x | (x << 6)).rotate_left(x)",
  "x.wrapping_sub(0xffffffff).wrapping_add(x)",
  "x & 255 ^ (x >> 24) | 0x80000000",
  "x.rotate_right(0).wrapping_add(127)",
  "x << 31"
].map(pattern)];
const marked = "// example\n" + src.replace("    (x", "    // input\n    (x");
const {span} = rattleWasm.compile(marked);
assert.equal(marked.slice(span.start, span.end), "(x ^ (x >> 1))\n        .wrapping_mul(65537)");
assert.deepEqual([span.line, span.lastLine], [6, 7]);
const folder = fs.mkdtempSync(path.join(os.tmpdir(), "rattle-wasm-"));
try {
  for (const program of sources) {
    const {bytes, run} = rattleWasm.compile(program);
    assert.deepEqual(WebAssembly.Module.imports(new WebAssembly.Module(bytes)), []);
    const code = program.replace("#![dialect(Rust)]", "") +
      "\nfn main() { for x in [" + inputs.join(",") + '] { println!("{}", pattern(x)); } }';
    const exe = path.join(folder, "reference");
    cp.execFileSync("rustc", ["--edition=2024", "-o", exe, "-"], {input:code,timeout:30000});
    const expected = cp.execFileSync(exe, [], {timeout:3000}).toString().trim().split("\n").map(Number);
    assert.deepEqual(inputs.map(run), expected);
  }
  for (const expr of ["x / 0", "x << 32", "x ^ 4294967296", "missing", "x; x", "x + 1",
                      "x.unrecognized(7)", "x } fn b() { x", "x >> x", "x ^ 0 + 1"])
    assert.throws(() => rattleWasm.compile(pattern(expr)));
  console.log("PASS " + (inputs.length*sources.length) +
              " WebAssembly results matched rustc and 10 unsupported inputs failed");
} finally {
  fs.rmSync(folder, {recursive:true, force:true});
}

// The two encodings recorded in community/stack, presented in slots.html.
const {storeAt} = require("./slots.js");
assert.deepEqual(storeAt(256).map(s => s.word), ["f81003a1"]);
assert.deepEqual(storeAt(264).map(s => s.word), ["d10423aa", "f9000141"]);
for (const n of [0, 7, 257, 328]) assert.throws(() => storeAt(n), RangeError);
