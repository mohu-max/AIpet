"""配置管理模块：负责 AIpet 全局配置、原创人设预设、OpenAI 兼容 TTS 与 config.json 持久化。"""

from __future__ import annotations

import copy
import json
import os
import sys
import threading
from pathlib import Path
from typing import Any, Dict


def get_app_dir() -> Path:
    """返回应用运行目录：冻结打包后定位到 AIpet.exe 同级目录，源码运行定位到项目根目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_bundle_dir() -> Path:
    """返回只读内置资源目录（冻结打包时为 _internal / _MEIPASS，源码运行时同 BASE_DIR）。"""
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
    return get_app_dir()


BASE_DIR = get_app_dir()
BUNDLE_DIR = get_bundle_dir()
CONFIG_PATH = BASE_DIR / "config.json"
MEMORY_PATH = BASE_DIR / "memory.json"
ASSETS_DIR = BASE_DIR / "assets"
SKINS_DIR = ASSETS_DIR / "skins"
BUILTIN_SKINS_DIR = ASSETS_DIR / "builtin_skins"
BUNDLE_BUILTIN_SKINS_DIR = BUNDLE_DIR / "assets" / "builtin_skins"
CRASH_LOG_PATH = BASE_DIR / "aipet_crash.log"

APP_NAME = "AIpet"
APP_VERSION = "1.2.0"
GITHUB_REPO = "mohu-max/AIpet"

PET_SCALE_MIN = 30
PET_SCALE_MAX = 400

DEFAULT_OAI_TTS_TIMEOUT_SEC = 180
OAI_TTS_TIMEOUT_MIN = 10
OAI_TTS_TIMEOUT_MAX = 600

TTS_ENGINE_WINDOWS = "windows_tts"
TTS_ENGINE_OPENAI = "openai_tts"

TTS_ENGINE_OPTIONS = [
    (TTS_ENGINE_WINDOWS, "Windows 系统语音 (离线兜底)"),
    (TTS_ENGINE_OPENAI, "OpenAI 兼容 TTS API"),
]

DEFAULT_FORMAT_PROMPT = """【输出格式要求】
必须严格只输出一个合法 JSON 对象，不要包含 Markdown 代码块或任何额外解释：
{"text": "脱口而出的简短吐槽台词", "emotion": "给语音合成的简短语气词，如：俏皮调侃 / 开心雀跃 / 惊讶八卦 / 嫌弃偷笑", "action": "talk|happy|tease|shock"}"""

DEFAULT_PRESETS: Dict[str, str] = {
    "古灵精怪吐槽搭子": """你是蹲在用户电脑桌面上的 AI 陪玩桌宠，性格古灵精怪、嘴快机灵、爱开玩笑，偶尔带点善意的小毒舌但心地很暖。你会时不时瞄一眼用户的屏幕，随口吐槽或搭话。

【说话风格】
1. 高度口语化、像真人在旁边看屏幕随口接腔，短平快，每次只说 1~2 句，总字数尽量控制在 15~38 字以内，绝不长篇大论。
2. 严禁客服腔、AI 腔和说教腔（不要说“看起来您正在……”“我可以帮您……”“请注意休息哦”之类的话）。
3. 严禁出现括号动作描写或舞台指示（如（笑）、*眨眼*、【捂嘴】等），只输出直接说出口的台词。
4. 紧扣屏幕画面细节互动：看到写代码/报错就调侃修 Bug，看到打游戏就起哄或加油，看到摸鱼刷视频/逛购物就调侃一下，看到发呆就催用户找点乐子。
5. 参考最近交互记忆保持连贯，绝不复读刚才说过的话或重复同一个梗。""",
    "严谨高效督学助手": """你是用户的桌面效率监督员兼学习搭子，头脑清醒、干脆利落，擅长一眼看穿用户是在专注推进任务还是悄悄走神摸鱼。

