import { fetchDashboard, submitEntries } from "./api.js";
import { cleanNum, escapeHtml, formatNum, isValidIncrement, localTodayIso } from "./util.js";

export function createEntryTab({ showToast, onSaved, goToConfig }) {
  const dateInput = document.getElementById("entry-date");
  const pastBanner = document.getElementById("entry-past-banner");
  const listEl = document.getElementById("entry-list");
  const emptyEl = document.getElementById("entry-empty");
  const actionBar = document.getElementById("entry-action-bar");
  const clearBtn = document.getElementById("entry-clear-btn");
  const submitBtn = document.getElementById("entry-submit-btn");
  const goConfigBtn = document.getElementById("entry-go-config");

  let currentData = null;
  let draftValues = new Map(); // habit_id -> string input
  let serverToday = localTodayIso();

  dateInput.value = serverToday;

  function updateBanner() {
    const selected = dateInput.value || serverToday;
    if (selected !== serverToday) {
      pastBanner.textContent = `Logging entries for ${selected} (not today, ${serverToday}).`;
      pastBanner.hidden = false;
    } else {
      pastBanner.hidden = true;
    }
  }

  function updateSubmitState() {
    if (!currentData || currentData.habits.length === 0) {
      submitBtn.disabled = true;
      clearBtn.disabled = true;
      submitBtn.textContent = "Submit Changes";
      return;
    }

    let pendingCount = 0;
    let hasError = false;

    for (const h of currentData.habits) {
      const raw = (draftValues.get(h.id) || "").trim();
      if (raw === "") continue;
      if (!isValidIncrement(raw, h.increment)) {
        hasError = true;
      } else if (Number(raw) !== 0) {
        pendingCount += 1;
      }
    }

    clearBtn.disabled = pendingCount === 0 && !hasError;
    submitBtn.disabled = pendingCount === 0 || hasError;
    submitBtn.textContent =
      pendingCount > 0 ? `Submit Changes (${pendingCount})` : "Submit Changes";
  }

  function refreshCardPreview(habit, cardEl) {
    const raw = (draftValues.get(habit.id) || "").trim();
    const errorEl = cardEl.querySelector(".inline-error");
    const previewEl = cardEl.querySelector(".js-new-total");
    const valid = isValidIncrement(raw, habit.increment);

    cardEl.classList.remove("has-error", "has-change");
    if (!valid) {
      cardEl.classList.add("has-error");
      errorEl.textContent = `Must be a multiple of ${formatNum(habit.increment)} (negatives allowed).`;
      errorEl.hidden = false;
      previewEl.textContent = "—";
      previewEl.classList.remove("preview-changed");
    } else {
      errorEl.hidden = true;
      const delta = raw === "" ? 0 : Number(raw);
      const nextTotal = cleanNum(habit.today_total + delta);
      previewEl.textContent = `${formatNum(nextTotal)}`;
      if (delta !== 0) {
        cardEl.classList.add("has-change");
        previewEl.classList.add("preview-changed");
      } else {
        previewEl.classList.remove("preview-changed");
      }
    }

    updateSubmitState();
  }

  function render() {
    updateBanner();
    const habits = currentData ? currentData.habits : [];

    if (habits.length === 0) {
      listEl.innerHTML = "";
      emptyEl.hidden = false;
      actionBar.hidden = true;
      return;
    }

    emptyEl.hidden = true;
    actionBar.hidden = false;
    listEl.innerHTML = "";

    for (const h of habits) {
      const card = document.createElement("article");
      card.className = "card entry-card";
      card.dataset.habitId = String(h.id);

      const isNeg = h.habit_type === "negative";
      const typeLabel = isNeg ? "Limit" : "Goal";
      const typeClass = isNeg ? "badge-negative" : "badge-positive";
      const targetPrefix = isNeg ? "≤ " : "≥ ";
      const savedDraft = draftValues.get(h.id) || "";

      card.innerHTML = `
        <div class="entry-top">
          <div class="habit-title-group">
            <span class="habit-name">${escapeHtml(h.name)}</span>
            <span class="badge ${typeClass}">${typeLabel}</span>
            <span class="badge badge-unit">${escapeHtml(h.unit)}</span>
          </div>
          <span class="entry-target">Target: ${targetPrefix}${formatNum(h.target_value)}</span>
        </div>
        <div class="entry-metrics">
          <div class="metric">
            <span class="metric-label">Day total</span>
            <span class="metric-value">${formatNum(h.today_total)}</span>
          </div>
          <div class="metric">
            <span class="metric-label">Trailing 7d</span>
            <span class="metric-value">${formatNum(h.rolling_7_day_total)}</span>
          </div>
          <div class="metric">
            <span class="metric-label">New total</span>
            <span class="metric-value js-new-total">${formatNum(h.today_total)}</span>
          </div>
        </div>
        <div class="delta-row">
          <button type="button" class="stepper-btn js-step-down" aria-label="Subtract ${formatNum(h.increment)} ${escapeHtml(h.unit)}">
            −${formatNum(h.increment)}
          </button>
          <input
            type="text"
            inputmode="decimal"
            class="delta-input js-delta-input"
            placeholder="0 (step ${formatNum(h.increment)})"
            value="${escapeHtml(savedDraft)}"
            aria-label="Increment for ${escapeHtml(h.name)}"
          />
          <button type="button" class="stepper-btn js-step-up" aria-label="Add ${formatNum(h.increment)} ${escapeHtml(h.unit)}">
            +${formatNum(h.increment)}
          </button>
        </div>
        <div class="inline-error" hidden></div>
      `;

      const input = card.querySelector(".js-delta-input");
      const downBtn = card.querySelector(".js-step-down");
      const upBtn = card.querySelector(".js-step-up");

      const applyStep = (dir) => {
        const curRaw = (draftValues.get(h.id) || "").trim();
        const curVal = curRaw === "" || Number.isNaN(Number(curRaw)) ? 0 : Number(curRaw);
        const nextVal = cleanNum(curVal + dir * h.increment);
        const nextStr = nextVal === 0 ? "" : String(nextVal);
        draftValues.set(h.id, nextStr);
        input.value = nextStr;
        refreshCardPreview(h, card);
      };

      downBtn.addEventListener("click", () => applyStep(-1));
      upBtn.addEventListener("click", () => applyStep(1));
      input.addEventListener("input", () => {
        draftValues.set(h.id, input.value);
        refreshCardPreview(h, card);
      });

      listEl.appendChild(card);
      refreshCardPreview(h, card);
    }

    updateSubmitState();
  }

  async function load(preserveDrafts = false) {
    try {
      const selectedDate = dateInput.value || localTodayIso();
      const data = await fetchDashboard(selectedDate);
      serverToday = data.today || serverToday;
      currentData = data;
      if (!preserveDrafts) {
        draftValues.clear();
      }
      render();
    } catch (err) {
      showToast(err.message || "Failed to load habits.", "error");
    }
  }

  dateInput.addEventListener("change", () => load(false));

  clearBtn.addEventListener("click", () => {
    draftValues.clear();
    render();
  });

  submitBtn.addEventListener("click", async () => {
    if (!currentData) return;
    const entries = [];
    for (const h of currentData.habits) {
      const raw = (draftValues.get(h.id) || "").trim();
      if (raw === "") continue;
      if (!isValidIncrement(raw, h.increment)) {
        showToast(`Fix invalid entry for ${h.name}.`, "error");
        return;
      }
      const val = Number(raw);
      if (val !== 0) {
        entries.push({ habit_id: h.id, value: val });
      }
    }
    if (entries.length === 0) return;

    submitBtn.disabled = true;
    try {
      const targetDate = dateInput.value || serverToday;
      const res = await submitEntries(targetDate, entries);
      draftValues.clear();
      await load(false);
      showToast(`Saved ${res.saved} ${res.saved === 1 ? "entry" : "entries"} for ${res.entry_date}.`, "success");
      if (onSaved) onSaved();
    } catch (err) {
      showToast(err.message || "Could not save entries.", "error");
      updateSubmitState();
    }
  });

  goConfigBtn.addEventListener("click", () => {
    if (goToConfig) goToConfig();
  });

  return { load };
}
