"""OpenAI 兼容接口 URL 智能归一化与模型列表拉取工具（参考 Cherry Studio 逻辑）。

供大脑 VLM（/chat/completions）与嘴巴 OpenAI 兼容 TTS（/audio/speech）共用。
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Tuple
from urllib.parse import urlparse, urlunparse

import httpx

from config import aliyun_model_supports_voice_design

CHAT_ENDPOINT_SUFFIX = "/chat/completions"
TTS_ENDPOINT_SUFFIX = "/audio/speech"

# 匹配常见已包含版本号或 OpenAI 兼容前缀的路径末尾，避免重复拼接 /v1
# 例如：/v1、/v2、/api/v3、/api/paas/v4、/compatible-mode/v1、/v1beta/openai、/openai
_VERSION_OR_COMPAT_RE = re.compile(
    r"(?:/v\d+(?:alpha|beta)?(?:/openai)?|/openai|/compatible-mode(?:/v\d+)?)$",
    re.IGNORECASE,
)

# OpenAI TTS 拉取模型时优先置顶的关键词（不区分大小写）
TTS_MODEL_PRIORITY_KEYWORDS = (
    "tts",
    "speech",
    "cosy",
    "fish",
    "audio",
    "voice",
)

# OpenAI 官方标准通用音色（当厂商未提供音色列表接口时优雅兜底）
OPENAI_STANDARD_VOICES: Tuple[str, ...] = (
    "alloy",
    "ash",
    "ballad",
    "coral",
    "echo",
    "fable",
    "nova",
    "onyx",
    "sage",
    "shimmer",
    "verse",
)

# 多路径智能探测顺序（适配本地 CosyVoice 3 / Kokoro / OpenedAI / 硅基流动等）
OPENAI_VOICE_PROBE_PATHS: Tuple[str, ...] = (
    "/audio/voices",
    "/voices",
    "/audio/voice/list",
)

# 硅基流动默认 TTS 模型与 8 个官方预设音色
SILICONFLOW_DEFAULT_TTS_MODEL = "FunAudioLLM/CosyVoice2-0.5B"
SILICONFLOW_PRESET_VOICE_NAMES: Tuple[str, ...] = (
    "alex",
    "benjamin",
    "charles",
    "david",
    "anna",
    "bella",
    "claire",
    "diana",
)
SILICONFLOW_VOICE_AUDIO_EXTS: Tuple[str, ...] = (".mp3", ".wav", ".opus", ".pcm")
_SILICONFLOW_MIME_MAP = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".opus": "audio/opus",
    ".pcm": "audio/pcm",
}
_SILICONFLOW_CUSTOM_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

# 硅基流动 ASR 模型过滤与 TTS 模型置顶规则（仅对 kind="tts" 生效）
_SILICONFLOW_ASR_SUBSTRINGS: Tuple[str, ...] = (
    "sensevoice",
    "whisper",
    "telespeech",
    "fun-asr",
    "funasr",
    "paraformer",
)
_SILICONFLOW_ASR_WORD_RE = re.compile(r"(?<![a-z])(asr|stt)(?![a-z])", re.IGNORECASE)
_SILICONFLOW_TTS_PRIORITY_KEYWORDS: Tuple[str, ...] = (
    "cosyvoice",
    "moss-ttsd",
    "fish-speech",
    "indextts",
    "tts",
)
_SILICONFLOW_TTS_FALLBACK_KEYWORDS: Tuple[str, ...] = (
    "cosyvoice",
    "moss-ttsd",
    "fish-speech",
    "indextts",
    "tts",
    "speech",
    "audio",
    "voice",
)

# 阿里云百炼 Qwen-Audio / CosyVoice TTS 地域、端点与音色复刻/设计规则
ALIYUN_TTS_STANDARD_REGIONS: Tuple[str, ...] = (
    "cn-beijing",
    "ap-southeast-1",
    "eu-central-1",
)
_ALIYUN_WORKSPACE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,62}$")

ALIYUN_CUSTOMIZATION_MODEL = "voice-enrollment"
ALIYUN_VOICE_CLONE_AUDIO_EXTS: Tuple[str, ...] = (".mp3", ".wav", ".m4a")
ALIYUN_VOICE_CLONE_MAX_BYTES = 10 * 1024 * 1024  # 10 MB
_ALIYUN_VOICE_MIME_MAP = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
}
_ALIYUN_VOICE_PREFIX_RE = re.compile(r"^[a-z0-9]{1,10}$")
_ALIYUN_SPEECH_SYNTH_PATH_RE = re.compile(
    r"/api/v1/services/audio/tts/SpeechSynthesizer/?$",
    re.IGNORECASE,
)
_ALIYUN_CUSTOMIZATION_PATH_RE = re.compile(
    r"/api/v1/services/audio/tts/customization/?$",
    re.IGNORECASE,
)
_ALIYUN_TRAILING_SYNTH_RE = re.compile(r"/SpeechSynthesizer/?$", re.IGNORECASE)


@dataclass(frozen=True)
class VoiceFetchResult:
    """OpenAI 兼容 TTS 音色列表探测结果。"""

    voices: List[str]
    source_url: str
    cache_key: str
    used_fallback: bool = False
    note: str = ""
    warning_code: str = ""
    cloud_count: int = 0
    preset_count: int = 0
    voice_labels: Dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class SiliconFlowVoiceItem:
    """硅基流动云端参考音色条目。"""

    uri: str
    custom_name: str = ""
    model: str = ""
    text: str = ""


@dataclass(frozen=True)
class AliyunCustomVoiceItem:
    """阿里云百炼云端自定义（复刻 / 设计）音色条目。"""

    voice_id: str
    target_model: str = ""
    status: str = ""
    gmt_create: str = ""
    gmt_modified: str = ""


@dataclass(frozen=True)
class NormalizedEndpoint:
    """URL 归一化结果，严格区分 SDK 用的 base_url 与完整请求端点，防止双重拼接 404。"""

    raw_input: str
    sdk_base_url: str
    final_endpoint: str
    models_url: str
    force_raw: bool = False
    kind: str = "chat"
    valid: bool = True
    note: str = ""


def is_local_url(url: str) -> bool:
    """判断 URL 是否指向本机回环地址，用于控制 httpx trust_env 绕过系统代理。"""
    try:
        host = (urlparse(url).hostname or "").lower()
        return host in ("127.0.0.1", "localhost", "0.0.0.0", "::1")
    except Exception:
        return False


def _endpoint_suffix(kind: str) -> str:
    return TTS_ENDPOINT_SUFFIX if (kind or "").strip().lower() == "tts" else CHAT_ENDPOINT_SUFFIX


def _strip_suffix_ci(path: str, suffix: str) -> Tuple[str, bool]:
    if path.lower().endswith(suffix.lower()):
        return path[: len(path) - len(suffix)], True
    return path, False


def _derive_models_url_from_raw(raw_url: str) -> str:
    """为 `#` 原样请求模式推导尽力而为的 /models 拉取地址。"""
    parsed = urlparse(raw_url)
    path = parsed.path.rstrip("/")
    for suffix in (CHAT_ENDPOINT_SUFFIX, TTS_ENDPOINT_SUFFIX, "/completions", "/embeddings"):
        stripped, matched = _strip_suffix_ci(path, suffix)
        if matched:
            models_path = stripped.rstrip("/") + "/models"
            return urlunparse((parsed.scheme, parsed.netloc, models_path, "", "", ""))

    # 若路径包含 /v1 等版本段，取到该版本段并拼 /models
    m = re.search(r"^(.*?/v\d+(?:alpha|beta)?(?:/openai)?)(?:/.*)?$", path, flags=re.IGNORECASE)
    if m:
        models_path = m.group(1).rstrip("/") + "/models"
    elif "/" in path.lstrip("/"):
        parent = path.rsplit("/", 1)[0]
        models_path = parent.rstrip("/") + "/models"
    else:
        models_path = path + "/models" if path else "/v1/models"

    return urlunparse((parsed.scheme, parsed.netloc, models_path, "", "", ""))


def normalize_openai_url(raw_url: str, kind: str = "chat") -> NormalizedEndpoint:
    """
    按 Cherry Studio 规则归一化 OpenAI 兼容 URL。

    规则：
    1. 去除首尾空格与多余尾部斜杠。
    2. 末尾带 `#` 时开启防补全模式：去掉 `#` 后按原样作为 final_endpoint（force_raw=True）。
    3. 末尾已带 `/chat/completions`（或 TTS 的 `/audio/speech`）时，自动剥离为正确 sdk_base_url，不重复拼接。
    4. 纯域名（空路径）自动补全 `/v1`。
    5. 末尾已有 `/v1`、`/api/v3`、`/api/paas/v4`、`/v1beta/openai`、`/compatible-mode/v1` 等版本/兼容前缀时，
       不再强行加 `/v1`，直接拼接目标端点与 `/models`。
    """
    norm_kind = "tts" if (kind or "").strip().lower() == "tts" else "chat"
    suffix = _endpoint_suffix(norm_kind)
    cleaned = (raw_url or "").strip()

    if not cleaned:
        return NormalizedEndpoint(
            raw_input=raw_url or "",
            sdk_base_url="",
            final_endpoint="",
            models_url="",
            force_raw=False,
            kind=norm_kind,
            valid=False,
            note="请输入 Base URL",
        )

    # 规则 4：Cherry Studio 经典 `#` 防补全语法
    if cleaned.endswith("#"):
        exact = cleaned[:-1].strip()
        if not exact:
            return NormalizedEndpoint(
                raw_input=raw_url,
                sdk_base_url="",
                final_endpoint="",
                models_url="",
                force_raw=True,
                kind=norm_kind,
                valid=False,
                note="请输入有效的 URL（# 前不能为空）",
            )
        parsed = urlparse(exact)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            return NormalizedEndpoint(
                raw_input=raw_url,
                sdk_base_url=exact.rstrip("/"),
                final_endpoint=exact,
                models_url="",
                force_raw=True,
                kind=norm_kind,
                valid=False,
                note="请以 http:// 或 https:// 开头",
            )

        # 尽量算出一个干净的 sdk_base_url 与 models_url（实际请求将走 httpx 直连 exact）
        sdk_base = exact.rstrip("/")
        for known in (CHAT_ENDPOINT_SUFFIX, TTS_ENDPOINT_SUFFIX):
            if sdk_base.lower().endswith(known):
                sdk_base = sdk_base[: len(sdk_base) - len(known)].rstrip("/")
                break
        models_url = _derive_models_url_from_raw(exact)
        return NormalizedEndpoint(
            raw_input=raw_url,
            sdk_base_url=sdk_base,
            final_endpoint=exact,
            models_url=models_url,
            force_raw=True,
            kind=norm_kind,
            valid=True,
            note="已启用 # 原样请求（不自动补全路径）",
        )

    # 常规模式：去掉尾部多余斜杠
    no_slash = cleaned.rstrip("/")
    parsed = urlparse(no_slash)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return NormalizedEndpoint(
            raw_input=raw_url,
            sdk_base_url=no_slash,
            final_endpoint="",
            models_url="",
            force_raw=False,
            kind=norm_kind,
            valid=False,
            note="请以 http:// 或 https:// 开头",
        )

    path = parsed.path.rstrip("/")

    # 规则 3：若用户直接粘贴了完整终结点（如 /chat/completions 或 /audio/speech），先剥离
    stripped_path, had_explicit_suffix = _strip_suffix_ci(path, suffix)
    if not had_explicit_suffix:
        # 也兜底处理不小心贴了另一类终结点或 /models 的情况？仅严格剥离本类终结点，避免误伤自定义路径
        stripped_path = path

    stripped_path = stripped_path.rstrip("/")

    if had_explicit_suffix:
        # 用户已给出完整路径，尊重其前缀，不再强加 /v1
        base_path = stripped_path
    elif not stripped_path:
        # 规则 2a：纯域名默认补全 /v1
        base_path = "/v1"
    elif _VERSION_OR_COMPAT_RE.search(stripped_path):
        # 规则 2b：已有版本号或兼容前缀（如 /v1、/api/v3、/api/paas/v4、/v1beta/openai），直接复用
        base_path = stripped_path
    else:
        # 其它自定义反代子路径默认补全 /v1（若不希望补全可在末尾加 #）
        base_path = f"{stripped_path}/v1"

    sdk_base_url = urlunparse((parsed.scheme, parsed.netloc, base_path, "", "", "")).rstrip("/")
    final_endpoint = f"{sdk_base_url}{suffix}"
    models_url = f"{sdk_base_url}/models"

    return NormalizedEndpoint(
        raw_input=raw_url,
        sdk_base_url=sdk_base_url,
        final_endpoint=final_endpoint,
        models_url=models_url,
        force_raw=False,
        kind=norm_kind,
        valid=True,
        note="",
    )


def format_endpoint_preview(raw_url: str, kind: str = "chat") -> str:
    """生成 UI 实时预览文本（随 i18n 当前语言切换）。"""
    from i18n import t

    ep = normalize_openai_url(raw_url, kind=kind)
    prefix = t("url.preview_prefix")
    if not ep.valid:
        note_map = {
            "请输入 Base URL": t("url.note_empty"),
            "请输入有效的 URL（# 前不能为空）": t("url.note_raw_empty"),
            "请以 http:// 或 https:// 开头": t("url.note_scheme"),
        }
        note = note_map.get(ep.note, ep.note) if ep.note else t("url.preview_invalid")
        return f"{prefix}{note}"
    if ep.force_raw:
        return f"{prefix}{ep.final_endpoint}{t('url.preview_raw_tag')}"
    return f"{prefix}{ep.final_endpoint}"


def sort_model_ids(model_ids: List[str], kind: str = "chat") -> List[str]:
    """去重并排序模型列表：VLM 按字母排序；OpenAI TTS 优先把音频/语音相关模型置顶。"""
    seen = set()
    unique: List[str] = []
    for raw in model_ids:
        s = str(raw).strip()
        if s and s not in seen:
            seen.add(s)
            unique.append(s)

    if (kind or "").strip().lower() == "tts":
        def _tts_key(name: str) -> Tuple[int, str]:
            low = name.lower()
            is_tts = any(kw in low for kw in TTS_MODEL_PRIORITY_KEYWORDS)
            return (0 if is_tts else 1, low)

        return sorted(unique, key=_tts_key)

    return sorted(unique, key=lambda s: s.lower())


def _extract_model_ids(payload: Any) -> List[str]:
    """解析标准 OpenAI /models 响应以及常见第三方兼容返回格式。"""
    items: List[Any] = []
    if isinstance(payload, dict):
        if isinstance(payload.get("data"), list):
            items = payload["data"]
        elif isinstance(payload.get("models"), list):
            items = payload["models"]
    elif isinstance(payload, list):
        items = payload

    ids: List[str] = []
    for item in items:
        if isinstance(item, str) and item.strip():
            ids.append(item.strip())
        elif isinstance(item, dict):
            mid = item.get("id") or item.get("name") or item.get("model")
            if isinstance(mid, str) and mid.strip():
                ids.append(mid.strip())
    return ids


def is_siliconflow_asr_model(model_id: str) -> bool:
    """判断硅基流动模型 ID 是否属于语音识别（ASR / STT），用于 TTS 模型列表中剔除。"""
    low = (model_id or "").strip().lower()
    if not low:
        return False
    if any(tok in low for tok in _SILICONFLOW_ASR_SUBSTRINGS):
        return True
    return bool(_SILICONFLOW_ASR_WORD_RE.search(low))


def filter_and_sort_siliconflow_tts_models(
    model_ids: List[str],
    require_tts_keyword: bool = False,
) -> List[str]:
    """
    硅基流动 TTS 模型过滤与排序：
    1. 去重并剔除 ASR / STT 语音识别模型；
    2. 当从全量 /models 回退拉取时（require_tts_keyword=True），优先只保留含语音合成关键词的模型；
    3. 将 CosyVoice / MOSS-TTSD / fish-speech / IndexTTS / tts 等常见 TTS 模型排在最前面。
    """
    seen = set()
    non_asr: List[str] = []
    for raw in model_ids:
        s = str(raw).strip()
        if not s or s in seen:
            continue
        seen.add(s)
        if is_siliconflow_asr_model(s):
            continue
        non_asr.append(s)

    candidates = non_asr
    if require_tts_keyword:
        kw_matched = [
            m for m in non_asr
            if any(kw in m.lower() for kw in _SILICONFLOW_TTS_FALLBACK_KEYWORDS)
        ]
        if kw_matched:
            candidates = kw_matched

    def _sf_tts_key(name: str) -> Tuple[int, str]:
        low = name.lower()
        if any(kw in low for kw in _SILICONFLOW_TTS_PRIORITY_KEYWORDS):
            return (0, low)
        if any(kw in low for kw in TTS_MODEL_PRIORITY_KEYWORDS):
            return (1, low)
        return (2, low)

    return sorted(candidates, key=_sf_tts_key)


def _append_query_string(url: str, query: str) -> str:
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}{query}"


def fetch_openai_models(
    base_url: str,
    api_key: str = "",
    kind: str = "chat",
    timeout_sec: float = 15.0,
) -> Tuple[List[str], str]:
    """
    请求归一化后的 models_url 拉取可用模型列表。
    当 kind=="tts" 且目标为硅基流动时，优先请求 ?type=audio&sub_type=text-to-speech，
    为空时回退 ?type=audio（过滤 ASR），仍为空则回退普通 /models 并关键词筛选。
    返回 (sorted_model_ids, models_url)。
    """
    ep = normalize_openai_url(base_url, kind=kind)
    if not ep.valid or not ep.models_url:
        raise ValueError(f"Base URL 无效：{ep.note or base_url}")

    headers = {"Accept": "application/json"}
    clean_key = (api_key or "").strip()
    if clean_key:
        headers["Authorization"] = f"Bearer {clean_key}"

    is_tts = (kind or "").strip().lower() == "tts"
    trust_env = not is_local_url(ep.models_url)

    # 硅基流动 TTS 专属精准拉取链路：不干扰 VLM（kind=="chat"）
    if is_tts and is_siliconflow_url(ep.models_url):
        probe_plan = (
            (_append_query_string(ep.models_url, "type=audio&sub_type=text-to-speech"), False),
            (_append_query_string(ep.models_url, "type=audio"), False),
            (ep.models_url, True),
        )
        last_error = ""
        with httpx.Client(trust_env=trust_env, timeout=float(timeout_sec), follow_redirects=True) as http:
            for probe_url, require_kw in probe_plan:
                resp = http.get(probe_url, headers=headers)
                if resp.status_code in (401, 403):
                    detail = _extract_http_error_detail(resp)
                    raise RuntimeError(
                        f"拉取模型列表失败（HTTP {resp.status_code}）[{probe_url}]：{detail}"
                    )
                if resp.status_code >= 400:
                    detail = _extract_http_error_detail(resp)
                    last_error = f"拉取模型列表失败（HTTP {resp.status_code}）[{probe_url}]：{detail}"
                    continue
                try:
                    payload = resp.json()
                except Exception as exc:
                    last_error = f"模型列表接口返回了非 JSON 内容 [{probe_url}]：{exc}"
                    continue
                raw_ids = _extract_model_ids(payload)
                filtered = filter_and_sort_siliconflow_tts_models(
                    raw_ids,
                    require_tts_keyword=require_kw,
                )
                if filtered:
                    return filtered, probe_url
        raise RuntimeError(
            last_error or f"接口 [{ep.models_url}] 返回成功，但未解析到任何硅基流动 TTS 模型 ID。"
        )

    with httpx.Client(trust_env=trust_env, timeout=float(timeout_sec), follow_redirects=True) as http:
        resp = http.get(ep.models_url, headers=headers)

    if resp.status_code >= 400:
        detail = resp.text.strip()
        if len(detail) > 240:
            detail = detail[:240] + "…"
        raise RuntimeError(f"拉取模型列表失败（HTTP {resp.status_code}）[{ep.models_url}]：{detail or resp.reason_phrase}")

    try:
        payload = resp.json()
    except Exception as exc:
        raise RuntimeError(f"模型列表接口返回了非 JSON 内容 [{ep.models_url}]：{exc}") from exc

    raw_ids = _extract_model_ids(payload)
    if not raw_ids:
        raise RuntimeError(f"接口 [{ep.models_url}] 返回成功，但未解析到任何模型 ID。")

    return sort_model_ids(raw_ids, kind=kind), ep.models_url


def is_siliconflow_url(url: str) -> bool:
    """基于主机名判断 URL 是否指向硅基流动接口。"""
    try:
        cleaned = (url or "").strip()
        if cleaned.endswith("#"):
            cleaned = cleaned[:-1].strip()
        host = (urlparse(cleaned).hostname or "").lower()
        return "siliconflow" in host
    except Exception:
        return False


def build_siliconflow_preset_voices(model: str = "") -> List[str]:
    """生成带模型前缀的硅基流动 8 个官方预设音色。"""
    effective_model = (model or "").strip() or SILICONFLOW_DEFAULT_TTS_MODEL
    return [f"{effective_model}:{name}" for name in SILICONFLOW_PRESET_VOICE_NAMES]


def validate_siliconflow_custom_name(name: str) -> bool:
    """校验硅基流动 customName（仅允许字母、数字、下划线与连字符）。"""
    return bool(_SILICONFLOW_CUSTOM_NAME_RE.match((name or "").strip()))


def resolve_openai_tts_api_root(base_url: str) -> str:
    """解析 OpenAI 兼容 TTS 的 API 根路径（如 https://api.siliconflow.cn/v1）。"""
    ep = normalize_openai_url(base_url, kind="tts")
    if not ep.valid:
        return ""
    if ep.models_url.lower().endswith("/models"):
        return ep.models_url[: -len("/models")].rstrip("/")
    return ep.sdk_base_url.rstrip("/")


