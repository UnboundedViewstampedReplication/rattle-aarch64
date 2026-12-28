// SPDX-License-Identifier: Apache-2.0
"use strict";
const byId = id => document.getElementById(id);
const source = byId("source"), slider = byId("input"), canvas = byId("bits");
const ctx = canvas.getContext("2d");
const presets = [source.defaultValue, ...[
  "x.wrapping_mul(2654435761)\n        ^ x.rotate_left(14)",
  "(x | (x << 6))\n        .rotate_left(x)"
].map(expr => "#![dialect(Rust)]\n\npub fn pattern(x: u32) -> u32 {\n    " + expr + "\n}")];
// Only built-in examples have public links. Never put edited source in a URL.
const home = document.querySelector('link[rel="canonical"]').href;
const names = ["folds", "weave", "stairs"];
const query = new URLSearchParams(window.location.search);
function linkControl(id, text, label) {
  const button = byId(id + "-link");
  const field = byId(id + "-url");
  const status = byId(id + "-status");
  const original = button.textContent;
  let timer;
  function resetLink() {
    button.textContent = original;
    field.hidden = true;
    status.textContent = "";
  }
  button.addEventListener("click", async () => {
    const link = text();
    if (!link) return;
    clearTimeout(timer);
    try {
      await navigator.clipboard.writeText(link);
      if (text() !== link) return;
      button.textContent = "Copied";
      status.textContent = label + " link copied.";
      timer = setTimeout(resetLink, 2200);
    } catch {
      if (text() !== link) return;
      field.value = link;
      field.hidden = false;
      field.select();
      status.textContent = "Copy the selected link.";
    }
  });
  return resetLink;
}
let active, url;
function rowLink() {
  const name = names[presets.indexOf(source.value)];
  return active && name ? home + "?preset=" + name + "&x=" + slider.value + "#demo" : "";
}
const clearRowLink = linkControl("row", rowLink, "Example");
function draw() {
  clearRowLink();
  byId("row-link").hidden = !rowLink();
  const row = Number(slider.value);
  byId("prev").disabled = !active || row === 0;
  byId("next").disabled = !active || row === 63;
  if (!ctx) return;
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (!active) return;
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 10*row, 640, 10);
  for (let y = 0; y < 64; y++) {
    const value = active.run(y);
    for (let x = 0; x < 32; x++) {
      const set = value & (1 << (31 - x));
      ctx.fillStyle = y === row ? (set ? "#071947" : "white") : (set ? "#ffd04b" : "#2350d4");
      ctx.fillRect(20*x+1, 10*y+1, 18, 8);
    }
  }
  const value = active.run(row);
  byId("number").textContent = row;
  byId("result").textContent = "pattern(x) = " + value;
  byId("digits").textContent = value.toString(2).padStart(32, "0").match(/.{8}/g).join(" ");
  byId("binary").hidden = false;
  slider.setAttribute("aria-valuetext", row + ", result " + value);
}
function report(text, error = false) {
  source.setAttribute("aria-invalid", String(error));
  source.setAttribute("aria-describedby", error ? "status hint" : "hint");
  byId("status").classList.toggle("error", error);
  if (byId("status").textContent !== text) byId("status").textContent = text;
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
  byId("digits").textContent = "";
  byId("binary").hidden = true;
  slider.removeAttribute("aria-valuetext");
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
    announceRow();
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
function announceRow() {
  byId("row-status").textContent = "Input " + slider.value + " gives " + active.run(Number(slider.value)) + ".";
}
function selectRow(row) {
  if (!active) return;
  slider.value = row;
  byId("location").textContent = "";
  draw();
  if (document.activeElement !== slider) announceRow();
}
slider.oninput = () => selectRow(slider.value);
byId("prev").onclick = () => selectRow(Number(slider.value) - 1);
byId("next").onclick = () => selectRow(Number(slider.value) + 1);
document.querySelector(".back").addEventListener("click", () => slider.focus({preventScroll:true}));
function showSource() {
  if (!active) return;
  const {start, end, line, lastLine} = active.span;
  source.focus();
  source.setSelectionRange(start, end);
  byId("location").textContent = "pattern.rt line " + line +
    (line === lastLine ? "" : " to " + lastLine) + " for x = " + slider.value;
}
byId("trace").onclick = showSource;
canvas.onclick = event => selectRow(Math.floor(event.offsetY * 64 / canvas.clientHeight));
document.querySelectorAll("#examples button").forEach((button, i) => {
  button.onclick = () => { source.value = presets[i]; run(); };
});
const preset = names.indexOf(query.get("preset"));
const input = query.get("x");
if (preset >= 0 && /^(?:[0-9]|[1-5][0-9]|6[0-3])$/.test(input)) {
  source.value = presets[preset];
  slider.value = input;
}
run();
if (active && ctx) {
  byId("playground").hidden = false;
  byId("still").hidden = true;
}

// Keep each command readable even when the clipboard is unavailable.
for (const block of document.querySelectorAll(".command")) {
  if (!navigator.clipboard) break;
  const copy = block.querySelector("button");
  const code = block.querySelector("code");
  const status = block.querySelector('[role="status"]');
  copy.hidden = false;
  let timer;
  copy.onclick = async () => {
    try {
      await navigator.clipboard.writeText(code.textContent);
      copy.textContent = "Copied";
      status.textContent = "Copied to clipboard.";
    } catch {
      const range = document.createRange();
      range.selectNodeContents(code);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      copy.textContent = "Selected";
      status.textContent = "Copy the selection using your device.";
    }
    clearTimeout(timer);
    timer = setTimeout(() => {
      copy.textContent = "Copy";
      status.textContent = "";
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
const clearPairLink = linkControl("pair", () => home + "?pair=" + pair.value + "#contribute", "Pair");
if ([...pair.options].some(option => option.value === query.get("pair"))) {
  pair.value = query.get("pair");
}
function showPair() {
  clearPairLink();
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
    : "Less than keeps the first. Less than or equal keeps the second.";
  byId("answer").textContent = "Both return " + result + ". " + path;
}
pair.addEventListener("change", showPair);
showPair();
byId("pairs").hidden = false;
