# Disaster_Rescue_DRRM · V4.4

**灾害现场智能监测与救援辅助系统**  
Disaster Rescue Dynamic Risk Ranking Model (DRRM)

树莓派边缘感知 + 云端汇聚 + 多模态 AI + 远程控制 + 数据留档的灾害救援辅助系统。

> 定位：为应急救援提供信息与决策辅助，**不是**完全自动救援系统；最终处置由人工决定。

---

## 1. 项目概览

系统以 **树莓派 5** 作为边缘节点，完成真实摄像头采集、人员检测、姿态/状态识别、DRRM 风险评估与救援排序；通过 **OneNET / 反向 SSH 隧道**与 **ECS 云端 FastAPI 服务**协同，在浏览器大屏上提供：

- 实时现场态势：真实摄像头画面、灾害航拍地图、人员统计、风险等级、最新告警
- 环境监测：DS18B20 温度、DHT11 湿度（可选）、高温阈值告警
- 远程控制：通过公网大屏控制 L298N 驱动的散热风扇
- 智能研判：VLM 场景理解、LLM 决策建议、Agent 任务规划、语音问答
- 数据存储：SQLite 持久化读数、告警、事件、任务、媒体取证
- 开机自启：树莓派 systemd 管理 webui、OneNET 上传、反向隧道

### 当前云端大屏

- 新大屏：`/screen-v2/`
- 旧版 WebUI：`/env`、`/alerts`、`/media`、`/ai`、`/voice`、`/system` 等
- 公网入口由 Cloudflare Tunnel 提供，地址以实际部署为准（临时隧道重启后 URL 会变化）

---

## 2. 系统架构

```text
┌──────────────────────── Raspberry Pi 5 ────────────────────────┐
│  OV5647 Camera (1280x720)  DS18B20 温度  DHT11 湿度（可选）     │
│  L298N + 直流风扇（GPIO27 控制）                               │
│   ↓                                                             │
│  webui FastAPI :8081                                            │
│    ├─ 摄像头 / YOLO / MediaPipe / 状态 / DRRM 风险 / 排序        │
│    ├─ /stream.mjpg（局域网 MJPEG）                              │
│    ├─ /api/frame.jpg（云端低码率最新帧快照）                     │
│    ├─ /api/fan（GPIO27 风扇控制）                               │
│    └─ /api/observe、/api/readings、/api/alerts ...              │
│   ↓                                                             │
│  OneNET MQTT 上传（温度）                                       │
│   ↓                                                             │
│  Pi 主动 SSH 反向隧道 -R 127.0.0.1:19090:127.0.0.1:8081          │
└────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌──────────────────────── ECS 云端 FastAPI ──────────────────────┐
│  cloud.app:app :8081（127.0.0.1）                              │
│    ├─ OneNET 拉取写入 SQLite / 高温告警状态机                    │
│    ├─ Pi 代理：observe / stream / media / snapshots / AI / 语音  │
│    ├─ 风扇非阻塞代理：缓存状态 + 后台调用 Pi                     │
│    ├─ /api/frame.jpg 最新帧代理                                 │
│    └─ 静态页面：/screen-v2/ 与旧版 WebUI                        │
│   ↓                                                             │
│  Cloudflare Tunnel → 公网 HTTPS 大屏                            │
└────────────────────────────────────────────────────────────────┘
```

### 边缘端（Raspberry Pi 5）

- **摄像头**：OV5647，1280×720 @15fps
- **视觉链路**：YOLO26n 检测 → MediaPipe Pose 33 关键点 → 五状态识别（Standing / Sitting / Lying / Fall / Help-Waving）→ DRRM 风险评分与救援排序
- **传感器**：DS18B20 温度；DHT11 湿度（GPIO17，读取失败时仅丢湿度，不影响温度）
- **风扇**：L298N + 直流风扇，GPIO27 逻辑控制；4 节 5 号电池（6V）独立给电机供电
- **webui**：单进程 FastAPI，提供摄像头流、感知结果、传感器、风扇、告警、语音和 AI 代理；启动失败时摄像头可降级 demo 帧源

### 云端（ECS）

