// SPDX-License-Identifier: Apache-2.0
(() => {
  // Select the objects once, while both integers are 7.
  const a = {value: 7};
  const b = {value: 7};
  const first = a.value < b.value ? b : a;
  const second = a.value > b.value ? a : b;

  // The URL contains values *after* binding. Never compare them again.
  const params = new URLSearchParams(location.search);
  const digit = key => params.getAll(key).length === 1 && /^[0-9]$/.test(params.get(key));
  if (digit("a") && digit("b")) {
    a.value = Number(params.get("a"));
    b.value = Number(params.get("b"));
  }
  const home = document.querySelector('link[rel="canonical"]').href;
  const clearLink = linkControl("case", () => home + "?a=" + a.value + "&b=" + b.value, "Pair");
  const buttons = document.querySelectorAll("[data-delta]");
  const objects = {a, b};
  function render() {
    clearLink();
    const atStart = a.value === 7 && b.value === 7;
    document.getElementById("question").hidden = !atStart;
    document.getElementById("changed").hidden = atStart;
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

  // Encode the public examples locally. No user input goes into these links.
  function explorer(selector, sourceId, language, id, options) {
    const source = document.getElementById(sourceId).textContent;
    const sessions = [{id: 1, language, compilers: [{id, options}], source}];
    const encoded = encodeURIComponent(btoa(JSON.stringify({sessions})));
    for (const link of document.querySelectorAll(selector)) {
      link.href = "https://godbolt.org/clientstate/" + encoded;
      link.hidden = false;
    }
  }
  explorer("[data-explorer]", "cpp", "c++", "arm64g1520", "-std=c++17 -O2");
  explorer("[data-explorer-c]", "unsigned-max", "c", "carm64g1520", "-std=c99 -O2");
})();
