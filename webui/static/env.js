/* D3 环境数据页：ECharts 双轴温湿度曲线 + 阈值线 / 窗口切换 / 采样周期自动刷新。 */
"use strict";

const $ = (s) => document.querySelector(s);

let chart = null;
let curWindow = "1h";
let samplePeriod = 10;          // 秒
let thresholds = { temperature_threshold: 40, level2_threshold: 50 };
let timer = null;
let dhtConfigured = false;      // edge.yaml sensor.dht11_pin 已接线（由 /api/sensor 返回）
let showThr = true;             // 阈值虚线显隐开关（顶栏「阈值线 开/关」）
let currentItems = [];          // 最近一次读数，供阈值开关即时重绘

async function apiGet(url) {
  const r = await fetch(url, { cache: "no-store" });
  if (r.status === 401) { DRRM.onUnauthorized(); throw new Error("未登录"); }
  if (!r.ok) throw new Error("HTTP " + r.status);
  return r.json();
}

function initChart() {
  chart = echarts.init($("#chart"));
  chart.setOption(fullOption({ temp: [], hum: [] }));
}

function fullOption(seriesData) {
  // 湿度数据存在才上湿度副轴/图例/绿线；当前 DS18B20 只出温度时隐藏空轴，避免误以为故障
  const hasHum = (seriesData.hum || []).length > 0;
  const markLines = [];
  if (showThr) {
    markLines.push({ yAxis: thresholds.temperature_threshold, name: "一级" });
    if (thresholds.level2_threshold != null) {
      markLines.push({ yAxis: thresholds.level2_threshold, name: "二级" });
    }
  }
  const yAxes = [
    {
      type: "value", name: "温度 °C", scale: true,
      nameTextStyle: { color: "#9fb2c8" },
      splitLine: { lineStyle: { color: "#26415f" } },
      axisLabel: { color: "#9fb2c8" },
    },
  ];
  const series = [
    {
      name: "温度 °C", type: "line",
      showSymbol: false, connectNulls: true,
      lineStyle: { width: 2, color: "#fbbf24" },
      itemStyle: { color: "#fbbf24" },
      tooltip: { valueFormatter: (v) => (v == null ? "—" : Number(v).toFixed(1) + " °C") },
      markLine: {
        symbol: "none",
        silent: true,
        label: { formatter: (p) => p.data.name + " " + p.data.yAxis, color: "#f87171", fontSize: 10 },
        lineStyle: { type: "dashed", color: "#f87171" },
        data: markLines,
      },
      data: seriesData.temp,
    },
  ];
  if (hasHum) {
    yAxes.push({
      type: "value", name: "湿度 %", scale: true,
      nameTextStyle: { color: "#9fb2c8" },
      splitLine: { show: false },
      axisLabel: { color: "#9fb2c8" },
    });
    series.push({
      name: "湿度 %", type: "line", yAxisIndex: 1,
      showSymbol: false, connectNulls: true,
      lineStyle: { width: 2, color: "#38bdf8" },
      itemStyle: { color: "#38bdf8" },
      tooltip: { valueFormatter: (v) => (v == null ? "—" : Number(v).toFixed(0) + " %") },
      data: seriesData.hum,
    });
  }
  return {
    backgroundColor: "transparent",
    tooltip: {
      trigger: "axis",
      backgroundColor: "#10233c",
      borderColor: "#26415f",
      textStyle: { color: "#e8f1fb" },
    },
    legend: {
      data: hasHum ? ["温度 °C", "湿度 %"] : ["温度 °C"],
      textStyle: { color: "#9fb2c8" },
      top: 4,
    },
    grid: { left: 50, right: hasHum ? 56 : 16, top: 44, bottom: 34 },
    xAxis: {
      type: "time",
      splitLine: { lineStyle: { color: "#26415f" } },
      axisLabel: { color: "#9fb2c8" },
    },
    yAxis: yAxes,
    series,
  };
}

function buildSeries(items) {
  const temp = [], hum = [];
  for (const it of items) {
    const t = Date.parse(it.device_captured_at);
    if (isNaN(t)) continue;
    if (it.temperature != null) temp.push([t, it.temperature]);
    if (it.humidity != null) hum.push([t, it.humidity]);
  }
  return { temp, hum };
}

function renderChart(items) {
  chart.setOption(fullOption(buildSeries(items)));
}

function setSensorState(online, text) {
  const chip = $("#sensorState");
  chip.innerHTML = "状态 <span class='dot " + (online ? "on" : "off") + "'></span> " + text;
}

// 双传感器状态卡：ok=null 表示「未接入」（灰点），true/false 用绿/红点
function setSensorChip(el, label, ok, text) {
  if (!el) return;
  el.innerHTML = label + '<span class="dot ' +
    (ok == null ? "none" : ok ? "on" : "off") + '"></span> ' + text;
}

function setHumNote(visible) {
  const note = $("#humNote");
  if (note) note.style.display = visible ? "" : "none";
}

function renderSensorChips(tempOk, humOk) {
  setSensorChip($("#chipDs18"), "DS18B20", tempOk, tempOk ? "在线" : "离线");
  if (dhtConfigured) {
    setSensorChip($("#chipDht"), "DHT11", humOk, humOk ? "在线" : "无湿度读数");
  } else {
    setSensorChip($("#chipDht"), "DHT11", null, "未接入");
  }
}

