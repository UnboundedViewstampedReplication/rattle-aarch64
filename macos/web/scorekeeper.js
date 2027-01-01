// SPDX-License-Identifier: Apache-2.0
// Step through five recorded status calls. No native program runs in the browser.
"use strict";
const rows = document.querySelectorAll("tbody tr");
const display = document.querySelectorAll(".score span");
const previous = document.getElementById("previous");
const next = document.getElementById("next");
const notes = [
  "The original rule gives 10 points.",
  "The new executable keeps all 10 points.",
  "The new rule adds 20 to the first 10.",
  "The original executable keeps all 30 points.",
  "A win is worth 10 again. The total is 40."
];
let step = 2;
function show(i) {
  step = i;
  const cells = rows[step].cells;
  const score = cells[2].textContent;
  display.forEach((digit, j) => { digit.textContent = score[j]; });
  document.getElementById("move").textContent = cells[0].textContent;
  document.getElementById("playback").textContent = notes[step];
  document.getElementById("position").textContent = (step + 1) + " / " + rows.length;
  previous.disabled = step === 0;
  next.disabled = step === rows.length - 1;
}
previous.onclick = () => show(step - 1);
next.onclick = () => show(step + 1);
document.getElementById("buttons").hidden = false;
