"""Token 消耗统计模块：记录本次会话与今日累计 Token 用量，独立持久化至 usage_stats.json。"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict

from config import BASE_DIR

USAGE_STATS_PATH = BASE_DIR / "usage_stats.json"


def _local_today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _safe_int(val: Any) -> int:
    try:
        if val is None or isinstance(val, bool):
            return 0
        return max(0, int(val))
    except Exception:
        return 0


def _get_attr_or_key(obj: Any, key: str) -> Any:
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(key)
    val = getattr(obj, key, None)
    if val is not None:
        return val
    extra = getattr(obj, "model_extra", None)
    if isinstance(extra, dict):
        return extra.get(key)
    return None


@dataclass
class TokenUsage:
    """单次 VLM 请求的 Token 消耗快照。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cached_tokens: int = 0
    reasoning_tokens: int = 0

    def has_data(self) -> bool:
        return (
            self.prompt_tokens > 0
            or self.completion_tokens > 0
            or self.total_tokens > 0
        )

    def format_brief(self) -> str:
        if not self.has_data():
            return ""
        in_part = f"输入 {self.prompt_tokens:,}"
        if self.cached_tokens > 0:
            in_part += f"（缓存命中 {self.cached_tokens:,}）"
        out_part = f"输出 {self.completion_tokens:,}"
        if self.reasoning_tokens > 0:
            out_part += f"（含思考 {self.reasoning_tokens:,}）"
        return f"Tokens: {in_part} | {out_part} | 总计 {self.total_tokens:,}"


@dataclass
class UsageBucket:
    """累计统计桶（用于本次会话或今日累计）。"""

    requests: int = 0
    prompt_tokens: int = 0
    cached_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    total_tokens: int = 0

    def add(self, usage: TokenUsage) -> None:
        self.requests += 1
        self.prompt_tokens += max(0, int(usage.prompt_tokens))
        self.cached_tokens += max(0, int(usage.cached_tokens))
        self.completion_tokens += max(0, int(usage.completion_tokens))
        self.reasoning_tokens += max(0, int(usage.reasoning_tokens))
        self.total_tokens += max(0, int(usage.total_tokens))

    def to_dict(self) -> Dict[str, int]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Any) -> "UsageBucket":
        if not isinstance(data, dict):
            return cls()
        return cls(
            requests=_safe_int(data.get("requests")),
            prompt_tokens=_safe_int(data.get("prompt_tokens")),
            cached_tokens=_safe_int(data.get("cached_tokens")),
            completion_tokens=_safe_int(data.get("completion_tokens")),
            reasoning_tokens=_safe_int(data.get("reasoning_tokens")),
            total_tokens=_safe_int(data.get("total_tokens")),
        )


def extract_usage_from_response(resp_or_dict: Any) -> TokenUsage:
    """
    从 OpenAI SDK 响应对象或原始 JSON 字典中提取 Token 统计。
    兼容 DeepSeek / OpenAI / Gemini 兼容中转站字段：
    - prompt_tokens / completion_tokens / total_tokens
    - prompt_cache_hit_tokens 或 prompt_tokens_details.cached_tokens
    - completion_tokens_details.reasoning_tokens
    """
    usage_obj = _get_attr_or_key(resp_or_dict, "usage")
    if usage_obj is None:
        return TokenUsage()

    prompt_tokens = _safe_int(_get_attr_or_key(usage_obj, "prompt_tokens"))
    completion_tokens = _safe_int(_get_attr_or_key(usage_obj, "completion_tokens"))
    total_tokens = _safe_int(_get_attr_or_key(usage_obj, "total_tokens"))
    if total_tokens == 0 and (prompt_tokens > 0 or completion_tokens > 0):
        total_tokens = prompt_tokens + completion_tokens

    # 缓存命中：优先 DeepSeek prompt_cache_hit_tokens，回退 OpenAI prompt_tokens_details.cached_tokens
    cached_tokens = _safe_int(_get_attr_or_key(usage_obj, "prompt_cache_hit_tokens"))
    if cached_tokens == 0:
        prompt_details = _get_attr_or_key(usage_obj, "prompt_tokens_details")
        cached_tokens = _safe_int(_get_attr_or_key(prompt_details, "cached_tokens"))

    # 思考消耗：completion_tokens_details.reasoning_tokens（或直接 reasoning_tokens）
    completion_details = _get_attr_or_key(usage_obj, "completion_tokens_details")
    reasoning_tokens = _safe_int(_get_attr_or_key(completion_details, "reasoning_tokens"))
    if reasoning_tokens == 0:
        reasoning_tokens = _safe_int(_get_attr_or_key(usage_obj, "reasoning_tokens"))

    return TokenUsage(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        cached_tokens=cached_tokens,
        reasoning_tokens=reasoning_tokens,
    )


class UsageTracker:
    """线程安全的 Token 消耗统计器：维护内存会话累计 + 独立原子持久化今日累计。"""

    def __init__(self, path: Path = USAGE_STATS_PATH) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._session = UsageBucket()
        self._today_date = _local_today_str()
        self._today = UsageBucket()
        self._load_today()

    def _load_today(self) -> None:
        with self._lock:
            today_str = _local_today_str()
            self._today_date = today_str
            self._today = UsageBucket()
            if not self.path.exists():
                return
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and str(raw.get("date", "")) == today_str:
                    self._today = UsageBucket.from_dict(raw.get("today"))
            except Exception:
                self._today = UsageBucket()

    def _save_today_locked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "date": self._today_date,
            "today": self._today.to_dict(),
        }
        tmp_path = self.path.with_suffix(".json.tmp")
        tmp_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp_path, self.path)

    def _rollover_if_needed_locked(self) -> bool:
        today_str = _local_today_str()
        if today_str != self._today_date:
            self._today_date = today_str
            self._today = UsageBucket()
            try:
                self._save_today_locked()
            except Exception:
                pass
            return True
        return False

    def record(self, usage: TokenUsage) -> Dict[str, Any]:
        with self._lock:
            self._rollover_if_needed_locked()
            self._session.add(usage)
            self._today.add(usage)
            try:
                self._save_today_locked()
            except Exception:
                pass
            return self._snapshot_locked()

    def reset(self) -> Dict[str, Any]:
        with self._lock:
            self._today_date = _local_today_str()
            self._session = UsageBucket()
            self._today = UsageBucket()
            try:
                self._save_today_locked()
            except Exception:
                pass
            return self._snapshot_locked()

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            self._rollover_if_needed_locked()
            return self._snapshot_locked()

    def _snapshot_locked(self) -> Dict[str, Any]:
        return {
            "date": self._today_date,
            "session": self._session.to_dict(),
            "today": self._today.to_dict(),
        }
