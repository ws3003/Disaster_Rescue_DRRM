# DRRM 云服务接入方案（定稿 v1.0）

> 状态：**已批准，待逐项实施**　|　日期：2026-11-28　|　分支：feature/v4.4-b-backend
> 定位：本文件是唯一权威依据。实施顺序 = P1.1 → P1.2 → P1.3 → （P2 视需要开启）。
> 范围红线：**不重构现有架构、不改 src 核心链路、每完成一项必须验证运行、不提前开发树莓派部署**（本方案仅新增外部云接入与少量增量代码）。

---

## 1. 目标

在现有「Pi 感知 → 钉钉告警+图 → OSS → 通义 VLM/LLM」已跑通的云主链路上，补齐四个真实短板：

1. **告警送达的最后一米**：DingTalk 断网/没看群时，HIGH 级告警无人接收 → 加短信保底。
2. **现场示警**：PRD 白名单自主动作"现场示警"未接线 → 加 TTS 语音播报。
3. **指挥员远程看现场**：webui 仅局域网可达 → 加轻量服务器 + frp 公网入口。
4. **行动闭环在 webUI 可见**：告警中心直接亮出 钉钉✅/短信✅/播报✅ 送达回执 → 加 P1.4 展示增强。

不做（详见 §6）：人脸识别、直播/CDN、跨云存储常规多活、救援调度平台。

---

## 2. 现状盘点（已核实的代码依据）

| 链路 | 实现位置 | 状态 |
|---|---|---|
| 钉钉告警 markdown | `src/tools/channels.py` DingTalkChannel.send_markdown；`communication_tool.py:_build_dingtalk_markdown`（首行含"灾害报警"安全关键词） | ✅ 在用 |
| 钉钉告警图（picURL） | `communication_tool.py:_resolve_public_image` / `_upload_snap_image` → `src/storage.py:OSSStorageProvider.upload` | ✅ 在用（公网桶 `disaster-rescue-images`） |
| 通义 VLM/LLM | `src/vlm/client.py`、`src/llm/client.py`（provider:`mock\|qwen`，OpenAI 兼容） | ✅ 在用 |
| ASR 真实现（Paraformer-v2） | `src/tools/voice_tool.py:_asr_aliyun`（OSS 传音频→异步任务→轮询） | ⚠️ 已写好，未启用 |
| TTS 真实现（百炼 qwen-tts） | `voice_tool.py:_tts_live`（返回 audio_url，**不本地落盘**） | ⚠️ 已写好，未启用 |
| TTS 默认分支（本地 edge-tts） | `voice_tool.py:_tts_edge`（zh-CN-XiaoxiaoNeural，Pi 实测 CLI 可用） | ✅ 默认走这条 |
| Pi 播音 | `src/voice/speaker.py`（mp3→mpg123 / wav→aplay -D plughw:2,0） | ✅ 就绪 |
| webui 监听 | `webui/server.py` 已绑 `0.0.0.0`，端口 8081 | ✅ 就绪，缺公网 |
| 启动/密钥注入 | `start_webui.sh` 整体 source `~/.config/disaster-rescue/webui.env`（chmod 600），VLM key 缺省从 `~/.bashrc:129/130` 提取 | ✅ 就绪 |

---

## 3. P1.1 短信保底（阿里云短信）

### 目标 / 不做
- HIGH 级告警与钉钉**并行/独立**发一条短信到值班手机；短信失败仅记日志，**不打断、不入队**（离线补发短信成本高且无意义）。
- 不做：低优先级短信、完美送达保证、多通道队列化。

### 需要开通
1. 阿里云控制台 → 短信服务（SMS）。
2. 申请**签名**（如 `灾害救援`）+ **模板**（如 `检测到人员${state}，风险等级${priority}，请查看钉钉`）。
3. RAM 子账号 AK（**只授权 SMS 相关权限**，不拿主账号 AK）。

### 代码改动（全部增量在 `src/tools/communication_tool.py`）
1. 新增 `_sms_enabled() -> bool`：读 `SMS_ENABLE` + `SMS_PHONE`，都非空才返回 True。
2. 新增 `_send_sms_aliyun(alert) -> dict`：
   - 用 `requests` 直调 `https://dysmsapi.aliyuncs.com/`，**RPC v1 签名**（HMAC-SHA1 + 参数按字典序 + RFC3986 百分号编码），约 60 行，**不装 SDK**。
   - 业务参数：`PhoneNumbers`（逗号分隔多手机号）、`SignName`、`TemplateCode`、`TemplateParam`（JSON，含 state/priority/risk_score）。
   - 全程 try/except，返回 `{ok, error}`，不抛异常。
