/* app.js：MJPEG 断流自动重连 / 列表快照防闪 / 告警提示音开关 回归测试 */
"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { loadStatic } = require("./helpers");

test("MJPEG 断流自动重连：排布单一定时 / 重复 error 不叠加 / 重建 src / 退避封顶 / 成功复位", () => {
  const sb = loadStatic("app.js");
  const timers = sb.__timers;
  const img = sb.__document.getElementById("stream");

  sb.onStreamError();
  assert.equal(timers.length, 1, "error 后排布 1 个重连定时");
  assert.equal(timers[0].delay, 2000, "首次重连延迟 2000ms");

  sb.onStreamError(); // 定时尚未触发，重复 error 不叠加
  assert.equal(timers.length, 1, "定时未触发时重复 error 不叠加");

  timers[0].fn(); // 触发 → reconnectStream
  assert.ok(/^\/stream\.mjpg\?t=\d+/.test(img.src), "重建 src 带时间戳（当前: " + img.src + "）");
  timers[0].fn = null;

  // 首个 2000ms 已消费，后续退避 5000→11000→15000 封顶
  const delays = [];
  for (let i = 0; i < 5; i++) {
    sb.onStreamError();
    const t = timers.find((x) => x && x.fn);
    delays.push(t.delay);
    t.fn();
    t.fn = null;
  }
  assert.deepEqual(delays, [5000, 11000, 15000, 15000, 15000], "退避序列封顶 15s（实际: " + delays.join(",") + "）");

  const clearedBefore = sb.__cleared.length;
  sb.onStreamError();
  sb.onStreamLoad(); // 成功 → 清掉待重连定时
  assert.ok(sb.__cleared.length > clearedBefore, "onStreamLoad 清除待重连定时");
  sb.onStreamError();
  const last = timers.filter((x) => x && x.fn).pop();
  assert.equal(last.delay, 2000, "成功后退避复位（下次从 2000ms 起）");
});

test("监控页列表快照防闪：数据未变不重绘，变化才重绘，空态回退", () => {
  const sb = loadStatic("app.js");
  const ol = sb.__document.getElementById("rankingList");
  const tb = sb.__document.getElementById("personRows");
  const cnt = sb.__document.getElementById("personCount");
  const P = (id, state, risk) => ({ id, state, confidence: 0.9, risk_score: risk, priority: "LOW" });

  sb.renderRanking([P(1, "Standing", 0.1), P(2, "Sitting", 0.2)]);
  const sets1 = ol._sets;
  assert.equal(ol.children.length, 2);
  sb.renderRanking([P(1, "Standing", 0.1), P(2, "Sitting", 0.2)]);
  assert.equal(ol._sets, sets1, "同数据重复渲染不重绘");
  sb.renderRanking([P(3, "Fall", 0.9)]);
  assert.equal(ol._sets, sets1 + 1, "数据变化才重绘");
  sb.renderRanking([]);
  assert.equal(ol.children.length, 0, "空列表回退占位");

  sb.renderPersons([P(1, "Standing", 0.1)]);
  const ps1 = tb._sets;
  sb.renderPersons([P(1, "Standing", 0.1)]);
  assert.equal(tb._sets, ps1, "同数据重复渲染不重绘");
  assert.equal(String(cnt.textContent), "1", "count 更新");
  sb.renderPersons([]);
  assert.equal(tb.children.length, 0);
  assert.equal(String(cnt.textContent), "0");
});

test("顶栏大屏入口：按钮已接线 → 点击跳转独立大屏页 /screen（不再切 body.bigscreen）", () => {
  const sb = loadStatic("app.js", { extra: { location: { href: "" } } });
  const btn = sb.__document.getElementById("bigScreenBtn");
  assert.ok(btn, "顶栏大屏按钮可获取");
  const clicks = btn.handlers.click || [];
  assert.equal(clicks.length, 1, "点击处理器已注册（取代旧的 body.bigscreen 弱化切换）");
  clicks[0]({ preventDefault() {} });
  assert.equal(sb.location.href, "/screen",
    "点击跳转独立大屏页 /screen（当前: " + sb.location.href + "）");
  assert.ok(!sb.__document.body.classList.contains("bigscreen"),
    "不再切 body.bigscreen 类（/screen 已是独立 DataV 大屏页）");
});