def get_openai_voices_cache_key(base_url: str, model: str = "") -> str:
    """基于归一化后的 API 根路径生成音色列表内存缓存键（硅基流动附带有效模型名）。"""
    api_root = resolve_openai_tts_api_root(base_url)
    if not api_root:
        return ""
    if is_siliconflow_url(api_root):
        effective_model = (model or "").strip() or SILICONFLOW_DEFAULT_TTS_MODEL
        return f"{api_root}::sf::{effective_model}"
    return api_root


def _extract_http_error_detail(resp: httpx.Response) -> str:
    """尽量从服务端错误响应中提取清晰的 code/message（如未实名认证提示）。"""
    try:
        data = resp.json()
        if isinstance(data, dict):
            code = data.get("code")
            msg = data.get("message") or data.get("msg") or data.get("detail")
            err_obj = data.get("error")
            if not msg and isinstance(err_obj, dict):
                msg = err_obj.get("message") or err_obj.get("detail")
                if not code:
                    code = err_obj.get("code")
            elif not msg and isinstance(err_obj, str):
                msg = err_obj
            if msg:
                msg_str = str(msg).strip()
                if code is not None and str(code).strip():
                    return f"[{code}] {msg_str}"
                return msg_str
    except Exception:
        pass
    text = (resp.text or "").strip()
    return text[:300] if text else (resp.reason_phrase or f"HTTP {resp.status_code}")