- **FastAPI**：`cloud/app.py`，默认监听 `127.0.0.1:8081`
- **SQLite**：`DRRM_DB`，默认 `/opt/iot-cloud/data/drrm.db`
- **OneNET 接入**：`cloud/ingest.py` 使用产品 AccessKey（旧版 secure-auth `2018-10-31`）轮询设备属性，写入 `readings` 并驱动高温告警状态机
- **Pi 代理**：`cloud/camera.py` 登录 Pi webui 会话，代理摄像头、媒体、快照、AI、语音
- **风扇代理**：`cloud/fan_proxy.py` 后台刷新状态、内存缓存、POST 后台执行，避免公网隧道等待导致按钮超时
- **大屏**：`screen/` Nuxt 3 SPA，构建产物挂载在 `/screen-v2/`

---

## 3. 核心功能

### 3.1 实时监控与大屏

- `/screen-v2/`：左侧人员统计、风险等级、最新告警；中间灾害航拍底图 + 真实摄像头 + 救援任务；右侧环境温度趋势 + 语音问答；顶部状态栏含风扇开关
- 局域网摄像头：`/stream.mjpg` MJPEG 实时流（带检测标注）
- 公网摄像头：`/api/frame.jpg` 最新 JPEG 快照轮询；新大屏自动并发拉取、只显示最新帧，避免弱网旧帧积压
- `webui/sources.py` 直接取 `CameraService.latest()` 最新帧，避免 24 帧 FIFO 队列造成约 1.6 秒旧帧延迟

### 3.2 风扇远程控制

- 树莓派：`webui/fan.py` 使用 `gpiozero` 控制 BCM GPIO27；默认关闭，重启后不会自转；GPIO 占用失败会自动重试
- 云端：`GET /api/fan` 返回缓存状态；`POST /api/fan` 立即返回并后台调用树莓派
- 大屏右上角按钮按**动作**显示：停转时“风扇 打开”，转动时“风扇 关闭”

接线摘要（详细说明见文档/历史记录）：

| 连接 | 接到 L298N |
|---|---|
| 电池盒正极（4×5 号，6V） | `+12V` |
| 电池盒负极 | `GND`，并与扩展板 GND 共地 |
| 风扇两根线 | `OUT1` / `OUT2` |
| 扩展板 `P27`（BCM27） | `IN1` |
| 扩展板 `GND` | `IN2` |
| 扩展板 `3.3V` | 悬空不接 |
| `ENA` 跳线帽 | 保持插着（板上 5V） |
| L298N `+5V` | 空着，不接电池 |

树莓派使用独立 USB-C 供电，电池只给 L298N 电机电源；**禁止**把电池电压接到树莓派 GPIO 或 5V。

### 3.3 环境监测与告警

- OneNET 温度上传与云端轮询
- 高温两级阈值与恢复状态机（`config/edge.yaml`：默认 40°C / 50°C，恢复 36°C）
- SQLite 表：`readings`、`sensor_alerts`、`sensor_fault_events`、`sensor_status`、`events`、`persons`、`tasks`、`agent_logs`、`media_evidence` 等

### 3.4 多模态 AI、Agent 与语音

- VLM（Qwen-VL）场景理解
- LLM（Qwen）救援建议与任务提案
- Agent：Planner / Executor / Memory / Alarm Fusion，规则约束下执行告警、记录、二次确认、冷却
- 语音链路：录音 → ASR → VoiceAssistant → TTS；当前 Demo 使用模拟按钮，实体 GPIO 按钮接口预留
- 钉钉 Webhook 报警、OSS 图片（可选）

### 3.5 数据持久化与复盘

- 云端 SQLite 汇聚温度、告警、人员事件、任务、媒体取证
- 旧版 WebUI 提供环境、告警、媒体、AI、语音、系统页面
- PC 端复盘导出作为独立功能/其他比赛内容维护，不在当前主分支默认启用

---

## 4. 目录结构

