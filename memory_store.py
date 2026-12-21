"""对话记忆持久化模块：独立原子读写 memory.json，保护 config.json 不受高频写入影响。"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Dict, List, Sequence

from brain_client import MemoryEntry
from config import MEMORY_PATH

MEMORY_SCHEMA_VERSION = 1
MAX_STORED_MEMORY = 10_000


class MemoryStore:
    """线程安全的记忆持久化存储：使用临时文件 + os.replace 实现原子写入，按 FIFO 滚动保留最新记录。"""

    def __init__(self, path: Path = MEMORY_PATH, max_entries: int = MAX_STORED_MEMORY) -> None:
        self.path = Path(path)
        self.max_entries = max(1, int(max_entries))
        self._lock = threading.RLock()

    def load(self) -> List[MemoryEntry]:
        """从 memory.json 载入全部有效历史记忆；文件不存在或损坏时安全返回空列表。"""
        with self._lock:
            if not self.path.exists():
                return []
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception:
                return []

            raw_entries: Any = None
            if isinstance(raw, dict):
                raw_entries = raw.get("entries")
            elif isinstance(raw, list):
                raw_entries = raw

            if not isinstance(raw_entries, list):
                return []

            loaded: List[MemoryEntry] = []
            for item in raw_entries:
                if not isinstance(item, dict):
                    continue
                assistant_text = str(item.get("assistant_text", "") or "").strip()
                if not assistant_text:
                    continue
                kind = str(item.get("kind", "watch") or "watch").strip().lower()
                if kind not in ("watch", "chat"):
                    kind = "watch"
                user_text = str(item.get("user_text", "") or "").strip()
                timestamp = str(item.get("timestamp", "") or "").strip()
                loaded.append(
                    MemoryEntry(
                        kind=kind,
                        user_text=user_text,
                        assistant_text=assistant_text,
                        timestamp=timestamp,
                    )
                )
            if len(loaded) > self.max_entries:
                loaded = loaded[-self.max_entries :]
            return loaded

    def save_entries(self, entries: Sequence[MemoryEntry]) -> None:
        """将当前记忆列表原子写入 memory.json（超出 max_entries 时按 FIFO 淘汰最旧记录）。"""
        with self._lock:
            serialized: List[Dict[str, str]] = []
            for item in entries:
                if isinstance(item, MemoryEntry):
                    a_txt = (item.assistant_text or "").strip()
                    if not a_txt:
                        continue
                    kind = "chat" if item.kind == "chat" else "watch"
                    entry_dict: Dict[str, str] = {
                        "kind": kind,
                        "user_text": (item.user_text or "").strip(),
                        "assistant_text": a_txt,
                    }
                    ts = (item.timestamp or "").strip()
                    if ts:
                        entry_dict["timestamp"] = ts
                    serialized.append(entry_dict)
            if len(serialized) > self.max_entries:
                serialized = serialized[-self.max_entries :]
            self._write_locked(serialized)

    def clear(self) -> None:
        """明确清空持久化记忆文件（仅在用户主动点击「清空当前记忆」时调用）。"""
        with self._lock:
            self._write_locked([])

    def _write_locked(self, serialized: List[Dict[str, str]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": MEMORY_SCHEMA_VERSION,
            "entries": serialized,
        }
        tmp_path = self.path.with_suffix(".json.tmp")
        tmp_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp_path, self.path)