3. `_send_alert` 尾部（markdown 发送分支结束后）追加：
   ```python
   if self._sms_enabled() and str(alert.get("severity","")).upper() == "HIGH":
       sms = self._send_sms_aliyun(alert)
       # 结果并入返回 dict: sms_ok / sms_error
   ```
   （`SMS_ALWAYS=true` 时对任意 severity 都发。）
4. 返回 dict 增加 `sms_ok` / `sms_error` 字段。
5. `_append_log` 每次记录**带 `event_id`**（取 alert 的 event_id，缺失记 `"-"`）——P1.4 展示回执靠它关联告警中心对应条目。

### 环境变量（所有 key 只写 `~/.config/disaster-rescue/webui.env`，脚本零改动）
```
SMS_ENABLE=true
SMS_ACCESS_KEY=…            # RAM 子账号
SMS_ACCESS_SECRET=…
SMS_SIGN_NAME=灾害救援
SMS_TEMPLATE_CODE=SMS_…
SMS_PHONE=138…,139…         # 逗号分隔
SMS_ALWAYS=                  # 可选：true=全等级都发
```

### 验证（P1.1 完成判据）
1. `venv/bin/python -c` 构造一次 `severity=HIGH` 的 `send_alert`（channel=mock）→ 无异常、`sms_ok` 字段出现。
2. 置真 key，真机触发一次 Fall/high_risk → 手机收到短信 + 钉钉照常。
3. 故意把 `SMS_ACCESS_SECRET` 填错 → 主流程（钉钉）不受影响，日志留 `sms_error`。
4. 低风险（如 Standing）告警**不**发短信。

---

## 4. P1.2 现场语音示警（TTS 播报）

### 目标 / 不做
- `send_alert` 真正成功（comm 返回 ok）且 `severity=HIGH` 时，Pi 音箱 TTS 播报示警。
- 不做：把语音绑进 Agent 决策链 / 让 LLM 自主决定喊话 / ASR 启用（ASR 代码已就绪，本文不展开）。

### 新增文件 `src/voice/alert_broadcaster.py`
```
broadcast(alert) -> dict
  1) 取文案字段: person_id / state / priority / risk_score
  2) 文案模板（固定，避免 LLM 自由发挥）:
     "检测到人员{id}，状态{state}，风险等级{priority}，请立即查看钉钉并前往现场支援。"
  3) VoiceTool().text_to_audio(文案)
     - 默认 edge（本地 edge-tts，零云成本）
     - ALERT_BROADCAST_TTS=live → 百炼 qwen-tts（返回 audio_url → 下载到 data/voice/alert_*.mp3）
  4) Speaker.play(local_path)
  5) 全程 try/except；结果记一行 data/broadcast_log.jsonl {ok, provider, error, event_id}
  任意失败不抛异常、不阻断主流程。
```

### 接线（唯一 hook）
`src/agent/agent.py` 决策3——**send_alert 成功且记 cooldown 处（~L477）**追加：
```python
if (cfg 里 voice.alert_broadcast 开关开
        and severity == "HIGH"
        and send_alert_result.get("ok")):
    from src.voice.alert_broadcaster import broadcast
    broadcast(alert)
```
- 开关：`config/edge.yaml` 新增 `voice.alert_broadcast: true`（webui 已用 edge.yaml，无需改装配）。
- 播报与"报警真正送达"绑定、受 agent 30min 冷却兜底，调频/费用有界。

### 环境变量
```
ALERT_BROADCAST_TTS=edge        # 默认；live 切百炼（复用 VLM_API_KEY）
TTS_API_KEY=                    # 仅 live 需要
TTS_MODEL=qwen-tts
TTS_VOICE=Cherry
```

### 验证（P1.2 完成判据）
1. `venv/bin/python -c "from src.voice.alert_broadcaster import broadcast; broadcast({'person_id':1,'state':'Fall','priority':'HIGH','risk_score':0.92})"` → USB 音箱出声。
2. 真机 Fall 一次 → 钉钉收到 + 音箱播报同步。
3. 拔掉音箱再触发 → 主流程不崩、`broadcast_log.jsonl` 有 error。