def _extract_siliconflow_voices(payload: Any) -> List[SiliconFlowVoiceItem]:
    """解析硅基流动 /audio/voice/list 返回的音色条目，严格优先提取 uri。"""
    items: List[Any] = []
    if isinstance(payload, dict):
        for key in ("result", "data", "voices", "items"):
            val = payload.get(key)
            if isinstance(val, list):
                items = val
                break
    elif isinstance(payload, list):
        items = payload

    parsed: List[SiliconFlowVoiceItem] = []
    seen = set()
    for item in items:
        uri = ""
        custom_name = ""
        model = ""
        text = ""
        if isinstance(item, str):
            uri = item.strip()
        elif isinstance(item, dict):
            for field_name in ("uri", "voice_id", "id", "voice"):
                val = item.get(field_name)
                if isinstance(val, str) and val.strip():
                    uri = val.strip()
                    break
            custom_name = str(
                item.get("customName") or item.get("custom_name") or item.get("name") or ""
            ).strip()
            model = str(item.get("model") or "").strip()
            text = str(item.get("text") or "").strip()
        if uri and uri not in seen:
            seen.add(uri)
            parsed.append(
                SiliconFlowVoiceItem(
                    uri=uri,
                    custom_name=custom_name or uri,
                    model=model,
                    text=text,
                )
            )
    return parsed


