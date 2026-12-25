"""AIpet v1.3.0 自动化单测与冒烟验证（零真实外网请求，全 Mock + PySide6 离屏冒烟）。"""

from __future__ import annotations

import base64
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List, Tuple
from unittest.mock import MagicMock, patch

import httpx
import numpy as np
import soundfile as sf

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from audio_player import AudioPlayer
from config import (
    ALIYUN_TTS_MODELS,
    ALIYUN_TTS_REGION_BEIJING,
    ALIYUN_TTS_REGION_CUSTOM,
    ALIYUN_TTS_REGION_SINGAPORE,
    APP_VERSION,
    ConfigManager,
    DEFAULT_CHANNEL_NAME,
    OAI_TTS_EMOTION_MODE_INSTRUCTIONS,
    OAI_TTS_EMOTION_MODE_PREFIX,
    TTS_ENGINE_ALIYUN,
    TTS_ENGINE_OPENAI,
    TTS_ENGINE_WINDOWS,
)
from i18n import LANG_EN, LANG_ZH, TRANSLATIONS, set_language, t
from tts_client import AliyunQwenTTSClient, OpenAITTSClient, TTSRouter, cleanup_tts_file
from url_utils import (
    SILICONFLOW_DEFAULT_TTS_MODEL,
    SILICONFLOW_PRESET_VOICE_NAMES,
    build_aliyun_tts_endpoint,
    build_siliconflow_preset_voices,
    delete_siliconflow_voice,
    fetch_openai_voices,
    format_aliyun_endpoint_preview,
    get_openai_voices_cache_key,
    is_siliconflow_url,
    list_siliconflow_voices,
    upload_siliconflow_voice,
)


def _make_sample_wav_bytes(duration_sec: float = 0.08, sr: int = 16000) -> bytes:
    """生成一段合法短 WAV 字节流供 Mock 响应与 soundfile 解码测试使用。"""
    n = max(1, int(sr * duration_sec))
    t_arr = np.linspace(0.0, duration_sec, n, endpoint=False, dtype=np.float32)
    wave = (0.15 * np.sin(2.0 * np.pi * 440.0 * t_arr)).astype(np.float32)
    buf = io.BytesIO()
    sf.write(buf, wave, sr, format="WAV")
    return buf.getvalue()


def _make_mock_httpx_response(
    status_code: int = 200,
    json_data: Any = None,
    content: bytes = b"",
    text: str = "",
) -> MagicMock:
    resp = MagicMock(spec=httpx.Response)
    resp.status_code = status_code
    resp.reason_phrase = "OK" if status_code < 400 else "Error"
    if json_data is not None:
        resp.json.return_value = json_data
        raw_txt = json.dumps(json_data, ensure_ascii=False)
        resp.text = raw_txt
        resp.content = raw_txt.encode("utf-8")
    else:
        resp.json.side_effect = ValueError("not json")
        resp.text = text
        resp.content = content if content else text.encode("utf-8")
    return resp


