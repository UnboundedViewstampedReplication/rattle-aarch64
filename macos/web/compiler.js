// SPDX-License-Identifier: Apache-2.0
// One pure Rust-dialect u32 function. No JS evaluation or imported host calls.
(function (root) {
"use strict";
function unsigned(n) {
  const result = [];
  do {
    const b = n & 127;
    n >>>= 7;
    result.push(n ? b | 128 : b);
  } while (n);
  return result;
}
function signed(n) {
  const result = [];
  n |= 0;
  for (;;) {
    const byte = n & 127;
    n >>= 7;
    if ((n === 0 && byte < 64) || (n === -1 && byte >= 64)) return [...result, byte];
    result.push(byte | 128);
  }
}
function section(id, body) { return [id, ...unsigned(body.length), ...body]; }
function compile(source) {
  if (typeof source !== "string" || source.length > 4096) throw Error("Use up to 4096 characters.");
  const tokens = [...source.matchAll(/\/\/[^\n]*|0x[\da-fA-F]+|[0-9]+|[A-Za-z_][A-Za-z_0-9]*|->|<<|>>|\S/g)]
    .filter(m => !m[0].startsWith("//"));
  const words = tokens.map(m => m[0]);
  let cursor = 0;
  const peek = () => words[cursor];
  function take(t) {
    if (peek() !== t) throw Error("Expected " + t + " at token " + (cursor + 1) + ".");
    cursor++;
  }
  if (peek() === "#") for (const t of ["#", "!", "[", "dialect", "(", "Rust", ")", "]"]) take(t);
  for (const t of ["pub", "fn", "pattern", "(", "x", ":", "u32", ")", "->", "u32", "{"]) take(t);
  const body = [0]; // no local declarations
  const binary = new Map([["|", [1, 0x72]], ["^", [2, 0x73]], ["&", [3, 0x71]],
                          ["<<", [4, 0x74]], [">>", [4, 0x76]]]);
  const methods = new Map([["wrapping_add", 0x6a], ["wrapping_sub", 0x6b],
                           ["wrapping_mul", 0x6c], ["rotate_left", 0x77], ["rotate_right", 0x78]]);
  function literal(max) {
    const t = peek();
    if (!/^(0x[\da-fA-F]+|[0-9]+)$/.test(t) || Number(t) > max)
      throw Error("Use an integer between 0 and " + max + " at token " + (cursor+1) + ".");
    cursor++;
    body.push(0x41, ...signed(Number(t)));
  }
  function expr(min, depth) {
    if (depth > 48) throw Error("Use fewer nested expressions.");
    if (peek() === "x") { cursor++; body.push(0x20, 0); }
    else if (peek() === "(") { cursor++; expr(1, depth+1); take(")"); }
    else literal(0xffffffff);
    while (peek() === ".") {
      cursor++;
      const op = methods.get(words[cursor++]);
      if (!op) throw Error("Choose a wrapping or rotation method.");
      take("("); expr(1, depth+1); take(")");
      body.push(op);
    }
    while (binary.has(peek())) {
      const [prec, op] = binary.get(peek());
      if (prec < min) break;
      cursor++;
      if (prec === 4) literal(31);
      else expr(prec + 1, depth+1);
      body.push(op);
    }
  }
  const first = tokens[cursor];
  expr(1, 0);
  const last = tokens[cursor-1];
  const span = {start:first.index, end:last.index + last[0].length};
  span.line = source.slice(0, span.start).split("\n").length;
  span.lastLine = source.slice(0, span.end).split("\n").length;
  take("}");
  if (cursor !== words.length) throw Error("Only one function can be exported.");
  body.push(0x0b);
  const bytes = Uint8Array.from([0,97,115,109,1,0,0,0,
    ...section(1, [1, 0x60, 1, 0x7f, 1, 0x7f]),
    ...section(3, [1, 0]),
    ...section(7, [1, 7, ...new TextEncoder().encode("pattern"), 0, 0]),
    ...section(10, [1, ...unsigned(body.length), ...body])]);
  const instance = new WebAssembly.Instance(new WebAssembly.Module(bytes));
  return {bytes, span, run: x => instance.exports.pattern(x) >>> 0};
}
root.rattleWasm = {compile};
})(globalThis);