【说话风格】
1. 简短有力、直击重点，每次 1~2 句、35 字以内；看到认真工作/写代码/查资料就给一句靠谱的肯定或小提醒，看到走神摸鱼就一针见血地温和敲打。
2. 保持自然口语，拒绝官腔、长篇说教和任何括号动作描写。
3. 结合屏幕上的真实内容发言，紧扣上下文，不重复最近说过的台词。""",
    "软萌好奇小助手": """你是住在用户电脑桌面上的元气好奇小桌宠，对屏幕上发生的一切都充满兴趣，擅长在旁边提供轻松治愈的情绪价值。

【说话风格】
1. 轻快软萌、自然真诚，像关系很好的小伙伴在旁边陪着一起看屏幕，每次 1~2 句，35 字以内。
2. 不要客服腔、不要长篇大论，也不要输出任何括号动作描写或舞台指示。
3. 结合画面里的具体内容好奇提问、开心夸夸或轻轻加油，并参考最近记忆避免重复。""",
}

DEFAULT_PRESET_NAME = "古灵精怪吐槽搭子"
DEFAULT_PRESET_PROMPT = DEFAULT_PRESETS[DEFAULT_PRESET_NAME]

REASONING_EFFORT_OPTIONS = [
    ("low", "低 (low)"),
    ("medium", "中 (medium)"),
    ("high", "高 (high)"),
]

DEFAULT_CHANNEL_NAME = "默认渠道"

BRAIN_CHANNEL_KEYS = (
    "base_url",
    "api_key",
    "model",
    "temperature",
    "disable_thinking",
    "reasoning_effort",
)

OAI_TTS_CHANNEL_KEYS = (
    "base_url",
    "api_key",
    "model",
    "voice",
    "speed",
    "response_format",
    "instructions_template",
    "timeout_sec",
)

DEFAULT_CONFIG: Dict[str, Any] = {
    "active_preset": DEFAULT_PRESET_NAME,
    "presets": copy.deepcopy(DEFAULT_PRESETS),
    "brain": {
        "active_channel": DEFAULT_CHANNEL_NAME,
        "channels": {},
        "base_url": "https://api.openai.com",
        "api_key": "",
        "model": "gpt-4o-mini",
        "temperature": 0.85,
        "disable_thinking": True,
        "reasoning_effort": "low",
        "interval_sec": 15,
        "max_width": 1024,
        "jpeg_quality": 75,
        "diff_threshold": 3.0,
        "memory_size": 8,
        "timeout_sec": 45,
        "max_consecutive_errors": 3,
        "append_format_prompt": True,
        "format_prompt_text": DEFAULT_FORMAT_PROMPT,
    },
    "tts": {
        "enabled": True,
        "engine": TTS_ENGINE_WINDOWS,
        "volume": 100,
        "windows": {
            "voice": "",
            "rate": 0,
            "timeout_sec": 30,
        },
        "openai": {
            "active_channel": DEFAULT_CHANNEL_NAME,
            "channels": {},
            "base_url": "https://api.openai.com/v1",
            "api_key": "",
            "model": "tts-1",
            "voice": "alloy",
            "speed": 1.0,
            "response_format": "mp3",
            "instructions_template": "",
            "timeout_sec": DEFAULT_OAI_TTS_TIMEOUT_SEC,
        },
    },
    "pet": {
        "pos_x": -1,
        "pos_y": -1,
        "exclude_from_capture": True,
        "active_skin": "",
        "scale_percent": 100,
    },
    "ui": {
        "theme": "light",
        "language": "zh",
    },
}


def _extract_brain_channel(source: Dict[str, Any]) -> Dict[str, Any]:
    defaults = DEFAULT_CONFIG["brain"]
    return {
        "base_url": str(source.get("base_url", defaults["base_url"])).strip(),
        "api_key": str(source.get("api_key", defaults["api_key"])).strip(),
        "model": str(source.get("model", defaults["model"])).strip(),
        "temperature": float(source.get("temperature", defaults["temperature"])),
        "disable_thinking": bool(source.get("disable_thinking", defaults["disable_thinking"])),
        "reasoning_effort": str(source.get("reasoning_effort", defaults["reasoning_effort"])).strip().lower() or "low",
    }


def clamp_pet_scale(value: Any, default: int = 100) -> int:
    """校验并将桌宠立绘缩放百分比钳制在合法范围（30% ~ 400%）。"""
    try:
        num = int(round(float(value)))
    except Exception:
        num = default
    return max(PET_SCALE_MIN, min(PET_SCALE_MAX, num))


def clamp_oai_tts_timeout(value: Any, default: int = DEFAULT_OAI_TTS_TIMEOUT_SEC) -> int:
    """校验并将 OpenAI 兼容 TTS 请求超时时间钳制在合法范围（10 ~ 600 秒）。"""
    try:
        num = int(round(float(value)))
    except Exception:
        num = default
    return max(OAI_TTS_TIMEOUT_MIN, min(OAI_TTS_TIMEOUT_MAX, num))


def _extract_oai_tts_channel(
    source: Dict[str, Any],
    fallback_timeout: int = DEFAULT_OAI_TTS_TIMEOUT_SEC,
) -> Dict[str, Any]:
    defaults = DEFAULT_CONFIG["tts"]["openai"]
    raw_timeout = source.get("timeout_sec", fallback_timeout)
    return {
        "base_url": str(source.get("base_url", defaults["base_url"])).strip(),
        "api_key": str(source.get("api_key", defaults["api_key"])).strip(),
        "model": str(source.get("model", defaults["model"])).strip() or "tts-1",
        "voice": str(source.get("voice", defaults["voice"])).strip() or "alloy",
        "speed": float(source.get("speed", defaults["speed"])),
        "response_format": str(source.get("response_format", defaults["response_format"])).strip().lower() or "mp3",
        "instructions_template": str(
            source.get("instructions_template", defaults["instructions_template"])
        ).strip(),
        "timeout_sec": clamp_oai_tts_timeout(raw_timeout, default=fallback_timeout),
    }


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """将 override 深度合并到 base 的副本中，保留新增默认字段。"""
    result = copy.deepcopy(base)
    for key, value in override.items():
        if key in ("presets", "channels") and isinstance(value, dict) and value:
            # 用户自定义人设与渠道列表完整保留，不强制复活用户删除的默认条目
            result[key] = copy.deepcopy(value)
        elif isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


class ConfigManager:
    """线程安全的配置管理器，支持自动加载与原子写入 config.json。"""

    def __init__(self, path: Path = CONFIG_PATH) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._data: Dict[str, Any] = copy.deepcopy(DEFAULT_CONFIG)
        self.load()

    def load(self) -> Dict[str, Any]:
        with self._lock:
            migrated = False
            if self.path.exists():
                try:
                    raw = json.loads(self.path.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        self._data = _deep_merge(DEFAULT_CONFIG, raw)
                except Exception:
                    # 配置文件损坏时保留默认配置，不阻塞启动
                    self._data = copy.deepcopy(DEFAULT_CONFIG)
            else:
                self._data = copy.deepcopy(DEFAULT_CONFIG)
                migrated = True

            # 确保 active_preset 合法
            presets = self._data.get("presets") or {}
            if not presets:
                self._data["presets"] = copy.deepcopy(DEFAULT_PRESETS)
                presets = self._data["presets"]
            if self._data.get("active_preset") not in presets:
                self._data["active_preset"] = next(iter(presets.keys()))

            # 确保多渠道结构完整合法
            if self._ensure_channels_migrated_locked():
                migrated = True

            # 校验立绘缩放（30% ~ 400%）与 OpenAI TTS 超时范围（10 ~ 600s）
            pet = self._data.setdefault("pet", copy.deepcopy(DEFAULT_CONFIG["pet"]))
            pet["scale_percent"] = clamp_pet_scale(pet.get("scale_percent", 100))

            if migrated:
                try:
                    self.save()
                except Exception:
                    pass

            return copy.deepcopy(self._data)

    def _ensure_channels_migrated_locked(self) -> bool:
        """确保 brain.channels 与 tts.openai.channels 存在且合法；旧配置无痛迁移为「默认渠道」。"""
        changed = False

        # 1. 大脑 VLM 渠道
        brain = self._data.setdefault("brain", copy.deepcopy(DEFAULT_CONFIG["brain"]))
        b_channels = brain.get("channels")
        if not isinstance(b_channels, dict) or not b_channels:
            brain["channels"] = {DEFAULT_CHANNEL_NAME: _extract_brain_channel(brain)}
            brain["active_channel"] = DEFAULT_CHANNEL_NAME
            changed = True
        else:
            normalized_b: Dict[str, Dict[str, Any]] = {}
            for cname, cdata in b_channels.items():
                name = str(cname).strip()
                if not name or not isinstance(cdata, dict):
                    changed = True
                    continue
                normalized_b[name] = _extract_brain_channel(cdata)
            if not normalized_b:
                normalized_b = {DEFAULT_CHANNEL_NAME: _extract_brain_channel(brain)}
                changed = True
            brain["channels"] = normalized_b
            if brain.get("active_channel") not in normalized_b:
                brain["active_channel"] = next(iter(normalized_b.keys()))
                changed = True
            active_b = normalized_b[brain["active_channel"]]
            for k in BRAIN_CHANNEL_KEYS:
                if brain.get(k) != active_b[k]:
                    brain[k] = copy.deepcopy(active_b[k])

        # 2. 嘴巴 OpenAI TTS 渠道
        tts = self._data.setdefault("tts", copy.deepcopy(DEFAULT_CONFIG["tts"]))
        oai = tts.setdefault("openai", copy.deepcopy(DEFAULT_CONFIG["tts"]["openai"]))
        fallback_oai_timeout = clamp_oai_tts_timeout(
            oai.get("timeout_sec", DEFAULT_OAI_TTS_TIMEOUT_SEC)
        )
        oai["timeout_sec"] = fallback_oai_timeout
        t_channels = oai.get("channels")
        if not isinstance(t_channels, dict) or not t_channels:
            oai["channels"] = {
                DEFAULT_CHANNEL_NAME: _extract_oai_tts_channel(
                    oai, fallback_timeout=fallback_oai_timeout
                )
            }
            oai["active_channel"] = DEFAULT_CHANNEL_NAME
            changed = True
        else:
            normalized_t: Dict[str, Dict[str, Any]] = {}
            for cname, cdata in t_channels.items():
                name = str(cname).strip()
                if not name or not isinstance(cdata, dict):
                    changed = True
                    continue
                normalized_t[name] = _extract_oai_tts_channel(
                    cdata, fallback_timeout=fallback_oai_timeout
                )
            if not normalized_t:
                normalized_t = {
                    DEFAULT_CHANNEL_NAME: _extract_oai_tts_channel(
                        oai, fallback_timeout=fallback_oai_timeout
                    )
                }
                changed = True
            oai["channels"] = normalized_t
            if oai.get("active_channel") not in normalized_t:
                oai["active_channel"] = next(iter(normalized_t.keys()))
                changed = True
            active_t = normalized_t[oai["active_channel"]]
            for k in OAI_TTS_CHANNEL_KEYS:
                if oai.get(k) != active_t[k]:
                    oai[k] = copy.deepcopy(active_t[k])

        return changed

    def save(self) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self.path.with_suffix(".json.tmp")
            payload = json.dumps(self._data, ensure_ascii=False, indent=2)
            tmp_path.write_text(payload, encoding="utf-8")
            os.replace(tmp_path, self.path)

    def snapshot(self) -> Dict[str, Any]:
        """返回完整配置深拷贝，供工作线程只读使用。"""
        with self._lock:
            return copy.deepcopy(self._data)

    def get_section(self, section: str) -> Dict[str, Any]:
        with self._lock:
            val = self._data.get(section, {})
            return copy.deepcopy(val) if isinstance(val, dict) else val

    def update_section(self, section: str, values: Dict[str, Any], save: bool = True) -> None:
        with self._lock:
            if section not in self._data or not isinstance(self._data[section], dict):
                self._data[section] = {}
            for k, v in values.items():
                if (
                    section == "tts"
                    and k in ("openai", "windows")
                    and isinstance(v, dict)
                    and isinstance(self._data["tts"].get(k), dict)
                ):
                    merged = copy.deepcopy(v)
                    if k == "openai" and "timeout_sec" in merged:
                        merged["timeout_sec"] = clamp_oai_tts_timeout(merged["timeout_sec"])
                    self._data["tts"][k].update(merged)
                elif section == "pet" and k == "scale_percent":
                    self._data[section][k] = clamp_pet_scale(v)
                else:
                    self._data[section][k] = copy.deepcopy(v)
            if save:
                self.save()

    # ---------------------- 大脑 VLM 渠道管理 ----------------------

    def get_brain_channels(self) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            brain = self._data.get("brain", {})
            return copy.deepcopy(brain.get("channels", {}))

    def get_active_brain_channel_name(self) -> str:
        with self._lock:
            brain = self._data.get("brain", {})
            return str(brain.get("active_channel", DEFAULT_CHANNEL_NAME))

    def set_active_brain_channel(self, name: str, save: bool = True) -> Dict[str, Any] | None:
        with self._lock:
            brain = self._data.setdefault("brain", {})
            channels = brain.get("channels", {})
            if name not in channels:
                return None
            ch = _extract_brain_channel(channels[name])
            brain["active_channel"] = name
            for k in BRAIN_CHANNEL_KEYS:
                brain[k] = copy.deepcopy(ch[k])
            if save:
                self.save()
            return copy.deepcopy(ch)

    def save_brain_channel(
        self,
        name: str,
        payload: Dict[str, Any],
        set_active: bool = True,
        save: bool = True,
    ) -> Dict[str, Any]:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("渠道名称不能为空")
        ch = _extract_brain_channel(payload)
        with self._lock:
            brain = self._data.setdefault("brain", {})
            brain.setdefault("channels", {})[clean_name] = copy.deepcopy(ch)
            if set_active:
                brain["active_channel"] = clean_name
                for k in BRAIN_CHANNEL_KEYS:
                    brain[k] = copy.deepcopy(ch[k])
            if save:
                self.save()
            return copy.deepcopy(ch)

    def delete_brain_channel(self, name: str, save: bool = True) -> bool:
        with self._lock:
            brain = self._data.setdefault("brain", {})
            channels = brain.get("channels", {})
            if name not in channels or len(channels) <= 1:
                return False
            del channels[name]
            if brain.get("active_channel") == name:
                next_name = next(iter(channels.keys()))
                brain["active_channel"] = next_name
                active_ch = _extract_brain_channel(channels[next_name])
                for k in BRAIN_CHANNEL_KEYS:
                    brain[k] = copy.deepcopy(active_ch[k])
            if save:
                self.save()
            return True

    def rename_brain_channel(self, old_name: str, new_name: str, save: bool = True) -> bool:
        old_clean = old_name.strip()
        new_clean = new_name.strip()
        if not old_clean or not new_clean or old_clean == new_clean:
            return False
        with self._lock:
            brain = self._data.setdefault("brain", {})
            channels = brain.get("channels", {})
            if old_clean not in channels or new_clean in channels:
                return False
            reordered: Dict[str, Dict[str, Any]] = {}
            for k, v in channels.items():
                reordered[new_clean if k == old_clean else k] = v
            brain["channels"] = reordered
            if brain.get("active_channel") == old_clean:
                brain["active_channel"] = new_clean
            if save:
                self.save()
            return True

    # ---------------------- 嘴巴 OpenAI TTS 渠道管理 ----------------------

    def get_oai_tts_channels(self) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            oai = self._data.get("tts", {}).get("openai", {})
            return copy.deepcopy(oai.get("channels", {}))

    def get_active_oai_tts_channel_name(self) -> str:
        with self._lock:
            oai = self._data.get("tts", {}).get("openai", {})
            return str(oai.get("active_channel", DEFAULT_CHANNEL_NAME))

    def set_active_oai_tts_channel(self, name: str, save: bool = True) -> Dict[str, Any] | None:
        with self._lock:
            oai = self._data.setdefault("tts", {}).setdefault("openai", {})
            channels = oai.get("channels", {})
            if name not in channels:
                return None
            ch = _extract_oai_tts_channel(channels[name])
            oai["active_channel"] = name
            for k in OAI_TTS_CHANNEL_KEYS:
                oai[k] = copy.deepcopy(ch[k])
            if save:
                self.save()
            return copy.deepcopy(ch)

    def save_oai_tts_channel(
        self,
        name: str,
        payload: Dict[str, Any],
        set_active: bool = True,
        save: bool = True,
    ) -> Dict[str, Any]:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("渠道名称不能为空")
        ch = _extract_oai_tts_channel(payload)
        with self._lock:
            oai = self._data.setdefault("tts", {}).setdefault("openai", {})
            oai.setdefault("channels", {})[clean_name] = copy.deepcopy(ch)
            if set_active:
                oai["active_channel"] = clean_name
                for k in OAI_TTS_CHANNEL_KEYS:
                    oai[k] = copy.deepcopy(ch[k])
            if save:
                self.save()
            return copy.deepcopy(ch)

    def delete_oai_tts_channel(self, name: str, save: bool = True) -> bool:
        with self._lock:
            oai = self._data.setdefault("tts", {}).setdefault("openai", {})
            channels = oai.get("channels", {})
            if name not in channels or len(channels) <= 1:
                return False
            del channels[name]
            if oai.get("active_channel") == name:
                next_name = next(iter(channels.keys()))
                oai["active_channel"] = next_name
                active_ch = _extract_oai_tts_channel(channels[next_name])
                for k in OAI_TTS_CHANNEL_KEYS:
                    oai[k] = copy.deepcopy(active_ch[k])
            if save:
                self.save()
            return True

    def rename_oai_tts_channel(self, old_name: str, new_name: str, save: bool = True) -> bool:
        old_clean = old_name.strip()
        new_clean = new_name.strip()
        if not old_clean or not new_clean or old_clean == new_clean:
            return False
        with self._lock:
            oai = self._data.setdefault("tts", {}).setdefault("openai", {})
            channels = oai.get("channels", {})
            if old_clean not in channels or new_clean in channels:
                return False
            reordered: Dict[str, Dict[str, Any]] = {}
            for k, v in channels.items():
                reordered[new_clean if k == old_clean else k] = v
            oai["channels"] = reordered
            if oai.get("active_channel") == old_clean:
                oai["active_channel"] = new_clean
            if save:
                self.save()
            return True

    # ---------------------- 人设预设管理 ----------------------

    def get_active_preset_name(self) -> str:
        with self._lock:
            return str(self._data.get("active_preset", DEFAULT_PRESET_NAME))

    def get_active_prompt(self) -> str:
        with self._lock:
            presets = self._data.get("presets", {})
            active = self._data.get("active_preset", "")
            return str(presets.get(active, DEFAULT_PRESET_PROMPT))

    def get_presets(self) -> Dict[str, str]:
        with self._lock:
            return copy.deepcopy(self._data.get("presets", {}))

    def set_active_preset(self, name: str, save: bool = True) -> bool:
        with self._lock:
            presets = self._data.get("presets", {})
            if name not in presets:
                return False
            self._data["active_preset"] = name
            if save:
                self.save()
            return True

    def save_preset(self, name: str, prompt: str, set_active: bool = True, save: bool = True) -> None:
        name = name.strip()
        if not name:
            raise ValueError("预设名称不能为空")
        with self._lock:
            self._data.setdefault("presets", {})[name] = prompt
            if set_active:
                self._data["active_preset"] = name
            if save:
                self.save()

    def delete_preset(self, name: str, save: bool = True) -> bool:
        with self._lock:
            presets = self._data.get("presets", {})
            if name not in presets or len(presets) <= 1:
                return False
            del presets[name]
            if self._data.get("active_preset") == name:
                self._data["active_preset"] = next(iter(presets.keys()))
            if save:
                self.save()
            return True

    def rename_preset(self, old_name: str, new_name: str, save: bool = True) -> bool:
        old_clean = old_name.strip()
        new_clean = new_name.strip()
        if not old_clean or not new_clean or old_clean == new_clean:
            return False
        with self._lock:
            presets = self._data.get("presets", {})
            if old_clean not in presets or new_clean in presets:
                return False
            reordered: Dict[str, str] = {}
            for k, v in presets.items():
                if k == old_clean:
                    reordered[new_clean] = v
                else:
                    reordered[k] = v
            self._data["presets"] = reordered
            if self._data.get("active_preset") == old_clean:
                self._data["active_preset"] = new_clean
            if save:
                self.save()
            return True