```text
cloud/        云端 FastAPI：OneNET 拉取、告警、Pi 代理、风扇代理、静态大屏
screen/       新大屏 Nuxt 3 源码（构建产物 screen/.output/public 不入库）
webui/        树莓派 WebUI：摄像头、感知管线、帧流、传感器、风扇、静态旧页面
src/          端侧核心：检测、姿态、状态、DRRM 风险、Agent、OneNET、数据库
server/       原 Gateway / S4 数据查询与推理服务
miniprogram/  微信小程序（态势展示与告警查看）
config/       阈值、引脚、模型等配置
deploy/       systemd 单元、树莓派 OneNET/反向隧道脚本
docs/         部署、接口、设计说明
scripts/      联调、构建、演示脚本
tests/        单元与联调测试
models/       模型权重（不入库，随附件包提供）
data/         小样例数据与运行时数据库（数据库/媒体不入库）
```

---

## 5. 部署与启动

### 5.1 树莓派

首次准备脚本（仓库内 `deploy/pi/`）：

```bash
cp deploy/pi/onenet_publish_loop.py /home/pi/
cp deploy/pi/start_onenet_upload.sh /home/pi/
cp deploy/pi/start_reverse_tunnel.sh /home/pi/start_drrm_tunnel.sh
chmod +x /home/pi/start_onenet_upload.sh /home/pi/start_drrm_tunnel.sh
```

手动启动：

```bash
cd /home/pi/Disaster_Rescue_DRRM_V4.4_B

# 1) webui：摄像头 + 感知 + 传感器 + 风扇接口
nohup bash start_webui.sh > /tmp/webui.log 2>&1 &

# 2) OneNET 温度上传
nohup bash /home/pi/start_onenet_upload.sh > /tmp/onenet.log 2>&1 &

# 3) 树莓派主动连接 ECS 的反向隧道（断线自动重连）
nohup setsid bash /home/pi/start_drrm_tunnel.sh < /dev/null > /tmp/drrm_tunnel.log 2>&1 &
```

树莓派启动前需要一把已授权到 ECS 的专用 SSH key（默认 `/home/pi/.ssh/drrm_tunnel_ed25519`），ECS 侧限制只允许 `127.0.0.1:19090` 远程监听。

### 5.2 开机自启（树莓派 systemd）

仓库 `deploy/systemd/` 提供三个单元：

- `drrm-webui.service`
- `drrm-onenet.service`
- `drrm-tunnel.service`

启用：

```bash
sudo cp deploy/systemd/drrm-webui.service \
        deploy/systemd/drrm-onenet.service \
        deploy/systemd/drrm-tunnel.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now drrm-webui drrm-onenet drrm-tunnel
```

管理：

```bash
systemctl status drrm-webui drrm-onenet drrm-tunnel
sudo systemctl restart drrm-webui
journalctl -u drrm-webui -n 50 --no-pager
```

ECS 侧 `drrm-cloud.service` 也应设置 `enabled`；Cloudflare quick tunnel 目前按需手动运行，重启后公网 URL 可能变化。

### 5.3 云端 ECS

```bash
cd /opt/iot-cloud/Disaster_Rescue_DRRM
pip install -r cloud/requirements.txt
python -m uvicorn cloud.app:app --host 127.0.0.1 --port 8081 --workers 1
```

环境文件默认读取 `/etc/drrm-cloud.env`（可用 `CLOUD_ENV_FILE` 覆盖）。

### 5.4 公网访问

在 ECS 上运行 Cloudflare Tunnel，把 `127.0.0.1:8081` 暴露为 HTTPS：

```bash
cloudflared tunnel --url http://127.0.0.1:8081 --no-autoupdate
```

输出的 `https://*.trycloudflare.com` 地址即为公网入口；登录后访问 `/screen-v2/`。临时隧道 URL 在重启后会变化，正式比赛/演示建议使用命名隧道或固定域名。

---

## 6. 环境变量

密钥和密码不要提交 Git，使用服务器上的 env 文件/进程环境变量。

### 云端（`/etc/drrm-cloud.env`）

| 变量 | 说明 |
|---|---|
| `WEBUI_PASSWORD` | 云端 WebUI 登录密码 |
| `DRRM_DB` | SQLite 路径，如 `/opt/iot-cloud/data/drrm.db` |
| `ONENET_PRODUCT_ID` / `ONENET_DEVICE_NAME` | OneNET 产品与设备名 |
| `ONENET_PRODUCT_ACCESS_KEY` | 产品 AccessKey（不是项目 KEY） |
| `ONENET_API_BASE` | 默认 `https://iot-api.heclouds.com` |
| `ONENET_SENSOR_ID` | 默认 `ds18b20-01` |
| `ONENET_POLL_SECONDS` / `ONENET_OFFLINE_SECONDS` / `ONENET_HISTORY_HOURS` | 轮询/离线/历史范围 |
| `PI_WEBUI_BASE` | Pi 隧道地址，默认 `http://127.0.0.1:19090` |
| `PI_WEBUI_PASSWORD` | Pi webui 登录密码（代理使用） |

