# DRRM 树莓派本地 Web UI 一体化方案（全功能展示）

> 状态：待评审
> 版本：v0.1
> 覆盖范围：V4.3 全部继承功能 + V4.4 全部（E6/E7/E8/E9、S4、C4、X4、X5）
> 已定稿决策：①树莓派单机一体化；②登录鉴权；③UI 覆盖全部功能页面

---

## 1. 目标

在树莓派本地提供一个 Web UI，把项目全部功能可视化：

- **实时画面**：把现有摄像头识别终端（YOLO 检测 + MediaPipe 骨架 + 五状态 + DRRM 风险 + 救援排序榜）呈现在浏览器上。
- **传感器曲线**：E7 真实温湿度采样以折线图呈现（实时 + 历史回放），并展示告警阈值、传感器在线/故障状态。
- **全功能聚合**：告警中心、取证档案、AI 决策（VLM/LLM/Agent）、语音交互、系统状态全部在一个网页内可达。

定位提醒：本项目为**信息与决策辅助**系统，Web UI 只做监测、展示与查询，不引入任何"自动调度/自动救援"类动作表述或能力。

---

## 2. 关键设计决策

| # | 决策 | 方案 | 理由 |
|---|---|---|---|
| D1 | 部署形态 | **树莓派单机一体化**：新增 `webui` 模块，一个进程内跑 `CameraService + 感知管线 + E7/E8 + FrameHub + FastAPI(UI/API) + MJPEG 流` | 摄像头帧不能跨进程共享；单进程免去帧转发链路，树莓派自给自足，不依赖 PC 服务器。现有 `server/api.py`、`edge_client.py` 一行不改 |
| D2 | 实时视频流 | **MJPEG over HTTP**（`multipart/x-mixed-replace`），前端 `<img>` 直接播放 | 零插件、延迟<0.1s、Pi 只做 JPEG 编码（消耗小）。WebRTC 需 GStreamer 配置复杂；HLS 延迟过高不适合实时监控 |
| D3 | 图表库 | 前端原生 HTML/JS + **本地 vendored ECharts**（不引公网 CDN） | 树莓派可能断网；零构建链 |
| D4 | 鉴权 | 简单登录页 + 会话 cookie，保护全部页面/API/流/媒体 | 真实现场画面与告警属敏感信息；延续项目"媒体签名访问、绝不公开匿名"口径 |
| D5 | 数据访问 | webui 查询直接**复用 `server.s4` 的共享查询函数**（`query_alerts/query_alert_detail/query_alert_related/query_readings`，它们与 FastAPI 解耦、不依赖 token） | 不复制第二套查询实现；本地直连 `data/drrm.db`，不走 S4-Bearer（页面级登录替代 token） |
| D6 | 摄像头接入 | 复用 `CameraService` 多订户广播 + 新增 `FrameHub` 单帧缓冲；**webui 绝不另开摄像头** | 摄像头唯一所有权在 CameraService；E8 录像、感知、Web 流都是订阅者，互不干扰 |

---

## 3. 总体架构

```
树莓派（单进程 `python -m webui.server`，端口 8080）
┌────────────────────────────────────────────────────────────────┐
│ CameraService —— 唯一 Picamera2 持有者（已存在，不改）          │
│   ├─→ 感知管线：YOLO→MediaPipe→五状态→DRRM→排序（已存在）       │
│   │    推理完每帧 → [新增一行] 写 FrameHub(标注图 + 结果JSON)    │
│   │       FrameHub ─→ MJPEG 流端点     <GET /stream.mjpg>       │
│   │              └─→ 实时结果端点      <GET /api/observe>        │
│   ├─→ E8 取证录像（已存在，告警触发时独立订阅）                  │
│   └─→ (感知/录像不冲突，帧服务天然多路分发)                      │
│ E7 传感器采样 → readings/sensor_alerts → data/drrm.db（已存在）  │
│ FastAPI(app)：                                                   │
│   ├─ 静态前端（7 页面 + 本地 ECharts）                           │
│   ├─ /api/login + 会话鉴权中间件                                 │
│   ├─ /api/readings · /api/alerts · /api/media · /api/system      │
│   ├─ /api/analyze（复用 V4.3 分析链，供 AI 决策页演示）          │
│   └─ /api/assistant（复用 V4.3 语音问答链）                      │
└────────────────────────────────────────────────────────────────┘
浏览器（局域网）→ http://<树莓派IP>:8080  → 登录 → 首页
```

