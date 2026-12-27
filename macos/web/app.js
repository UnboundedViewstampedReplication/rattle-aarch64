// SPDX-License-Identifier: Apache-2.0
"use strict";
const byId = id => document.getElementById(id);
const source = byId("source"), slider = byId("input"), canvas = byId("bits");
const ctx = canvas.getContext("2d");
const presets = [source.value, ...[
  "x.wrapping_mul(2654435761)\n        ^ x.rotate_left(14)",
  "(x | (x << 6))\n        .rotate_left(x)"
].map(expr => "#![dialect(Rust)]\n\npub fn pattern(x: u32) -> u32 {\n    " + expr + "\n}")];
let active, url;
function draw() {
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (!active) return;
  const row = Number(slider.value);
  for (let y = 0; y < 64; y++) {
    const value = active.run(y);
    for (let x = 0; x < 32; x++) {
      const set = value & (1 << (31 - x));
      ctx.fillStyle = y === row ? (set ? "#071947" : "white") : (set ? "#dbff41" : "#254bc4");
      ctx.fillRect(20*x+1, 10*y+1, 18, 8);
    }
  }
  byId("number").textContent = row;
  byId("result").textContent = "pattern(x) = " + active.run(row);
}
function report(text, error = false) {
  byId("status").classList.toggle("error", error);
  byId("status").textContent = text;
}
function reset() {
  active = null;
  if (url) URL.revokeObjectURL(url);
  url = null;
  byId("download").removeAttribute("href");
  byId("result").textContent = "";
  byId("trace").disabled = true;
  byId("location").textContent = "";
  slider.disabled = true;
  draw();
}
function run() {
  reset();
  try {
    active = rattleWasm.compile(source.value);
    url = URL.createObjectURL(new Blob([active.bytes], {type:"application/wasm"}));
    byId("download").href = url;
    byId("trace").disabled = false;
    slider.disabled = false;
    draw();
    report("WebAssembly ran 64 inputs. Module size " + active.bytes.length + " bytes.");
  } catch (e) {
    reset();
    report(e.message, true);
  }
}
source.addEventListener("input", () => {
  reset();
  report("Compile and run to update the output.");
});
source.addEventListener("keydown", event => {
  if ((event.ctrlKey || event.metaKey) && event.key === "Enter") run();
});
byId("compile").onclick = run;
slider.oninput = () => {
  byId("location").textContent = "";
  draw();
};
function showSource() {
  if (!active) return;
  const {start, end, line, lastLine} = active.span;
  source.focus();
  source.setSelectionRange(start, end);
  byId("location").textContent = "pattern.rt line " + line +
    (line === lastLine ? "" : " to " + lastLine) + " for x = " + slider.value;
}
byId("trace").onclick = showSource;
canvas.onclick = event => {
  if (!active) return;
  slider.value = Math.floor(event.offsetY * 64 / canvas.clientHeight);
  draw();
  showSource();
};
document.querySelectorAll("#examples button").forEach((button, i) => {
  button.onclick = () => { source.value = presets[i]; run(); };
});
run();
