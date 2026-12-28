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
      ctx.fillStyle = y === row ? (set ? "#071947" : "white") : (set ? "#ffd04b" : "#2350d4");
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
  document.querySelectorAll("#examples button").forEach((button, i) => {
    button.setAttribute("aria-pressed", String(source.value === presets[i]));
  });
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

// Keep the command readable even when the clipboard is unavailable.
const copy = byId("copy");
if (copy && navigator.clipboard) {
  copy.hidden = false;
  let timer;
  copy.onclick = async () => {
    try {
      await navigator.clipboard.writeText(byId("brew").textContent);
      copy.textContent = "Copied";
      byId("copied").textContent = "Install command copied.";
    } catch {
      const range = document.createRange();
      range.selectNodeContents(byId("brew"));
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      copy.textContent = "Selected";
      byId("copied").textContent = "Copy the selected command using your device.";
    }
    clearTimeout(timer);
    timer = setTimeout(() => {
      copy.textContent = "Copy";
      byId("copied").textContent = "";
    }, 2500);
  };
}


// Replay the two branch flags from community/maximum/observed.txt.
// Keep the unsigned 64-bit results as strings, including the largest value.
const pairs = [
  ["7", "7", "7", false, true],
  ["6", "7", "7", true, true],
  ["7", "6", "7", false, false],
  ["0", "0", "0", false, true],
  ["2⁶³", "1", "9223372036854775808", false, false],
  ["1", "2⁶³", "9223372036854775808", true, true],
  ["2⁶⁴−1", "2⁶⁴−1", "18446744073709551615", false, true]
];
const pair = byId("pair");
function showPair() {
  const [a, b, result, lower, lowerOrSame] = pairs[pair.selectedIndex];
  const rows = byId("branches").tBodies[0].rows;
  const picks = [lower, lowerOrSame].map(taken => taken ? "Second" : "First");
  [lower, lowerOrSame].forEach((taken, i) => {
    const cells = rows[i].cells;
    cells[0].textContent = a + (i ? " ≤ " : " < ") + b;
    cells[2].textContent = taken ? "Yes" : "No";
    cells[3].textContent = picks[i];
  });
  const path = lower === lowerOrSame ? "Both pick the " + picks[0].toLowerCase() + " input."
    : "The two branches pick different inputs.";
  byId("answer").textContent = "Both return " + result + ". " + path;
}
pair.addEventListener("change", showPair);
showPair();
byId("pairs").hidden = false;
