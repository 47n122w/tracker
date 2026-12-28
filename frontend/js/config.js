import { archiveHabit, createHabit, fetchHabits, restoreHabit, updateHabit } from "./api.js";
import { escapeHtml, formatNum } from "./util.js";

export function createConfigTab({ showToast, onChanged }) {
  const addBtn = document.getElementById("config-add-btn");
  const formCard = document.getElementById("config-form-card");
  const formTitle = document.getElementById("config-form-title");
  const form = document.getElementById("habit-form");
  const cancelBtn = document.getElementById("config-cancel-btn");
  const resetBtn = document.getElementById("config-reset-btn");
  const saveBtn = document.getElementById("config-save-btn");
  const formError = document.getElementById("config-form-error");

  const idInput = document.getElementById("habit-id");
  const nameInput = document.getElementById("habit-name");
  const typeSelect = document.getElementById("habit-type");
  const unitInput = document.getElementById("habit-unit");
  const targetInput = document.getElementById("habit-target");
  const incInput = document.getElementById("habit-increment");
  const minInput = document.getElementById("habit-min-rec");
  const maxInput = document.getElementById("habit-max-rec");
  const typeHint = document.getElementById("habit-type-hint");

  const activeList = document.getElementById("config-active-list");
  const emptyEl = document.getElementById("config-empty");
  const archivedSection = document.getElementById("archived-section");
  const archivedCount = document.getElementById("archived-count");
  const archivedList = document.getElementById("config-archived-list");

  function syncTypeUI() {
    const isNeg = typeSelect.value === "negative";
    if (isNeg) {
      minInput.value = "0";
      minInput.disabled = true;
      typeHint.textContent =
        "Negative habits track staying at or under your target (minimum recommendation is locked to 0).";
    } else {
      minInput.disabled = false;
      typeHint.textContent =
        "Positive habits track meeting or exceeding your target. Updating the target preserves historical target lines.";
    }
  }

  function showForm(habit = null) {
    formError.hidden = true;
    formCard.hidden = false;

    if (habit) {
      formTitle.textContent = `Edit "${habit.name}"`;
      idInput.value = String(habit.id);
      nameInput.value = habit.name;
      typeSelect.value = habit.habit_type;
      unitInput.value = habit.unit;
      targetInput.value = String(habit.target_value);
      incInput.value = String(habit.increment);
      minInput.value = String(habit.min_recommendation);
      maxInput.value = String(habit.max_recommendation);
      saveBtn.textContent = "Update Habit";
    } else {
      formTitle.textContent = "Add Habit";
      form.reset();
      idInput.value = "";
      typeSelect.value = "positive";
      minInput.value = "0";
      saveBtn.textContent = "Save Habit";
    }

    syncTypeUI();
    nameInput.focus();
  }

  function hideForm() {
    formCard.hidden = true;
    formError.hidden = true;
    form.reset();
    idInput.value = "";
  }

  function buildHabitCard(habit, isArchived) {
    const card = document.createElement("article");
    card.className = isArchived ? "card config-card archived-card" : "card config-card";
    const isNeg = habit.habit_type === "negative";
    const badgeClass = isNeg ? "badge-negative" : "badge-positive";
    const badgeText = isNeg ? "Limit" : "Goal";
    const targetPrefix = isNeg ? "≤ " : "≥ ";

    card.innerHTML = `
      <div class="config-info">
        <div class="habit-title-group">
          <span class="habit-name">${escapeHtml(habit.name)}</span>
          <span class="badge ${badgeClass}">${badgeText}</span>
          <span class="badge badge-unit">${escapeHtml(habit.unit)}</span>
        </div>
        <div class="config-meta">
          Target ${targetPrefix}${formatNum(habit.target_value)} · Step ${formatNum(habit.increment)} · Rec range ${formatNum(habit.min_recommendation)}–${formatNum(habit.max_recommendation)}
        </div>
      </div>
      <div class="config-actions">
        ${
          isArchived
            ? `<button type="button" class="btn btn-primary btn-sm js-restore">Restore</button>`
            : `<button type="button" class="btn btn-secondary btn-sm js-edit">Edit</button>
               <button type="button" class="btn btn-danger-outline btn-sm js-archive">Archive</button>`
        }
      </div>
    `;

    if (isArchived) {
      card.querySelector(".js-restore").addEventListener("click", async () => {
        try {
          await restoreHabit(habit.id);
          showToast(`Restored "${habit.name}".`, "success");
          await load();
          if (onChanged) onChanged();
        } catch (err) {
          showToast(err.message || "Could not restore habit.", "error");
        }
      });
    } else {
      card.querySelector(".js-edit").addEventListener("click", () => showForm(habit));
      card.querySelector(".js-archive").addEventListener("click", async () => {
        const ok = window.confirm(
          `Archive "${habit.name}"? All historical data will be kept and you can restore it anytime.`
        );
        if (!ok) return;
        try {
          await archiveHabit(habit.id);
          showToast(`Archived "${habit.name}".`, "success");
          await load();
          if (onChanged) onChanged();
        } catch (err) {
          showToast(err.message || "Could not archive habit.", "error");
        }
      });
    }

    return card;
  }

  async function load() {
    try {
      const data = await fetchHabits(true);
      const all = data.habits || [];
      const active = all.filter((h) => !h.archived);
      const archived = all.filter((h) => h.archived);

      activeList.innerHTML = "";
      archivedList.innerHTML = "";

      emptyEl.hidden = active.length > 0;
      for (const h of active) {
        activeList.appendChild(buildHabitCard(h, false));
      }

      archivedSection.hidden = archived.length === 0;
      archivedCount.textContent = String(archived.length);
      for (const h of archived) {
        archivedList.appendChild(buildHabitCard(h, true));
      }
    } catch (err) {
      showToast(err.message || "Failed to load configuration.", "error");
    }
  }

  typeSelect.addEventListener("change", syncTypeUI);
  addBtn.addEventListener("click", () => showForm(null));
  cancelBtn.addEventListener("click", hideForm);
  resetBtn.addEventListener("click", hideForm);

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    formError.hidden = true;

    const payload = {
      name: nameInput.value.trim(),
      habit_type: typeSelect.value,
      unit: unitInput.value.trim(),
      target_value: Number(targetInput.value),
      increment: Number(incInput.value),
      min_recommendation: typeSelect.value === "negative" ? 0 : Number(minInput.value),
      max_recommendation: Number(maxInput.value),
    };

    if (!payload.name || !payload.unit) {
      formError.textContent = "Name and unit are required.";
      formError.hidden = false;
      return;
    }
    if (!Number.isFinite(payload.increment) || payload.increment <= 0) {
      formError.textContent = "Allowed increment must be greater than 0.";
      formError.hidden = false;
      return;
    }
    if (payload.max_recommendation < payload.min_recommendation) {
      formError.textContent = "Maximum recommendation must be >= minimum recommendation.";
      formError.hidden = false;
      return;
    }

    saveBtn.disabled = true;
    try {
      const existingId = idInput.value ? Number(idInput.value) : null;
      if (existingId) {
        await updateHabit(existingId, payload);
        showToast(`Updated "${payload.name}".`, "success");
      } else {
        await createHabit(payload);
        showToast(`Created "${payload.name}".`, "success");
      }
      hideForm();
      await load();
      if (onChanged) onChanged();
    } catch (err) {
      formError.textContent = err.message || "Could not save habit.";
      formError.hidden = false;
    } finally {
      saveBtn.disabled = false;
    }
  });

  return { load, openNewForm: () => showForm(null) };
}