### 树莓派

| 变量/文件 | 说明 |
|---|---|
| `WEBUI_PASSWORD` | Pi webui 登录密码 |
| `FAN_GPIO_PIN` | 风扇 GPIO，默认 `27` |
| `VLM_API_KEY` / `LLM_API_KEY` | Qwen-VL / Qwen LLM |
| `DINGTALK_WEBHOOK` | 钉钉告警机器人 |
| `ONENET_CONFIG` / `ONENET_PRODUCT_ID` / `ONENET_DEVICE_NAME` / `ONENET_DEVICE_KEY_FILE` | OneNET MQTT 配置 |
| `TTS_API_KEY` / `ASR_API_KEY` | 语音服务（通常与 VLM key 共用） |

详细变量名见 `deploy/systemd/edge.env.example`、`config/` 和启动脚本。

---

## 7. 当前实现状态

### 已实现

- 树莓派真实摄像头采集、感知、风险排序
- 云端 FastAPI、SQLite、OneNET 拉取与高温告警
- 新大屏 `/screen-v2/`：灾害航拍地图、真实摄像头、人员/风险/告警/任务/环境/语音
- 公网快照轮询摄像头 + 局域网 MJPEG
- 风扇远程控制（云端非阻塞代理 + GPIO27）
- 反向 SSH 隧道（树莓派主动连接 ECS）
- 树莓派 webui / OneNET / 隧道 systemd 开机自启
- VLM/LLM/Agent/语音/钉钉/OSS 等原有能力
- 微信小程序源码

### 已知限制

- 公网大屏摄像头使用低码率快照轮询，约 1–2 帧/秒，受 Cloudflare 临时隧道延迟影响
- 带检测标注的视频流约 3fps（Pi 5 推理速度限制），不是 15fps 原始画面
- 风扇为远程手动控制，不是自动温控
- Cloudflare quick tunnel URL 重启会变化；正式提交建议固定域名
- 地图为真实灾害航拍底图（FEMA / Public Domain，示意位置），未接入真实 GPS 坐标
- 摄像头/告警在实验室演示环境拍摄，不冒充真实灾区
- 实体语音按钮未接入；当前使用模拟按钮
- 模型权重、数据库、运行日志、env、媒体证据不入库

---

## 8. 分支与版本

- `main`：当前对外提交/展示分支，已包含云端、大屏、WebUI、风扇、摄像头与开机自启
- 历史开发分支保留在 `feature/*`，便于追溯
- 版本标签：
  - `v4.4-new`：带新大屏/风扇/公网快照的版本快照
  - `v4.4-autostart`：增加树莓派 systemd 自启单元的版本标签
  - 后续更新可基于 `main` 重新打标签

---

## 9. 许可与使用范围

- 本项目整体以 **GNU Affero General Public License v3.0（AGPL-3.0）** 发布，全文见仓库根目录 `LICENSE`。
- 说明：检测框架采用 Ultralytics YOLO（AGPL-3.0），本项目未修改其框架源码，权重与业务代码独立；按 AGPL-3.0 要求，使用该框架的衍生作品需以同等许可开放源码，故本仓库整体采用 AGPL-3.0。
- 使用范围：允许学习、研究、复现与二次开发；若通过网络向第三方提供服务，须按 AGPL-3.0 第 13 条向使用者提供对应源码。
- 第三方组件各自遵循其原始许可（Ultralytics AGPL-3.0、MediaPipe Apache-2.0、Picamera2 BSD-2-Clause、FastAPI MIT、OpenCV Apache-2.0、SQLite Public Domain），详见作品介绍文档表 7-1。
- 模型权重 `models/disaster_best.pt` 由本项目成员自主训练，随参赛附件包提供，同样适用上述许可。