- 树莓派若有需要仍可保留 C4 对外同步（把告警 readings 推到 PC 服务的 outbox 逻辑不动）。
- 单机模式下去掉对 PC server.api 的运行时依赖；如需恢复双机模式，`webui` 可作为独立可选入口，二者共存。

---

## 4. 功能地图（功能 → 页面 → 实现）

| 页面 | 承载功能 | 复用（已存在） | 新增 |
|---|---|---|---|
| **① 实时监控** | 4.3 视觉全链（检测/姿态/状态/风险/排序）+ E6 云边增强状态 | `CameraService`、感知管线、`src/main.py` 绘图逻辑 | `FrameHub`、`stream.py`、`/api/observe`、页面 |
| **② 环境数据** | E7 全链（采样/校验/阈值/持续确认/故障/存储） | readings 表、`sensor.config`、`s4.query_readings` | `/api/readings`（聚合窗口）、曲线页、阈值配置入口 |
| **③ 告警中心** | V4.3 人员告警 + E7 传感器告警；详情/关联读数/冷却 | events、sensor_alerts 表、`s4.query_alerts/detail/related` | `/api/alerts` 包装、列表/详情页 |
| **④ 取证档案** | E8 录像 + X5 上传状态机 + 图片/视频播放 | media_evidence 表、`server.media` 签名前途 | `/api/media` + 签名访问页、播放页（预览占位） |
| **⑤ AI 决策** | V4.3 VLM/LLM/Agent + E9 云端调用日志 + E6 云边结果差异 | `llm/vlm/agent`、agent_logs | 单帧分析演示页、云边结果对比视图 |
| **⑥ 语音交互** | V4.3 语音链（提问→ASR→意图→回答→TTS） | `server.api` assistant 链路 | 前端 MediaRecorder 录音 → `/api/assistant` |
| **⑦ 系统状态** | S4-01 状态、E6 云端健康、C4 同步队列、各模块心跳 | C4 outbox、agent_logs | `/api/system` 真实健康聚合、状态页 |

---

## 5. 新增组件与接口清单

### 5.1 新增模块（`webui/` 包，均不改动既有代码）

| 文件 | 职责 |
|---|---|
| `webui/__init__.py` | 包标识 |
| `webui/framehub.py` | 线程安全单帧缓冲：`put(frame, meta)` / `get_latest()` |
| `webui/stream.py` | MJPEG `StreamingResponse`（从 FrameHub 读流，发送 `--frame` 边界） |
| `webui/auth.py` | 登录校验 + 会话签发 + `check_session` 依赖（保护 API/流/静态页） |
| `webui/api.py` | /api/readings · /api/alerts · /api/media · /api/system · /api/observe；复用 `server.s4` 共享查询函数 |
| `webui/server.py` | 单进程装配入口：启动 `CameraService` + 感知管线 + E7/E8 + FrameHub + FastAPI + 静态挂载 |
| `webui/static/` | 7 个页面 + 原生 JS + `vendor/echarts.min.js`（本地） |
| `deploy/systemd/webui.service` | 树莓派开机自启服务文件 |

### 5.2 对既有代码的唯一侵入点

感知管线推理成功路径增加一行（受配置开关 `webui.stream.enabled` 控制，默认关闭不影响原有行为）：

```python
FrameHub.put(annotated_frame_bgr, {"persons": persons, "ranking": ranking, "ts": now})
```

### 5.3 新增/复用接口总览

| 端点 | 鉴权 | 说明 |
|---|---|---|
| `GET /stream.mjpg` | 会话 | MJPEG 实时流 |
| `GET /api/observe` | 会话 | 最近一帧检测结果 JSON（person 列表/状态/风险/排序） |
| `GET /api/readings?window=1h&sensor_id=` | 会话 | 温湿度曲线数据（聚合窗口，直连 DB） |
| `GET /api/alerts?category=&page=` | 会话 | 告警列表（复用 `s4.query_alerts`） |
| `GET /api/alerts/{key}` | 会话 | 告警详情（复用 `s4.query_alert_detail/related`） |
| `GET /api/media?source=` | 会话 | 取证任务列表（media_evidence） |
| `POST /api/media/{id}/access` | 会话 | 签发短期签名播放 URL（复用 `server.media` 逻辑） |
| `GET /api/system` | 会话 | 模块健康聚合（相机/传感器/云端/同步/心跳） |
| `POST /api/analyze` | 会话 | 单帧上传 → VLM/LLM/Agent 全链演示（复用 `server.api` 逻辑） |
| `POST /api/assistant` | 会话 | 语音(audio)/文本问答 → TTS 播放（复用 `server.api` assistant 链路） |
| `POST /api/login` / `POST /api/logout` | 公开 | 登录/登出 |

