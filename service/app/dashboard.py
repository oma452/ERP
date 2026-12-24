"""The what-if dashboard page, served by the API itself.

One self-contained HTML document: inline CSS and JavaScript, no external
assets, no CDN. The page reads ``GET /forecast`` once for the recommended
reorder levels and backtest scores, then posts the slider values to
``POST /simulate`` on every change and redraws the stock charts on canvas,
with stockout days marked.
"""
from __future__ import annotations

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Factory what-if simulator</title>
<style>
  :root { color-scheme: light dark; }
  body { font-family: system-ui, sans-serif; margin: 1.5rem auto; max-width: 980px; padding: 0 1rem; }
  h1 { font-size: 1.4rem; margin-bottom: 0.2rem; }
  .sub { opacity: 0.75; margin-top: 0; }
  .controls { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 0.8rem 1.4rem;
              border: 1px solid #8884; border-radius: 10px; padding: 1rem; margin: 1rem 0; }
  label { display: block; font-size: 0.85rem; margin-bottom: 0.25rem; }
  input[type=range] { width: 100%; }
  .value { font-weight: 600; }
  .cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 0.8rem; margin: 1rem 0; }
  .card { border: 1px solid #8884; border-radius: 10px; padding: 0.8rem; }
  .card .big { font-size: 1.35rem; font-weight: 700; }
  .card .label { font-size: 0.8rem; opacity: 0.75; }
  canvas { width: 100%; height: 220px; border: 1px solid #8884; border-radius: 10px; }
  table { border-collapse: collapse; margin: 0.6rem 0 1.2rem; }
  th, td { border: 1px solid #8884; padding: 0.35rem 0.7rem; text-align: right; font-size: 0.9rem; }
  th:first-child, td:first-child { text-align: left; }
  button { padding: 0.45rem 0.9rem; border-radius: 8px; cursor: pointer; }
  .note { font-size: 0.85rem; opacity: 0.8; }
  .error { color: #c0392b; font-weight: 600; }
</style>
</head>
<body>
<h1>Factory what-if simulator</h1>
<p class="sub">Synthetic seed, deterministic simulation. Move a slider: the page posts to
<code>POST /simulate</code> and redraws. Red dots are stockout days, the dashed line is the
reorder level.</p>

<div class="controls" id="controls">
  <div><label>Demand multiplier <span class="value" id="v-multiplier"></span></label>
    <input type="range" id="multiplier" min="0.2" max="3" step="0.1" value="1"></div>
  <div><label>Horizon (working days) <span class="value" id="v-days"></span></label>
    <input type="range" id="days" min="30" max="365" step="5" value="90"></div>
  <div><label>Lead time (days) <span class="value" id="v-lead"></span></label>
    <input type="range" id="lead" min="0" max="21" step="1" value="5"></div>
  <div><label>Film reorder level (kg) <span class="value" id="v-film-reorder"></span></label>
    <input type="range" id="film-reorder" min="0" max="2000" step="10" value="750"></div>
  <div><label>Ink reorder level (kg) <span class="value" id="v-ink-reorder"></span></label>
    <input type="range" id="ink-reorder" min="0" max="80" step="1" value="20"></div>
  <div><label>Film opening stock (kg) <span class="value" id="v-film-opening"></span></label>
    <input type="range" id="film-opening" min="0" max="3000" step="20" value="1400"></div>
  <div><label>Ink opening stock (kg) <span class="value" id="v-ink-opening"></span></label>
    <input type="range" id="ink-opening" min="0" max="150" step="1" value="45"></div>
  <div><label>Forecast recommendation</label>
    <button id="apply-recommended" type="button">Apply recommended reorder levels</button></div>
</div>

<p class="error" id="error"></p>
<div class="cards" id="cards"></div>
<div id="charts"></div>

<h2>Forecast and backtest</h2>
<div id="forecast"><p class="note">Loading /forecast ...</p></div>
<p class="note" id="assumptions"></p>

<script>
"use strict";
const $ = (id) => document.getElementById(id);
const FILM = "RM-FLM-030", INK = "RM-INK-BLK";
let recommended = {};

function params() {
  return {
    days: Number($("days").value),
    demand_multiplier: Number($("multiplier").value),
    lead_time_days: Number($("lead").value),
    reorder_levels: { [FILM]: Number($("film-reorder").value), [INK]: Number($("ink-reorder").value) },
    opening_stock: { [FILM]: Number($("film-opening").value), [INK]: Number($("ink-opening").value) }
  };
}

function showValues() {
  $("v-multiplier").textContent = "x" + Number($("multiplier").value).toFixed(1);
  $("v-days").textContent = $("days").value;
  $("v-lead").textContent = $("lead").value;
  $("v-film-reorder").textContent = $("film-reorder").value;
  $("v-ink-reorder").textContent = $("ink-reorder").value;
  $("v-film-opening").textContent = $("film-opening").value;
  $("v-ink-opening").textContent = $("ink-opening").value;
}

function drawChart(canvas, material) {
  const ratio = window.devicePixelRatio || 1;
  const width = canvas.clientWidth, height = canvas.clientHeight;
  canvas.width = width * ratio; canvas.height = height * ratio;
  const ctx = canvas.getContext("2d");
  ctx.scale(ratio, ratio);
  const rows = material.daily;
  const pad = { left: 46, right: 10, top: 12, bottom: 22 };
  const plotW = width - pad.left - pad.right, plotH = height - pad.top - pad.bottom;
  const maxStock = Math.max(material.reorder_level, ...rows.map(r => r.stock_end)) * 1.1 || 1;
  const x = (day) => pad.left + (rows.length <= 1 ? 0 : (day - 1) / (rows.length - 1) * plotW);
  const y = (stock) => pad.top + plotH - stock / maxStock * plotH;
  const ink = getComputedStyle(document.body).color;
  ctx.strokeStyle = ink; ctx.fillStyle = ink; ctx.globalAlpha = 0.55; ctx.lineWidth = 1;
  ctx.beginPath(); ctx.moveTo(pad.left, pad.top); ctx.lineTo(pad.left, pad.top + plotH);
  ctx.lineTo(pad.left + plotW, pad.top + plotH); ctx.stroke();
  ctx.globalAlpha = 1; ctx.font = "11px system-ui";
  ctx.fillText(maxStock.toFixed(0), 4, pad.top + 10);
  ctx.fillText("0", 4, pad.top + plotH);
  ctx.fillText("day " + rows.length, pad.left + plotW - 44, height - 6);
  // reorder level
  ctx.setLineDash([5, 4]); ctx.strokeStyle = "#e67e22"; ctx.beginPath();
  ctx.moveTo(pad.left, y(material.reorder_level)); ctx.lineTo(pad.left + plotW, y(material.reorder_level));
  ctx.stroke(); ctx.setLineDash([]);
  // stock path
  ctx.strokeStyle = "#2471a3"; ctx.lineWidth = 2; ctx.beginPath();
  rows.forEach((row, i) => { const px = x(row.day), py = y(row.stock_end);
    if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py); });
  ctx.stroke();
  // stockout markers
  ctx.fillStyle = "#c0392b";
  rows.filter(r => r.unmet > 0).forEach(row => {
    ctx.beginPath(); ctx.arc(x(row.day), y(row.stock_end), 3.5, 0, Math.PI * 2); ctx.fill();
  });
}

async function simulate() {
  showValues();
  try {
    const response = await fetch("/simulate", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(params())
    });
    if (!response.ok) throw new Error("simulate returned " + response.status);
    const report = await response.json();
    $("error").textContent = "";
    const totals = report.totals;
    $("cards").innerHTML = [
      ["Stockout material-days", totals.stockout_day_count],
      ["Purchase orders", totals.purchase_order_count],
      ["Average inventory value", Math.round(totals.average_inventory_value).toLocaleString() + " " + report.currency],
      ["Max inventory value", Math.round(totals.max_inventory_value).toLocaleString() + " " + report.currency]
    ].map(([label, value]) =>
      `<div class="card"><div class="big">${value}</div><div class="label">${label}</div></div>`).join("");
    $("charts").innerHTML = report.materials.map((material, i) => `
      <h3>${material.item} - ${material.name} (${material.uom})</h3>
      <p class="note">Demand ${material.daily_demand}/day, stockout days
      ${material.summary.stockout_day_count}, fill rate ${(material.summary.fill_rate * 100).toFixed(1)}%,
      purchase orders ${material.summary.purchase_order_count}, ending stock
      ${material.summary.ending_stock} ${material.uom}</p>
      <canvas id="chart-${i}"></canvas>`).join("");
    report.materials.forEach((material, i) => drawChart($("chart-" + i), material));
  } catch (err) {
    $("error").textContent = "Simulation failed: " + err.message;
  }
}

async function loadForecast() {
  try {
    const response = await fetch("/forecast");
    if (!response.ok) throw new Error("forecast returned " + response.status);
    const report = await response.json();
    const rows = report.materials.map(material => {
      recommended[material.item] = material.reorder.recommended_level;
      const methods = material.backtest.methods;
      return `<tr><td>${material.item}</td><td>${methods.moving_average.mae}</td>
        <td>${methods.holt.mae}</td><td>${material.backtest.best_method}</td>
        <td>${material.forecast.mean_daily_demand}</td>
        <td>${material.reorder.current_level}</td><td>${material.reorder.recommended_level}</td></tr>`;
    }).join("");
    $("forecast").innerHTML = `<table><tr><th>Material</th><th>Moving-avg MAE</th><th>Holt MAE</th>
      <th>Best</th><th>Forecast kg/day</th><th>Current level</th><th>Recommended level</th></tr>${rows}</table>`;
    $("assumptions").textContent = report.assumptions.join(" ");
  } catch (err) {
    $("forecast").innerHTML = `<p class="error">Forecast failed: ${err.message}</p>`;
  }
}

$("apply-recommended").addEventListener("click", () => {
  if (recommended[FILM]) $("film-reorder").value = Math.round(recommended[FILM] / 10) * 10;
  if (recommended[INK]) $("ink-reorder").value = Math.round(recommended[INK]);
  simulate();
});
document.querySelectorAll("#controls input").forEach(input =>
  input.addEventListener("input", simulate));
window.addEventListener("resize", simulate);
loadForecast();
simulate();
</script>
</body>
</html>
"""