test("告警提示音开关：按钮文案 / localStorage 持久化 / 无权限静默", () => {
  let stored = null;
  const sb = loadStatic("app.js", {
    extra: { localStorage: { getItem: () => null, setItem: (_k, v) => { stored = v; } } },
  });
  const btn = sb.__document.getElementById("soundBtn");
  sb.syncSoundBtn();
  assert.ok(btn.textContent.includes("提示音开"), "初始为开（当前: " + btn.textContent + "）");
  sb.toggleAlertSound();
  assert.ok(btn.textContent.includes("提示音关"), "点击后为关");
  assert.equal(stored, "0", "localStorage 持久化 0");
  sb.toggleAlertSound();
  assert.ok(btn.textContent.includes("提示音开"), "再点恢复开");
  assert.doesNotThrow(() => sb.notifyNewHighAlert({ state: "Fall", risk_score: 0.7, priority: "HIGH" }),
    "无 Notification 权限时静默不抛");
  assert.doesNotThrow(() => sb.playAlertSound(), "无 AudioContext 时静默不抛");
});

// 救援行动看板：高危行高亮 + 状态图标 + 建议动作 + 顶上汇总
test("救援行动看板：高危行高亮 / 建议动作 / 汇总一行", () => {
  const sb = loadStatic("app.js");
  const ol = sb.__document.getElementById("rankingList");
  const sum = sb.__document.getElementById("boardSummary");
  const P = (id, state, risk, prio) => ({
    id, state, confidence: 0.9, risk_score: risk, priority: prio, rank: id,
  });

  // 高危（Fall + HIGH）：行高亮、建议动作含"立即现场救援 + 优先处置"、状态图标 🚨
  sb.renderRanking([P(1, "Fall", 0.87, "HIGH")], 3);
  assert.equal(ol.children.length, 1, "渲染 1 行");
  const li = ol.children[0];
  assert.ok(String(li.className).includes("board-high"), "HIGH 行带 board-high 高亮");
  assert.ok(String(li.className).includes("prio-HIGH"), "优先级类 prio-HIGH");
  assert.ok(li._html.includes("🚨"), "Fall 状态图标 🚨");
  assert.ok(li._html.includes("立即现场救援"), "建议动作含 立即现场救援");
  assert.ok(li._html.includes("优先处置"), "建议动作含 优先处置");
  assert.ok(li._html.includes("0.87"), "风险分已格式化显示");

  // 汇总行：在场 + 高危数 + 最优先（innerHTML 显示 <b> 图片，在桩里看 _html）
  assert.ok(String(sum._html).includes("高危"), "汇总含高危标注");
  assert.ok(String(sum._html).includes("在场"), "汇总含在场人数");
  assert.ok(String(sum._html).includes("最优先"), "汇总含最优先 #1");

  // 普通（Standing + LOW）：无高亮、建议动作＝持续观察
  sb.renderRanking([P(2, "Standing", 0.1, "LOW")], 2);
  assert.ok(!String(ol.children[0].className).includes("board-high"), "普通行不高亮");
  assert.ok(ol.children[0]._html.includes("持续观察"), "普通建议动作=持续观察");

  // 空态：保留在场人数、无行
  sb.renderRanking([], 3);
  assert.ok(String(sum.textContent).includes("在场 3"), "空态汇总保留在场人数");
  assert.ok(String(sum.textContent).includes("均正常"), "空态汇总显示均正常");
  assert.equal(ol.children.length, 0, "空列表无行");

  // 超过 Top-K：追加"更多"提示行
  const list = [1, 2, 3, 4, 5, 6].map((i) => P(i, "Sitting", 0.1, "LOW"));
  sb.renderRanking(list, 6);
  assert.equal(ol.children.length, 6, "Top5 + 1 条'更多'提示");
  assert.ok(String(ol.children[5].textContent).includes("1 名后续"), "'更多'提示行文案");
});
// 态势总览 hero：在场/倒地/挥手/高危/最高风险 数字 + 危险项红色高亮
test("态势总览 hero：数字统计与告警高亮", () => {
  const sb = loadStatic("app.js");
  const persons = [
    { id: 1, state: "Standing", risk_score: 0.1 },
    { id: 2, state: "Fall", risk_score: 0.87 },
    { id: 3, state: "Sitting", risk_score: 0.3 },
  ];
  const ranking = [
    { id: 2, state: "Fall", risk_score: 0.87, priority: "HIGH" },
    { id: 1, state: "Standing", risk_score: 0.1, priority: "LOW" },
  ];
  sb.renderHero({ persons, ranking });
  assert.equal(String(sb.__document.getElementById("heroPersons").textContent), "3");
  assert.equal(String(sb.__document.getElementById("heroFall").textContent), "1");
  assert.equal(String(sb.__document.getElementById("heroWave").textContent), "0");
  assert.equal(String(sb.__document.getElementById("heroHigh").textContent), "1");
  assert.equal(String(sb.__document.getElementById("heroMaxRisk").textContent), "0.87");
  assert.ok(sb.__document.getElementById("heroFall").classList.contains("warn-on"), "倒地>0 高亮");
  assert.ok(sb.__document.getElementById("heroHigh").classList.contains("warn-on"), "高危>0 高亮");

  // 无人员 → 最高风险展示 —，且全部不高亮
  sb.renderHero({ persons: [], ranking: [] });
  assert.equal(String(sb.__document.getElementById("heroMaxRisk").textContent), "—");
  assert.ok(!sb.__document.getElementById("heroFall").classList.contains("warn-on"), "无倒地不告警");
});

