// SPDX-License-Identifier: Apache-2.0
// Loaded only in the CI copy of the page, after the production scripts.
(() => {
  const pick = id => document.getElementById(id);
  const plot = pick("bits");
  const rect = plot.getBoundingClientRect();
  plot.dispatchEvent(new MouseEvent("click", {
    clientX:rect.left + 4, clientY:rect.top + rect.height * 42.5 / 64
  }));
  const editor = pick("source");
  if (document.activeElement === editor) throw Error("the grid opened the keyboard");
  pick("prev").click();
  if (pick("input").value !== "41") throw Error("wrong previous row");
  pick("next").click();
  if (pick("digits").textContent !== "00000000 00111111 00000000 00111111") throw Error("wrong bits");
  pick("trace").click();
  const selected = editor.value.slice(editor.selectionStart, editor.selectionEnd);
  if (selected !== "(x ^ (x >> 1))\n        .wrapping_mul(65537)" ||
      pick("location").textContent !== "pattern.rt line 4 to 5 for x = 42" ||
      pick("result").textContent !== "pattern(x) = 4128831") throw Error("wrong span");
  editor.value = editor.value.replace("65537", "1");
  editor.dispatchEvent(new Event("input"));
  if (!pick("trace").disabled || pick("location").textContent !== "") throw Error("stale span");
  pick("compile").click();
  pick("trace").click();
  if (pick("result").textContent !== "pattern(x) = 63" ||
      !editor.value.slice(editor.selectionStart, editor.selectionEnd).endsWith("wrapping_mul(1)"))
    throw Error("wrong output after edit");
  // The largest pair must survive without rounding to a JavaScript Number.
  const pair = pick("pair");
  pair.selectedIndex = 6;
  pair.dispatchEvent(new Event("change"));
  const rows = pick("branches").tBodies[0].rows;
  if (!pick("answer").textContent.includes("18446744073709551615") ||
      rows[0].cells[3].textContent !== "First" ||
      rows[1].cells[3].textContent !== "Second") throw Error("wrong tie result");
  document.documentElement.dataset.sourceTest = "passed";
})();
