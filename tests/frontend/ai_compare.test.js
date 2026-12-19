/* ai.js：loadCompare 云边结果对比 回归测试
   （tool 过滤 / person_count 人口径优先 / 旧日志降级 / 时间差展示与降级） */
"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { loadStatic } = require("./helpers");

const URL_OB = "/api/observe";
const URL_HIST = "/api/history?hours=24&logs=300&tool=x4";

function setup() {
  const calls = [];
  const routes = {};
  const sb = loadStatic("ai.js", {
    extra: {
      fetch: (url) => {
        calls.push(String(url));
        const b = routes[String(url)] || {};
        return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) });
      },
    },
  });
  return { sb, calls, routes, byId: sb.__document.byId };
}

function local(ts, n) {
  return {
    ok: true, ts,
    persons: Array.from({ length: n }, (_, i) => ({ id: i + 1, state: "Standing", risk_score: 0.1, priority: "LOW" })),
  };
}
function cloudLog(ts, out, provider) {
  return {
    log_id: 10, tool_name: "x4_infer", ts, latency_ms: 120,
    input: JSON.stringify({ state: "cloud" }),
    output: JSON.stringify(Object.assign(
      { provider: provider || "cloud", model_id: "m", success: true, fallback_used: false, detection_count: 3 },
      out)),
  };
}

test("loadCompare：请求带 tool=x4；新日志 person_count 优先；间隔 12s 不降级", async () => {
  const { sb, calls, routes, byId } = setup();
  routes[URL_OB] = local("2026-11-29T15:12:59", 2);
  routes[URL_HIST] = { ok: true, tool: "x4", agent_logs: [cloudLog("2026-11-29T15:12:47", { person_count: 2 })] };
  await sb.loadCompare();

  assert.ok(calls.includes(URL_HIST), "对比请求走 tool=x4 过滤");
  assert.equal(byId["cmpCloudCount"].textContent, "2 人", "口径=人数（当前: " + byId["cmpCloudCount"].textContent + "）");
  assert.ok(byId["cmpCloudTs"].textContent.includes("相隔 12秒"), "显示时间差 12 秒");
  assert.ok(byId["cmpVerdict"]._html.includes("数量一致"), "判定一致");
  assert.ok(!byId["cmpVerdict"]._html.includes("仅供参考"), "≤30s 不出降级文案");
});

test("loadCompare：旧日志无 person_count → 降级目标口径 + 标注", async () => {
  const { sb, routes, byId } = setup();
  routes[URL_OB] = local("2026-11-29T15:12:59", 2);
  routes[URL_HIST] = { ok: true, tool: "x4", agent_logs: [cloudLog("2026-11-29T15:12:47", {})] };
  await sb.loadCompare();

  assert.equal(byId["cmpCloudCount"].textContent, "3 目标（含非人）", "旧日志退化为目标口径");
  assert.ok(byId["cmpVerdict"]._html.includes("差 1"), "本地 2 vs 云 3 → 差 1");
  assert.ok(byId["cmpVerdict"]._html.includes("旧版总数口径"), "标注旧口径");
});

test("loadCompare：间隔>30s 显示时间差并降级结论", async () => {
  const { sb, routes, byId } = setup();
  routes[URL_OB] = local("2026-11-29T15:12:59", 2);
  routes[URL_HIST] = { ok: true, tool: "x4", agent_logs: [cloudLog("2026-11-29T15:11:49", { person_count: 2 })] };
  await sb.loadCompare();
  assert.ok(byId["cmpVerdict"]._html.includes("1分10秒"), "间隔 70s 格式化 1分10秒");
  assert.ok(byId["cmpVerdict"]._html.includes("仅供参考"), "间隔过大出现降级警示");
});

test("loadCompare：边缘兜底分支带最近真云时间差", async () => {
  const { sb, routes, byId } = setup();
  routes[URL_OB] = local("2026-11-29T15:12:59", 2);
  routes[URL_HIST] = {
    ok: true, tool: "x4", agent_logs: [
      cloudLog("2026-11-29T15:12:30", { provider: "edge", success: true, fallback_used: true, person_count: 1 }),
      cloudLog("2026-11-29T15:10:30", { provider: "cloud", success: true, fallback_used: false, person_count: 2 }),
    ],
  };
  await sb.loadCompare();
  const v = byId["cmpVerdict"]._html;
  assert.ok(v.includes("边缘兜底"), "判定边缘兜底");
  assert.ok(v.includes("比本地早约 "), "lastCloud 分支带时间差");
  assert.ok(v.includes("数量一致"), "旧真云 2 人与本地一致");
});