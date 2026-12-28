// SPDX-License-Identifier: Apache-2.0
// Encode the two forms used by community/stack/run.sh at x29 - 256 and x29 - 264.
function storeAt(bytes) {
  if (!Number.isInteger(bytes) || bytes < 8 || bytes > 320 || bytes % 8 !== 0) {
    throw new RangeError("Choose a multiple of 8 from 8 to 320 bytes.");
  }
  // STUR takes a signed 9-bit byte offset. The low ten bits select x29 and x1.
  if (bytes <= 256) {
    const imm9 = (-bytes) & 0x1ff;
    return [{ asm: `stur x1, [x29, #-${bytes}]`, word: (0xf80003a1 + (imm9 << 12)).toString(16) }];
  }
  // SUB takes an unsigned 12-bit immediate. Store through its result in x10.
  return [
    { asm: `sub x10, x29, #${bytes}`, word: (0xd10003aa + (bytes << 10)).toString(16) },
    { asm: "str x1, [x10]", word: "f9000141" }
  ];
}

function displaySlotExperiment() {
  const panel = document.querySelector("#instrument");
  const distance = document.querySelector("#distance");
  const ruler = document.querySelector("#slots");
  const bases = [...document.querySelectorAll("[data-bytes]")];
  const cells = Array.from({length: 40}, () => {
    const cell = document.createElement("i");
    ruler.append(cell);
    return cell;
  });
  const result = document.querySelector("#instructions");
  const state = document.querySelector("#feedback");
  const label = document.querySelector("#offset");
  function paint() {
    const n = distance.valueAsNumber;
    const steps = storeAt(n);
    label.textContent = "−" + n;
    distance.setAttribute("aria-valuetext", n + " bytes below the frame pointer");
    cells.forEach((c, i) => c.classList.toggle("target", (i + 1) * 8 === n));
    bases.forEach(b => b.setAttribute("aria-pressed", Number(b.dataset.bytes) === n ? "true" : "false"));
    result.replaceChildren(...steps.map(step => {
      const row = document.createElement("div");
      const word = document.createElement("span");
      word.textContent = step.word;
      row.append(step.asm, word);
      return row;
    }));
    state.textContent = steps.length === 1 ?
      (n === 256 ? "One instruction. This is the last slot STUR can reach below x29." :
       "One instruction. The byte offset fits in the store.") :
      "Two instructions. Subtract " + n + " from x29, then store at that address.";
    panel.dataset.form = steps.length === 1 ? "single" : "pair";
  }
  bases.forEach(b => b.addEventListener("click", () => {
    distance.value = b.dataset.bytes;
    paint();
  }));
  distance.addEventListener("input", paint);
  paint();
  panel.hidden = false;
}

if (typeof document !== "undefined") displaySlotExperiment();
if (typeof module !== "undefined") module.exports = { storeAt };
