/* D3 环境数据页：ECharts 双轴温湿度曲线 + 阈值线 / 窗口切换 / 采样周期自动刷新。 */
"use strict";

const $ = (s) => document.querySelector(s);

let chart = null;
let curWindow = "1h";
let samplePeriod = 10;          // 秒
let thresholds = { temperature_threshold: 40, level2_threshold: 50 };
let timer = null;

async function apiGet(url) {
  const r = await fetch(url, { cache: "no-store" });
  if (r.status === 401) { location.href = "/login.html"; throw new Error("未登录"); }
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
  markLines.push({ yAxis: thresholds.temperature_threshold, name: "一级" });
  if (thresholds.level2_threshold != null) {
    markLines.push({ yAxis: thresholds.level2_threshold, name: "二级" });
  }
  const yAxes = [
    {
      type: "value", name: "温度 °C", scale: true,
      nameTextStyle: { color: "#8b949e" },
      splitLine: { lineStyle: { color: "#21262d" } },
      axisLabel: { color: "#8b949e" },
    },
  ];
  const series = [
    {
      name: "温度 °C", type: "line",
      showSymbol: false, connectNulls: true,
      lineStyle: { width: 2, color: "#d29922" },
      itemStyle: { color: "#d29922" },
      markLine: {
        symbol: "none",
        silent: true,
        label: { formatter: (p) => p.data.name + " " + p.data.yAxis, color: "#f85149", fontSize: 10 },
        lineStyle: { type: "dashed", color: "#f85149" },
        data: markLines,
      },
      data: seriesData.temp,
    },
  ];
  if (hasHum) {
    yAxes.push({
      type: "value", name: "湿度 %", scale: true,
      nameTextStyle: { color: "#8b949e" },
      splitLine: { show: false },
      axisLabel: { color: "#8b949e" },
    });
    series.push({
      name: "湿度 %", type: "line", yAxisIndex: 1,
      showSymbol: false, connectNulls: true,
      lineStyle: { width: 2, color: "#3fb950" },
      itemStyle: { color: "#3fb950" },
      data: seriesData.hum,
    });
  }
  return {
    backgroundColor: "transparent",
    tooltip: {
      trigger: "axis",
      backgroundColor: "#161b22",
      borderColor: "#21262d",
      textStyle: { color: "#e6edf3" },
    },
    legend: {
      data: hasHum ? ["温度 °C", "湿度 %"] : ["温度 °C"],
      textStyle: { color: "#8b949e" },
      top: 4,
    },
    grid: { left: 50, right: hasHum ? 56 : 16, top: 44, bottom: 34 },
    xAxis: {
      type: "time",
      splitLine: { lineStyle: { color: "#21262d" } },
      axisLabel: { color: "#8b949e" },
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

function setHumNote(visible) {
  const note = $("#humNote");
  if (note) note.style.display = visible ? "" : "none";
}

function renderState(items) {
  const latest = items[items.length - 1];
  if (!latest) {
    $("#curTemp").textContent = "—";
    $("#curHum").textContent = "—（无湿度）";
    $("#curTs").textContent = "—";
    setSensorState(false, "无数据");
    setHumNote(true);
    return;
  }
  const t = latest.temperature;
  const h = latest.humidity;
  $("#curTemp").textContent = (t != null ? Number(t).toFixed(1) : "—") + " °C";
  $("#curHum").textContent = (h != null ? Number(h).toFixed(0) : "—") + (h != null ? " %" : "（无湿度）");
  setHumNote(h == null);
  $("#curTs").textContent = latest.device_captured_at || "—";
  const dt = Date.parse(latest.device_captured_at);
  const staleMs = Math.max(samplePeriod * 5, 30) * 1000;
  const online = !isNaN(dt) && (Date.now() - dt) < staleMs;
  setSensorState(online, online ? "在线" : "离线");
}

async function load() {
  const d = await apiGet("/api/readings?window=" + curWindow);
  const items = d.items || [];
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

  initChart();
  try {
    const s = await apiGet("/api/sensor");
    if (s.ok) {
      $("#sensorId").textContent = "传感器 " + (s.sensor_id || "—");
      $("#curPeriod").textContent = (s.sample_period_seconds != null ? s.sample_period_seconds : "—") + " s";
      if (s.sample_period_seconds) samplePeriod = s.sample_period_seconds;
      if (s.temperature_threshold != null) thresholds.temperature_threshold = s.temperature_threshold;
      if (s.level2_threshold != null) thresholds.level2_threshold = s.level2_threshold;
    }
  } catch (err) {
    console.warn("sensor config:", err);
  }
  await load();
  schedule();
});