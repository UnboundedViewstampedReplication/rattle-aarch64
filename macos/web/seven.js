// SPDX-License-Identifier: Apache-2.0
(() => {
  // Select the objects once, while both integers are 7.
  const a = {value: 7};
  const b = {value: 7};
  const first = a.value < b.value ? b : a;
  const second = a.value > b.value ? a : b;

  const buttons = document.querySelectorAll("[data-delta]");
  const objects = {a, b};
  function render() {
    for (const [name, object] of Object.entries({a, b, first, second})) {
      document.getElementById(name).textContent = object.value;
    }
    for (const button of buttons) {
      const next = objects[button.dataset.name].value + Number(button.dataset.delta);
      button.disabled = next < 0 || next > 9;
    }
  }

  for (const button of buttons) {
    button.addEventListener("click", () => {
      objects[button.dataset.name].value += Number(button.dataset.delta);
      render();
    });
  }
  document.getElementById("reset").addEventListener("click", () => {
    a.value = b.value = 7;
    render();
  });
  render();
  document.getElementById("instrument").hidden = false;
})();