def list_siliconflow_voices(
    base_url: str,
    api_key: str,
    timeout_sec: float = 15.0,
) -> Tuple[List[SiliconFlowVoiceItem], str]:
    """拉取硅基流动已上传的云端参考音色列表（GET {sdk_base}/audio/voice/list）。"""
    api_root = resolve_openai_tts_api_root(base_url)
    if not api_root:
        raise ValueError(f"Base URL 无效：{base_url}")
    clean_key = (api_key or "").strip()
    if not clean_key:
        raise ValueError("请先填写 API Key")

    list_url = f"{api_root}/audio/voice/list"
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {clean_key}",
    }
    trust_env = not is_local_url(list_url)
    with httpx.Client(trust_env=trust_env, timeout=float(timeout_sec), follow_redirects=True) as http:
        try:
            resp = http.get(list_url, headers=headers)
        except httpx.RequestError as exc:
            raise RuntimeError(f"无法连接服务 [{list_url}]：{exc}") from exc

    if resp.status_code >= 400:
        detail = _extract_http_error_detail(resp)
        raise RuntimeError(f"HTTP {resp.status_code}：{detail}")

    try:
        payload = resp.json()
    except Exception as exc:
        raise RuntimeError(f"解析云端音色列表 JSON 失败：{exc}") from exc

    return _extract_siliconflow_voices(payload), list_url


