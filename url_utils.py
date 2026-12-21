"""OpenAI 兼容接口 URL 智能归一化与模型列表拉取工具（参考 Cherry Studio 逻辑）。

供大脑 VLM（/chat/completions）与嘴巴 OpenAI 兼容 TTS（/audio/speech）共用。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, List, Tuple
from urllib.parse import urlparse, urlunparse

import httpx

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


@dataclass(frozen=True)
class VoiceFetchResult:
    """OpenAI 兼容 TTS 音色列表探测结果。"""

    voices: List[str]
    source_url: str
    cache_key: str
    used_fallback: bool = False
    note: str = ""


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


def fetch_openai_models(
    base_url: str,
    api_key: str = "",
    kind: str = "chat",
    timeout_sec: float = 15.0,
) -> Tuple[List[str], str]:
    """
    请求归一化后的 models_url 拉取可用模型列表。
    返回 (sorted_model_ids, models_url)。
    """
    ep = normalize_openai_url(base_url, kind=kind)
    if not ep.valid or not ep.models_url:
        raise ValueError(f"Base URL 无效：{ep.note or base_url}")

    headers = {"Accept": "application/json"}
    clean_key = (api_key or "").strip()
    if clean_key:
        headers["Authorization"] = f"Bearer {clean_key}"

    trust_env = not is_local_url(ep.models_url)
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


def get_openai_voices_cache_key(base_url: str) -> str:
    """基于归一化后的 API 根路径生成音色列表内存缓存键。"""
    ep = normalize_openai_url(base_url, kind="tts")
    if not ep.valid:
        return ""
    if ep.models_url.lower().endswith("/models"):
        return ep.models_url[: -len("/models")].rstrip("/")
    return ep.sdk_base_url.rstrip("/")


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
            for field_name in ("id", "uri", "voice_id", "voice", "name", "customName"):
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
) -> VoiceFetchResult:
    """
    基于归一化后的 API 根路径，按顺序多路径智能探测 OpenAI 兼容 TTS 音色列表：
      1. {base}/audio/voices
      2. {base}/voices
      3. {base}/audio/voice/list
    若所有候选端点均不支持（404/405/501）或返回空列表，则优雅兜底返回 OpenAI 标准通用音色。
    """
    ep = normalize_openai_url(base_url, kind="tts")
    if not ep.valid:
        raise ValueError(f"Base URL 无效：{ep.note or base_url}")

    api_root = get_openai_voices_cache_key(base_url)
    if not api_root:
        raise ValueError(f"无法解析 TTS API 根路径：{base_url}")

    headers = {"Accept": "application/json"}
    clean_key = (api_key or "").strip()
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
                detail = resp.text.strip()[:200]
                raise RuntimeError(
                    f"获取音色鉴权失败（HTTP {resp.status_code}）[{probe_url}]：{detail or resp.reason_phrase}"
                )

            if resp.status_code in (404, 405, 501):
                saw_unsupported_or_empty = True
                continue

            detail = resp.text.strip()[:200]
            last_http_error = f"HTTP {resp.status_code} [{probe_url}]：{detail or resp.reason_phrase}"

    if saw_unsupported_or_empty:
        return VoiceFetchResult(
            voices=list(OPENAI_STANDARD_VOICES),
            source_url=api_root,
            cache_key=api_root,
            used_fallback=True,
            note="该接口未提供音色列表，已填入 OpenAI 通用音色，也可直接手动输入",
        )

    raise RuntimeError(last_http_error or f"未能从 {api_root} 获取音色列表")

