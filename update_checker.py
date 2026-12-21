"""新版本更新检测模块：优先请求国内免翻墙版本接口，失败自动静默回退 GitHub Releases。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Tuple

import httpx

from config import APP_NAME, APP_VERSION, GITHUB_REPO

PRIMARY_UPDATE_URL = "https://22339999.xyz/aipet/version.json"
FALLBACK_GITHUB_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
DEFAULT_ZH_DOWNLOAD_URL = "https://22339999.xyz/aipet/"
DEFAULT_EN_DOWNLOAD_URL = f"https://github.com/{GITHUB_REPO}/releases/latest"
UPDATE_TIMEOUT_SEC = 8.0


def normalize_version_str(ver: str) -> str:
    """去除前导 v/V 与空白，保留核心版本号字符串。"""
    s = (ver or "").strip()
    if s.startswith(("v", "V")):
        s = s[1:].strip()
    return s


def parse_version_key(ver: str) -> Tuple[Tuple[int, ...], int, str]:
    """
    将版本号转为可比较的语义化元组：
    - 兼容带/不带前导 v（如 v1.2.0 / 1.2.0 / 1.2）；
    - 同主版本号下，正式版 (1) > 预发布版如 -beta.1 (0)。
    """
    cleaned = normalize_version_str(ver)
    if not cleaned:
        return ((0,), 1, "")
    # 拆离构建元数据 (+...) 与预发布标签 (-...)
    core = cleaned.split("+", 1)[0]
    if "-" in core:
        main_part, pre_part = core.split("-", 1)
        is_stable = 0
    else:
        main_part, pre_part = core, ""
        is_stable = 1

    nums = tuple(int(tok) for tok in re.findall(r"\d+", main_part))
    if not nums:
        nums = (0,)
    # 去掉末尾多余的 0 以便 1.2 与 1.2.0 语义相等
    trimmed = list(nums)
    while len(trimmed) > 1 and trimmed[-1] == 0:
        trimmed.pop()
    return (tuple(trimmed), is_stable, pre_part.lower())


def is_newer_version(remote_ver: str, current_ver: str = APP_VERSION) -> bool:
    """语义化对比远端版本是否高于当前版本。"""
    remote_clean = normalize_version_str(remote_ver)
    if not remote_clean:
        return False
    return parse_version_key(remote_clean) > parse_version_key(current_ver)


@dataclass
class UpdateCheckResult:
    ok: bool
    has_update: bool = False
    current_version: str = APP_VERSION
    latest_version: str = ""
    notes: str = ""
    zh_url: str = DEFAULT_ZH_DOWNLOAD_URL
    en_url: str = DEFAULT_EN_DOWNLOAD_URL
    source: str = ""  # "primary" | "github" | ""
    error: str = ""

    def get_download_url(self, language: str = "zh") -> str:
        """按当前界面语言智能分流下载页：中文走博客下载页，英文走 GitHub Releases。"""
        lang = (language or "zh").strip().lower()
        if lang == "en":
            return (self.en_url or "").strip() or DEFAULT_EN_DOWNLOAD_URL
        return (self.zh_url or "").strip() or DEFAULT_ZH_DOWNLOAD_URL


def _parse_primary_payload(payload: object, current_version: str) -> UpdateCheckResult:
    if not isinstance(payload, dict):
        raise ValueError("Invalid primary version payload")
    win = payload.get("windows")
    if not isinstance(win, dict):
        raise ValueError("Missing 'windows' section in primary version payload")
    raw_ver = str(win.get("version") or "").strip()
    latest = normalize_version_str(raw_ver)
    if not latest:
        raise ValueError("Missing 'windows.version' in primary version payload")
    notes = str(win.get("notes") or "").strip()
    url = str(win.get("url") or "").strip() or DEFAULT_ZH_DOWNLOAD_URL
    return UpdateCheckResult(
        ok=True,
        has_update=is_newer_version(latest, current_version),
        current_version=normalize_version_str(current_version),
        latest_version=latest,
        notes=notes,
        zh_url=url,
        en_url=DEFAULT_EN_DOWNLOAD_URL,
        source="primary",
    )


def _parse_github_payload(payload: object, current_version: str) -> UpdateCheckResult:
    if not isinstance(payload, dict):
        raise ValueError("Invalid GitHub release payload")
    raw_tag = str(payload.get("tag_name") or "").strip()
    latest = normalize_version_str(raw_tag)
    if not latest:
        raise ValueError("Missing 'tag_name' in GitHub release payload")
    notes = str(payload.get("body") or "").strip()
    html_url = str(payload.get("html_url") or "").strip() or DEFAULT_EN_DOWNLOAD_URL
    return UpdateCheckResult(
        ok=True,
        has_update=is_newer_version(latest, current_version),
        current_version=normalize_version_str(current_version),
        latest_version=latest,
        notes=notes,
        zh_url=DEFAULT_ZH_DOWNLOAD_URL,
        en_url=html_url,
        source="github",
    )


def check_for_updates(
    current_version: str = APP_VERSION,
    timeout_sec: float = UPDATE_TIMEOUT_SEC,
    primary_url: str = PRIMARY_UPDATE_URL,
    github_api_url: str = FALLBACK_GITHUB_API_URL,
) -> UpdateCheckResult:
    """
    双源更新检测：
    1. 优先请求国内免翻墙主源（默认超时 8s），解析 windows 字段；
    2. 主源超时或任意报错时静默回退 GitHub Releases API。
    """
    ua = f"{APP_NAME}/{normalize_version_str(current_version)}"
    timeout = httpx.Timeout(float(timeout_sec))
    primary_err = ""

    with httpx.Client(trust_env=True, timeout=timeout, follow_redirects=True) as client:
        # 1. 主源
        try:
            resp = client.get(
                primary_url,
                headers={"User-Agent": ua, "Accept": "application/json"},
            )
            resp.raise_for_status()
            return _parse_primary_payload(resp.json(), current_version)
        except Exception as exc:
            primary_err = str(exc)

        # 2. 备源（GitHub Releases）
        try:
            resp = client.get(
                github_api_url,
                headers={
                    "User-Agent": ua,
                    "Accept": "application/vnd.github+json",
                },
            )
            resp.raise_for_status()
            return _parse_github_payload(resp.json(), current_version)
        except Exception as exc:
            fallback_err = str(exc)

    err_msg = fallback_err or primary_err or "Unknown network error"
    return UpdateCheckResult(
        ok=False,
        has_update=False,
        current_version=normalize_version_str(current_version),
        error=err_msg,
    )