def upload_siliconflow_voice(
    base_url: str,
    api_key: str,
    file_path: str,
    model: str,
    custom_name: str,
    text: str,
    timeout_sec: float = 60.0,
) -> SiliconFlowVoiceItem:
    """上传本地参考音频制作硅基流动云端参考音色（POST {sdk_base}/uploads/audio/voice）。"""
    api_root = resolve_openai_tts_api_root(base_url)
    if not api_root:
        raise ValueError(f"Base URL 无效：{base_url}")
    clean_key = (api_key or "").strip()
    if not clean_key:
        raise ValueError("请先填写 API Key")

    audio_path = Path((file_path or "").strip())
    if not audio_path.is_file():
        raise ValueError(f"参考音频文件不存在：{file_path}")
    ext = audio_path.suffix.lower()
    if ext not in SILICONFLOW_VOICE_AUDIO_EXTS:
        raise ValueError(f"不支持的音频格式（仅支持 .mp3 / .wav / .opus / .pcm）：{audio_path.name}")

    clean_name = (custom_name or "").strip()
    if not clean_name:
        raise ValueError("自定义音色名称（customName）不能为空")
    if not validate_siliconflow_custom_name(clean_name):
        raise ValueError("自定义音色名称仅支持字母、数字、下划线(_)和连字符(-)")

    clean_text = (text or "").strip()
    if not clean_text:
        raise ValueError("参考音频文字内容（text）不能为空")

    effective_model = (model or "").strip() or SILICONFLOW_DEFAULT_TTS_MODEL
    upload_url = f"{api_root}/uploads/audio/voice"
    mime_type = _SILICONFLOW_MIME_MAP.get(ext, "application/octet-stream")
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {clean_key}",
    }
    form_data = {
        "model": effective_model,
        "customName": clean_name,
        "text": clean_text,
    }
    trust_env = not is_local_url(upload_url)

    with audio_path.open("rb") as fh:
        files = {"file": (audio_path.name, fh, mime_type)}
        with httpx.Client(trust_env=trust_env, timeout=float(timeout_sec), follow_redirects=True) as http:
            try:
                resp = http.post(upload_url, headers=headers, data=form_data, files=files)
            except httpx.RequestError as exc:
                raise RuntimeError(f"上传参考音色网络失败 [{upload_url}]：{exc}") from exc

    if resp.status_code >= 400:
        detail = _extract_http_error_detail(resp)
        raise RuntimeError(f"HTTP {resp.status_code}：{detail}")

    try:
        payload = resp.json()
    except Exception as exc:
        raise RuntimeError(f"上传成功但解析返回 JSON 失败：{exc}") from exc

    uri = ""
    if isinstance(payload, dict):
        raw_uri = payload.get("uri")
        if isinstance(raw_uri, str) and raw_uri.strip():
            uri = raw_uri.strip()
        else:
            for container_key in ("data", "result"):
                sub = payload.get(container_key)
                if isinstance(sub, dict) and isinstance(sub.get("uri"), str) and sub["uri"].strip():
                    uri = sub["uri"].strip()
                    break
    if not uri:
        raise RuntimeError(f"接口返回成功但未包含音色 uri：{str(payload)[:200]}")

    return SiliconFlowVoiceItem(
        uri=uri,
        custom_name=clean_name,
        model=effective_model,
        text=clean_text,
    )


def delete_siliconflow_voice(
    base_url: str,
    api_key: str,
    uri: str,
    timeout_sec: float = 15.0,
) -> None:
    """删除硅基流动已上传的云端参考音色（POST {sdk_base}/audio/voice/deletions）。"""
    api_root = resolve_openai_tts_api_root(base_url)
    if not api_root:
        raise ValueError(f"Base URL 无效：{base_url}")
    clean_key = (api_key or "").strip()
    if not clean_key:
        raise ValueError("请先填写 API Key")
    clean_uri = (uri or "").strip()
    if not clean_uri:
        raise ValueError("待删除的音色 uri 不能为空")

    delete_url = f"{api_root}/audio/voice/deletions"
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Authorization": f"Bearer {clean_key}",
    }
    trust_env = not is_local_url(delete_url)
    with httpx.Client(trust_env=trust_env, timeout=float(timeout_sec), follow_redirects=True) as http:
        try:
            resp = http.post(delete_url, headers=headers, json={"uri": clean_uri})
        except httpx.RequestError as exc:
            raise RuntimeError(f"删除云端音色网络失败 [{delete_url}]：{exc}") from exc

    if resp.status_code >= 400:
        detail = _extract_http_error_detail(resp)
        raise RuntimeError(f"HTTP {resp.status_code}：{detail}")


def _extract_voice_ids(payload: Any) -> List[str]:
    """多格式容错解析音色列表，保留服务端顺序并去重。"""
    items: List[Any] = []
    if isinstance(payload, dict):
        for key in ("voices", "data", "result", "items"):
            val = payload.get(key)
            if isinstance(val, list):
                items = val
                break
    elif isinstance(payload, list):
        items = payload

    voices: List[str] = []
    seen = set()
    for item in items:
        vid = ""
        if isinstance(item, str):
            vid = item.strip()
        elif isinstance(item, dict):
            # 优先取实际调用 ID/URI（如 OpenAI/CosyVoice 的 id、硅基流动的 uri），再回退显示名
            for field_name in ("uri", "id", "voice_id", "voice", "name", "customName"):
                val = item.get(field_name)
                if isinstance(val, str) and val.strip():
                    vid = val.strip()
                    break
        if vid and vid not in seen:
            seen.add(vid)
            voices.append(vid)
    return voices


