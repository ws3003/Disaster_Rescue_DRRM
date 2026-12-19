/* ai.js：renderAutoAnalyze 增量渲染 回归测试（15s 轮询不整块重建、取证图不闪） */
"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { loadStatic } = require("./helpers");

function alog(log_id, ts) {
  return {
    log_id, tool_name: "auto_analysis", ts, task_id: "t" + log_id,
    output: JSON.stringify({
      media_id: "m" + log_id,
      vlm: { overall_severity: "HIGH", scene_type: "s", hazards: ["a"] },
      contract: { event_summary: "sum" + log_id },
      llm: {},
    }),
  };
}

test("renderAutoAnalyze：占位清理 / 不重复 / 新卡在顶 / 旧卡不重建 / 增删 / 清空恢复", () => {
  const sb = loadStatic("ai.js");
  const box = sb.__document.getElementById("autoCards");

  // 初始占位「加载中…」
  const ph = sb.__document.createElement();
  ph.className = "empty";
  box.appendChild(ph);
  assert.equal(box.querySelectorAll(".empty").length, 1, "初始占位存在");

  // 首次渲染（新→旧 3,1）
  sb.renderAutoAnalyze([alog(3, "t3"), alog(1, "t1")]);
  assert.equal(box.children.length, 2, "渲染 2 张卡");
  assert.equal(box.querySelectorAll(".empty").length, 0, "占位已移除");
  assert.ok(String(box.children[0].children[0]._html).includes("t3"), "最新卡 task t3 在最前");

  // 重复渲染（模拟轮询）→ 不重建、旧卡原节点
  const firstCard = box.children[0];
  sb.renderAutoAnalyze([alog(3, "t3"), alog(1, "t1")]);
  assert.equal(box.children.length, 2, "重复渲染不产生重复卡");
  assert.equal(box.children[0], firstCard, "已有卡保持同一节点（不重建 → 取证图不闪）");

  // 新增一条 → 新卡在顶、旧卡原位
  sb.renderAutoAnalyze([alog(5, "t5"), alog(3, "t3"), alog(1, "t1")]);
  assert.equal(box.children.length, 3);
  assert.equal(box.children[1], firstCard, "旧卡 t3 保持原节点、紧随新卡");
  assert.ok(String(box.children[0].children[0]._html).includes("t5"), "最新卡 task t5 在最前");

  // 移除一条（数据项减少）
  sb.renderAutoAnalyze([alog(5, "t5"), alog(3, "t3")]);
  assert.equal(box.children.length, 2, "移除 1 条 → 2 张");
  assert.equal(box.children[1], firstCard, "剩余旧卡仍是原节点，被删的才移除");

  // 清空 → 回退占位；再渲染 → 正常恢复
  sb.renderAutoAnalyze([]);
  assert.equal(box.children.length, 0, "空列表清空容器");
  assert.ok(box._html.includes("暂无自动分析"), "空状态占位");
  sb.renderAutoAnalyze([alog(9, "t9")]);
  assert.equal(box.children.length, 1, "清空后重新渲染正常");
  assert.ok(String(box.children[0].children[0]._html).includes("t9"), "新渲染卡正确");
});