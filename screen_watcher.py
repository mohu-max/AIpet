"""截屏与画面变化检测模块，以及 Windows 截屏隐身工具函数。"""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import io
import sys
import threading
import time
from dataclasses import dataclass
from typing import Optional

import mss
import numpy as np
from PIL import Image

# Windows 10 2004+ / Windows 11: 窗口在屏幕捕获中完全不可见
WDA_NONE = 0x00000000
WDA_EXCLUDEFROMCAPTURE = 0x00000011

HWND_TOPMOST = -1
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040


def set_window_exclude_from_capture(hwnd: int, exclude: bool = True) -> bool:
    """设置窗口是否在截屏中隐身（仅 Windows 生效）。"""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        affinity = WDA_EXCLUDEFROMCAPTURE if exclude else WDA_NONE
        res = ctypes.windll.user32.SetWindowDisplayAffinity(
            wintypes.HWND(hwnd),
            wintypes.DWORD(affinity),
        )
        return bool(res)
    except Exception:
        return False


def enforce_window_topmost(hwnd: int) -> bool:
    """用 Win32 SetWindowPos 重新置顶窗口（不抢夺当前前台焦点）。"""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        res = ctypes.windll.user32.SetWindowPos(
            wintypes.HWND(hwnd),
            wintypes.HWND(HWND_TOPMOST),
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
        )
        return bool(res)
    except Exception:
        return False


@dataclass
class CaptureResult:
    changed: bool
    diff_percent: float
    image_base64: Optional[str]
    width: int
    height: int
    jpeg_kb: float
    elapsed_sec: float
    is_first_frame: bool = False


class ScreenWatcher:
    """负责主屏幕截取、等比压缩与帧间变化率检测（线程安全）。"""

    _THUMB_SIZE = (160, 90)
    _PIXEL_CHANGE_DELTA = 15.0  # 0~255 灰度变化超过该值视为有效变化像素

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last_thumb: Optional[np.ndarray] = None

    def reset_history(self) -> None:
        with self._lock:
            self._last_thumb = None

    def capture_and_check(
        self,
        max_width: int = 1024,
        jpeg_quality: int = 75,
        diff_threshold: float = 3.0,
        force: bool = False,
    ) -> CaptureResult:
        """
        截取主屏幕并计算与上一张截图的画面变化率（0~100%）。
        - 当 force=False 且变化率低于 diff_threshold 时，不编码 JPEG，直接返回 changed=False。
        - 注意：mss 实例在当前工作线程内按次创建，避免 Windows GDI 跨线程句柄问题。
        """
        t0 = time.perf_counter()
        with mss.mss() as sct:
            # monitors[1] 为主显示器，monitors[0] 为全虚拟桌面
            monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            shot = sct.grab(monitor)
            img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")

        # 生成低分辨率灰度缩略图用于快速变化率检测
        thumb_img = img.convert("L").resize(self._THUMB_SIZE, Image.Resampling.BILINEAR)
        cur_thumb = np.asarray(thumb_img, dtype=np.float32)

        with self._lock:
            is_first = self._last_thumb is None
            if is_first:
                diff_percent = 100.0
            else:
                abs_diff = np.abs(cur_thumb - self._last_thumb)
                # 统计明显变化像素占比（0~100%），比整图平均差更符合桌面局部变化直觉
                diff_percent = float(np.mean(abs_diff > self._PIXEL_CHANGE_DELTA) * 100.0)

            should_proceed = force or is_first or (diff_percent >= diff_threshold)
            if should_proceed:
                self._last_thumb = cur_thumb

        if not should_proceed:
            elapsed = time.perf_counter() - t0
            return CaptureResult(
                changed=False,
                diff_percent=diff_percent,
                image_base64=None,
                width=img.width,
                height=img.height,
                jpeg_kb=0.0,
                elapsed_sec=elapsed,
                is_first_frame=is_first,
            )

        # 等比压缩以节省多模态 Token
        orig_w, orig_h = img.size
        target_max_w = max(256, int(max_width))
        if orig_w > target_max_w:
            ratio = target_max_w / float(orig_w)
            new_size = (target_max_w, max(1, int(round(orig_h * ratio))))
            img = img.resize(new_size, Image.Resampling.LANCZOS)

        buf = io.BytesIO()
        quality = max(30, min(95, int(jpeg_quality)))
        img.save(buf, format="JPEG", quality=quality, optimize=True)
        jpeg_bytes = buf.getvalue()
        b64_str = base64.b64encode(jpeg_bytes).decode("ascii")

        elapsed = time.perf_counter() - t0
        return CaptureResult(
            changed=True,
            diff_percent=diff_percent,
            image_base64=b64_str,
            width=img.width,
            height=img.height,
            jpeg_kb=len(jpeg_bytes) / 1024.0,
            elapsed_sec=elapsed,
            is_first_frame=is_first,
        )
