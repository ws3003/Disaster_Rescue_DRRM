# webui 前端 JS 回归测试（`tests/frontend/`）

把 `webui/static/*.js` 加载进 Node `vm` 沙箱，注入 DOM / fetch / 定时器桩，验证逻辑行为——**不跑浏览器、不依赖真相机/服务**。覆盖这几轮改动：

- `app.js`：MJPEG 断流重连（排布/退避/复位）、监控页列表快照防闪、告警提示音开关
- `ai.js`：`renderAutoAnalyze` 增量渲染（不重复/旧卡不重建/顺序）、`loadCompare` 云边对比（tool 过滤 / person_count 口径 / 时间差降级）
- `env.js`：`fullOption` 阈值线开关与 tooltip 单位

## 运行

```bash
cd tests/frontend && node --test      # 推荐（沙箱目录内）
# 或
cd tests/frontend && npm test
# 或（仓库根目录，用 glob 形式）
node --test "tests/frontend/*.test.js"
```

## 结构

- `helpers.js`：`makeEl/makeDocument/loadStatic/fireDomReady` 桩（`loadStatic("app.js", { runDomReady:true, extra:{ fetch, echarts, ... } })`）
- `*.test.js`：按模块组织的断言（node:test + assert/strict）

## 约定

- 新增前端逻辑改动时，凡可测的纯逻辑（渲染切换、轮询、定时器、决策文案）都应在此补一条断言，避免再次"手写临时桩跑完就扔"。
- 需要浏览器交互/真硬件（MediaRecorder 录音、Notification 权限）的不在这里测，属手工验收。