class TestConfigBackwardCompatAndV130(unittest.TestCase):
    def test_app_version_is_1_3_0(self) -> None:
        self.assertEqual(APP_VERSION, "1.3.0")

    def test_legacy_v120_config_migrates_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"
            legacy_data = {
                "active_preset": "我的自定义人设",
                "presets": {"我的自定义人设": "测试自定义人设正文"},
                "brain": {
                    "active_channel": "DeepSeek",
                    "channels": {
                        "DeepSeek": {
                            "base_url": "https://api.deepseek.com",
                            "api_key": "sk-legacy-brain",
                            "model": "deepseek-chat",
                            "temperature": 0.7,
                            "disable_thinking": True,
                            "reasoning_effort": "low",
                        }
                    },
                },
                "tts": {
                    "enabled": True,
                    "engine": TTS_ENGINE_OPENAI,
                    "volume": 85,
                    "windows": {"voice": "Microsoft Huihui Desktop", "rate": 1, "timeout_sec": 30},
                    "openai": {
                        "active_channel": "本地CosyVoice",
                        "channels": {
                            "本地CosyVoice": {
                                "base_url": "http://127.0.0.1:50000/v1",
                                "api_key": "",
                                "model": "cosyvoice-3",
                                "voice": "spk_01",
                                "speed": 1.1,
                                "response_format": "wav",
                                "instructions_template": "用{emotion}说",
                                "timeout_sec": 240,
                            }
                        },
                    },
                },
            }
            cfg_path.write_text(json.dumps(legacy_data, ensure_ascii=False, indent=2), encoding="utf-8")

            mgr = ConfigManager(path=cfg_path)
            snap = mgr.snapshot()

            # 原有人设、大脑、OpenAI 渠道完整保留
            self.assertEqual(snap["active_preset"], "我的自定义人设")
            self.assertEqual(snap["presets"]["我的自定义人设"], "测试自定义人设正文")
            self.assertEqual(snap["brain"]["channels"]["DeepSeek"]["api_key"], "sk-legacy-brain")
            oai_ch = snap["tts"]["openai"]["channels"]["本地CosyVoice"]
            self.assertEqual(oai_ch["timeout_sec"], 240)
            self.assertEqual(oai_ch["emotion_mode"], OAI_TTS_EMOTION_MODE_INSTRUCTIONS)

            # 自动补齐阿里云百炼默认渠道
            ali = snap["tts"]["aliyun"]
            self.assertEqual(ali["active_channel"], DEFAULT_CHANNEL_NAME)
            self.assertIn(DEFAULT_CHANNEL_NAME, ali["channels"])
            self.assertEqual(ali["model"], ALIYUN_TTS_MODELS[0])
            self.assertEqual(ali["voice"], "longanhuan_v3.1")
            self.assertTrue(ali["enable_markdown_filter"])

    def test_aliyun_channel_crud_and_clamping(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mgr = ConfigManager(path=Path(td) / "config.json")
            saved = mgr.save_aliyun_tts_channel(
                "百炼北京",
                {
                    "region": ALIYUN_TTS_REGION_BEIJING,
                    "workspace_id": "llm-test123",
                    "api_key": "sk-ali",
                    "model": "qwen-audio-3.1-tts-plus",
                    "voice": "my_clone_v1",
                    "rate": 5.0,  # 超上限，应钳制到 2.0
                    "format": "wav",
                    "timeout_sec": 9999,  # 超上限，应钳制到 600
                    "instruction_template": "用{emotion}的语气说",
                    "language_hints": "zh",
                    "sample_rate": 24000,
                    "enable_markdown_filter": False,
                },
                set_active=True,
                save=True,
            )
            self.assertEqual(saved["rate"], 2.0)
            self.assertEqual(saved["timeout_sec"], 600)
            self.assertEqual(mgr.get_active_aliyun_tts_channel_name(), "百炼北京")

            self.assertTrue(mgr.rename_aliyun_tts_channel("百炼北京", "百炼主力"))
            self.assertEqual(mgr.get_active_aliyun_tts_channel_name(), "百炼主力")
            self.assertTrue(mgr.delete_aliyun_tts_channel(DEFAULT_CHANNEL_NAME))
            # 最后一套不可删除
            self.assertFalse(mgr.delete_aliyun_tts_channel("百炼主力"))


class TestSiliconFlowVoicesAndPrefix(unittest.TestCase):
    def test_siliconflow_detection_and_cache_key_includes_model(self) -> None:
        self.assertTrue(is_siliconflow_url("https://api.siliconflow.cn/v1"))
        self.assertTrue(is_siliconflow_url("https://api.siliconflow.com/v1/audio/speech#"))
        self.assertFalse(is_siliconflow_url("https://api.openai.com/v1"))

        k1 = get_openai_voices_cache_key("https://api.siliconflow.cn/v1", model="FunAudioLLM/CosyVoice2-0.5B")
        k2 = get_openai_voices_cache_key("https://api.siliconflow.cn/v1", model="IndexTeam/IndexTTS-2")
        self.assertNotEqual(k1, k2)

        presets_default = build_siliconflow_preset_voices("")
        self.assertEqual(len(presets_default), 8)
        self.assertEqual(presets_default[0], f"{SILICONFLOW_DEFAULT_TTS_MODEL}:alex")
        self.assertEqual(presets_default[-1], f"{SILICONFLOW_DEFAULT_TTS_MODEL}:diana")

    def test_siliconflow_upload_list_delete_mock(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            wav_file = Path(td) / "ref.wav"
            wav_file.write_bytes(_make_sample_wav_bytes())

            # 1. Upload success
            mock_client = MagicMock()
            mock_client.__enter__.return_value = mock_client
            mock_client.post.return_value = _make_mock_httpx_response(
                200, json_data={"uri": "speech:my_voice:user123:abcd"}
            )
            with patch("url_utils.httpx.Client", return_value=mock_client):
                item = upload_siliconflow_voice(
                    base_url="https://api.siliconflow.cn",
                    api_key="sk-sf-key",
                    file_path=str(wav_file),
                    model="FunAudioLLM/CosyVoice2-0.5B",
                    custom_name="my_voice",
                    text="你好世界测试文本",
                )
            self.assertEqual(item.uri, "speech:my_voice:user123:abcd")
            call_args, call_kwargs = mock_client.post.call_args
            self.assertEqual(call_args[0], "https://api.siliconflow.cn/v1/uploads/audio/voice")
            self.assertEqual(call_kwargs["headers"]["Authorization"], "Bearer sk-sf-key")
            self.assertEqual(call_kwargs["data"]["customName"], "my_voice")
            self.assertEqual(call_kwargs["data"]["model"], "FunAudioLLM/CosyVoice2-0.5B")
            self.assertEqual(call_kwargs["data"]["text"], "你好世界测试文本")
            self.assertIn("file", call_kwargs["files"])

            # 2. Upload error (real-name auth message surfaced)
            mock_client.post.return_value = _make_mock_httpx_response(
                403, json_data={"code": 20015, "message": "请先完成实名认证后再上传参考音频"}
            )
            with patch("url_utils.httpx.Client", return_value=mock_client):
                with self.assertRaises(RuntimeError) as ctx:
                    upload_siliconflow_voice(
                        base_url="https://api.siliconflow.cn/v1",
                        api_key="sk-sf-key",
                        file_path=str(wav_file),
                        model="FunAudioLLM/CosyVoice2-0.5B",
                        custom_name="my_voice",
                        text="你好",
                    )
            self.assertIn("实名认证", str(ctx.exception))

            # 3. List voices (strictly prefers uri over id; supports result & data)
            mock_client.get.return_value = _make_mock_httpx_response(
                200,
                json_data={
                    "result": [
                        {
                            "id": "wrong-internal-id",
                            "uri": "speech:girl_01:u1:xyz",
                            "customName": "girl_01",
                            "model": "FunAudioLLM/CosyVoice2-0.5B",
                        }
                    ]
                },
            )
            with patch("url_utils.httpx.Client", return_value=mock_client):
                items, src_url = list_siliconflow_voices("https://api.siliconflow.cn/v1", "sk-sf-key")
            self.assertEqual(src_url, "https://api.siliconflow.cn/v1/audio/voice/list")
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0].uri, "speech:girl_01:u1:xyz")
            self.assertEqual(items[0].custom_name, "girl_01")

            # 4. Delete voice
            mock_client.post.return_value = _make_mock_httpx_response(200, json_data={"status": "ok"})
            with patch("url_utils.httpx.Client", return_value=mock_client):
                delete_siliconflow_voice(
                    "https://api.siliconflow.cn/v1", "sk-sf-key", "speech:girl_01:u1:xyz"
                )
            del_args, del_kwargs = mock_client.post.call_args
            self.assertEqual(del_args[0], "https://api.siliconflow.cn/v1/audio/voice/deletions")
            self.assertEqual(del_kwargs["json"], {"uri": "speech:girl_01:u1:xyz"})

    def test_fetch_openai_voices_siliconflow_cloud_first_and_8_presets(self) -> None:
        mock_client = MagicMock()
        mock_client.__enter__.return_value = mock_client
        mock_client.get.return_value = _make_mock_httpx_response(
            200,
            json_data={
                "result": [
                    {"uri": "speech:custom_a:1", "customName": "custom_a", "model": "Custom/Model"},
                    {"uri": "speech:custom_b:2", "customName": "custom_b", "model": "Custom/Model"},
                ]
            },
        )
        with patch("url_utils.httpx.Client", return_value=mock_client):
            res = fetch_openai_voices(
                base_url="https://api.siliconflow.cn/v1",
                api_key="sk-sf",
                model="Custom/CosyModel",
            )
        self.assertFalse(res.used_fallback)
        self.assertEqual(res.warning_code, "sf_ok")
        self.assertEqual(res.cloud_count, 2)
        self.assertEqual(res.preset_count, 8)
        self.assertEqual(res.voices[:2], ["speech:custom_a:1", "speech:custom_b:2"])
        expected_presets = [f"Custom/CosyModel:{n}" for n in SILICONFLOW_PRESET_VOICE_NAMES]
        self.assertEqual(res.voices[2:], expected_presets)

    def test_fetch_openai_voices_siliconflow_no_key_and_401_fallback_to_8_presets(self) -> None:
        # 未填 Key（方案 A）：不发网络请求，直接返回默认模型前缀的 8 个官方预设
        res_no_key = fetch_openai_voices(
            base_url="https://api.siliconflow.cn/v1",
            api_key="",
            model="",
        )
        self.assertTrue(res_no_key.used_fallback)
        self.assertEqual(res_no_key.warning_code, "sf_no_key")
        self.assertEqual(len(res_no_key.voices), 8)
        self.assertTrue(all(v.startswith(f"{SILICONFLOW_DEFAULT_TTS_MODEL}:") for v in res_no_key.voices))

        # 401 鉴权失败（方案 A）：返回 8 个预设并标注 sf_auth_failed
        mock_client = MagicMock()
        mock_client.__enter__.return_value = mock_client
        mock_client.get.return_value = _make_mock_httpx_response(
            401, json_data={"message": "Invalid API key"}
        )
        with patch("url_utils.httpx.Client", return_value=mock_client):
            res_401 = fetch_openai_voices(
                base_url="https://api.siliconflow.cn/v1",
                api_key="sk-bad",
                model="FunAudioLLM/CosyVoice2-0.5B",
            )
        self.assertTrue(res_401.used_fallback)
        self.assertEqual(res_401.warning_code, "sf_auth_failed")
        self.assertEqual(len(res_401.voices), 8)
        self.assertEqual(res_401.voices[0], "FunAudioLLM/CosyVoice2-0.5B:alex")

    def test_openai_tts_prefix_endofprompt_sdk_and_raw(self) -> None:
        wav_bytes = _make_sample_wav_bytes()
        client = OpenAITTSClient()

        # 1. SDK 模式 + prefix_endofprompt（拼接无多余空格，不传 instructions）
        captured_kwargs: List[Dict[str, Any]] = []

        class _FakeSpeechResp:
            def read(self) -> bytes:
                return wav_bytes

        class _FakeOpenAI:
            def __init__(self, **_kw: Any) -> None:
                self.audio = MagicMock()
                self.audio.speech.create.side_effect = self._create

            def _create(self, **kw: Any) -> _FakeSpeechResp:
                captured_kwargs.append(dict(kw))
                return _FakeSpeechResp()

        with patch("tts_client.OpenAI", _FakeOpenAI):
            res = client.synthesize(
                tts_text="今天代码写得真顺！",
                base_url="https://api.siliconflow.cn/v1",
                api_key="sk-sf",
                model="FunAudioLLM/CosyVoice2-0.5B",
                voice="FunAudioLLM/CosyVoice2-0.5B:anna",
                response_format="wav",
                emotion="开心雀跃",
                instructions_template="用{emotion}的语气说<|endofprompt|>",
                emotion_mode=OAI_TTS_EMOTION_MODE_PREFIX,
            )
        try:
            self.assertEqual(len(captured_kwargs), 1)
            self.assertEqual(
                captured_kwargs[0]["input"],
                "用开心雀跃的语气说<|endofprompt|>今天代码写得真顺！",
            )
            self.assertNotIn("instructions", captured_kwargs[0])
            self.assertEqual(res.warnings, [])
        finally:
            cleanup_tts_file(res.wav_path)

        # 2. prefix_endofprompt + 空模板 -> 不拼孤立 <|endofprompt|>
        captured_kwargs.clear()
        with patch("tts_client.OpenAI", _FakeOpenAI):
            res_empty = client.synthesize(
                tts_text="普通台词",
                base_url="https://api.siliconflow.cn/v1",
                api_key="sk-sf",
                response_format="wav",
                emotion="开心",
                instructions_template="",
                emotion_mode=OAI_TTS_EMOTION_MODE_PREFIX,
            )
        try:
            self.assertEqual(captured_kwargs[0]["input"], "普通台词")
            self.assertNotIn("instructions", captured_kwargs[0])
        finally:
            cleanup_tts_file(res_empty.wav_path)

        # 3. `#` 原样直连模式 + prefix_endofprompt
        mock_http = MagicMock()
        mock_http.__enter__.return_value = mock_http
        mock_http.post.return_value = _make_mock_httpx_response(200, content=wav_bytes)
        with patch("tts_client.httpx.Client", return_value=mock_http):
            res_raw = client.synthesize(
                tts_text="你好呀",
                base_url="https://api.siliconflow.cn/v1/audio/speech#",
                api_key="sk-sf",
                response_format="wav",
                emotion="俏皮调侃",
                instructions_template="请用{emotion}的语气说",
                emotion_mode=OAI_TTS_EMOTION_MODE_PREFIX,
            )
        try:
            _, post_kwargs = mock_http.post.call_args
            self.assertEqual(post_kwargs["json"]["input"], "请用俏皮调侃的语气说<|endofprompt|>你好呀")
            self.assertNotIn("instructions", post_kwargs["json"])
        finally:
            cleanup_tts_file(res_raw.wav_path)

        # 4. 默认 instructions 模式仍保留 400/422 自动移除 instructions 重试保护
        raw_payloads: List[Dict[str, Any]] = []

        def _raw_post(url: str, headers: Any = None, json: Any = None) -> MagicMock:
            raw_payloads.append(dict(json or {}))
            if len(raw_payloads) == 1:
                return _make_mock_httpx_response(400, text="unsupported field: instructions")
            return _make_mock_httpx_response(200, content=wav_bytes)

        mock_http.post.side_effect = _raw_post
        with patch("tts_client.httpx.Client", return_value=mock_http):
            res_fb = client.synthesize(
                tts_text="降级验证",
                base_url="http://127.0.0.1:50000/v1/audio/speech#",
                api_key="",
                response_format="wav",
                emotion="开心",
                instructions_template="用{emotion}说",
                emotion_mode=OAI_TTS_EMOTION_MODE_INSTRUCTIONS,
            )
        try:
            self.assertEqual(len(raw_payloads), 2)
            self.assertEqual(raw_payloads[0]["instructions"], "用开心说")
            self.assertEqual(raw_payloads[0]["input"], "降级验证")
            self.assertNotIn("instructions", raw_payloads[1])
            self.assertEqual(res_fb.instruct_used, "")
            self.assertEqual(len(res_fb.warnings), 1)
        finally:
            cleanup_tts_file(res_fb.wav_path)


