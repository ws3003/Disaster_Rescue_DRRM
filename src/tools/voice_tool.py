"""src/tools/voice_tool.py — 语音输入/输出工具 (V4.1 Assistant 交互层)。

定位: 语音只是 Assistant 的输入输出方式; 不进入 Agent 执行链,
      不触发 rescue_tool / communication_tool / 报警/救援任务。

Provider 架构 (Phase6):
  - mock  默认, 零网络, 返回固定转写/占位音频 URL(离线/测试/CI)
  - live  真实 ASR/TTS, 惰性 requests, 由环境变量驱动(架构级, 不绑定具体厂商;
          预留接入阿里云语音 / 讯飞 / CosyVoice)

环境变量:
  VOICE_PROVIDER      总选择: mock(默认) / live
  VOICE_ASR_PROVIDER  ASR 侧选择(mock默认/live); 缺省回落 VOICE_PROVIDER
  ASR_API_KEY/ASR_BASE_URL   live ASR 凭据与端点
  VOICE_TTS_PROVIDER  TTS 侧选择(mock默认/live); 缺省回落 VOICE_PROVIDER
  TTS_API_KEY/TTS_BASE_URL   live TTS 凭据与端点

接口不变: audio_to_text(audio_path) -> {ok,text,provider} ; text_to_audio(text)->{ok,audio_url,provider}
失败统一: {ok:false, error:"..."} (不抛异常)
"""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

from src.tools.base import Tool

_VOICE_PROVIDER_ENV = "VOICE_PROVIDER"
_VOICE_ASR_PROVIDER_ENV = "VOICE_ASR_PROVIDER"
_VOICE_TTS_PROVIDER_ENV = "VOICE_TTS_PROVIDER"
_ASR_API_KEY_ENV = "ASR_API_KEY"
_ASR_BASE_URL_ENV = "ASR_BASE_URL"
_ASR_MODEL_ENV = "ASR_MODEL"
# 实时语音识别（WebSocket）模型。文件转写(paraformer-v2@OSS URL)实测
# DashScope 拉不到本机 OSS → FILE_DOWNLOAD_FAILED；HTTP 一句话识别(recognition)
# 当前账号不支持("current user api does not support http call")。→ 用 WebSocket 实时识别。
_ASR_DEFAULT_MODEL = "paraformer-realtime-v2"
_VLM_API_KEY_ENV = "VLM_API_KEY"   # ASR/TTS 与 VLM 共用同一把 DashScope key（用户确认）
_TTS_API_KEY_ENV = "TTS_API_KEY"
_TTS_BASE_URL_ENV = "TTS_BASE_URL"
_TTS_PROVIDER_ENV = "TTS_PROVIDER"
_TTS_MODEL_ENV = "TTS_MODEL"
_TTS_DEFAULT_MODEL = "qwen3-tts-flash"   # 旧名 qwen-tts 已下架，换代为本模型
_TTS_VOICE_ENV = "TTS_VOICE"
_TTS_DEFAULT_VOICE = "Cherry"
_VOICE_AUDIO_DIR = "data/audio"
_TTS_OUT_DIR = "data/voice"

_DEFAULT_ASR_TEXT = "现场情况怎么样"
_VOICE_OUT_DIR = "data/voice"


