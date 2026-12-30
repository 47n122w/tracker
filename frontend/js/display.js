import { fetchDashboard, fetchHistory } from "./api.js";
import { escapeHtml, formatNum, shortDayLabel, shortMonthDay } from "./util.js";

const STATUS_HEX = {
  green: "#1e9e62",
  yellow: "#d39618",
  red: "#d44747",
};

function getChartColors() {
  const styles = getComputedStyle(document.documentElement);
  const read = (name, fallback) => styles.getPropertyValue(name).trim() || fallback;
  return {
    green: read("--green", STATUS_HEX.green),
    yellow: read("--yellow", STATUS_HEX.yellow),
    red: read("--red", STATUS_HEX.red),
    mean: read("--chart-mean", "#3b556e"),
    band: read("--chart-band", "rgba(59, 85, 110, 0.16)"),
    target: read("--chart-target", "#0e6f7a"),
    textMuted: read("--text-muted", "#5b6878"),
    grid: read("--chart-grid", "rgba(23, 33, 43, 0.06)"),
  };
}

export function createDisplayTab({ showToast }) {
  const refreshBtn = document.getElementById("display-refresh-btn");
  const gridContainer = document.getElementById("grid-container");
  const recList = document.getElementById("recommendations-list");
  const chartsContainer = document.getElementById("charts-container");
  const emptyEl = document.getElementById("display-empty");
  const gridCard = gridContainer.closest(".card");
  const recCard = recList.closest(".card");
  const chartsHeading = document.querySelector(".charts-heading");

  let chartInstances = [];

  function destroyCharts() {
    for (const chart of chartInstances) {
      chart.destroy();
    }
    chartInstances = [];
  }

  function renderGrid(data) {
    const habits = data.habits || [];
    const dates = data.grid_dates || [];
    if (habits.length === 0) {
      gridContainer.innerHTML = "";
      return;
    }

    const headCells = dates
      .map((d) => {
        const { dow, day } = shortDayLabel(d);
        return `<th title="${escapeHtml(d)}">${dow}<br/>${day}</th>`;
      })
      .join("");

    const bodyRows = habits
      .map((h) => {
        const squares = h.last_8_days
          .map((cell) => {
            const title = `${h.name} · ${cell.date}: ${formatNum(cell.value)} / ${formatNum(cell.target)} ${h.unit}`;
            return `<td><span class="status-square status-${cell.status}" title="${escapeHtml(title)}"></span></td>`;
          })
          .join("");
        return `<tr><td class="name-col">${escapeHtml(h.name)}</td>${squares}</tr>`;
      })
      .join("");

    gridContainer.innerHTML = `
      <table class="status-grid">
        <thead>
          <tr><th class="name-col">Habit</th>${headCells}</tr>
        </thead>
        <tbody>${bodyRows}</tbody>
      </table>
    `;
  }

  function renderRecommendations(data) {
    const habits = data.habits || [];
    if (habits.length === 0) {
      recList.innerHTML = "";
      return;
    }

    recList.innerHTML = habits
      .map((h) => {
        const isNeg = h.habit_type === "negative";
        const weeklyPct =
          h.weekly_target > 0
            ? Math.min(100, Math.round((h.rolling_7_day_total / h.weekly_target) * 100))
            : 0;

        let barClass = "status-green";
        let highlightText = "";
        let highlightClass = "";

        if (isNeg) {
          if (h.rolling_7_day_total > h.weekly_target * 1.2) {
            barClass = "status-red";
            highlightClass = "warn";
          } else if (h.rolling_7_day_total > h.weekly_target) {
            barClass = "status-yellow";
          }
          highlightText =
            h.remaining_today > 0
              ? `${formatNum(h.remaining_today)} ${escapeHtml(h.unit)} left under limit`
              : "Limit reached for today";
        } else {
          if (h.rolling_7_day_total >= h.weekly_target) {
            barClass = "status-green";
            highlightClass = "done";
          } else if (h.rolling_7_day_total >= h.weekly_target * 0.8) {
            barClass = "status-yellow";
          } else {
            barClass = "status-red";
          }
          highlightText =
            h.remaining_today > 0
              ? `${formatNum(h.remaining_today)} ${escapeHtml(h.unit)} to go today`
              : "Today's goal met!";
          if (h.remaining_today === 0) highlightClass = "done";
        }

        return `
          <div class="rec-item">
            <div class="rec-top">
              <span class="rec-name">${escapeHtml(h.name)}</span>
              <span class="rec-highlight ${highlightClass}">${highlightText}</span>
            </div>
            <div class="progress-track">
              <div class="progress-fill ${barClass}" style="width: ${weeklyPct}%"></div>
            </div>
            <div class="rec-meta">
              <span>7-day: ${formatNum(h.rolling_7_day_total)} / ${formatNum(h.weekly_target)} ${escapeHtml(h.unit)}</span>
              <span>Today rec: ${formatNum(h.recommended_today)} (logged ${formatNum(h.today_total)})</span>
            </div>
          </div>
        `;
      })
      .join("");
  }

  function renderCharts(historyData) {
    destroyCharts();
    chartsContainer.innerHTML = "";

    const seriesList = historyData.habits || [];
    if (seriesList.length === 0) return;

    if (typeof window.Chart === "undefined") {
      chartsContainer.innerHTML = `<div class="card empty-state">Chart.js failed to load.</div>`;
      return;
    }

    const colors = getChartColors();

    for (const item of seriesList) {
      const { habit, points } = item;
      const card = document.createElement("article");
      card.className = "card chart-card";
      card.innerHTML = `
        <div class="card-title-row">
          <h3>${escapeHtml(habit.name)}</h3>
          <span class="muted-label">${escapeHtml(habit.unit)} · ${habit.habit_type === "negative" ? "limit" : "goal"}</span>
        </div>
        <div class="chart-canvas-wrap">
          <canvas></canvas>
        </div>
      `;
      chartsContainer.appendChild(card);

      const canvas = card.querySelector("canvas");
      const labels = points.map((p) => p.date);
      const values = points.map((p) => p.value);
      const dotColors = points.map((p) => STATUS_HEX[p.status] || colors.green);
      const means = points.map((p) => p.rolling_mean);
      const sdLow = points.map((p) => p.rolling_sd_low);
      const sdHigh = points.map((p) => p.rolling_sd_high);
      const targets = points.map((p) => p.target);

      const chart = new window.Chart(canvas, {
        type: "line",
        data: {
          labels,
          datasets: [
            {
              label: "±0.5 SD low",
              data: sdLow,
              borderColor: "transparent",
              backgroundColor: "transparent",
              pointRadius: 0,
              pointHoverRadius: 0,
              borderWidth: 0,
              tension: 0.2,
              order: 4,
            },
            {
              label: "±0.5 SD band",
              data: sdHigh,
              borderColor: "transparent",
              backgroundColor: colors.band,
              fill: "-1",
              pointRadius: 0,
              pointHoverRadius: 0,
              borderWidth: 0,
              tension: 0.2,
              order: 3,
            },
            {
              label: "14-day mean",
              data: means,
              borderColor: colors.mean,
              borderWidth: 1.5,
              pointRadius: 0,
              pointHoverRadius: 3,
              fill: false,
              tension: 0.2,
              order: 2,
            },
            {
              label: "Target",
              data: targets,
              borderColor: colors.target,
              borderWidth: 1.4,
              borderDash: [5, 4],
              stepped: true,
              pointRadius: 0,
              pointHoverRadius: 0,
              fill: false,
              order: 2,
            },
            {
              label: "Daily",
              data: values,
              showLine: false,
              pointRadius: 2.8,
              pointHoverRadius: 5,
              pointBackgroundColor: dotColors,
              pointBorderColor: dotColors,
              pointBorderWidth: 0,
              order: 1,
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          animation: false,
          interaction: {
            mode: "index",
            intersect: false,
          },
          plugins: {
            legend: {
              display: false,
            },
            tooltip: {
              filter: (ctx) => ctx.datasetIndex >= 2,
              callbacks: {
                title: (items) => (items.length ? items[0].label : ""),
                label: (ctx) => {
                  const idx = ctx.dataIndex;
                  const pt = points[idx];
                  if (ctx.dataset.label === "Daily") {
                    return `Actual: ${formatNum(pt.value)} ${habit.unit} (${pt.status})`;
                  }
                  if (ctx.dataset.label === "Target") {
                    return `Target: ${formatNum(pt.target)} ${habit.unit}`;
                  }
                  if (ctx.dataset.label === "14-day mean") {
                    return `14d mean: ${formatNum(pt.rolling_mean)} (±0.5 SD: ${formatNum(pt.rolling_sd_low)}–${formatNum(pt.rolling_sd_high)})`;
                  }
                  return `${ctx.dataset.label}: ${formatNum(ctx.parsed.y)}`;
                },
              },
            },
          },
          scales: {
            x: {
              ticks: {
                maxTicksLimit: 7,
                color: colors.textMuted,
                font: { size: 11 },
                callback(val) {
                  const label = this.getLabelForValue(val);
                  return label ? shortMonthDay(label) : "";
                },
              },
              grid: {
                display: false,
              },
            },
            y: {
              beginAtZero: true,
              ticks: {
                color: colors.textMuted,
                font: { size: 11 },
                maxTicksLimit: 6,
              },
              grid: {
                color: colors.grid,
              },
            },
          },
        },
      });

      chartInstances.push(chart);
    }
  }

  function updateTheme() {
    if (chartInstances.length === 0) return;
    const colors = getChartColors();
    for (const chart of chartInstances) {
      if (chart.data.datasets[1]) {
        chart.data.datasets[1].backgroundColor = colors.band;
      }
      if (chart.data.datasets[2]) {
        chart.data.datasets[2].borderColor = colors.mean;
      }
      if (chart.data.datasets[3]) {
        chart.data.datasets[3].borderColor = colors.target;
      }
      if (chart.options.scales && chart.options.scales.x && chart.options.scales.x.ticks) {
        chart.options.scales.x.ticks.color = colors.textMuted;
      }
      if (chart.options.scales && chart.options.scales.y) {
        if (chart.options.scales.y.ticks) chart.options.scales.y.ticks.color = colors.textMuted;
        if (chart.options.scales.y.grid) chart.options.scales.y.grid.color = colors.grid;
      }
      chart.update("none");
    }
  }

  async function load() {
    try {
      const [dashboard, history] = await Promise.all([
        fetchDashboard(""),
        fetchHistory(6, ""),
      ]);
      const hasHabits = dashboard.habits && dashboard.habits.length > 0;
      emptyEl.hidden = hasHabits;
      gridCard.hidden = !hasHabits;
      recCard.hidden = !hasHabits;
      chartsHeading.hidden = !hasHabits;
      if (!hasHabits) {
        destroyCharts();
        chartsContainer.innerHTML = "";
        return;
      }
      renderGrid(dashboard);
      renderRecommendations(dashboard);
      renderCharts(history);
    } catch (err) {
      showToast(err.message || "Failed to load display data.", "error");
    }
  }

  refreshBtn.addEventListener("click", load);

  return { load, updateTheme };
}
