# 把 PC 端导出功能接入云端：给队友的任务提示词

> 前提：你已经在 PC 端实现了导出功能。现在不要重写，直接把它接进云端 FastAPI，做成独立 `/review` 页面，和当前大屏并存。

## 最终目标

云端同时提供两个链接，互不影响：

- 比赛 A（当前大屏，冻结不动）：
  `https://method-technology-tribunal-armor.trycloudflare.com/screen-v2/`
- 比赛 B（你的导出/复盘页）：
  `https://method-technology-tribunal-armor.trycloudflare.com/review`

**方案 A：不做第二个完整大屏。** 只新增 `/review` 页面和导出接口；当前 `/screen-v2/`、风扇按钮、真实摄像头、真实航拍地图全部保持原样。

---

## 基线

从当前冻结版本新建分支：

```bash
git fetch --tags
git checkout -b cloud-review v4.4-competition-a-20261210
```

这个 tag 已经包含当前大屏、风扇代理、真实摄像头和灾害航拍地图。**不要删掉或改坏 `/api/fan` 等现有路由。**

---

## 只允许改这些文件

- 新增 `cloud/review.py`
- 新增 `cloud/templates/review.html`（如果你 PC 端已有 HTML，可以改造成这个文件）
- `cloud/app.py`：只加一行 `include_router`
- `cloud/README.md`：补一段说明

**不要改：**

- `screen/`（当前大屏和构建产物）
- `src/`
- `webui/`
- `server/`
- `deploy/`
- `cloud/ingest.py`
- `cloud/camera.py`
- `cloud/env.py`
- `cloud/requirements.txt`

---

## 接口要求

### 1. `GET /review`

- 登录后访问，复用 `webui.auth.require_page`
- 返回 `cloud/templates/review.html`
- 页面自包含，内联 CSS/JS，无外部 CDN
- 显示：读数数量、传感器告警数、高风险事件数、温度峰值、最高风险人员、媒体取证数
- 显示最近 20 条告警/事件
- 提供“下载全部 ZIP”、单表 CSV、summary.json 链接
- 页面默认全量导出，不做日期筛选，避免时区问题

### 2. `GET /api/review/summary`

- 登录后访问，复用 `webui.auth.require_api`
- 返回英文 key 的 JSON
- 至少包含：
  `counts`、`temperature`、`sensor_alerts`、`events`、`highest_risk_person`、`media`、`tasks`、`faults`、`notes`
- 响应头加 `Cache-Control: no-store`

### 3. `GET /api/review/export.zip`

- 登录后访问
- ZIP 内含：
  - `readings.csv`
  - `sensor_alerts.csv`
  - `events.csv`
  - `media_evidence.csv`
  - `summary.json`
- CSV 用 `utf-8-sig`，Excel 直接打开不乱码

### 4. `GET /api/review/export.csv?kind=...`

- `kind` 只允许 `readings` / `sensor_alerts` / `events` / `media_evidence`
- 其他值返回 400

### CSV 列

`readings.csv`：

```text
reading_id,sensor_id,temperature,humidity,device_captured_at,edge_received_at,received_at
```

`sensor_alerts.csv`：

```text
alert_id,type,severity,temperature,humidity,threshold,status,occurred_at,resolved_at,device_captured_at,reading_id
```

`events.csv`：

```text
event_id,ts,type,severity,person_id,payload
```

`media_evidence.csv`：

```text
media_id,source,ref_id,media_type,status,upload_status,captured_at
```

`media_evidence` 不要输出 `local_path` 绝对路径。

---

## 复用你 PC 端的实现

你已经在 PC 端做过导出，按这个原则搬：

1. 把 PC 端的**统计/导出核心函数**抽出来，放进 `cloud/review.py`
2. 如果 PC 端是独立脚本，保留它的统计口径和 CSV 列，只把数据源改成 `DRRM_DB`
3. 如果 PC 端是 HTML 页面，改造成 `cloud/templates/review.html`，API 调用改成同源 `/api/review/...`
4. 不要重新发明一套统计逻辑；以你 PC 端已经验证过的结果为准
5. 不要引入 pandas/openpyxl/Jinja2；用标准库 `csv`、`json`、`zipfile`、`sqlite3`

---

## 数据库要求

- 路径用环境变量 `DRRM_DB`
  - ECS：`/opt/iot-cloud/data/drrm.db`
  - 本地默认：`data/drrm.db`