function renderState(items) {
  const latest = items[items.length - 1];
  if (!latest) {
    $("#curTemp").textContent = "—";
    $("#curHum").textContent = "—（无湿度）";
    $("#curTs").textContent = "—";
    setSensorState(false, "无数据");
    renderSensorChips(false, false);
    setHumNote(!dhtConfigured);
    return;
  }
  const t = latest.temperature;
  const h = latest.humidity;
  $("#curTemp").textContent = (t != null ? Number(t).toFixed(1) : "—") + " °C";
  $("#curHum").textContent = (h != null ? Number(h).toFixed(0) : "—") + (h != null ? " %" : "（无湿度）");
  $("#curTs").textContent = latest.device_captured_at || "—";
  const dt = Date.parse(latest.device_captured_at);
  const staleMs = Math.max(samplePeriod * 5, 30) * 1000;
  const online = !isNaN(dt) && (Date.now() - dt) < staleMs;
  setSensorState(online, online ? "在线" : "离线");
  setHumNote(!dhtConfigured && h == null);
  renderSensorChips(t != null && online, h != null && online);
}

async function load() {
  const d = await apiGet("/api/readings?window=" + curWindow);
  const items = d.items || [];
  currentItems = items;
  renderChart(items);
  renderState(items);
}

function schedule() {
  if (timer) clearInterval(timer);
  timer = setInterval(load, Math.max(samplePeriod * 1000, 10000));
}

document.addEventListener("DOMContentLoaded", async () => {
  document.querySelectorAll(".win-btn").forEach((b) => {
    b.addEventListener("click", () => {
      curWindow = b.dataset.window;
      document.querySelectorAll(".win-btn")
        .forEach((x) => x.classList.toggle("active", x === b));
      load().catch(console.warn);
    });
  });

  const thrBtn = document.getElementById("thrToggle");
  if (thrBtn) {
    thrBtn.addEventListener("click", () => {
      showThr = !showThr;
      thrBtn.classList.toggle("active", showThr);
      thrBtn.textContent = showThr ? "阈值线 开" : "阈值线 关";
      if (chart) chart.setOption(fullOption(buildSeries(currentItems)), true); // 只换线，不重载数据
    });
  }

  initChart();
  try {
    const s = await apiGet("/api/sensor");
    if (s.ok) {
      $("#sensorId").textContent = "传感器 " + (s.sensor_id || "—");
      $("#curPeriod").textContent = (s.sample_period_seconds != null ? s.sample_period_seconds : "—") + " s";
      if (s.sample_period_seconds) samplePeriod = s.sample_period_seconds;
      if (s.temperature_threshold != null) thresholds.temperature_threshold = s.temperature_threshold;
      if (s.level2_threshold != null) thresholds.level2_threshold = s.level2_threshold;
      if (s.dht11_pin) dhtConfigured = true;
    }
  } catch (err) {
    console.warn("sensor config:", err);
  }
  await load();
  schedule();
  initFan();
});

// ---- Cooling fan (L298N on GPIO27; cloud requests are proxied to the Pi) ----
let fanBusy = false;

function renderFan(d) {
  const chip = $("#fanState");
  const btn = $("#fanToggle");
  const hint = $("#fanHint");
  if (!chip || !btn) return;
  if (!d || d.available === false) {
    chip.innerHTML = '<span class="dot none"></span> Unavailable';
    btn.disabled = true;
    btn.textContent = "Turn ON";
    hint.textContent = (d && d.error) ? d.error : "fan hardware is not available on this host";
    return;
  }
  const on = !!d.on;
  chip.innerHTML = '<span class="dot ' + (on ? "on" : "off") + '"></span> ' + (on ? "ON" : "OFF");
  btn.disabled = false;
  btn.textContent = on ? "Turn OFF" : "Turn ON";
  hint.textContent = "L298N driver · GPIO" + (d.pin != null ? d.pin : "27") + " · battery-powered";
}

async function refreshFan() {
  try {
    const r = await fetch("/api/fan", { cache: "no-store" });
    if (r.status === 401) { DRRM.onUnauthorized(); return; }
    if (!r.ok) { renderFan(null); return; }
    renderFan(await r.json());
  } catch (err) {
    renderFan(null);
  }
}

async function toggleFan() {
  if (fanBusy) return;
  const btn = $("#fanToggle");
  const wantOn = btn.textContent.trim() === "Turn ON";
  fanBusy = true;
  btn.disabled = true;
  try {
    const r = await fetch("/api/fan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ on: wantOn }),
    });
    if (r.status === 401) { DRRM.onUnauthorized(); return; }
    const d = await r.json().catch(() => null);
    if (r.ok && d) {
      renderFan(d);
    } else {
      $("#fanHint").textContent = (d && d.error) ? d.error : ("request failed: HTTP " + r.status);
      await refreshFan();
    }
  } catch (err) {
    $("#fanHint").textContent = "request failed: " + err.message;
  } finally {
    fanBusy = false;
  }
}

function initFan() {
  const btn = document.getElementById("fanToggle");
  if (!btn) return;
  btn.addEventListener("click", toggleFan);
  refreshFan();
  setInterval(refreshFan, 5000);
}