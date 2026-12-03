/* env.js：fullOption 阈值线开关 + 温湿度 tooltip 单位 回归测试 */
"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { loadStatic } = require("./helpers");

const echartsStubBuilder = () => ({ init: () => ({ setOption() {} }) });

test("env 图表：默认阈值线两条 + tooltip 单位 + 双序列；关闭开关后阈值线移除", () => {
  const sb = loadStatic("env.js", {
    runDomReady: true,
    extra: { echarts: echartsStubBuilder() },
  });
  const byId = sb.__document.byId;

  const optOn = sb.fullOption({ temp: [[Date.now(), 26]], hum: [[Date.now(), 80]] });
  assert.equal(optOn.series.length, 2, "有序湿度 → 温度+湿度双序列");
  assert.equal(optOn.series[0].markLine.data.length, 2, "阈值线开启 → 一级+二级");
  assert.ok(optOn.series[0].tooltip && typeof optOn.series[0].tooltip.valueFormatter === "function",
    "温度序列带 tooltip valueFormatter");
  assert.ok(optOn.series[1].tooltip.valueFormatter, "湿度序列带 tooltip valueFormatter");

  // 通过顶栏「阈值线 开/关」按钮驱动（走真实绑定，不触碰内部状态）
  const btn = byId["thrToggle"];
  assert.ok(btn.handlers.click && btn.handlers.click.length === 1, "阈值线按钮已绑定点击");
  btn.handlers.click[0](); // 关闭
  const optOff = sb.fullOption({ temp: [], hum: [] });
  assert.equal(optOff.series[0].markLine.data.length, 0, "点击关闭后无阈值线");
});