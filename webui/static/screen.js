/* DRRM WebUI · 作战大屏逻辑（/screen）
 * 对接现有接口：/api/observe(1s) /api/alerts(3s) /api/readings(5s) /api/system(10s)
 * DataV 组件由 vendor/datav.min.js(UMD) 注册为 Vue 全局组件
 */

"use strict";

const $id = (s) => document.getElementById(s);
const pad = (n) => (String(n).length < 2 ? "0" + n : String(n));

const STATE_ORDER = ["Standing", "Sitting", "Lying", "Fall", "Help-Waving"];
const STATE_COLORS = {
  Standing: "#2ae2ff",
  Sitting: "#4aa8ff",
  Lying: "#ffc34d",
  Fall: "#ff5b6e",
  "Help-Waving": "#c06bff",
};

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[c]);
}

function fmtTime(iso) {
  if (!iso) return "--:--:--";
  try {
    const d = new Date(iso);
    if (isNaN(d.getTime())) return "--:--:--";
    return pad(d.getHours()) + ":" + pad(d.getMinutes()) + ":" + pad(d.getSeconds());
  } catch (e) {
    return "--:--:--";
  }
}

function alertSummary(a) {
  if (a.category === "person") {
    const parts = [a.state, a.priority];
    if (a.risk_score != null) parts.push("risk=" + Number(a.risk_score).toFixed(2));
    return parts.filter(Boolean).join("  ") || a.type || "—";
  }
  const parts = [];
  if (a.temperature != null) parts.push(a.temperature + "°C");
  if (a.humidity != null) parts.push(a.humidity + "%");
  if (a.threshold != null) parts.push("阈值 " + a.threshold);
  return parts.join("  ") || a.type || "—";
}