---

## 5. P1.3 webui 公网可达（轻量服务器 + frp）

### 目标 / 不做
- 指挥员在公网（手机 4G）可打开 webui 全部页面（实时监控/环境曲线/告警/AI 决策）。
- webui 代码**零改动**（已绑 0.0.0.0:8081）。
- 不做：systemd 开机自启（沿用用户明确的手动启动方式）、FRP HA、证书自动续期脚本化（安装 certbot 手动续）。

### 部署（默认：**阿里云轻量应用服务器**，同账号统一账单；腾讯轻量可替代）
1. 购轻量服务器（2C1G，约几十元/月）+ 一个域名（如 `drrm.example.com`）解析到公网 IP。
2. 服务器端：
   - 装 `frps`：`frps.toml` 设 `bindPort=7000` + 强随机 `auth.token`。
   - nginx 反代 `https://drrm.example.com → 127.0.0.1:8081`，Let's Encrypt 证书。
   - 安全组只放 80/443/7000。
3. Pi 端 `frpc.toml`：
```toml
serverAddr = "<服务器公网IP>"
serverPort = 7000
auth.token = "<强token>"

[[proxies]]
name = "drrm-webui"
type = "tcp"
localIP   = "127.0.0.1"
localPort = 8081
remotePort = 8081
```
4. `frpc` 加进 `start_webui.sh` 手动拉起（不装 systemd）。
5. 把 `WEBUI_PASSWORD` 从 `123456` 改成强口令（写入 webui.env），并设 `STORAGE_BASE_URL=https://drrm.example.com`（覆盖旧残留 env）。

### 验证（P1.3 完成判据）
1. **手机开 4G（不连家/公司 WiFi）** 访问 `https://drrm.example.com` → 登录 → 实时监控 / DHT11·DS18B20 曲线 / AI 决策自动卡片全部可用。
2. 局域网其他设备仍可走 `http://<PI_IP>:8081`（双入口不冲突）。

### 附带收益（解锁后续）
- 钉钉互动卡片回调 URL、告警图本地直发 URL 都可复用此公网入口（见 P2）。

---

## 6. P1.4 webUI「行动闭环」送达回执展示

### 目标 / 不做
- webUI **告警中心每条告警**直接显示三路送达回执：`钉钉✅ / 短信✅ / 播报✅`（任一失败显示 `⚠️` + 错误摘要）。
- 不做：改动 src 主链路 / 改 DB schema / 给 communication 加新队列——回执是**只读聚合**现有 JSONL。

### 数据来源与关联键
- `data/communication_log.jsonl`（含 `send_alert` 的 `status/dingtalk/sms_ok/sms_error/event_id`，P1.1 起带）
- `data/broadcast_log.jsonl`（P1.2 起带 `event_id`）
- `events` 表 `person_alert` / `high_risk_alert` → **按 `event_id` 关联**，回执才精确挂到对应那条告警。

### 代码改动
1. 后端 `webui/api.py` 新增 `GET /api/alert-echoes`：读两个 JSONL 逐行解析，按 `event_id` 聚合为 `{dingtalk_ok, sms_ok, sms_error, broadcast_ok, broadcast_error, first_sent_at}`。
2. 前端 `webui/static/alerts.js`：告警表新增「送达」列，行内拉 `/api/alert-echoes` 渲染 ✅/⚠️；无回执显示 `—`。
3. 对无 event_id 的旧日志（P1.1 之前的）直接忽略，不回退模糊匹配。

### 验证（P1.4 完成判据）
1. 真机 HIGH 告警 → 告警中心该条显示 `钉钉✅ 短信✅ 播报✅`。
2. 故意把 `SMS_ACCESS_SECRET` 改错再触发 → 该条显示 `短信⚠️`，钉钉/播报仍 ✅，主流程不崩。
3. 清空告警中心后新告警回执正常；旧孤儿日志不显示。

### 依赖
P1.1 / P1.2 先落地（本项只消费它们的日志）。

---

## 7. P2 后续可选（本节默认不做，需要时单开任务）