class TestAliyunQwenTTS(unittest.TestCase):
    def test_aliyun_endpoint_builder_and_preview(self) -> None:
        ep, ok, err = build_aliyun_tts_endpoint(ALIYUN_TTS_REGION_BEIJING, "llm-abc123")
        self.assertTrue(ok)
        self.assertEqual(
            ep,
            "https://llm-abc123.cn-beijing.maas.aliyuncs.com/api/v1/services/audio/tts/SpeechSynthesizer",
        )

        ep_sg, ok_sg, _ = build_aliyun_tts_endpoint(ALIYUN_TTS_REGION_SINGAPORE, "llm-sg01")
        self.assertTrue(ok_sg)
        self.assertEqual(
            ep_sg,
            "https://llm-sg01.ap-southeast-1.maas.aliyuncs.com/api/v1/services/audio/tts/SpeechSynthesizer",
        )

        ep_empty, ok_empty, note_key = build_aliyun_tts_endpoint(ALIYUN_TTS_REGION_BEIJING, "")
        self.assertFalse(ok_empty)
        self.assertEqual(note_key, "url.ali_note_workspace_empty")

        ep_custom, ok_custom, _ = build_aliyun_tts_endpoint(
            ALIYUN_TTS_REGION_CUSTOM, "", "http://127.0.0.1:9000/custom/tts"
        )
        self.assertTrue(ok_custom)
        self.assertEqual(ep_custom, "http://127.0.0.1:9000/custom/tts")

        set_language(LANG_ZH)
        self.assertIn("llm-abc123.cn-beijing.maas.aliyuncs.com", format_aliyun_endpoint_preview("cn-beijing", "llm-abc123"))

    def test_aliyun_two_step_post_and_get_and_cleanup(self) -> None:
        wav_bytes = _make_sample_wav_bytes()
        recorded_post: List[Tuple[str, Dict[str, str], Dict[str, Any]]] = []
        recorded_get: List[Tuple[str, Dict[str, Any]]] = []

        class _FakeClient:
            def __init__(self, **_kw: Any) -> None:
                pass

            def __enter__(self) -> "_FakeClient":
                return self

            def __exit__(self, *args: Any) -> None:
                return None

            def post(self, url: str, headers: Dict[str, str] | None = None, json: Any = None) -> MagicMock:
                recorded_post.append((url, dict(headers or {}), dict(json or {})))
                return _make_mock_httpx_response(
                    200,
                    json_data={
                        "output": {
                            "audio": {
                                "url": "https://dashscope-oss.example.com/signed/audio.wav?Expires=999",
                            }
                        }
                    },
                )

            def get(self, url: str, **kwargs: Any) -> MagicMock:
                recorded_get.append((url, dict(kwargs)))
                return _make_mock_httpx_response(200, content=wav_bytes)

        router = TTSRouter()
        tts_cfg = {
            "engine": TTS_ENGINE_ALIYUN,
            "aliyun": {
                "region": ALIYUN_TTS_REGION_BEIJING,
                "workspace_id": "llm-ws001",
                "custom_url": "",
                "api_key": "sk-aliyun-secret",
                "model": "qwen-audio-3.1-tts-flash",
                "voice": "longanhuan_v3.1",
                "rate": 1.15,
                "format": "wav",
                "timeout_sec": 180,
                "instruction_template": "用{emotion}的语气说",
                "language_hints": "zh",
                "sample_rate": 24000,
                "enable_markdown_filter": True,
            },
        }
        with patch("tts_client.httpx.Client", _FakeClient):
            res = router.synthesize_from_config("百炼语音测试", "开心", tts_cfg)

        self.assertEqual(res.engine, TTS_ENGINE_ALIYUN)
        self.assertEqual(res.instruct_used, "用开心的语气说")
        self.assertEqual(len(recorded_post), 1)
        post_url, post_headers, post_body = recorded_post[0]
        self.assertEqual(
            post_url,
            "https://llm-ws001.cn-beijing.maas.aliyuncs.com/api/v1/services/audio/tts/SpeechSynthesizer",
        )
        self.assertEqual(post_headers["Authorization"], "Bearer sk-aliyun-secret")
        self.assertNotIn("X-DashScope-SSE", post_headers)
        self.assertEqual(post_body["model"], "qwen-audio-3.1-tts-flash")
        inp = post_body["input"]
        self.assertEqual(inp["text"], "百炼语音测试")
        self.assertEqual(inp["voice"], "longanhuan_v3.1")
        self.assertEqual(inp["format"], "wav")
        self.assertEqual(inp["rate"], 1.15)
        self.assertTrue(inp["enable_markdown_filter"])
        self.assertEqual(inp["instruction"], "用开心的语气说")
        self.assertEqual(inp["language_hints"], ["zh"])  # 必须是 array[string]
        self.assertEqual(inp["sample_rate"], 24000)

        # 验证第 2 步 GET 绝不携带 Authorization 请求头
        self.assertEqual(len(recorded_get), 1)
        get_url, get_kwargs = recorded_get[0]
        self.assertEqual(get_url, "https://dashscope-oss.example.com/signed/audio.wav?Expires=999")
        self.assertNotIn("headers", get_kwargs)

        # 验证 AudioPlayer 真实解码 & finally 彻底删除临时文件
        player = AudioPlayer()
        temp_path = Path(res.wav_path)
        self.assertTrue(temp_path.is_file())
        try:
            loaded = player.load_audio(res.wav_path)
            self.assertGreater(loaded.duration_sec, 0.0)
        finally:
            cleanup_tts_file(res.wav_path)
        self.assertFalse(temp_path.exists())
        self.assertFalse(temp_path.parent.exists())

    def test_aliyun_instruction_400_fallback_and_optional_fields_omitted(self) -> None:
        wav_bytes = _make_sample_wav_bytes()
        post_payloads: List[Dict[str, Any]] = []

        class _FallbackClient:
            def __init__(self, **_kw: Any) -> None:
                pass

            def __enter__(self) -> "_FallbackClient":
                return self

            def __exit__(self, *args: Any) -> None:
                return None

            def post(self, url: str, headers: Dict[str, str] | None = None, json: Any = None) -> MagicMock:
                post_payloads.append(dict(json or {}))
                if len(post_payloads) == 1:
                    return _make_mock_httpx_response(
                        400,
                        json_data={
                            "code": "InvalidParameter",
                            "message": "instruction is not supported for this voice",
                        },
                    )
                return _make_mock_httpx_response(
                    200,
                    json_data={"output": {"audio": {"url": "http://127.0.0.1:8000/a.wav"}}},
                )

            def get(self, url: str, **kwargs: Any) -> MagicMock:
                return _make_mock_httpx_response(200, content=wav_bytes)

        client = AliyunQwenTTSClient()
        with patch("tts_client.httpx.Client", _FallbackClient):
            res = client.synthesize(
                tts_text="降级测试",
                region=ALIYUN_TTS_REGION_BEIJING,
                workspace_id="llm-ws002",
                api_key="sk-ali",
                response_format="wav",
                emotion="调侃",
                instruction_template="用{emotion}语气",
                language_hints="",
                sample_rate=0,
                enable_markdown_filter=True,
            )
        try:
            self.assertEqual(len(post_payloads), 2)
            # 第一次携带 instruction，不携带空 language_hints / 默认 sample_rate
            self.assertIn("instruction", post_payloads[0]["input"])
            self.assertNotIn("language_hints", post_payloads[0]["input"])
            self.assertNotIn("sample_rate", post_payloads[0]["input"])
            # 第二次降级去掉 instruction
            self.assertNotIn("instruction", post_payloads[1]["input"])
            self.assertEqual(res.instruct_used, "")
            self.assertEqual(len(res.warnings), 1)
            self.assertIn("InvalidParameter", res.warnings[0])
        finally:
            cleanup_tts_file(res.wav_path)

    def test_aliyun_base64_fallback_and_error_reporting(self) -> None:
        wav_bytes = _make_sample_wav_bytes()
        b64 = base64.b64encode(wav_bytes).decode("ascii")

        mock_http = MagicMock()
        mock_http.__enter__.return_value = mock_http
        mock_http.post.return_value = _make_mock_httpx_response(
            200, json_data={"output": {"audio": {"data": b64}}}
        )
        client = AliyunQwenTTSClient()
        with patch("tts_client.httpx.Client", return_value=mock_http):
            res = client.synthesize(
                tts_text="Base64 兜底测试",
                region=ALIYUN_TTS_REGION_BEIJING,
                workspace_id="llm-ws003",
                api_key="sk-ali",
                response_format="wav",
            )
        try:
            self.assertTrue(Path(res.wav_path).is_file())
        finally:
            cleanup_tts_file(res.wav_path)

        # HTTP 200 但返回错误 JSON
        mock_http.post.return_value = _make_mock_httpx_response(
            200, json_data={"code": "Throttling", "message": "Rate limit exceeded"}
        )
        with patch("tts_client.httpx.Client", return_value=mock_http):
            with self.assertRaises(RuntimeError) as ctx:
                client.synthesize(
                    tts_text="限流报错测试",
                    region=ALIYUN_TTS_REGION_BEIJING,
                    workspace_id="llm-ws003",
                    api_key="sk-ali",
                )
        self.assertIn("Throttling", str(ctx.exception))
        self.assertIn("Rate limit exceeded", str(ctx.exception))


