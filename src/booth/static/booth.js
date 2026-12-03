(function () {
  "use strict";

  const distros = JSON.parse(document.getElementById("booth-data").textContent);
  const distroById = new Map(distros.map((d) => [d.id, d]));

  const navButtons = Array.from(document.querySelectorAll(".distro-btn"));
  const titleEl = document.getElementById("distro-title");
  const subtitleEl = document.getElementById("distro-subtitle");
  const flavorSelectorEl = document.getElementById("flavor-selector");
  const bulletsEl = document.getElementById("flavor-bullets");
  const screenshotEl = document.getElementById("flavor-screenshot");
  const launchBtn = document.getElementById("launch-btn");
  const launchBtnLabel = document.getElementById("launch-btn-label");
  const resetBtn = document.getElementById("reset-btn");
  const statusPill = document.getElementById("active-status");
  const statusText = document.getElementById("active-status-text");
  const feedbackEl = document.getElementById("action-feedback");

  const confirmDialog = document.getElementById("confirm-dialog");
  const confirmTitle = document.getElementById("confirm-title");
  const confirmMessage = document.getElementById("confirm-message");
  const confirmOk = document.getElementById("confirm-ok");
  const confirmCancel = document.getElementById("confirm-cancel");

  let selectedDistro = distros[0];
  let selectedFlavor = selectedDistro.flavors[0];
  let activeId = null;
  let activeName = null;
  let busy = false;
  let pendingAction = null;

  function setFeedback(message) {
    if (!message) {
      feedbackEl.hidden = true;
      feedbackEl.textContent = "";
      return;
    }
    feedbackEl.textContent = message;
    feedbackEl.hidden = false;
  }

  function renderFlavor(flavor) {
    selectedFlavor = flavor;
    screenshotEl.src = flavor.screenshot_url;
    screenshotEl.alt = flavor.display_name + " preview";

    bulletsEl.replaceChildren();
    for (const text of flavor.bullets) {
      const li = document.createElement("li");
      li.className = "bullet-item";
      const icon = document.createElement("span");
      icon.className = "icon icon-check";
      icon.setAttribute("aria-hidden", "true");
      const label = document.createElement("span");
      label.textContent = text;
      li.append(icon, label);
      bulletsEl.append(li);
    }

    for (const btn of flavorSelectorEl.querySelectorAll(".flavor-btn")) {
      const isSelected = btn.dataset.flavorId === flavor.id;
      btn.classList.toggle("is-selected", isSelected);
      btn.setAttribute("aria-pressed", String(isSelected));
    }
    updateControls();
  }

  function renderDistro(distro) {
    selectedDistro = distro;
    titleEl.textContent = distro.name;
    subtitleEl.textContent = distro.subtitle;

    for (const btn of navButtons) {
      const isSelected = btn.dataset.distroId === distro.id;
      btn.classList.toggle("is-selected", isSelected);
      btn.setAttribute("aria-pressed", String(isSelected));
    }

    flavorSelectorEl.replaceChildren();
    if (distro.flavors.length <= 1) {
      flavorSelectorEl.classList.add("is-hidden");
    } else {
      flavorSelectorEl.classList.remove("is-hidden");
      for (const flavor of distro.flavors) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "flavor-btn";
        btn.dataset.flavorId = flavor.id;
        btn.textContent = flavor.name;
        btn.addEventListener("click", () => renderFlavor(flavor));
        flavorSelectorEl.append(btn);
      }
    }

    renderFlavor(distro.flavors[0]);
  }

  function updateControls() {
    if (activeId && activeName) {
      statusPill.classList.add("is-active");
      statusText.textContent = "Running: " + activeName;
    } else {
      statusPill.classList.remove("is-active");
      statusText.textContent = "Ready — pick a distribution to launch";
    }

    launchBtn.disabled = busy;
    resetBtn.disabled = busy || !activeId;
    if (busy) {
      launchBtnLabel.textContent = "Starting VM...";
    } else if (activeId === selectedFlavor.id) {
      launchBtnLabel.textContent = "Restart " + selectedFlavor.display_name;
    } else {
      launchBtnLabel.textContent = "Launch on main screen";
    }
  }

  function applyStatus(data) {
    activeId = data.active_id || null;
    activeName = data.active_name || null;
    updateControls();
  }

  async function pollStatus() {
    try {
      const res = await fetch("/api/status", { cache: "no-store" });
      if (res.ok) {
        applyStatus(await res.json());
      }
    } catch (_) {
      // Transient error during restart; next poll recovers.
    }
  }

  async function runApiPost(url) {
    busy = true;
    setFeedback("");
    updateControls();
    try {
      const res = await fetch(url, { method: "POST" });
      if (res.ok) {
        applyStatus(await res.json());
      } else if (res.status === 409) {
        setFeedback("A VM transition is already in progress. Please wait a moment.");
      } else {
        setFeedback("Could not start the selected distribution.");
      }
    } catch (_) {
      setFeedback("Lost connection to the booth controller.");
    } finally {
      busy = false;
      updateControls();
    }
  }

  function askConfirm(title, message, onConfirm) {
    pendingAction = onConfirm;
    confirmTitle.textContent = title;
    confirmMessage.textContent = message;
    confirmDialog.showModal();
  }

  confirmCancel.addEventListener("click", () => {
    pendingAction = null;
    confirmDialog.close();
  });

  confirmOk.addEventListener("click", () => {
    const action = pendingAction;
    pendingAction = null;
    confirmDialog.close();
    if (action) {
      action();
    }
  });

  for (const btn of navButtons) {
    btn.addEventListener("click", () => {
      const distro = distroById.get(btn.dataset.distroId);
      if (distro) {
        setFeedback("");
        renderDistro(distro);
      }
    });
  }

  // Bind initial flavor buttons rendered by Jinja2.
  for (const btn of flavorSelectorEl.querySelectorAll(".flavor-btn")) {
    btn.addEventListener("click", () => {
      const flavor = selectedDistro.flavors.find((f) => f.id === btn.dataset.flavorId);
      if (flavor) {
        renderFlavor(flavor);
      }
    });
  }

  launchBtn.addEventListener("click", () => {
    const target = selectedFlavor;
    const url = "/api/launch/" + encodeURIComponent(target.id);
    if (!activeId) {
      runApiPost(url);
      return;
    }
    if (activeId === target.id) {
      askConfirm(
        "Restart " + target.display_name + "?",
        "This will discard the current session and boot a fresh " + target.display_name + " VM.",
        () => runApiPost(url)
      );
      return;
    }
    askConfirm(
      "Switch to " + target.display_name + "?",
      activeName + " is currently running on the big screen. Switching will close it and start " + target.display_name + ".",
      () => runApiPost(url)
    );
  });

  resetBtn.addEventListener("click", () => {
    if (!activeId) return;
    askConfirm(
      "Reset " + activeName + "?",
      "This will discard all changes in the running VM and boot a clean " + activeName + " session.",
      () => runApiPost("/api/reset")
    );
  });

  pollStatus();
  window.setInterval(pollStatus, 2000);
})();