| 项 | 落点 | 触发条件 |
|---|---|---|
| P2.1 告警图双保险 | `communication_tool.py:_resolve_public_image` 增加「frp 公网 URL 直发 → OSS」两级；若坚持"第二家云存对象"，再加 COS/BOS 上传 fallback | P1.3 跑稳后 |
| P2.2 LLM/VLM 备路 | `src/llm/client.py`、`src/vlm/client.py`：provider 扩 `ernie\|hunyuan`（OpenAI 兼容端点复用 `_completions`），`_dispatch` 失败顺延 | qwen 单点不可接受时 |
| P2.3 钉钉互动卡片（双向） | 卡片按钮 → frp 回调 → Pi 回传实时照片/环境趋势 | P1.3 公网就绪后 |

---

## 8. 明确不做

- 人脸识别 / 图片内容审核（隐私合规高风险，YOLO+VLM 已覆盖）
- 视频直播 / CDN（2.5fps 低帧率体验差、4G 带宽成本大）
- 跨云存储常规多活、多冗余备份（除非覆盖钉钉图片这条关键路径，见 P2.1）
- 救援调度 / 多队伍协同平台（论文/答辩讲愿景）

---

## 9. 执行顺序、工作量、成本

```
P1.1 短信 (~0.5 天) → P1.2 语音示警 (~0.5 天) → P1.4 送达回执展示 (~0.5 天) → P1.3 公网 (~1 天，独立可插)
```
- P1.4 依赖 P1.1/P1.2 先产出带 `event_id` 的日志；P1.3 与其他项独立，可最后做。
- 月度开销：短信 ~0.05 元/条、TTS 按字符、轻量服务器几十元/月 → **演示规模每月 ¥100 以内**。

---

## 10. 凭据与安全规范（务必遵守）

1. **所有新 key 只写 `~/.config/disaster-rescue/webui.env`（chmod 600）**；`start_webui.sh` 已整文件 source，脚本零改动。
2. SMS 用 **RAM 子账号 AK（最小权限）**，不用主账号。
3. 真实密钥**永不进 git**；`.env.example` 只补 key 名注释（无值）。
4. 告警图走 OSS **公开桶**；**严禁**把私有 `OSS_EVIDENCE_BUCKET`（取证桶）图片走公开 URL 发钉钉。
5. frp 用**强随机 token**，webui 登录密码改强，公网域名走 HTTPS。
6. 费用有界：短信按条、TTS 按字符、云推理沿用 `frame_selection` 选帧思路——任何自动闭环都受 Agent 冷却兜底。

---

## 11. 整体验收（P1 全部完成才算定稿落地）

- [ ] 真机 Fall 一次 → 钉钉 markdown+图 到达、手机收短信、音箱播报，三路同时且 `communication_log.jsonl` / `broadcast_log.jsonl` 都有留痕
- [ ] 告警中心该条 HIGH 告警显示 `钉钉✅/短信✅/播报✅`；把短信 key 改错后重发 → 该条显示 `短信⚠️` 且钉钉不受影响
- [ ] 手机 4G 打开 `https://drrm.example.com` 全页可用，局域网直连不冲突
- [ ] 任一云侧故障（短信/OSS/TTS）→ 钉钉链路不受影响，日志留 error、主进程稳定

---

## 附：关键代码锚点索引

| 位置 | 说明 |
|---|---|
| `src/tools/communication_tool.py:_send_alert` | P1.1 短信并联 hook 点 |
| `src/tools/communication_tool.py:_resolve_public_image` / `_upload_snap_image` | P2.1 图片 URL 两级化 |
| `src/tools/voice_tool.py` `_tts_edge`/`_tts_live`/`_asr_aliyun` | P1.2 复用对象（均已实现） |
| `src/voice/speaker.py` | P1.2 播音（plughw:2,0） |
| `src/agent/agent.py` 决策3（~L477） | P1.2 播报唯一 hook |
| `webui/server.py:280` + `start_webui.sh` | P1.3 公网（零代码改动） |
| `src/storage.py` OSSStorageProvider | 现有 OSS 基座，P2.1 参照 |
| `webui/api.py` + `webui/static/alerts.js` | P1.4 送达回执端点与前端展示 |
| `src/tools/communication_tool.py:_append_log` / `src/voice/alert_broadcaster.py` | P1.4 关联键：日志统一带 event_id |