- 只读连接：

```python
sqlite3.connect("file:<abs_path>?mode=ro", uri=True)
```

- 执行：

```sql
PRAGMA query_only=ON;
```

- **禁止建表、INSERT、UPDATE、DELETE、迁移、写 WAL**
- **禁止修改本地或 ECS 的 `drrm.db`**
- 如果只读打开因 WAL 失败：复制数据库到临时文件读副本，绝不写原库
- 用 `PRAGMA table_info` 检查表/列；缺表缺列跳过并在 `notes` 说明，不要返回 500

---

## 统计口径

- 温湿度：数量、最低/最高/平均温度、最高温度时间、湿度范围；空表显示 `N/A`
- 告警：`sensor_alerts` 总数、active/resolved、按 type/severity 分组
- 高风险事件：`events` 中 severity 为 HIGH/CRITICAL 的条数，`heartbeat` 不算
- `sensor_alerts` 和 `events` 必须分开显示，不能合并成一个数字
- 最高风险人员：
  - 优先看 `persons.latest_risk`
  - 没有就从 `events` 中筛选 `person_id` 非空的高风险事件
  - 按 person_id 统计，取数量最多且时间最新的
  - 没有显示 `N/A`
- 媒体：按 status/source 计数
- 任务/Agent：`tasks` 按 status 计数，`agent_logs` 总数和平均 `latency_ms`
- 故障：`sensor_fault_events` 按 fault_type/status 计数，最近一条
- 数据范围：各表最小/最大时间

---

## 时间与安全

- 数据库里同时存在 `2026-12-03T22:56:41.238255`（无时区）和 `2026-12-03T22:37:46+08:00`（带时区）
- 必须都能解析，不能直接比较 naive 和 aware datetime
- 显示统一为 `YYYY-MM-DD HH:MM:SS`
- 每张表最多 100000 行，超出截断并在报告里标注
- CSV 注入防护只对文本字段做（`= + - @` 开头加 `'`）；温度/湿度数字不要加
- 不暴露数据库绝对路径、堆栈或密钥
- 页面渲染 DB 值时用 `textContent` 或 `html.escape`，禁止直接 `innerHTML` 拼 DB 数据
- 页面/API 加 `Cache-Control: no-store`

---

## 代码规范

- Python 代码、变量、注释、CLI、CSV 表头、JSON key 用英文
- HTML 展示文案可以用中文
- 只用 Python 标准库 + 现有 FastAPI
- 不新增依赖；不要安装 torch、mediapipe、pandas

---

## 本机验证

用项目现有 venv，或新建 venv 只装 `cloud/requirements.txt`：

```bash
python -m venv .venv-cloud
.venv-cloud/Scripts/pip install -r cloud/requirements.txt
set WEBUI_PASSWORD=devpass
set DRRM_DB=D:\path\to\cloud_copy.db
.venv-cloud/Scripts/python -m uvicorn cloud.app:app --host 127.0.0.1 --port 8090
```

打开：

```text
http://127.0.0.1:8090/login.html
```

验证：

1. `/screen-v2/` 仍然正常
2. `/api/fan` 仍然正常
3. `/review` 登录后正常打开
4. `/api/review/summary` 返回 JSON
5. `/api/review/export.zip` 能下载并解压出 5 个文件
6. CSV 用 Excel 打开正常
7. 空表不报 500
8. 运行前后 `data/drrm.db` 修改时间不变
9. `git diff` 只包含允许改动的文件

本机 `data/drrm.db` 的 `readings`/`sensor_alerts` 可能是 0 行，这是正常的；要验证温度峰值，用 ECS 数据库副本。

---

## Git 交付

```bash
git add cloud/review.py cloud/templates/review.html cloud/app.py cloud/README.md
git commit -m "feat(cloud): port PC export into review page and CSV export"
git push -u origin cloud-review
```

推分支后开 PR。

**不要 merge，不要部署 ECS，不要重启 `drrm-cloud.service`，不要重启 cloudflared，不要改 `screen/`。**

部署和最终第二个比赛链接由负责人完成。

---

## 最终交付结果

负责人部署后：

- 比赛 A：`/screen-v2/` 保持当前版本
- 比赛 B：`/review` 带导出数据功能
- 两个链接同一个域名、同一个登录密码，互不影响
- 当前大屏的风扇、摄像头、航拍地图不受影响
