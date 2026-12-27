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
  document.documentElement.dataset.sourceTest = "passed";
})();