class TestI18nParityAndGuiSmoke(unittest.TestCase):
    def test_i18n_zh_en_100_percent_parity(self) -> None:
        zh = TRANSLATIONS[LANG_ZH]
        en = TRANSLATIONS[LANG_EN]
        missing_in_en = sorted(set(zh.keys()) - set(en.keys()))
        missing_in_zh = sorted(set(en.keys()) - set(zh.keys()))
        self.assertEqual(missing_in_en, [], f"Missing in EN: {missing_in_en}")
        self.assertEqual(missing_in_zh, [], f"Missing in ZH: {missing_in_zh}")

        placeholder_re = re.compile(r"\{([a-zA-Z0-9_]+)(?:[^}]*)\}")
        for key in zh:
            self.assertTrue(zh[key].strip(), f"Empty ZH value for {key}")
            self.assertTrue(en[key].strip(), f"Empty EN value for {key}")
            zh_vars = set(placeholder_re.findall(zh[key]))
            en_vars = set(placeholder_re.findall(en[key]))
            self.assertEqual(zh_vars, en_vars, f"Placeholder mismatch for {key}: {zh_vars} vs {en_vars}")

    def test_control_panel_and_sf_dialog_smoke(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        from control_panel import ControlPanel
        from siliconflow_voice_dialog import SiliconFlowVoiceDialog

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as td:
            mgr = ConfigManager(path=Path(td) / "config.json")
            panel = ControlPanel(mgr)
            try:
                # 切换 3 个引擎无异常
                self.assertEqual(panel.combo_tts_engine.count(), 3)
                self.assertEqual(panel.tts_stack.count(), 3)
                for idx in (0, 1, 2):
                    panel.combo_tts_engine.setCurrentIndex(idx)
                    app.processEvents()
                self.assertEqual(panel._active_tts_engine, TTS_ENGINE_ALIYUN)

                # 编辑百炼表单并保存校验落盘
                panel.edit_ali_workspace.setText("llm-ui-smoke")
                panel.edit_ali_key.setText("sk-ui-ali")
                panel.combo_ali_model.setEditText("qwen-audio-3.1-tts-plus")
                panel.combo_ali_voice.setEditText("longanhuan_v3.1")
                panel.spin_ali_rate.setValue(1.25)
                panel.edit_ali_instruction.setText("用{emotion}说")
                panel.combo_ali_lang.setCurrentIndex(panel.combo_ali_lang.findData("zh"))
                panel.combo_ali_sr.setCurrentIndex(panel.combo_ali_sr.findData(24000))
                panel.switch_ali_md_filter.set_checked_instant(False)

                # 编辑 OpenAI 情绪注入模式
                panel.combo_oai_emotion_mode.setCurrentIndex(
                    panel.combo_oai_emotion_mode.findData(OAI_TTS_EMOTION_MODE_PREFIX)
                )
                panel.edit_oai_tts_url.setText("https://api.siliconflow.cn/v1")
                panel.combo_oai_tts_model.setEditText("FunAudioLLM/CosyVoice2-0.5B")
                panel._save_tts_fields_to_config()

                reloaded = ConfigManager(path=Path(td) / "config.json").snapshot()
                self.assertEqual(reloaded["tts"]["engine"], TTS_ENGINE_ALIYUN)
                self.assertEqual(reloaded["tts"]["openai"]["emotion_mode"], OAI_TTS_EMOTION_MODE_PREFIX)
                self.assertEqual(reloaded["tts"]["aliyun"]["workspace_id"], "llm-ui-smoke")
                self.assertEqual(reloaded["tts"]["aliyun"]["language_hints"], "zh")
                self.assertEqual(reloaded["tts"]["aliyun"]["sample_rate"], 24000)
                self.assertFalse(reloaded["tts"]["aliyun"]["enable_markdown_filter"])

                # 中英双语热切换 + 浅/深主题热切换冒烟
                panel._apply_language(LANG_EN, persist=False, show_toast=False)
                self.assertEqual(panel.combo_tts_engine.itemText(2), t("tts.engine_aliyun"))
                panel._apply_theme("dark", persist=False, show_toast=False)
                panel._apply_language(LANG_ZH, persist=False, show_toast=False)
                panel._apply_theme("light", persist=False, show_toast=False)

                # 硅基流动弹窗实例化 + voice_selected / voices_mutated 联动主界面 Voice 框
                with patch("siliconflow_voice_dialog.SiliconFlowVoiceDialog.refresh_voices"):
                    dlg = SiliconFlowVoiceDialog(
                        base_url="https://api.siliconflow.cn/v1",
                        api_key="sk-sf-ui",
                        model="FunAudioLLM/CosyVoice2-0.5B",
                        theme="dark",
                        parent=panel,
                    )
                    dlg.voice_selected.connect(panel._on_sf_voice_selected)
                    dlg.voices_mutated.connect(panel._on_sf_voices_mutated)
                    dlg.voice_selected.emit("speech:demo:uri:1")
                    dlg.voices_mutated.emit(["speech:demo:uri:1"])
                    app.processEvents()
                    self.assertEqual(panel.combo_oai_tts_voice.currentText(), "speech:demo:uri:1")
                    self.assertEqual(panel.combo_oai_tts_voice.count(), 9)  # 1 云端 + 8 预设
                    dlg.close()
            finally:
                panel.close()
                app.processEvents()


class TestSiliconFlowModelsAndAliyunCustomization(unittest.TestCase):
    def test_siliconflow_tts_models_query_filter_asr_and_fallback(self) -> None:
        from url_utils import fetch_openai_models, is_siliconflow_asr_model

        # 词边界校验：过滤 ASR/STT 但不误伤 FastTTS
        self.assertTrue(is_siliconflow_asr_model("FunAudioLLM/SenseVoiceSmall"))
        self.assertTrue(is_siliconflow_asr_model("openai/whisper-large-v3"))
        self.assertTrue(is_siliconflow_asr_model("TeleAI/TeleSpeechASR"))
        self.assertTrue(is_siliconflow_asr_model("Fun-ASR-Nano"))
        self.assertTrue(is_siliconflow_asr_model("vendor/demo-stt-v1"))
        self.assertFalse(is_siliconflow_asr_model("vendor/FastTTS-v1"))
        self.assertFalse(is_siliconflow_asr_model("FunAudioLLM/CosyVoice2-0.5B"))

        # 1) 优先 ?type=audio&sub_type=text-to-speech，若空则回退 ?type=audio 并过滤 ASR + 置顶 TTS
        called_urls = []

        class _FakeModelsHttp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def get(self, url, headers=None):
                called_urls.append(url)
                if "sub_type=text-to-speech" in url:
                    return _make_mock_httpx_response(200, json_data={"data": []})
                if "type=audio" in url:
                    return _make_mock_httpx_response(
                        200,
                        json_data={
                            "data": [
                                {"id": "FunAudioLLM/SenseVoiceSmall"},
                                {"id": "openai/whisper-large-v3"},
                                {"id": "TeleAI/TeleSpeechASR"},
                                {"id": "vendor/demo-stt"},
                                {"id": "vendor/FastTTS-v1"},
                                {"id": "fnlp/MOSS-TTSD-v0.5"},
                                {"id": "IndexTeam/IndexTTS-2"},
                                {"id": "FunAudioLLM/CosyVoice2-0.5B"},
                                {"id": "fishaudio/fish-speech-1.5"},
                                {"id": "other/audio-helper"},
                            ]
                        },
                    )
                return _make_mock_httpx_response(200, json_data={"data": []})

        with patch("url_utils.httpx.Client", return_value=_FakeModelsHttp()):
            models, src_url = fetch_openai_models(
                base_url="https://api.siliconflow.cn/v1",
                api_key="sk-sf",
                kind="tts",
            )
        self.assertEqual(
            called_urls,
            [
                "https://api.siliconflow.cn/v1/models?type=audio&sub_type=text-to-speech",
                "https://api.siliconflow.cn/v1/models?type=audio",
            ],
        )
        self.assertEqual(src_url, "https://api.siliconflow.cn/v1/models?type=audio")
        self.assertNotIn("FunAudioLLM/SenseVoiceSmall", models)
        self.assertNotIn("openai/whisper-large-v3", models)
        self.assertNotIn("TeleAI/TeleSpeechASR", models)
        self.assertNotIn("vendor/demo-stt", models)
        self.assertIn("vendor/FastTTS-v1", models)
        self.assertEqual(models[-1], "other/audio-helper")
        self.assertIn("FunAudioLLM/CosyVoice2-0.5B", models[:5])

        # 2) 两次 ?type=audio* 均为空 -> 安全回退普通 /models 并用 TTS 关键词筛选
        called_urls_fb = []

        class _FallbackModelsHttp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def get(self, url, headers=None):
                called_urls_fb.append(url)
                if "type=audio" in url:
                    return _make_mock_httpx_response(200, json_data={"data": []})
                return _make_mock_httpx_response(
                    200,
                    json_data={
                        "data": [
                            {"id": "Qwen/Qwen2.5-72B-Instruct"},
                            {"id": "FunAudioLLM/SenseVoiceSmall"},
                            {"id": "FunAudioLLM/CosyVoice2-0.5B"},
                            {"id": "fishaudio/fish-speech-1.5"},
                        ]
                    },
                )

        with patch("url_utils.httpx.Client", return_value=_FallbackModelsHttp()):
            fb_models, fb_url = fetch_openai_models(
                base_url="https://api.siliconflow.cn/v1",
                api_key="sk-sf",
                kind="tts",
            )
        self.assertEqual(len(called_urls_fb), 3)
        self.assertEqual(fb_url, "https://api.siliconflow.cn/v1/models")
        self.assertEqual(
            fb_models,
            ["fishaudio/fish-speech-1.5", "FunAudioLLM/CosyVoice2-0.5B"],
        )

        # 3) kind="chat" 时严禁加 ?type=audio，避免影响大脑 VLM 模型拉取
        chat_urls = []

        class _ChatModelsHttp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def get(self, url, headers=None):
                chat_urls.append(url)
                return _make_mock_httpx_response(
                    200,
                    json_data={"data": [{"id": "Qwen/Qwen2.5-VL-72B-Instruct"}]},
                )

        with patch("url_utils.httpx.Client", return_value=_ChatModelsHttp()):
            chat_models, _ = fetch_openai_models(
                base_url="https://api.siliconflow.cn/v1",
                api_key="sk-sf",
                kind="chat",
            )
        self.assertEqual(chat_urls, ["https://api.siliconflow.cn/v1/models"])
        self.assertEqual(chat_models, ["Qwen/Qwen2.5-VL-72B-Instruct"])

    def test_aliyun_models_cosyvoice_v2_and_v35_rules(self) -> None:
        from config import (
            ALIYUN_TTS_MODELS,
            aliyun_model_has_no_system_voices,
            aliyun_model_supports_markdown_filter,
            aliyun_model_supports_voice_design,
            get_aliyun_system_voice_ids,
            is_aliyun_voice_incompatible_system_voice,
        )

        # 全部 9 个官方模型补齐
        self.assertEqual(len(ALIYUN_TTS_MODELS), 9)
        for m in (
            "qwen-audio-3.1-tts-flash",
            "qwen-audio-3.1-tts-plus",
            "qwen-audio-3.0-tts-flash",
            "qwen-audio-3.0-tts-plus",
            "cosyvoice-v3-flash",
            "cosyvoice-v3-plus",
            "cosyvoice-v3.5-flash",
            "cosyvoice-v3.5-plus",
            "cosyvoice-v2",
        ):
            self.assertIn(m, ALIYUN_TTS_MODELS)

        self.assertTrue(aliyun_model_has_no_system_voices("cosyvoice-v3.5-flash"))
        self.assertEqual(get_aliyun_system_voice_ids("cosyvoice-v3.5-plus"), [])
        self.assertFalse(aliyun_model_supports_markdown_filter("cosyvoice-v2"))
        self.assertFalse(aliyun_model_supports_voice_design("qwen-audio-3.0-tts-flash"))
        self.assertFalse(aliyun_model_supports_voice_design("cosyvoice-v2"))
        self.assertTrue(aliyun_model_supports_voice_design("qwen-audio-3.1-tts-flash"))
        self.assertTrue(is_aliyun_voice_incompatible_system_voice("qwen-audio-3.0-tts-flash", "longanhuan_v3.1"))
        self.assertFalse(is_aliyun_voice_incompatible_system_voice("qwen-audio-3.0-tts-flash", "custom_cloned_voice_01"))

        # ConfigManager 允许 cosyvoice-v3.5-flash 保存空 voice，不再强制写回 longanhuan_v3.1
        with tempfile.TemporaryDirectory() as td:
            mgr = ConfigManager(path=Path(td) / "config.json")
            mgr.save_aliyun_tts_channel(
                "v35",
                {
                    "region": ALIYUN_TTS_REGION_BEIJING,
                    "workspace_id": "llm-v35",
                    "api_key": "sk-v35",
                    "model": "cosyvoice-v3.5-flash",
                    "voice": "",
                },
                set_active=True,
                save=True,
            )
            reloaded = ConfigManager(path=Path(td) / "config.json").snapshot()
            self.assertEqual(reloaded["tts"]["aliyun"]["model"], "cosyvoice-v3.5-flash")
            self.assertEqual(reloaded["tts"]["aliyun"]["voice"], "")

        # cosyvoice-v3.5-flash 空音色合成前给出明确错误提示
        client = AliyunQwenTTSClient()
        with self.assertRaises(ValueError) as ctx:
            client.synthesize(
                tts_text="无系统音色报错测试",
                region=ALIYUN_TTS_REGION_BEIJING,
                workspace_id="llm-v35",
                api_key="sk-v35",
                model="cosyvoice-v3.5-flash",
                voice="",
            )
        self.assertIn("cosyvoice-v3.5-flash", str(ctx.exception))

        # cosyvoice-v2 合成默认不传 enable_markdown_filter
        posted = []
        wav_bytes = _make_sample_wav_bytes()
        b64 = base64.b64encode(wav_bytes).decode("ascii")

        class _V2Http:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def post(self, url, headers=None, json=None):
                posted.append(json)
                return _make_mock_httpx_response(200, json_data={"output": {"audio": {"data": b64}}})

        with patch("tts_client.httpx.Client", return_value=_V2Http()):
            res = client.synthesize(
                tts_text="v2 参数检查",
                region=ALIYUN_TTS_REGION_BEIJING,
                workspace_id="llm-v2",
                api_key="sk-v2",
                model="cosyvoice-v2",
                voice="longxiaochun_v2",
                response_format="wav",
                enable_markdown_filter=True,
            )
        try:
            self.assertNotIn("enable_markdown_filter", posted[0]["input"])
            self.assertEqual(posted[0]["input"]["voice"], "longxiaochun_v2")
        finally:
            cleanup_tts_file(res.wav_path)

    def test_aliyun_customization_endpoints_clone_design_list_delete(self) -> None:
        from url_utils import (
            ALIYUN_CUSTOMIZATION_MODEL,
            build_aliyun_customization_endpoint,
            create_aliyun_cloned_voice,
            create_aliyun_designed_voice,
            delete_aliyun_custom_voice,
            encode_aliyun_audio_data_uri,
            list_aliyun_custom_voices,
            validate_aliyun_voice_prefix,
        )

        # 端点推导：标准地域 + 自定义反代保留路径前缀 + 裸域名回退
        ep1, ok1, _ = build_aliyun_customization_endpoint("cn-beijing", "llm-ws999")
        self.assertTrue(ok1)
        self.assertEqual(
            ep1,
            "https://llm-ws999.cn-beijing.maas.aliyuncs.com/api/v1/services/audio/tts/customization",
        )
        ep2, ok2, _ = build_aliyun_customization_endpoint(
            "custom",
            "",
            "https://proxy.example.com/bailian/api/v1/services/audio/tts/SpeechSynthesizer",
        )
        self.assertTrue(ok2)
        self.assertEqual(
            ep2,
            "https://proxy.example.com/bailian/api/v1/services/audio/tts/customization",
        )
        ep3, ok3, _ = build_aliyun_customization_endpoint("custom", "", "https://gw.example.com/v1")
        self.assertTrue(ok3)
        self.assertEqual(ep3, "https://gw.example.com/api/v1/services/audio/tts/customization")

        # prefix 严格小写字母数字 1~10
        self.assertTrue(validate_aliyun_voice_prefix("mypet01"))
        self.assertFalse(validate_aliyun_voice_prefix("MyPet01"))
        self.assertFalse(validate_aliyun_voice_prefix("my_pet"))
        self.assertFalse(validate_aliyun_voice_prefix("a" * 11))

        # Data URI MIME 编码 + 体积上限校验
        with tempfile.TemporaryDirectory() as td:
            mp3_file = Path(td) / "demo.mp3"
            mp3_file.write_bytes(b"ID3DEMO")
            uri_mp3 = encode_aliyun_audio_data_uri(str(mp3_file))
            self.assertTrue(uri_mp3.startswith("data:audio/mpeg;base64,"))

            m4a_file = Path(td) / "demo.m4a"
            m4a_file.write_bytes(b"M4ADATA")
            self.assertTrue(encode_aliyun_audio_data_uri(str(m4a_file)).startswith("data:audio/mp4;base64,"))

            with self.assertRaises(ValueError):
                encode_aliyun_audio_data_uri(str(mp3_file), max_bytes=3)

            # Mock 复刻 / 设计 / 列表 / 删除全流程
            sent_payloads = []

            class _FakeCustomHttp:
                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

                def post(self, url, headers=None, json=None):
                    sent_payloads.append((url, json))
                    action = json["input"]["action"]
                    if action == "create_voice" and "audio" in json["input"]:
                        return _make_mock_httpx_response(
                            200,
                            json_data={
                                "output": {
                                    "voice_id": "cosyvoice-v3.5-flash-mypet01-abc",
                                    "status": "DEPLOYING",
                                }
                            },
                        )
                    if action == "create_voice" and "voice_prompt" in json["input"]:
                        return _make_mock_httpx_response(
                            200,
                            json_data={
                                "output": {
                                    "voice_id": "qwen-audio-3.1-tts-flash-cute01-xyz",
                                    "status": "OK",
                                }
                            },
                        )
                    if action == "list_voice":
                        return _make_mock_httpx_response(
                            200,
                            json_data={
                                "output": {
                                    "voice_list": [
                                        {
                                            "voice_id": "cosyvoice-v3.5-flash-mypet01-abc",
                                            "target_model": "cosyvoice-v3.5-flash",
                                            "status": "OK",
                                        },
                                        {
                                            "voice_id": "qwen-audio-3.1-tts-flash-cute01-xyz",
                                            "target_model": "qwen-audio-3.1-tts-flash",
                                            "status": "DEPLOYING",
                                        },
                                    ]
                                }
                            },
                        )
                    if action == "delete_voice":
                        return _make_mock_httpx_response(200, json_data={"output": {}})
                    raise AssertionError(f"Unexpected action: {action}")

            with patch("url_utils.httpx.Client", return_value=_FakeCustomHttp()):
                cloned = create_aliyun_cloned_voice(
                    region="cn-beijing",
                    workspace_id="llm-ws999",
                    api_key="sk-ali",
                    target_model="cosyvoice-v3.5-flash",
                    prefix="mypet01",
                    file_path=str(mp3_file),
                    language_hints="zh",
                )
                self.assertEqual(cloned.voice_id, "cosyvoice-v3.5-flash-mypet01-abc")
                self.assertEqual(cloned.status, "DEPLOYING")
                self.assertEqual(sent_payloads[0][1]["model"], ALIYUN_CUSTOMIZATION_MODEL)
                self.assertEqual(sent_payloads[0][1]["input"]["language_hints"], ["zh"])
                self.assertTrue(sent_payloads[0][1]["input"]["audio"].startswith("data:audio/mpeg;base64,"))

                designed = create_aliyun_designed_voice(
                    region="cn-beijing",
                    workspace_id="llm-ws999",
                    api_key="sk-ali",
                    target_model="qwen-audio-3.1-tts-flash",
                    prefix="cute01",
                    voice_prompt="古灵精怪的二次元少女音，语速轻快",
                    preview_text="你好呀，今天也要元气满满地一起写代码、打游戏哦！",
                    language_hints="zh",
                )
                self.assertEqual(designed.voice_id, "qwen-audio-3.1-tts-flash-cute01-xyz")
                self.assertEqual(designed.status, "OK")

                listed, list_ep = list_aliyun_custom_voices(
                    region="cn-beijing",
                    workspace_id="llm-ws999",
                    api_key="sk-ali",
                )
                self.assertEqual(list_ep, ep1)
                self.assertEqual(len(listed), 2)
                self.assertEqual(listed[0].target_model, "cosyvoice-v3.5-flash")

                delete_aliyun_custom_voice(
                    region="cn-beijing",
                    workspace_id="llm-ws999",
                    api_key="sk-ali",
                    voice_id="cosyvoice-v3.5-flash-mypet01-abc",
                )
                self.assertEqual(sent_payloads[-1][1]["input"]["action"], "delete_voice")
                self.assertEqual(
                    sent_payloads[-1][1]["input"]["voice_id"],
                    "cosyvoice-v3.5-flash-mypet01-abc",
                )

            # 不支持 Voice Design 的模型提前拦截
            with self.assertRaises(ValueError):
                create_aliyun_designed_voice(
                    region="cn-beijing",
                    workspace_id="llm-ws999",
                    api_key="sk-ali",
                    target_model="cosyvoice-v2",
                    prefix="bad01",
                    voice_prompt="元气少女音",
                    preview_text="这是一段超过十五个字的试听预览台词测试！",
                )

    def test_gui_aliyun_model_voice_linkage_and_dialog_sync(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        from aliyun_voice_dialog import AliyunVoiceDialog
        from control_panel import ControlPanel
        from url_utils import AliyunCustomVoiceItem

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as td:
            mgr = ConfigManager(path=Path(td) / "config.json")
            panel = ControlPanel(mgr)
            try:
                # 1) 硅基流动切 Model 自动刷新 8 预设前缀 & 模型缓存剥离查询串
                panel.edit_oai_tts_url.setText("https://api.siliconflow.cn/v1")
                panel.show_fetched_models(
                    "tts",
                    ["FunAudioLLM/CosyVoice2-0.5B", "IndexTeam/IndexTTS-2"],
                    "https://api.siliconflow.cn/v1/models?type=audio&sub_type=text-to-speech",
                    "",
                )
                self.assertIn(
                    ("tts", "https://api.siliconflow.cn/v1/models"),
                    panel._models_cache,
                )
                panel.combo_oai_tts_model.setEditText("FunAudioLLM/CosyVoice2-0.5B")
                panel._last_oai_tts_model = "FunAudioLLM/CosyVoice2-0.5B"
                panel.show_fetched_oai_voices(
                    ["speech:myvoice:1", "FunAudioLLM/CosyVoice2-0.5B:alex"],
                    "https://api.siliconflow.cn/v1/audio/voice/list",
                    "https://api.siliconflow.cn/v1::sf::FunAudioLLM/CosyVoice2-0.5B",
                    False,
                    "",
                    True,
                    "sf_ok",
                    1,
                    1,
                    {"speech:myvoice:1": "小胡桃 · speech:myvoice:1"},
                )
                # 选中带昵称的下拉项 -> 自动规范化回写纯 uri
                panel._on_oai_tts_voice_activated(0)
                self.assertEqual(panel.combo_oai_tts_voice.currentText(), "speech:myvoice:1")

                # 切到新 Model 时旧前缀官方预设自动同步为新模型前缀
                panel.combo_oai_tts_voice.setEditText("FunAudioLLM/CosyVoice2-0.5B:alex")
                panel.combo_oai_tts_model.setEditText("IndexTeam/IndexTTS-2")
                panel._on_oai_tts_model_committed()
                self.assertEqual(panel.combo_oai_tts_voice.currentText(), "IndexTeam/IndexTTS-2:alex")

                # 2) 百炼切换模型自动联动兼容系统音色（绝不残留旧模型音色）
                panel.edit_ali_workspace.setText("llm-link01")
                panel.edit_ali_key.setText("sk-link01")
                panel.combo_ali_model.setEditText("qwen-audio-3.1-tts-flash")
                panel._last_ali_tts_model = "qwen-audio-3.1-tts-flash"
                panel.combo_ali_voice.setEditText("longanhuan_v3.1")

                # 切到 qwen-audio-3.0-tts-flash -> 自动切为 3.0 首个兼容音色 longanhuan_v3.6
                panel.combo_ali_model.setEditText("qwen-audio-3.0-tts-flash")
                panel._on_ali_model_committed()
                self.assertEqual(panel.combo_ali_voice.currentText(), "longanhuan_v3.6")

                # 下拉点选带描述的条目 -> 输入框写入纯 voice_id，落盘无脏备注
                panel._on_ali_voice_activated(1)
                self.assertEqual(panel.combo_ali_voice.currentText(), "longanfengyue")

                # 切到 cosyvoice-v3.5-flash（无系统音色）-> 自动清空并展示警告提示
                panel.combo_ali_model.setEditText("cosyvoice-v3.5-flash")
                panel._on_ali_model_committed()
                self.assertEqual(panel.combo_ali_voice.currentText(), "")
                self.assertEqual(panel.lbl_ali_voice_hint.objectName(), "WarnHintLabel")

                # 3) 获取百炼云端自定义音色 -> 当前模型匹配项置顶
                panel.show_fetched_aliyun_voices(
                    [
                        AliyunCustomVoiceItem("v35-custom-01", "cosyvoice-v3.5-flash", "OK"),
                        AliyunCustomVoiceItem("v31-custom-02", "qwen-audio-3.1-tts-plus", "DEPLOYING"),
                    ],
                    "https://llm-link01.cn-beijing.maas.aliyuncs.com/api/v1/services/audio/tts/customization",
                    "",
                    True,
                )
                self.assertEqual(panel.combo_ali_voice.count(), 1)
                self.assertEqual(panel.combo_ali_voice.itemData(0), "v35-custom-01")

                # 4) AliyunVoiceDialog 实例化 + 选用跨模型自定义音色自动同步主界面 target_model
                with patch("aliyun_voice_dialog.AliyunVoiceDialog.refresh_voices"):
                    adlg = AliyunVoiceDialog(
                        region=ALIYUN_TTS_REGION_BEIJING,
                        workspace_id="llm-link01",
                        custom_url="",
                        api_key="sk-link01",
                        model="cosyvoice-v2",
                        theme="dark",
                        parent=panel,
                    )
                    # cosyvoice-v2 不支持 Voice Design，应提示警告
                    self.assertFalse(adlg.lbl_design_unsup.isHidden())
                    adlg.voice_selected.connect(panel._on_ali_voice_selected)
                    adlg.voices_mutated.connect(panel._on_ali_voices_mutated)
                    adlg.voice_selected.emit("v31-custom-02", "qwen-audio-3.1-tts-plus", "DEPLOYING")
                    app.processEvents()
                    self.assertEqual(panel.combo_ali_model.currentText(), "qwen-audio-3.1-tts-plus")
                    self.assertEqual(panel.combo_ali_voice.currentText(), "v31-custom-02")
                    adlg.close()
            finally:
                panel.close()
                app.processEvents()


if __name__ == "__main__":
    unittest.main(verbosity=2)
