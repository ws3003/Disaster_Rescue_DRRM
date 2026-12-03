# screen/ —— 灾害现场智能监测与救援辅助系统大屏（基于 feidu 改造的 Nuxt 3 前端）

独立子项目，复用 feidu 的技术栈与视觉语言，重写业务为灾害现场监测与救援辅助。
生产环境以静态产物接入现有 WebUI（端口 8081），数据全部来自现有 WebUI 只读接口。

## 一、技术栈与版本（与 feidu 锁定一致）

| 依赖 | 版本（feidu yarn.lock 锁定值） |
|---|---|
| nuxt | 3.16.1 |
| vue / vue-router | 3.5.13 / 4.5.0 |
| echarts | 5.6.0 |
| tailwindcss / @tailwindcss/vite | 4.0.17 |
| element-plus / @element-plus/nuxt | 2.9.7 / 1.1.1 |

- 依赖以 `package.json` 精确版本 + `overrides` 固定：`@nuxt/kit`、`@nuxt/schema` 全树钉到 3.16.1
  （否则 npm 会把 caret 解析到最新，导致 `@nuxt/*` 版本不一致、构建报 `.nuxt/fetch.mjs` 缺失）。
- **不激活 `@tailwindcss/vite` 插件**：Nuxt 3.16.1 与 Tailwind v4 Vite 插件存在虚拟模块不兼容，
  本大屏自实现样式、未使用 Tailwind 工具类（依赖仍保留）。
- 锁文件：`npm install` 生成 `package-lock.json`（`yarn.lock` 未沿用，直接依赖版本与 feidu 一致）。

## 二、目录结构（新增部分）

```
screen/
  nuxt.config.ts         baseURL=/screen-v2/ · ssr:false · dev 代理到 WEBUI_BACKEND
  app.vue                主壳：顶部状态栏 + 主内容区 + 底部导航（总览/告警/证据/任务）
  components/
    TopStatusBar / SectionHeader / StatCard / BottomNav / EChart
    ScreenOverview.vue   总览主屏（左=人员统计 · 中=现场视频 · 右=环境与风险 · 底部=告警/任务/证据）
    live/LiveVideoPanel.vue   central <img /stream.mjpg> + persons 状态标签
    stats/PersonStats.vue     人员数量/5 态计数/构成环形图/最近人员
    env/EnvMonitor.vue        DS18B20 温度、湿度、E7 档位、温度趋势
    env/RiskLevelPanel.vue    帧内最高风险、最近告警时间、E8 取证状态
    alerts/AlarmList.vue      最新告警（严重置顶，无闪烁，钉钉送达标记）
    tasks/RescueTaskPanel.vue 现场处置留痕(/api/disposition) + 任务流水(/api/history)
    evidence/VideoEvidencePanel.vue  E8 媒体列表（图片/视频缩略播放）
    centers/*.vue             告警中心 / 取证档案 / 任务流水 页签子屏
  composables/
    api/http.ts + api/usePoll.ts   单例轮询封装（401→login.html）
    useStore.ts                   9 个真实接口的轮询单例（observe 1s / alerts 3s / readings 5s …）
    adapters/*.ts                 后端 DTO → 大屏视图模型
    charts/*.ts                   ECharts 配置（feidu 风格）
  vendor/feidu/                   feidu 原文件快照（保留参考，不参与构建）
```

## 三、构建与运行

### 生产（直连现有 WebUI）
```bash
bash scripts/build_screen.sh          # npm install + nuxt generate → screen/.output/public
bash start_webui.sh                   # 或重启现有 webui（8081）
# 浏览器访问 http://<Pi-IP>:8081/screen-v2/（需先登录 /login.html）
```

### 开发（Vite HMR + 后端代理）
```bash
cd screen && npm install && npm run dev   # 默认 http://127.0.0.1:3000/screen-v2/
# 先在 http://127.0.0.1:3000/login.html 登录（经 devProxy /api → WEBUI_BACKEND，默认 127.0.0.1:8081）
export WEBUI_BACKEND=http://127.0.0.1:8081  # 后端地址默认 8081，可覆盖
```

## 四、数据来源（全部为现有 WebUI 只读接口，未新增后端 API）

- 现场画面：`/stream.mjpg`（标注帧流，后端已画检测框/状态）
- 帧级结果：`/api/observe` → persons/state/risk/priority/rank/bbox、fps、frame_seq
- 系统状态：`/api/system`（摄像头/树莓派/云端推理/帧率/DB 计数）
- 环境：`/api/readings?window=1h` + `/api/sensor`（温度/湿度/阈值档位）
- 告警：`/api/alerts` + `/api/alert-echoes`（人员&环境告警、钉钉送达回执）
- 证据：`/api/media`（E8 列表，播放走 `/api/media/{id}/file`）
- 处置/任务流水：`/api/disposition` + `/api/history`（明确标注"留痕/流水"，非任务队列）

> 文案口径：无对应数据时显示「暂无数据/未接入」，绝不编造实时状态。

## 五、验证要点（新旧大屏并存）

- 新路由 `/screen-v2`（HTML 入口 require_page，未登录 307→/login.html；`_nuxt` 资源公开挂载）。
- 旧路由 `/screen`（DataV 大屏）与 `/stream.mjpg`、`/static/*`、`/api/*` 全部未改动。
- 双 MJPEG 消费者已验证：后端每请求独立推送，一帧单次编码。
- 相关代码改动仅两处：`webui/server.py` 增量挂载 `/screen-v2`；`nuxt.config.ts`/`app.vue`/组件等均在 `screen/` 子目录。