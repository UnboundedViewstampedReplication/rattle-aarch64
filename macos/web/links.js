// SPDX-License-Identifier: Apache-2.0
"use strict";

// Share only a URL constructed by the experiment. Keep a manual copy fallback.
function linkControl(id, text, label) {
  const button = document.getElementById(id + "-link");
  const field = document.getElementById(id + "-url");
  const status = document.getElementById(id + "-status");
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
