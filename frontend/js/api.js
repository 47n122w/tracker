// API helper using relative paths so the app works under any URL prefix (e.g. /tracker/).

async function request(path, options = {}) {
  const res = await fetch(path, {
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
    ...options,
  });

  const isJson = (res.headers.get("content-type") || "").includes("application/json");
  const body = isJson ? await res.json() : null;

  if (!res.ok) {
    const details = body && Array.isArray(body.details) ? ` ${body.details.join(" ")}` : "";
    const msg = (body && body.error ? body.error : `Request failed (${res.status})`) + details;
    throw new Error(msg);
  }

  return body;
}

export function fetchDashboard(dateStr) {
  const qs = dateStr ? `?date=${encodeURIComponent(dateStr)}` : "";
  return request(`./api/dashboard${qs}`);
}

export function submitEntries(dateStr, entries) {
  return request("./api/entries", {
    method: "POST",
    body: JSON.stringify({ date: dateStr, entries }),
  });
}

export function fetchHistory(months = 6, endDate = "") {
  const params = new URLSearchParams({ months: String(months) });
  if (endDate) params.set("date", endDate);
  return request(`./api/history?${params.toString()}`);
}

export function fetchHabits(includeArchived = true) {
  return request(`./api/habits?include_archived=${includeArchived ? "true" : "false"}`);
}

export function createHabit(payload) {
  return request("./api/habits", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateHabit(habitId, payload) {
  return request(`./api/habits/${habitId}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function archiveHabit(habitId) {
  return request(`./api/habits/${habitId}/archive`, {
    method: "POST",
  });
}

export function restoreHabit(habitId) {
  return request(`./api/habits/${habitId}/restore`, {
    method: "POST",
  });
}