// 屏幕分区 zoneOf：bbox + 帧宽高 → 九宫格（左上/中央/右下…）
test("屏幕分区 zoneOf：九宫格映射与缺参回退", () => {
  const sb = loadStatic("app.js");
  assert.equal(sb.zoneOf({ bbox: [0, 0, 90, 90] }, 300, 300), "左上");
  assert.equal(sb.zoneOf({ bbox: [105, 105, 195, 195] }, 300, 300), "中央");
  assert.equal(sb.zoneOf({ bbox: [210, 120, 300, 300] }, 300, 300), "右下");
  assert.equal(sb.zoneOf({ bbox: [120, 0, 180, 100] }, 300, 300), "中上");
  assert.equal(sb.zoneOf({}, 300, 300), "", "无 bbox 回退空串");
  assert.equal(sb.zoneOf(null, 300, 300), "", "null 回退空串");
});

// 看板：带 bbox 时建议行显示 📍分区，且渲染处置按钮（到场/完成）
test("看板：分区显示 + 处置按钮渲染", () => {
  const sb = loadStatic("app.js");
  const ol = sb.__document.getElementById("rankingList");
  const P = { id: 7, state: "Fall", risk_score: 0.9, priority: "HIGH", rank: 1,
              bbox: [105, 105, 195, 195] };
  sb.renderRanking([P], 1, 300, 300);
  assert.equal(ol.children.length, 1);
  assert.ok(ol.children[0]._html.includes("📍 中央"), "建议行显示分区（当前: " + ol.children[0]._html + "）");
  assert.ok(ol.children[0]._html.includes("到场"), "渲染「到场」处置按钮");
  assert.ok(ol.children[0]._html.includes("完成"), "渲染「完成」处置按钮");
  // 未处置默认显示「待处置」
  assert.ok(ol.children[0]._html.includes("待处置"), "未处置状态徽标");
});