class VoiceTool(Tool):
    """语音 ASR / TTS (mock / live 双 provider)。仅输入输出转换, 不产生动作。"""

    name = "voice_tool"

    SUPPORTED_PROVIDERS = ("mock", "live")

    def __init__(self, provider: Optional[str] = None):
        """provider 缺省读 VOICE_PROVIDER 环境变量, 再缺省 "mock"。"""
        if provider is None:
            provider = os.environ.get(_VOICE_PROVIDER_ENV, "mock")
        provider = str(provider or "mock").lower()
        if provider not in self.SUPPORTED_PROVIDERS:
            raise ValueError(
                f"unsupported voice provider: {provider!r}, "
                f"support: {self.SUPPORTED_PROVIDERS}"
            )
        self.provider = provider

    @property
    def description(self) -> str:
        return ("语音交互工具: asr(音频转文本) / tts(文本转音频)。"
                "仅做输入输出转换, 不触发任何救援动作。")

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["asr", "tts"]},
                "audio_path": {"type": "string", "description": "asr: 音频文件路径"},
                "text": {"type": "string", "description": "tts: 要合成的文本"},
            },
            "additionalProperties": True,
        }

    def run(self, **kwargs: Any) -> Dict[str, Any]:
        action = kwargs.get("action")
        if action == "asr":
            return self.audio_to_text(audio_path=kwargs.get("audio_path"))
        if action == "tts":
            return self.text_to_audio(text=kwargs.get("text"))
        return {"ok": False, "action": action or "?", "error": f"Unsupported voice action: {action}"}

    # ------------------------------------------------------------ 侧级选择
    def _asr_mode(self) -> str:
        """返回 ASR provider: mock | live | aliyun。VOICE_ASR_PROVIDER 优先, 否则 provider。"""
        p = (os.environ.get(_VOICE_ASR_PROVIDER_ENV, "").strip().lower()
             or self.provider or "mock")
        return p if p in ("mock", "live", "aliyun") else "mock"

    def _tts_is_live(self) -> bool:
        p = (os.environ.get(_VOICE_TTS_PROVIDER_ENV, "").strip().lower() or self.provider)
        return p == "live"

    # ------------------------------------------------------------ ASR
    def audio_to_text(self, audio_path: Optional[str] = None) -> Dict[str, Any]:
        mode = self._asr_mode()
        if mode == "aliyun":
            return self._asr_aliyun(audio_path)
        if mode == "live":
            return self._asr_live(audio_path)
        return self._asr_mock(audio_path)

    def _asr_mock(self, audio_path: Optional[str] = None) -> Dict[str, Any]:
        try:
            text = _DEFAULT_ASR_TEXT
            if audio_path:
                text = f"{_DEFAULT_ASR_TEXT} (来自 {audio_path})"
            return {"ok": True, "text": text, "provider": "mock"}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "text": "", "error": str(exc)}

    def _asr_live(self, audio_path: Optional[str] = None) -> Dict[str, Any]:
        try:
            key = os.environ.get(_ASR_API_KEY_ENV, "").strip()
            url = os.environ.get(_ASR_BASE_URL_ENV, "").strip()
            if not key or not url:
                return {"ok": False, "text": "", "error": "ASR service unavailable"}
            import requests  # 惰性加载, 不影响 mock / 启动

            if audio_path and os.path.exists(audio_path):
                with open(audio_path, "rb") as fh:
                    payload = fh.read()
            else:
                payload = b""
            headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/octet-stream"}
            resp = requests.post(url, data=payload, headers=headers, timeout=20)
            resp.raise_for_status()
            text = self._extract_text(resp)
            if not text:
                return {"ok": False, "text": "", "error": "ASR service unavailable"}
            return {"ok": True, "text": text, "provider": "live"}
        except Exception as exc:  # noqa: BLE001 — 真实服务失败不冒泡
            return {"ok": False, "text": "", "error": "ASR service unavailable"}

    def _asr_aliyun(self, audio_path: Optional[str] = None) -> Dict[str, Any]:
        """阿里云 DashScope 实时语音识别（WebSocket, paraformer-realtime-v2）。

        用 dashscope.audio.asr.Recognition 直接流式识别本地音频文件（同步 call，一次性出最终文本）。
        全程只与 DashScope（同 VLM 的 key）通信，不依赖 OSS/URL 下载。
        输入先做内容嗅探/归一：非 wav 或采样率/声道不符的（如浏览器 MediaRecorder 直传的
        webm/opus、服务端统一落盘成 .wav 后缀的 blob）先用 ffmpeg 转 16k 单声道 wav 再识别；
        wav16k 输入走快路径。解析失败/服务失败统一回落 ASR service unavailable。
        """
        try:
            import wave  # 惰性加载
            import dashscope
            from dashscope.audio.asr import Recognition, RecognitionCallback

            key = (os.environ.get(_ASR_API_KEY_ENV)
                   or os.environ.get(_VLM_API_KEY_ENV) or "").strip()  # 与 VLM 共用 DashScope key
            model = (os.environ.get(_ASR_MODEL_ENV, "").strip() or _ASR_DEFAULT_MODEL)
            if not key:
                return {"ok": False, "text": "", "error": "ASR service unavailable"}
            if not audio_path or not os.path.exists(audio_path):
                return {"ok": False, "text": "", "error": "audio file not found"}

            size = 0
            try:
                size = os.path.getsize(audio_path)
            except OSError:
                pass
            # 诊断：记录到达服务端的音频字节数/嗅探结果（排查“空文件/格式错”问题）
            print(f"[ASR] size={size} fmt_hint=file:{str(audio_path)[-8:]}")
            if size == 0:
                print("[ASR] empty audio file (0 bytes) —— 浏览器端未录到有效音频/上传为空")
                return {"ok": False, "text": "", "error": "audio file is empty (0 bytes)"}

            fmt, sample_rate, work, tmp = self._prepare_asr_audio(audio_path)
            try:
                dashscope.api_key = key

                class _CB(RecognitionCallback):
                    """结果从 call() 返回值读取，无需额外回调动作。"""

                rec = Recognition(model=model, format=fmt, sample_rate=sample_rate, callback=_CB())
                result = rec.call(str(work))
                text = self._extract_asr_text(result)
            finally:
                if tmp:
                    # 只清理归一化产生的临时 wav，绝不删原始上传文件
                    try:
                        os.unlink(tmp)
                    except OSError:
                        pass
            if not text:
                print(f"[ASR] no text in result status={getattr(result, 'status_code', '?')}")
                return {"ok": False, "text": "", "error": "ASR service unavailable"}
            return {"ok": True, "text": text, "provider": "aliyun"}
        except Exception as exc:  # noqa: BLE001 — 真实服务失败不冒泡
            print("[ASR-ERROR] exception:", exc)
            return {"ok": False, "text": "", "error": "ASR service unavailable"}

    def _prepare_asr_audio(self, audio_path: str):
        """内容嗅探 + 归一化，返回 (fmt, sample_rate, work_path, tmp_path)。

        - 真实 WAV：直接用，采样率取文件头（前端 wav16k 即此快路径）。
        - 其它容器（webm/opus/ogg/mp4，含被服务端落盘成 .wav 后缀的 MediaRecorder blob）：
          用 ffmpeg 转成 16k 单声道 wav 临时文件（tmp_path 非空，调用方负责清理）；
          ffmpeg 缺失/转码失败 → 尽力按 opus 直送（可能失败，fail-closed 由上游兜底）。
        - 未识别内容 → 尽力当 wav 直送。
        """
        import shutil
        import subprocess
        import tempfile
        import wave

        head = b""
        try:
            with open(audio_path, "rb") as fh:
                head = fh.read(16)
        except OSError:
            head = b""

        # 1) 真实 RIFF-WAVE → 直接识别，采样率取文件头
        if head.startswith(b"RIFF") and head[8:12] == b"WAVE":
            try:
                with wave.open(audio_path, "rb") as wf:
                    sr = int(wf.getframerate() or 16000)
                    print(f"[ASR] sniff=wav sr={sr} ch={wf.getnchannels()}")
                    return "wav", sr, audio_path, None
            except Exception:  # noqa: BLE001
                return "wav", 16000, audio_path, None

        # 2) 已知容器（EBML=webm/mkv、Ogg、MP4）→ ffmpeg 转 16k 单声道 wav
        sniffed = (head.startswith(b"\x1aE\xdf\xa3") or head.startswith(b"OggS")
                   or head[4:8] == b"ftyp")
        if sniffed:
            label = "webm" if head.startswith(b"\x1aE\xdf\xa3") else ("ogg" if head.startswith(b"OggS") else "mp4")
            print(f"[ASR] sniff={label} size=已确认非 wav → ffmpeg 转 16k 单声道")
            ffmpeg = shutil.which("ffmpeg")
            if ffmpeg:
                fd, tmp = tempfile.mkstemp(suffix=".wav")
                os.close(fd)
                try:
                    proc = subprocess.run(
                        [ffmpeg, "-y", "-i", audio_path, "-ar", "16000", "-ac", "1",
                         "-acodec", "pcm_s16le", "-f", "wav", tmp],
                        capture_output=True, timeout=90)
                    if proc.returncode == 0 and os.path.getsize(tmp) > 0:
                        return "wav", 16000, tmp, tmp
                except Exception:  # noqa: BLE001
                    pass
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
            # 无 ffmpeg / 转码失败：尽力按 opus 直送（可能失败，fail-closed）
            return "opus", 16000, audio_path, None

        # 3) 未识别（干净录音字节/测试假数据）→ 尽力当 wav 直送
        return "wav", 16000, audio_path, None

    def _extract_asr_text(self, data: Any) -> str:
        """从 ASR 结果取 text(尽力尝试多种返回值形态)。

        兼容:
          - dashscope 实时识别 RecognitionResult: output.sentence[].text(拼接)
          - 常见 dict: {"output": {"text"/"sentence"/"sentences"/"paragraphs"}}
          - 旧结构: {"result": [{"transcription": {"text"}}]} 等
        """
        if data is None:
            return ""
        # RecognitionResult 对象(WebSocket 实时识别): 有 get_sentence()
        getter = getattr(data, "get_sentence", None)
        if callable(getter):
            try:
                segs = getter()
                if segs:
                    return self._join(segs if isinstance(segs, list) else [segs])
            except Exception:  # noqa: BLE001
                pass
        if not isinstance(data, dict):
            return ""
        # 常见: {"output": {"text": ...}} / {"result": [{"transcription": {"text": ...}}]}
        out = data.get("output")
        if isinstance(out, dict):
            if out.get("text"):
                return str(out["text"])
            # realtime/paraformer: text 在 output.sentence[].text / sentences / paragraphs
            for k in ("sentence", "sentences", "paragraphs"):
                if out.get(k):
                    return self._join(out[k])
        result = data.get("result")
        if isinstance(result, dict) and isinstance(result.get("transcription"), dict):
            t = result["transcription"].get("text")
            if t:
                return str(t)
        if isinstance(result, list):
            for r in result:
                if isinstance(r, dict):
                    tr = r.get("transcription")
                    if isinstance(tr, dict) and tr.get("text"):
                        return str(tr["text"])
                    if r.get("text"):
                        return str(r["text"])
        if data.get("text"):
            return str(data["text"])
        return ""

    @staticmethod
    def _join(segs: Any) -> str:
        """拼接 segment 列表的 text 字段(供 paraformer sentence/paragraph)。"""
        parts = []
        for s in (segs or []):
            if not isinstance(s, dict):
                continue
            t = s.get("text")
            if t:
                parts.append(str(t))
        return "".join(parts).strip()

    @staticmethod
    def _extract_text(resp: Any) -> str:
        try:
            data = resp.json()
        except Exception:
            return str(resp.text or "").strip()
        if isinstance(data, dict):
            for k in ("text", "result", "transcript", "words"):
                if k in data:
                    v = data[k]
                    if isinstance(v, list) and v:
                        v = v[0]
                    if isinstance(v, dict):
                        v = v.get("text")
                    if v:
                        return str(v)
            return ""
        return str(data)

    # ------------------------------------------------------------ TTS
    def _tts_mode(self) -> str:
        """返回 TTS provider: mock | live(DashScope/旧) | edge(默认, 本地 edge-tts)。

        默认 edge: 只有显式设置 TTS_PROVIDER 或 VOICE_TTS_PROVIDER 才切换;
        不随 VOICE_PROVIDER(ASR)或 self.provider 变(避免默认落入 mock/live)。
        """
        p = (os.environ.get(_TTS_PROVIDER_ENV, "")
             or os.environ.get(_VOICE_TTS_PROVIDER_ENV, "")).strip().lower()
        if p in ("mock", "live", "edge"):
            return p
        return "edge"

    def text_to_audio(self, text: Optional[str] = None) -> Dict[str, Any]:
        mode = self._tts_mode()
        if mode == "edge":
            return self._tts_edge(text)
        if mode == "live":
            return self._tts_live(text)
        return self._tts_mock(text)

    def _tts_edge(self, text: Optional[str] = None) -> Dict[str, Any]:
        """本地 edge-tts(微软) CLI: text -> data/audio/response.mp3, 返回音频路径。

        树莓派实测: edge-tts Python API(Communicate.save) 连不上
        speech.platform.bing.com:443 (Connection reset by peer), 而系统
        edge-tts CLI 可正常输出; 故走 subprocess 调用 CLI。
        文本过长经 stdin 传入, 避免 argv 长度/转义问题。
        """
        import shutil
        import subprocess

        out_path = "data/audio/response.mp3"
        os.makedirs("data/audio", exist_ok=True)

        cli = shutil.which("edge-tts")
        if not cli:
            return {"ok": False, "error": "edge-tts CLI not found (pip install edge-tts)"}
        try:
            # -f - 从 stdin 读文本(util.py: -f 为 - /dev/stdin 时读取 stdin),
            # 避免 --text 在 argv 传长文/中文转义问题, 也符合 user 已验证的 CLI 用法。
            args = [cli, "-f", "-", "--voice", "zh-CN-XiaoxiaoNeural",
                    "--write-media", out_path]
            env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
            proc = subprocess.run(
                args, input=str(text or "").encode("utf-8"), capture_output=True,
                timeout=60, env=env)
        except Exception as exc:  # noqa: BLE001 — CLI 缺失/超时/编码
            return {"ok": False, "error": f"edge-tts unavailable: {exc}"}
        if proc.returncode != 0 or not os.path.exists(out_path):
            msg = proc.stderr.decode("utf-8", "replace").strip() or "edge-tts produced no file"
            return {"ok": False, "error": msg}
        return {"ok": True, "audio_path": out_path, "provider": "edge"}

    def _tts_mock(self, text: Optional[str] = None) -> Dict[str, Any]:
        try:
            seed = abs(hash(str(text or ""))) % (10 ** 8)
            audio_url = f"mock://voice/output_{seed}.mp3"
            return {"ok": True, "audio_url": audio_url, "provider": "mock"}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "audio_url": "", "error": str(exc)}

    def _tts_live(self, text: Optional[str] = None) -> Dict[str, Any]:
        """百炼 Qwen TTS —— 走 dashscope.audio.qwen_tts (aigc/multimodal-generation)。

        注: qwen-audio 系 TTS 模型不能在 cosyvoice 的 WebSocket 入口(dashscope.audio.tts)
        调用(会 411); qwen_tts 入口返回 output.audio.url, 不再本地落盘。
        """
        try:
            key = (os.environ.get(_TTS_API_KEY_ENV)
                   or os.environ.get(_VLM_API_KEY_ENV) or "").strip()  # 与 VLM 共用 DashScope key
            model = os.environ.get(_TTS_MODEL_ENV, "").strip() or _TTS_DEFAULT_MODEL
            # 兼容旧模型名（已下架/换代）→ 归一为新默认，避免 env 残留旧值导致 404
            if model in ("qwen-tts", "qwen-audio-3.1-tts-flash"):
                model = _TTS_DEFAULT_MODEL
            voice = os.environ.get(_TTS_VOICE_ENV, "").strip() or _TTS_DEFAULT_VOICE
            if not key:
                return {"ok": False, "audio_url": "", "error": "TTS service unavailable"}
            import dashscope  # 惰性加载
            from dashscope.audio.qwen_tts import SpeechSynthesizer

            dashscope.api_key = key
            result = SpeechSynthesizer.call(
                model=model,
                text=str(text or ""),
                voice=voice,
            )
            url = self._extract_tts_url(result)
            if not url:
                return {"ok": False, "audio_url": "", "error": "TTS service unavailable"}
            return {"ok": True, "audio_url": url, "provider": "qwen-tts"}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "audio_url": "", "error": "TTS service unavailable"}

    @staticmethod
    def _extract_tts_url(result: Any) -> str:
        """从 qwen_tts 返回中取 output.audio.url(尽力兼容 dict/属性访问)。"""
        try:
            if result is None:
                return ""
            if isinstance(result, dict):
                out = result.get("output") or {}
                audio = out.get("audio") or {}
                return str(audio.get("url") or "") if isinstance(audio, dict) else str(out.get("url") or "")
            # 对象形态: result.output.audio.url
            out = getattr(result, "output", None) or {}
            audio = out.get("audio") or {}
            return str(audio.get("url") or "") if isinstance(audio, dict) else str(out.get("url") or "")
        except Exception:  # noqa: BLE001
            return ""

    def _save_audio(self, data: bytes, ext: str) -> str:
        """把音频字节保存到 data/voice/<ts>.<ext>, 返回绝对路径。"""
        from pathlib import Path
        from datetime import datetime
        out_dir = Path(_TTS_OUT_DIR)
        out_dir.mkdir(parents=True, exist_ok=True)
        name = f"tts_{datetime.now().strftime('%Y%m%d%H%M%S%f')}.{ext}"
        path = out_dir / name
        path.write_bytes(data)
        return str(path)

    def _resolve_audio_url(self, resp: Any, text: str) -> str:
        """优先取响应 JSON 中的 audio_url/url; 否则若是音频二进制则落盘本地返回路径。"""
        try:
            data = resp.json()
        except Exception:
            data = None
        if isinstance(data, dict):
            for k in ("audio_url", "url", "data.url"):
                if k in data and data[k]:
                    return str(data[k])
        ctype = str(resp.headers.get("Content-Type", ""))
        if ctype.startswith("audio/") or resp.content:
            try:
                from pathlib import Path
                from datetime import datetime
                out_dir = Path(_VOICE_OUT_DIR)
                out_dir.mkdir(parents=True, exist_ok=True)
                name = f"tts_{datetime.now().strftime('%Y%m%d%H%M%S')}_{abs(hash(text)) % 10 ** 6}.mp3"
                out = out_dir / name
                out.write_bytes(resp.content)
                return str(out)
            except Exception:
                return ""
        return ""


if __name__ == "__main__":
    t = VoiceTool()
    print(t.info())
    print("Provider(=mock 若未 set):", t.provider)
    print("live 需 env:", _VOICE_ASR_PROVIDER_ENV, _ASR_API_KEY_ENV, _ASR_BASE_URL_ENV,
          _VOICE_TTS_PROVIDER_ENV, _TTS_API_KEY_ENV, _TTS_BASE_URL_ENV)
    print(t.run(action="asr", audio_path="demo.wav"))
    print(t.run(action="tts", text="当前天气晴，温度25℃"))