def fetch_openai_voices(
    base_url: str,
    api_key: str = "",
    timeout_sec: float = 12.0,
    model: str = "",
) -> VoiceFetchResult:
    """
    基于归一化后的 API 根路径智能探测 OpenAI 兼容 TTS 音色列表：
    - 硅基流动域名：直连 {base}/audio/voice/list 拉取用户云端参考音色并排在最前，
      随后自动追加带当前 Model 前缀的 8 个官方预设音色（无 Key 或鉴权失败时优雅返回 8 个预设并给出告警码）；
    - 其他 OpenAI 兼容服务：按 /audio/voices -> /voices -> /audio/voice/list 顺序探测，
      全部不支持或返回空列表时优雅兜底返回 OpenAI 标准通用音色。
    """
    ep = normalize_openai_url(base_url, kind="tts")
    if not ep.valid:
        raise ValueError(f"Base URL 无效：{ep.note or base_url}")

    api_root = resolve_openai_tts_api_root(base_url)
    if not api_root:
        raise ValueError(f"无法解析 TTS API 根路径：{base_url}")

    clean_key = (api_key or "").strip()

    # 硅基流动专属智能兼容：直达 /audio/voice/list + 追加带模型前缀的 8 个官方预设
    if is_siliconflow_url(api_root):
        effective_model = (model or "").strip() or SILICONFLOW_DEFAULT_TTS_MODEL
        presets = build_siliconflow_preset_voices(effective_model)
        cache_key = get_openai_voices_cache_key(base_url, model=effective_model)
        list_url = f"{api_root}/audio/voice/list"

        if not clean_key:
            return VoiceFetchResult(
                voices=presets,
                source_url=list_url,
                cache_key=cache_key,
                used_fallback=True,
                note="未填写 API Key，已自动填入硅基流动官方预设音色",
                warning_code="sf_no_key",
                cloud_count=0,
                preset_count=len(presets),
            )

        headers = {
            "Accept": "application/json",
            "Authorization": f"Bearer {clean_key}",
        }
        trust_env = not is_local_url(list_url)
        with httpx.Client(trust_env=trust_env, timeout=float(timeout_sec), follow_redirects=True) as http:
            try:
                resp = http.get(list_url, headers=headers)
            except httpx.RequestError as exc:
                raise RuntimeError(f"无法连接硅基流动服务 [{list_url}]：{exc}") from exc

        if resp.status_code in (401, 403):
            detail = _extract_http_error_detail(resp)
            return VoiceFetchResult(
                voices=presets,
                source_url=list_url,
                cache_key=cache_key,
                used_fallback=True,
                note=f"HTTP {resp.status_code}：{detail}",
                warning_code="sf_auth_failed",
                cloud_count=0,
                preset_count=len(presets),
            )

        cloud_uris: List[str] = []
        voice_labels: Dict[str, str] = {}
        if resp.status_code == 200:
            try:
                payload = resp.json()
            except Exception as exc:
                raise RuntimeError(f"解析硅基流动音色列表失败：{exc}") from exc
            cloud_items = _extract_siliconflow_voices(payload)
            for item in cloud_items:
                if item.uri:
                    cloud_uris.append(item.uri)
                    if item.custom_name and item.custom_name != item.uri:
                        voice_labels[item.uri] = f"{item.custom_name} · {item.uri}"
        elif resp.status_code not in (404, 405, 501):
            detail = _extract_http_error_detail(resp)
            raise RuntimeError(f"获取硅基流动音色失败（HTTP {resp.status_code}）[{list_url}]：{detail}")

        merged: List[str] = []
        seen = set()
        for v in cloud_uris:
            if v not in seen:
                seen.add(v)
                merged.append(v)
        for v in presets:
            if v not in seen:
                seen.add(v)
                merged.append(v)

        return VoiceFetchResult(
            voices=merged,
            source_url=list_url,
            cache_key=cache_key,
            used_fallback=False,
            note="",
            warning_code="sf_ok",
            cloud_count=len(cloud_uris),
            preset_count=len(presets),
            voice_labels=voice_labels,
        )

    headers = {"Accept": "application/json"}
    if clean_key:
        headers["Authorization"] = f"Bearer {clean_key}"

    trust_env = not is_local_url(api_root)
    saw_unsupported_or_empty = False
    last_http_error = ""

    with httpx.Client(trust_env=trust_env, timeout=float(timeout_sec), follow_redirects=True) as http:
        for suffix in OPENAI_VOICE_PROBE_PATHS:
            probe_url = f"{api_root}{suffix}"
            try:
                resp = http.get(probe_url, headers=headers)
            except httpx.RequestError as exc:
                # 端口未启动、连接被拒或网络不可达时直接报错，不伪装成通用音色成功
                raise RuntimeError(f"无法连接 TTS 服务 [{probe_url}]：{exc}") from exc

            if resp.status_code == 200:
                try:
                    payload = resp.json()
                except Exception:
                    saw_unsupported_or_empty = True
                    continue
                voices = _extract_voice_ids(payload)
                if voices:
                    return VoiceFetchResult(
                        voices=voices,
                        source_url=probe_url,
                        cache_key=api_root,
                        used_fallback=False,
                        note="",
                    )
                saw_unsupported_or_empty = True
                continue

            if resp.status_code in (401, 403):
                detail = _extract_http_error_detail(resp)
                raise RuntimeError(
                    f"获取音色鉴权失败（HTTP {resp.status_code}）[{probe_url}]：{detail}"
                )

            if resp.status_code in (404, 405, 501):
                saw_unsupported_or_empty = True
                continue

            detail = _extract_http_error_detail(resp)
            last_http_error = f"HTTP {resp.status_code} [{probe_url}]：{detail}"

    if saw_unsupported_or_empty:
        return VoiceFetchResult(
            voices=list(OPENAI_STANDARD_VOICES),
            source_url=api_root,
            cache_key=api_root,
            used_fallback=True,
            note="该接口未提供音色列表，已填入 OpenAI 通用音色，也可直接手动输入",
        )

    raise RuntimeError(last_http_error or f"未能从 {api_root} 获取音色列表")


def build_aliyun_tts_endpoint(
    region: str,
    workspace_id: str,
    custom_url: str = "",
) -> Tuple[str, bool, str]:
    """
    构建阿里云百炼 Qwen-Audio-TTS 请求端点。
    返回 (endpoint_url, valid, note_key)。
    """
    reg = (region or "").strip().lower() or "cn-beijing"
    if reg == "custom":
        raw = (custom_url or "").strip()
        if not raw:
            return "", False, "url.ali_note_custom_empty"
        parsed = urlparse(raw)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            return raw, False, "url.note_scheme"
        return raw, True, ""

    if reg not in ALIYUN_TTS_STANDARD_REGIONS:
        reg = "cn-beijing"
    ws = (workspace_id or "").strip()
    if not ws:
        return "", False, "url.ali_note_workspace_empty"
    if not _ALIYUN_WORKSPACE_RE.match(ws):
        return "", False, "url.ali_note_workspace_invalid"
    endpoint = f"https://{ws}.{reg}.maas.aliyuncs.com/api/v1/services/audio/tts/SpeechSynthesizer"
    return endpoint, True, ""


def format_aliyun_endpoint_preview(
    region: str,
    workspace_id: str,
    custom_url: str = "",
) -> str:
    """生成阿里云百炼 Qwen-TTS 端点实时预览文本（随 i18n 当前语言切换）。"""
    from i18n import t

    endpoint, valid, note_key = build_aliyun_tts_endpoint(region, workspace_id, custom_url)
    prefix = t("url.preview_prefix")
    if not valid:
        note = t(note_key) if note_key else t("url.preview_invalid")
        return f"{prefix}{note}"
    return f"{prefix}{endpoint}"


