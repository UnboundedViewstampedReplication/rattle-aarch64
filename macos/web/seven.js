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

  // Build the link locally. Only the two public functions go to Compiler Explorer.
  const source = document.getElementById("cpp").textContent;
  const compilers = [{id: "arm64g1520", options: "-std=c++17 -O2"}];
  const sessions = [{id: 1, language: "c++", compilers, source}];
  const encoded = encodeURIComponent(btoa(JSON.stringify({sessions})));
  for (const link of document.querySelectorAll("[data-explorer]")) {
    link.href = "https://godbolt.org/clientstate/" + encoded;
    link.hidden = false;
  }
})();