new Vue({
  el: "#screenApp",

  data: {
    version: "v0.1",
    streamErr: false,
    srcLabel: "—",
    camOn: false,
    fps: 0,
    seq: 0,

    nowStr: "",

    // 四个大数字（dv-digital-flop config）
    flopPeople: { number: [0], content: "", toFixed: 0, textAlign: "center", rowGap: 4,
                  style: { fill: "#3ff0c0", fontSize: 36, fontWeight: "bold" } },
    flopHigh: { number: [0], content: "", toFixed: 0, textAlign: "center", rowGap: 4,
                style: { fill: "#ff5b6e", fontSize: 36, fontWeight: "bold" } },
    flopFps: { number: [0], content: "", toFixed: 1, textAlign: "center", rowGap: 4,
               style: { fill: "#2ae2ff", fontSize: 36, fontWeight: "bold" } },
    flopWarn: { number: [0], content: "", toFixed: 0, textAlign: "center", rowGap: 4,
                style: { fill: "#ffc34d", fontSize: 36, fontWeight: "bold" } },

    // 救援排序榜（dv-scroll-ranking-board）
    rankConfig: { data: [], rowNum: 5, waitTime: 3000, carousel: "single", sort: true },
    rankKey: "",

    // 告警滚动（dv-scroll-board）
    alertBoard: {
      header: ["时间", "类型", "内容", "等级"],
      data: [],
      rowNum: 10,
      waitTime: 2600,
      headerBGC: "rgba(0,60,110,.5)",
      headerHeight: 30,
      columnWidth: [72, 62, 250, 66],
    },
    alertKey: "",

    dangerText: "暂无高危告警",
    warnTotal: 0,
    temp: null, hum: null,
    cloudTxt: "—",
  },

  computed: {
    tempTxt() { return this.temp != null ? Number(this.temp).toFixed(1) + "°C" : "--°C"; },
    humTxt() { return this.hum != null ? Number(this.hum).toFixed(0) + "%" : "--%"; },
  },

  methods: {
    // ---- 实时流 ----
    onStreamLoad() { this.streamErr = false; },
    onStreamError() {
      this.streamErr = true;
      // MJPEG <img> 断流：退避重拉（换 query 强制刷新会话）
      clearTimeout(this._retryT);
      this._retryT = setTimeout(() => {
        const img = $id("stream");
        if (img) img.src = "/stream.mjpg?t=" + Date.now();
      }, 2500);
    },

    // ---- /api/observe ----
    async pollObserve() {
      try {
        const r = await fetch("/api/observe", { cache: "no-store" });
        if (r.status === 401) { this.onUnauthorized(); return; }
        if (!r.ok) return;
        const o = await r.json();
        this.srcLabel = o.source || "—";
        this.camOn = !!(o.camera && o.camera.online);
        this.fps = Number.isFinite(o.fps) ? o.fps : 0;
        this.seq = (o.frame_seq != null ? o.frame_seq : o.frame_count) || 0;

        const persons = Array.isArray(o.persons) ? o.persons : [];
        const ranking = Array.isArray(o.ranking) ? o.ranking : [];
        this.updateStats(persons);
        this.updateRank(ranking);
        this.updateChart(persons);

        // 顶栏时间随帧时间对齐
        const mt = $id("metaTs");
        if (mt && o.ts) mt.textContent = fmtTime(o.ts);
      } catch (e) { /* 网络抖动静默，下轮重试 */ }
    },

    updateStats(persons) {
      const n = persons.length;
      const high = persons.filter((p) => p.priority === "HIGH" || Number(p.risk_score || 0) >= 0.6).length;
      this.flopPeople = Object.assign({}, this.flopPeople, { number: [n] });
      this.flopHigh = Object.assign({}, this.flopHigh, { number: [high] });
      this.flopFps = Object.assign({}, this.flopFps, { number: [this.fps] });
    },

    updateRank(ranking) {
      const key = ranking.map((r) => r.id + ":" + r.state + ":" + r.risk_score + ":" + r.priority).join("|");
      if (key === this.rankKey) return;
      this.rankKey = key;
      const data = ranking.map((r) => ({
        name: esc("#" + (r.id != null ? r.id : "?") + " · " + (r.state || "—") + " [" + (r.priority || "—") + "]"),
        value: Math.round((Number(r.risk_score || 0)) * 1000) / 10,
      }));
      this.rankConfig = Object.assign({}, this.rankConfig, { data });
    },

    // ---- /api/alerts ----
    async pollAlerts() {
      try {
        const r = await fetch("/api/alerts?page_size=30", { cache: "no-store" });
        if (r.status === 401) { this.onUnauthorized(); return; }
        if (!r.ok) return;
        const j = await r.json();
        if (!Array.isArray(j.data)) return;
        const list = j.data;
        this.warnTotal = (j.meta && j.meta.total) || list.length;
        this.flopWarn = Object.assign({}, this.flopWarn, { number: [this.warnTotal] });

        const rows = list.map((a) => {
          const ts = a.ts || a.occurred_at || a.received_at || a.device_captured_at || "";
          const cat = a.category === "person" ? "人员"
            : (a.category === "sensor_environment" ? "环境" : (a.category || "—"));
          const sev = a.severity || (a.category === "sensor_environment" ? (a.status || "") : "") || "—";
          return [fmtTime(ts), cat, esc(alertSummary(a)), sev];
        });
        const key = JSON.stringify(rows);
        if (key !== this.alertKey) {
          this.alertKey = key;
          this.alertBoard = Object.assign({}, this.alertBoard, { data: rows });
        }

        const hi = list.find((a) =>
          a.category === "person" && (a.priority === "HIGH" || a.severity === "HIGH" || a.severity === "CRITICAL"));
        const ts0 = (hi && (hi.ts || hi.occurred_at || hi.received_at)) || "";
        this.dangerText = hi ? (fmtTime(ts0) + "  " + alertSummary(hi)) : "暂无高危告警";
      } catch (e) { /* 静默 */ }
    },

    // ---- /api/readings ----
    async pollEnv() {
      try {
        const r = await fetch("/api/readings?window=1h", { cache: "no-store" });
        if (r.status === 401) { this.onUnauthorized(); return; }
        if (!r.ok) return;
        const j = await r.json();
        if (j.latest) {
          this.temp = j.latest.temperature;
          this.hum = j.latest.humidity;
        }
      } catch (e) { /* 静默 */ }
    },

    // ---- /api/system ----
    async pollSystem() {
      try {
        const r = await fetch("/api/system", { cache: "no-store" });
        if (r.status === 401) { this.onUnauthorized(); return; }
        if (!r.ok) return;
        const j = await r.json();
        const c = j.cloud || {};
        if (c.enabled) this.cloudTxt = "云端在线";
        else if (c.configured_enabled) this.cloudTxt = "边缘兜底";
        else this.cloudTxt = "未接入";
      } catch (e) { /* 静默 */ }
    },

    // ---- 人员状态分布环图（ECharts，本地 vendor） ----
    initChart() {
      const el = $id("stateChart");
      const state = window.echarts;
      if (!el || !state) return;
      this.chart = state.init(el);
    },

    updateChart(persons) {
      if (!this.chart) return;
      const counts = {};
      STATE_ORDER.forEach((s) => { counts[s] = 0; });
      (persons || []).forEach((p) => {
        const s = p.state || "—";
        counts[s] = (counts[s] || 0) + 1;
      });
      const sum = Object.keys(counts).reduce((a, k) => a + counts[k], 0);
      const data = STATE_ORDER
        .map((s) => ({ name: s, value: counts[s], itemStyle: { color: STATE_COLORS[s] } }))
        .filter((d) => d.value > 0);

      const opt = {
        tooltip: { trigger: "item", backgroundColor: "#0a1f42", borderColor: "#1d5fa8", textStyle: { color: "#d6ecff" } },
        legend: {
          bottom: 0,
          icon: "circle",
          itemWidth: 10,
          itemHeight: 8,
          textStyle: { color: "#8fb6dd", fontSize: 13 },
        },
        series: [{
          type: "pie",
          radius: ["52%", "74%"],
          center: ["50%", "42%"],
          avoidLabelOverlap: true,
          label: { show: true, formatter: "{b}\n{d}%", color: "#d6ecff", fontSize: 12, lineHeight: 15 },
          labelLine: { length: 12, lineStyle: { color: "rgba(42,226,255,.4)" } },
          emphasis: { scaleSize: 6 },
          data,
        }],
        graphic: sum > 0 ? [{
          type: "text",
          left: "center",
          top: "36%",
          style: {
            text: sum + " 人",
            textAlign: "center",
            fill: "#eaf6ff",
            font: "bold 22px Consolas, Menlo, monospace",
            textShadowBlur: 12,
            textShadowColor: "rgba(42,226,255,.6)",
          },
        }] : [],
      };
      this.chart.setOption(opt, true);
    },

    resizeChart() {
      if (this.chart) this.chart.resize();
    },

    onUnauthorized() {
      if (this._authAt) return;
      this._authAt = Date.now();
      location.href = "/login.html";
    },

    // ---- 时钟 ----
    tickClock() {
      const d = new Date();
      const t = $id("clockTime");
      if (t) t.textContent = pad(d.getHours()) + ":" + pad(d.getMinutes()) + ":" + pad(d.getSeconds());
      const dt = $id("clockDate");
      if (dt) dt.textContent = d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()) +
        " 周" + "日一二三四五六"[d.getDay()];
      const foot = new Date();
      this.nowStr = foot.getFullYear() + "-" + pad(foot.getMonth() + 1) + "-" + pad(foot.getDate()) +
        " " + pad(foot.getHours()) + ":" + pad(foot.getMinutes()) + ":" + pad(foot.getSeconds());
    },
  },

  mounted() {
    this.tickClock();
    setInterval(() => this.tickClock(), 1000);
    this.initChart();
    window.addEventListener("resize", () => this.resizeChart());

    // 各接口独立轮询频率，降低负载
    this.pollObserve();
    this.pollAlerts();
    this.pollEnv();
    this.pollSystem();
    setInterval(() => this.pollObserve(), 1000);
    setInterval(() => this.pollAlerts(), 3000);
    setInterval(() => this.pollEnv(), 5000);
    setInterval(() => this.pollSystem(), 10000);
  },
});

// ---- 悬浮控制条（普通 DOM，不进 Vue 根） ----
(function () {
  const fs = $id("fsBtn");
  if (fs) {
    fs.addEventListener("click", () => {
      const d = document;
      if (d.fullscreenElement || d.webkitFullscreenElement) {
        (d.exitFullscreen || d.webkitExitFullscreen).call(d);
      } else if (d.documentElement.requestFullscreen) {
        d.documentElement.requestFullscreen();
      } else if (d.documentElement.webkitRequestFullscreen) {
        d.documentElement.webkitRequestFullscreen();
      }
    });
  }
  const ex = $id("exitBtn");
  if (ex) ex.addEventListener("click", () => { location.href = "/"; });
})();