### 5.4 鉴权细节

- 密码配置：环境变量 `WEBUI_PASSWORD`（不落 git，符合红线）。
- 会话：登录成功签发随机 token 存服务端内存/本地文件 + HttpOnly cookie。
- 保护面：除 `/api/login` 与静态登录页外，所有 API、`/stream.mjpg`、媒体、业务页面均要求会话；未登录重定向登录页。
- 复杂度匹配"局域网小工具"：不做用户体系、不做密码找回，单一密码即可。

---

## 6. 七页面详细设计

### ① 实时监控页（核心验收点）
- 左侧大画面：`<img src="/stream.mjpg">`，叠加信息在**画面内**（沿用 cv2 绘制的 bbox/骨架/状态/风险/排序榜，直接看流即可）。
- 右侧面板：最新一帧结构化结果（`/api/observe`，轮询 1s）：人员表（id/状态/置信度/risk/priority）、排序 Top-K、当前帧时间、感知 fps。
- 顶部徽章：摄像头在线/离线、云端增强状态（X4 本地兜底生效中/云端暂停/云端复核中）。
- 兜底：流/帧不可用时显示占位与原因（对齐"不给白屏"的既有要求）。

### ② 环境数据页
- ECharts 双轴折线图：温度（℃）主轴、湿度（%）副轴；叠加高温阈值线（`temperature_threshold` 与 `level2_threshold`）。
- 窗口切换：1h / 6h / 24h；实时模式每 `sample_period_seconds` 自动刷新。
- 卡片：当前温度/湿度、最近一次警报时间、传感器状态（在线/离线/故障，来自 E7 故障记录）。
- 阈值配置：展示当前配置值（`config/edge.yaml`）与修改入口（写回配置并提示重启生效，或运行时注入）。

### ③ 告警中心页
- Tab/筛选：人员告警 / 传感器环境告警 / 全部。
- 列表：时间、类型、severity、状态（active/resolved）、人员状态或温度读数、阈值。
- 详情（抽屉/页）：基础信息 + 关联读数 + 关联媒体（跳取证档案）+ 冷却状态。

### ④ 取证档案页
- 列表：media_evidence（source/类型/status/upload_status/时间）。
- 图片直接缩略图；视频点击 → `POST /api/media/{id}/access` 拿到签名 URL 后 `<video>` 播放。
- 状态机可视化：待处理 → 处理中 → 成功 / 失败待重试；失败任务显示可重试标记（对齐 X5-04 语义）。

### ⑤ AI 决策页
- 单帧分析演示：本地上传图 → `/api/analyze` → 分栏展示 VLM（scene_type/severity/hazards）、LLM（event_summary/rescue_suggestions/task_proposals）、Agent 收敛动作。
- 历史分析：查 agent_logs / events，展示本地 vs 云端结果差异（来自 E6 记录）。
- 说明文案：一切输出为**建议**，最终处置由人工决定（对齐项目口径）。

### ⑥ 语音交互页
- 录音按钮：浏览器 MediaRecorder → 上传 wav（复用 `VoiceAssistant.handle(audio=...)`）→ 显示回答文本 + 自动播放 TTS。
- 也可直接输入文本提问。
- 兜底：ASR/TTS 未配置/无网时显示明确"语音服务不可用，可用文本"（对齐"部分实现"项）。

### ⑦ 系统状态页
- 模块健康表：相机（CameraService 状态/fault）、传感器（last reading 时间戳）、云端（X4 健康/暂停）、Agent（最近心跳）、C4（outbox 待同步数/冲突数）、DB（大小/表计数）。
- 版本与运行时长、进程 PID。
- 该页是 S4-01 占位的**真实实现**（本地聚合，不走 `/system/status` 占位端点）。