def validate_aliyun_voice_prefix(prefix: str) -> bool:
    """校验百炼自定义音色 prefix（仅允许小写字母与数字，长度 1~10）。"""
    return bool(_ALIYUN_VOICE_PREFIX_RE.match((prefix or "").strip()))


def build_aliyun_customization_endpoint(
    region: str,
    workspace_id: str,
    custom_url: str = "",
) -> Tuple[str, bool, str]:
    """
    构建阿里云百炼音色定制接口端点（/api/v1/services/audio/tts/customization）。
    自定义 URL 时优先替换路径中的 /SpeechSynthesizer（保留反代路径前缀），匹配不到再回退域名根路径。
    """
    reg = (region or "").strip().lower() or "cn-beijing"
    if reg == "custom":
        raw = (custom_url or "").strip()
        if not raw:
            return "", False, "url.ali_note_custom_empty"
        parsed = urlparse(raw)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            return raw, False, "url.note_scheme"
        path = parsed.path or ""
        if _ALIYUN_CUSTOMIZATION_PATH_RE.search(path):
            new_path = path.rstrip("/")
        elif _ALIYUN_SPEECH_SYNTH_PATH_RE.search(path):
            new_path = _ALIYUN_SPEECH_SYNTH_PATH_RE.sub(
                "/api/v1/services/audio/tts/customization",
                path,
            )
        elif _ALIYUN_TRAILING_SYNTH_RE.search(path):
            new_path = _ALIYUN_TRAILING_SYNTH_RE.sub("/customization", path)
        else:
            new_path = "/api/v1/services/audio/tts/customization"
        endpoint = urlunparse((parsed.scheme, parsed.netloc, new_path, "", "", ""))
        return endpoint, True, ""

    if reg not in ALIYUN_TTS_STANDARD_REGIONS:
        reg = "cn-beijing"
    ws = (workspace_id or "").strip()
    if not ws:
        return "", False, "url.ali_note_workspace_empty"
    if not _ALIYUN_WORKSPACE_RE.match(ws):
        return "", False, "url.ali_note_workspace_invalid"
    endpoint = f"https://{ws}.{reg}.maas.aliyuncs.com/api/v1/services/audio/tts/customization"
    return endpoint, True, ""


def encode_aliyun_audio_data_uri(
    file_path: str,
    max_bytes: int = ALIYUN_VOICE_CLONE_MAX_BYTES,
) -> str:
    """将本地参考音频文件编码为阿里云百炼要求的 Base64 Data URI（校验格式与体积上限）。"""
    audio_path = Path((file_path or "").strip())
    if not audio_path.is_file():
        raise ValueError(f"参考音频文件不存在：{file_path}")
    ext = audio_path.suffix.lower()
    if ext not in ALIYUN_VOICE_CLONE_AUDIO_EXTS:
        raise ValueError(f"不支持的音频格式（仅支持 .mp3 / .wav / .m4a）：{audio_path.name}")
    size = audio_path.stat().st_size
    if size <= 0:
        raise ValueError(f"参考音频文件为空：{audio_path.name}")
    if size > max_bytes:
        max_mb = max_bytes / (1024 * 1024)
        actual_mb = size / (1024 * 1024)
        raise ValueError(
            f"参考音频过大（{actual_mb:.1f} MB），超过上限 {max_mb:.0f} MB，请裁剪或压缩后重试"
        )
    mime = _ALIYUN_VOICE_MIME_MAP[ext]
    raw_bytes = audio_path.read_bytes()
    b64 = base64.b64encode(raw_bytes).decode("ascii")
    return f"data:{mime};base64,{b64}"


def _post_aliyun_customization(
    region: str,
    workspace_id: str,
    custom_url: str,
    api_key: str,
    input_payload: Dict[str, Any],
    timeout_sec: float = 15.0,
) -> Tuple[Dict[str, Any], str]:
    """向百炼 /api/v1/services/audio/tts/customization 发送统一的 voice-enrollment 请求。"""
    endpoint, valid, note_key = build_aliyun_customization_endpoint(region, workspace_id, custom_url)
    if not valid or not endpoint:
        raise ValueError(f"阿里云百炼音色接口端点无效：{note_key or '请检查地域与业务空间 ID'}")
    clean_key = (api_key or "").strip()
    if not clean_key:
        raise ValueError("请先填写阿里云百炼 API Key")

    payload: Dict[str, Any] = {
        "model": ALIYUN_CUSTOMIZATION_MODEL,
        "input": input_payload,
    }
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {clean_key}",
        "Content-Type": "application/json",
    }
    trust_env = not is_local_url(endpoint)
    with httpx.Client(trust_env=trust_env, timeout=float(timeout_sec), follow_redirects=True) as http:
        try:
            resp = http.post(endpoint, headers=headers, json=payload)
        except httpx.RequestError as exc:
            raise RuntimeError(f"无法连接阿里云百炼服务 [{endpoint}]：{exc}") from exc

    if resp.status_code >= 400:
        detail = _extract_http_error_detail(resp)
        raise RuntimeError(f"HTTP {resp.status_code}：{detail}")

    try:
        data = resp.json()
    except Exception as exc:
        raise RuntimeError(f"解析百炼响应 JSON 失败：{exc}") from exc

    if not isinstance(data, dict):
        raise RuntimeError(f"百炼返回了非预期响应结构：{str(data)[:200]}")

    if data.get("code") and not isinstance(data.get("output"), dict):
        code = str(data.get("code") or "").strip()
        msg = str(data.get("message") or data.get("msg") or "Request failed").strip()
        raise RuntimeError(f"[{code}] {msg}")

    return data, endpoint


def _extract_aliyun_custom_voices(payload: Dict[str, Any]) -> List[AliyunCustomVoiceItem]:
    """从百炼 list_voice 响应中解析自定义音色列表。"""
    output = payload.get("output")
    raw_list: Any = None
    if isinstance(output, dict):
        raw_list = output.get("voice_list")
        if not isinstance(raw_list, list):
            raw_list = output.get("voices")
    if not isinstance(raw_list, list):
        raw_list = payload.get("voice_list")
    if not isinstance(raw_list, list):
        return []

    parsed: List[AliyunCustomVoiceItem] = []
    seen = set()
    for item in raw_list:
        if isinstance(item, str):
            vid = item.strip()
            if vid and vid not in seen:
                seen.add(vid)
                parsed.append(AliyunCustomVoiceItem(voice_id=vid))
            continue
        if not isinstance(item, dict):
            continue
        vid = str(item.get("voice_id") or item.get("voice") or item.get("id") or "").strip()
        if not vid or vid in seen:
            continue
        seen.add(vid)
        parsed.append(
            AliyunCustomVoiceItem(
                voice_id=vid,
                target_model=str(item.get("target_model") or item.get("model") or "").strip(),
                status=str(item.get("status") or "").strip().upper(),
                gmt_create=str(item.get("gmt_create") or "").strip(),
                gmt_modified=str(item.get("gmt_modified") or "").strip(),
            )
        )
    return parsed


