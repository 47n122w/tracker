import { createConfigTab } from "./config.js";
import { createDisplayTab } from "./display.js";
import { createEntryTab } from "./entry.js";

const toastEl = document.getElementById("toast");
let toastTimer = null;

function showToast(message, kind = "info") {
  if (toastTimer) clearTimeout(toastTimer);
  toastEl.textContent = message;
  toastEl.className = `toast ${kind === "success" ? "toast-success" : kind === "error" ? "toast-error" : ""}`;
  toastEl.hidden = false;
  toastTimer = setTimeout(() => {
    toastEl.hidden = true;
  }, 3200);
}

const tabButtons = Array.from(document.querySelectorAll(".tab-btn"));
const tabPanels = {
  entry: document.getElementById("tab-entry"),
  display: document.getElementById("tab-display"),
  config: document.getElementById("tab-config"),
};

let activeTab = "entry";
let displayDirty = true;
let configDirty = true;

const entryTab = createEntryTab({
  showToast,
  onSaved: () => {
    displayDirty = true;
  },
  goToConfig: () => {
    switchTab("config");
    configTab.openNewForm();
  },
});

const displayTab = createDisplayTab({ showToast });

const configTab = createConfigTab({
  showToast,
  onChanged: () => {
    displayDirty = true;
    entryTab.load(true);
  },
});

function switchTab(name) {
  activeTab = name;
  for (const btn of tabButtons) {
    const selected = btn.dataset.tab === name;
    btn.classList.toggle("active", selected);
    btn.setAttribute("aria-selected", selected ? "true" : "false");
  }
  for (const [key, panel] of Object.entries(tabPanels)) {
    panel.hidden = key !== name;
    panel.classList.toggle("active", key === name);
  }

  if (name === "entry") {
    entryTab.load(true);
  } else if (name === "display" && displayDirty) {
    displayDirty = false;
    displayTab.load();
  } else if (name === "config" && configDirty) {
    configDirty = false;
    configTab.load();
  }
}

for (const btn of tabButtons) {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
}

// Initial load: Data Entry tab is default per specification.
entryTab.load(false);