---

## 7. 树莓派部署

```bash
# 1. 代码同步到树莓派（或 git clone）
# 2. 依赖补装（requirements_pi 基础上增加 fastapi/uvicorn 已在列，ECharts 为静态文件）
# 3. 配置
export WEBUI_PASSWORD='<局域网弱口令>'   # 或 systemd Environment= 注入
# 4. 启动
python -m webui.server --config config/edge.yaml --port 8080
# 5. 开机自启
sudo cp deploy/systemd/webui.service /etc/systemd/system/ && sudo systemctl enable --now webui
```

资源预估：现有感知管线已吃大头（模型加载）；webui 新增约 100~200MB 常驻 + JPEG 编码 CPU（与推理同核，帧率由推理背压，可忽略额外排队）。真机需实测内存/温度，内存不足时调低 e8.record_seconds 或采样周期。

---

## 8. 风险与限制

| 风险 | 等级 | 缓解 |
|---|---|---|
| 树莓派 CPU 推理帧率有限（画面非 30fps） | 已知限制 | 展示为"实时感知画面"而非监控级视频；不改推理通路 |
| 摄像头资源独占 | 中 | 由 CameraService 唯一持有，webui 只订阅；E8 与感知共享已有机制 |
| 多客户端同时看流重复编码 | 低 | 限制并发观看订阅数（如 3），或缓存最近帧给相近客户端 |
| 断网导致云服务（语音/VLM/云端复核）不可用 | 中 | 所有在线能力做"不可用"占位兜底；本地识别/告警不断（对齐项目铁律） |
| 敏感画面裸奔 | 已由 D4 缓解 | 登录鉴权覆盖全部面 |
| 单进程崩了全部不可用 | 中 | 感知/E7 线程 daemon + 异常隔离；systemd Restart=on-failure |

---

## 9. 实施里程碑（全部覆盖，分批交付）

| 里程碑 | 内容 | 验收标准 |
|---|---|---|
| **M0 骨架+鉴权** | `webui.server` 起得来；登录页；7 页导航框架；`/api/system`；直连 DB 查告警 | 浏览器登录后进入首页，系统状态页显示真实健康 |
| **M1 实时监控** | FrameHub + `/stream.mjpg` + `/api/observe` + 实时监控页 | 摆动作/模拟人员，浏览器实时看到 bbox+骨架+状态+排序 |
| **M2 环境曲线** | `/api/readings` + ECharts 曲线页 + 传感器状态卡片 | 温湿度曲线随时间增长，阈值线显示，传感器离线有提示 |
| **M3 告警中心+取证** | 告警列表/详情/关联；media 列表与签名播放 | 一条 E8 录像从告警中心能点开播放 |
| **M4 AI 决策+语音** | `/api/analyze` 演示页；录音问答页 | 上传一帧出 VLM/LLM/Agent 全链结果；语音问现场状态可答 |
| **M5 部署打磨** | systemd 服务、日志、并发限制、真机性能调优 | 树莓派开机自启，稳定运行 |

---

## 10. 验收清单（对齐 SRS 功能编号）

- [ ] REQ-E1~E3（V4.3 检测/姿态/告警）→ ① 实时监控页
- [ ] REQ-E7-01~08（传感器采样/校验/阈值/持续确认/故障/存储）→ ② 环境数据页
- [ ] REQ-E8-01~05（10s 取证录像全链）→ ④ 取证档案页 + ③ 关联
- [ ] REQ-E6-01~07（云边增强状态与结果对比）→ ① 徽章 + ⑤ 对比视图
- [ ] REQ-S4-01~06（系统状态/告警列表/详情/关联/环境数据）→ ③ ② ⑦ 页
- [ ] REQ-X5-01~07（媒体上传/关联/状态/重试/恢复/清理/签名访问）→ ④ 页
- [ ] REQ-X4-01~03（云端推理/健康/日志）→ ⑦ 系统状态 + ⑤ 日志视图
- [ ] V4.3 语音链路（按钮/录音/ASR/问答/TTS）→ ⑥ 语音页（浏览器录音替代实体按钮）
- [ ] V4.3 VLM/LLM/Agent 决策链 → ⑤ AI 决策页