def list_aliyun_custom_voices(
    region: str,
    workspace_id: str,
    custom_url: str = "",
    api_key: str = "",
    page_size: int = 100,
    page_index: int = 0,
    timeout_sec: float = 15.0,
) -> Tuple[List[AliyunCustomVoiceItem], str]:
    """拉取阿里云百炼账号下所有自定义（复刻 / 设计）音色列表。"""
    data, endpoint = _post_aliyun_customization(
        region=region,
        workspace_id=workspace_id,
        custom_url=custom_url,
        api_key=api_key,
        input_payload={
            "action": "list_voice",
            "page_size": max(1, int(page_size)),
            "page_index": max(0, int(page_index)),
        },
        timeout_sec=timeout_sec,
    )
    return _extract_aliyun_custom_voices(data), endpoint


def create_aliyun_cloned_voice(
    region: str,
    workspace_id: str,
    custom_url: str = "",
    api_key: str = "",
    target_model: str = "",
    prefix: str = "",
    file_path: str = "",
    language_hints: str = "",
    timeout_sec: float = 60.0,
) -> AliyunCustomVoiceItem:
    """上传本地音频（Base64 Data URI）在百炼创建复刻音色。"""
    clean_model = (target_model or "").strip()
    if not clean_model:
        raise ValueError("目标模型（target_model）不能为空")
    clean_prefix = (prefix or "").strip()
    if not validate_aliyun_voice_prefix(clean_prefix):
        raise ValueError("前缀（prefix）仅允许小写字母与数字，长度 1~10 位")
    data_uri = encode_aliyun_audio_data_uri(file_path)

    input_obj: Dict[str, Any] = {
        "action": "create_voice",
        "target_model": clean_model,
        "prefix": clean_prefix,
        "audio": data_uri,
    }
    clean_lang = (language_hints or "").strip().lower()
    if clean_lang:
        input_obj["language_hints"] = [clean_lang]

    data, _endpoint = _post_aliyun_customization(
        region=region,
        workspace_id=workspace_id,
        custom_url=custom_url,
        api_key=api_key,
        input_payload=input_obj,
        timeout_sec=timeout_sec,
    )
    output = data.get("output") if isinstance(data.get("output"), dict) else {}
    voice_id = str(output.get("voice_id") or output.get("voice") or "").strip()
    if not voice_id:
        raise RuntimeError(f"音色复刻响应缺少 output.voice_id：{str(data)[:240]}")
    status = str(output.get("status") or "DEPLOYING").strip().upper()
    return AliyunCustomVoiceItem(
        voice_id=voice_id,
        target_model=str(output.get("target_model") or clean_model).strip(),
        status=status,
    )


def create_aliyun_designed_voice(
    region: str,
    workspace_id: str,
    custom_url: str = "",
    api_key: str = "",
    target_model: str = "",
    prefix: str = "",
    voice_prompt: str = "",
    preview_text: str = "",
    language_hints: str = "",
    timeout_sec: float = 60.0,
) -> AliyunCustomVoiceItem:
    """通过文字声音描述在百炼创建设计音色（Voice Design）。"""
    clean_model = (target_model or "").strip()
    if not clean_model:
        raise ValueError("目标模型（target_model）不能为空")
    if not aliyun_model_supports_voice_design(clean_model):
        raise ValueError(
            f"模型 {clean_model} 不支持文字捏音色（Voice Design），请切换到 3.1 或 CosyVoice v3/v3.5 模型"
        )
    clean_prefix = (prefix or "").strip()
    if not validate_aliyun_voice_prefix(clean_prefix):
        raise ValueError("前缀（prefix）仅允许小写字母与数字，长度 1~10 位")
    clean_prompt = (voice_prompt or "").strip()
    if not clean_prompt:
        raise ValueError("声音描述（voice_prompt）不能为空")
    if len(clean_prompt) > 500:
        raise ValueError("声音描述（voice_prompt）最多 500 字")
    clean_preview = (preview_text or "").strip()
    if len(clean_preview) < 15 or len(clean_preview) > 200:
        raise ValueError("预览台词（preview_text）长度需在 15~200 字之间")

    input_obj: Dict[str, Any] = {
        "action": "create_voice",
        "target_model": clean_model,
        "prefix": clean_prefix,
        "voice_prompt": clean_prompt,
        "preview_text": clean_preview,
    }
    clean_lang = (language_hints or "").strip().lower()
    if clean_lang:
        input_obj["language_hints"] = [clean_lang]

    data, _endpoint = _post_aliyun_customization(
        region=region,
        workspace_id=workspace_id,
        custom_url=custom_url,
        api_key=api_key,
        input_payload=input_obj,
        timeout_sec=timeout_sec,
    )
    output = data.get("output") if isinstance(data.get("output"), dict) else {}
    voice_id = str(output.get("voice_id") or output.get("voice") or "").strip()
    if not voice_id:
        raise RuntimeError(f"音色设计响应缺少 output.voice_id：{str(data)[:240]}")
    status = str(output.get("status") or "DEPLOYING").strip().upper()
    return AliyunCustomVoiceItem(
        voice_id=voice_id,
        target_model=str(output.get("target_model") or clean_model).strip(),
        status=status,
    )


def delete_aliyun_custom_voice(
    region: str,
    workspace_id: str,
    custom_url: str = "",
    api_key: str = "",
    voice_id: str = "",
    timeout_sec: float = 15.0,
) -> str:
    """删除百炼账号下的自定义音色（action: delete_voice）。"""
    clean_vid = (voice_id or "").strip()
    if not clean_vid:
        raise ValueError("待删除的音色 ID（voice_id）不能为空")
    _data, endpoint = _post_aliyun_customization(
        region=region,
        workspace_id=workspace_id,
        custom_url=custom_url,
        api_key=api_key,
        input_payload={
            "action": "delete_voice",
            "voice_id": clean_vid,
        },
        timeout_sec=timeout_sec,
    )
    return endpoint


