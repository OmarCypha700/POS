"use strict";

(async () => {
  const desktop = window.acposDesktop;
  const form = document.getElementById("form");
  const address = document.getElementById("address");
  const fingerprint = document.getElementById("fingerprint");
  const localOnly = document.getElementById("local-only");
  const hint = document.getElementById("address-hint");
  const problem = document.getElementById("problem");
  const connectButton = document.getElementById("connect");
  const cancelButton = document.getElementById("cancel");

  if (!desktop?.setup) {
    problem.textContent = "This page only works inside the Alfa Calix POS desktop app.";
    problem.hidden = false;
    connectButton.disabled = true;
    return;
  }

  function mode() {
    return form.elements.mode.value;
  }

  function showMode() {
    const local = mode() === "local";
    localOnly.hidden = !local;
    address.placeholder = local ? "https://pos-server.local" : "https://shop.example.com";
    hint.textContent = local
      ? "The address on the local server's setup page. Starts with https://"
      : "Starts with https://";
  }

  const current = await desktop.setup.current();
  if (current.mode) {
    form.elements.mode.value = current.mode;
    address.value = current.origin;
  }
  if (!current.first) cancelButton.hidden = false;
  showMode();

  for (const radio of form.elements.mode) radio.addEventListener("change", showMode);
  cancelButton.addEventListener("click", () => desktop.setup.cancel());

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    problem.hidden = true;
    connectButton.disabled = true;
    connectButton.textContent = "Connecting…";
    try {
      const result = await desktop.setup.connect({
        mode: mode(),
        address: address.value.trim(),
        fingerprint: fingerprint.value,
      });
      if (result?.problem) {
        problem.textContent = result.problem;
        problem.hidden = false;
      }
    } catch {
      problem.textContent = "Something went wrong. Try again.";
      problem.hidden = false;
    } finally {
      connectButton.disabled = false;
      connectButton.textContent = "Connect";
    }
  });
})();
