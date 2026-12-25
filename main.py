"""AIpet 主入口：状态机调度、工作线程管理、系统托盘、双引擎 TTS 与双窗口联动。"""

from __future__ import annotations

import os
import sys
import threading
import traceback
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from typing import Deque, Dict, List, Optional, Set


def _ensure_stdio_streams() -> None:
    """无控制台窗口（--windowed）打包运行时，为 None 的 stdout/stderr 提供安全兜底。"""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def _init_local_no_proxy() -> None:
    """在导入任何 HTTP 客户端前确保本地回环地址绕过系统代理。"""
    required = ("localhost", "127.0.0.1", "0.0.0.0", "::1")
    for key in ("NO_PROXY", "no_proxy"):
        items = [x.strip() for x in os.environ.get(key, "").split(",") if x.strip()]
        for host in required:
            if host not in items:
                items.append(host)
        os.environ[key] = ",".join(items)


_ensure_stdio_streams()
_init_local_no_proxy()

from PySide6.QtCore import QObject, QRectF, Qt, QThread, QTimer, Signal  # noqa: E402
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon  # noqa: E402

from audio_player import AudioPlayer  # noqa: E402
from brain_client import BrainClient, MemoryEntry, format_local_timestamp  # noqa: E402
from config import (  # noqa: E402
    APP_NAME,
    APP_VERSION,
    ASSETS_DIR,
    BUNDLE_DIR,
    CRASH_LOG_PATH,
    TTS_ENGINE_WINDOWS,
    ConfigManager,
)
from control_panel import ControlPanel  # noqa: E402
from i18n import LANG_ZH, set_language, t  # noqa: E402
from memory_store import MemoryStore  # noqa: E402
from pet_window import PetWindow  # noqa: E402
from screen_watcher import CaptureResult, ScreenWatcher  # noqa: E402
from tts_client import TTSRouter, cleanup_tts_file, ensure_local_no_proxy  # noqa: E402
from update_checker import UpdateCheckResult, check_for_updates  # noqa: E402
from url_utils import fetch_openai_models, list_aliyun_custom_voices  # noqa: E402
from usage_tracker import TokenUsage, UsageTracker  # noqa: E402
from win_native_menu import install_native_edit_context_menu  # noqa: E402


def _append_crash_log(context: str, exc_type, exc_value, exc_tb) -> None:
    """将未捕获异常写入程序同级目录的 aipet_crash.log，方便无黑框模式下排查问题。"""
    try:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        CRASH_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with CRASH_LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(f"=== [{ts}] {context} ===\n{tb_text}\n")
    except Exception:
        pass


def _install_crash_hooks() -> None:
    def _sys_hook(exc_type, exc_value, exc_tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        _append_crash_log("Unhandled Exception", exc_type, exc_value, exc_tb)

    def _thread_hook(args: threading.ExceptHookArgs) -> None:
        if issubclass(args.exc_type, SystemExit):
            return
        thread_name = args.thread.name if args.thread else "unknown"
        _append_crash_log(
            f"Unhandled Thread Exception ({thread_name})",
            args.exc_type,
            args.exc_value,
            args.exc_traceback,
        )

    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook


def create_app_icon() -> QIcon:
    """加载 assets/app_icon.ico 作为窗口与托盘图标；不存在时用 QPainter 兜底绘制靛蓝图标。"""
    for candidate in (
        ASSETS_DIR / "app_icon.ico",
        BUNDLE_DIR / "assets" / "app_icon.ico",
    ):
        if candidate.is_file():
            ico = QIcon(str(candidate))
            if not ico.isNull():
                return ico

    size = 128
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)

    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    clip = QPainterPath()
    radius = size * 0.225
    clip.addRoundedRect(QRectF(0.0, 0.0, float(size), float(size)), radius, radius)
    p.setClipPath(clip)

    # 与安卓版 ic_launcher_background / ic_launcher_foreground 完全同款矢量
    crop_inset = 14.0
    scale = size / (108.0 - 2.0 * crop_inset)
    p.scale(scale, scale)
    p.translate(-crop_inset, -crop_inset)

    p.fillRect(QRectF(0.0, 0.0, 108.0, 108.0), QColor("#4F46E5"))

    wave = QPainterPath()
    wave.moveTo(0.0, 62.0)
    wave.cubicTo(36.0, 42.0, 72.0, 82.0, 108.0, 52.0)
    wave.lineTo(108.0, 108.0)
    wave.lineTo(0.0, 108.0)
    wave.closeSubpath()
    wave_color = QColor("#3B82F6")
    wave_color.setAlphaF(0.45)
    p.setPen(Qt.PenStyle.NoPen)
    p.fillPath(wave, wave_color)

    white = QColor("#FFFFFF")
    ear_l = QPainterPath()
    ear_l.moveTo(31.0, 42.0)
    ear_l.lineTo(37.0, 25.0)
    ear_l.lineTo(47.0, 36.0)
    ear_l.closeSubpath()
    p.fillPath(ear_l, white)

    ear_r = QPainterPath()
    ear_r.moveTo(77.0, 42.0)
    ear_r.lineTo(71.0, 25.0)
    ear_r.lineTo(61.0, 36.0)
    ear_r.closeSubpath()
    p.fillPath(ear_r, white)

    head = QPainterPath()
    head.moveTo(54.0, 32.0)
    head.cubicTo(72.0, 32.0, 82.0, 42.0, 82.0, 56.0)
    head.cubicTo(82.0, 70.0, 70.0, 80.0, 54.0, 80.0)
    head.cubicTo(38.0, 80.0, 26.0, 70.0, 26.0, 56.0)
    head.cubicTo(26.0, 42.0, 36.0, 32.0, 54.0, 32.0)
    head.closeSubpath()
    p.fillPath(head, white)

    visor = QPainterPath()
    visor.moveTo(54.0, 40.0)
    visor.cubicTo(66.0, 40.0, 73.0, 46.0, 73.0, 56.0)
    visor.cubicTo(73.0, 66.0, 66.0, 72.0, 54.0, 72.0)
    visor.cubicTo(42.0, 72.0, 35.0, 66.0, 35.0, 56.0)
    visor.cubicTo(35.0, 46.0, 42.0, 40.0, 54.0, 40.0)
    visor.closeSubpath()
    p.fillPath(visor, QColor("#EEF2FF"))

    indigo = QColor("#4F46E5")
    p.setBrush(indigo)
    p.drawEllipse(QRectF(41.0, 51.0, 8.0, 8.0))
    p.drawEllipse(QRectF(59.0, 51.0, 8.0, 8.0))

    smile = QPainterPath()
    smile.moveTo(49.0, 62.0)
    smile.quadTo(54.0, 67.0, 59.0, 62.0)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(indigo, 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawPath(smile)

    p.end()
    return QIcon(pm)


# ==================== 工作线程定义 ====================


class RoastPipelineWorker(QThread):
    """核心看屏吐槽流水线：截屏对比 -> VLM 识图 -> OpenAI 兼容 TTS 合成 -> 精准同步播报。"""

    log_emitted = Signal(str, str)
    stage_changed = Signal(str, str)       # (status_text, pet_state)
    speak_started = Signal(str, str)       # (text, action)
    speak_finished = Signal(str, str)      # (spoken_text, request_timestamp)
    usage_recorded = Signal(object)        # (TokenUsage)
    cycle_outcome = Signal(str, str)       # ("success"|"skipped"|"cancelled"|"error", detail)

    def __init__(
        self,
        config_snapshot: dict,
        recent_history: List[MemoryEntry],
        screen_watcher: ScreenWatcher,
        brain_client: BrainClient,
        tts_router: TTSRouter,
        audio_player: AudioPlayer,
        force: bool = False,
    ) -> None:
        super().__init__()
        self.cfg = config_snapshot
        self.recent_history = list(recent_history)
        self.screen_watcher = screen_watcher
        self.brain_client = brain_client
        self.tts_router = tts_router
        self.audio_player = audio_player
        self.force = force
        self._cancel_event = threading.Event()

    def request_cancel(self) -> None:
        self._cancel_event.set()
        self.audio_player.stop()

    def run(self) -> None:
        try:
            brain_cfg = self.cfg.get("brain", {})
            tts_cfg = self.cfg.get("tts", {})
            presets = self.cfg.get("presets", {})
            active_preset = self.cfg.get("active_preset", "")
            system_prompt = presets.get(active_preset, "")

            # 1. 截屏 + 画面变化率检测
            cap = self.screen_watcher.capture_and_check(
                max_width=int(brain_cfg.get("max_width", 1024)),
                jpeg_quality=int(brain_cfg.get("jpeg_quality", 75)),
                diff_threshold=float(brain_cfg.get("diff_threshold", 3.0)),
                force=self.force,
            )

            if self._cancel_event.is_set():
                self.cycle_outcome.emit("cancelled", "")
                return

            if not cap.changed:
                self.log_emitted.emit(
                    "INFO",
                    f"截屏检测完成：画面变化率 {cap.diff_percent:.2f}% < 阈值 "
                    f"{float(brain_cfg.get('diff_threshold', 3.0)):.1f}%，跳过本次请求。",
                )
                self.cycle_outcome.emit("skipped", "")
                return

            mode_tag = "手动触发" if self.force else ("首帧触发" if cap.is_first_frame else "自动触发")
            self.log_emitted.emit(
                "INFO",
                f"截屏完成（{mode_tag}）：变化率 {cap.diff_percent:.2f}%，"
                f"压缩后 {cap.width}x{cap.height}（{cap.jpeg_kb:.1f} KB，耗时 {cap.elapsed_sec:.2f}s）",
            )

            # 2. 大脑识图（VLM）
            self.stage_changed.emit("status.thinking", "think")
            brain_res = self.brain_client.analyze_screen(
                image_base64=cap.image_base64 or "",
                system_prompt=system_prompt,
                recent_history=self.recent_history,
                base_url=str(brain_cfg.get("base_url", "")),
                api_key=str(brain_cfg.get("api_key", "")),
                model=str(brain_cfg.get("model", "")),
                temperature=float(brain_cfg.get("temperature", 0.85)),
                disable_thinking=bool(brain_cfg.get("disable_thinking", True)),
                reasoning_effort=str(brain_cfg.get("reasoning_effort", "low")),
                timeout_sec=float(brain_cfg.get("timeout_sec", 45)),
                append_format_prompt=bool(brain_cfg.get("append_format_prompt", True)),
                format_prompt_text=str(brain_cfg.get("format_prompt_text", "")),
            )

            if self._cancel_event.is_set():
                self.cycle_outcome.emit("cancelled", "")
                return

            self.usage_recorded.emit(brain_res.usage)
            for warn_msg in brain_res.warnings:
                self.log_emitted.emit("WARN", warn_msg)

            fb_note = "（JSON 解析降级为纯文本）" if brain_res.used_fallback else ""
            meta_parts = [f"耗时 {brain_res.elapsed_sec:.2f}s"]
            if brain_res.reasoning_chars > 0:
                meta_parts.append(f"思考 {brain_res.reasoning_chars} 字")
            if brain_res.finish_reason and brain_res.finish_reason != "stop":
                meta_parts.append(f"finish={brain_res.finish_reason}")
            usage_brief = brain_res.usage.format_brief()
            usage_line = f"\n  {usage_brief}" if usage_brief else ""
            self.log_emitted.emit(
                "VLM",
                f"识图完成（{'，'.join(meta_parts)}）{fb_note}\n"
                f"  台词：{brain_res.text}\n"
                f"  情绪：{brain_res.emotion} | 动作：{brain_res.action}{usage_line}\n"
                f"  原始返回：{brain_res.raw_response.strip()}",
            )

            # 3. 嘴巴发声（Windows 系统离线语音 / OpenAI 兼容 TTS）或无声气泡模式
            tts_enabled = bool(tts_cfg.get("enabled", True))
            if tts_enabled:
                self.stage_changed.emit("status.tts_synth", "think")
                tts_res = self.tts_router.synthesize_from_config(
                    tts_text=brain_res.text,
                    emotion=brain_res.emotion,
                    tts_cfg=tts_cfg,
                )

                try:
                    if self._cancel_event.is_set():
                        self.cycle_outcome.emit("cancelled", "")
                        return

                    for warn_msg in tts_res.warnings:
                        self.log_emitted.emit("WARN", warn_msg)

                    loaded = self.audio_player.load_audio(tts_res.wav_path)
                finally:
                    cleanup_tts_file(tts_res.wav_path)
                instruct_info = f" | 参数：{tts_res.instruct_used}" if tts_res.instruct_used else ""
                self.log_emitted.emit(
                    "TTS",
                    f"[{tts_res.engine}] 合成完成（耗时 {tts_res.elapsed_sec:.2f}s，"
                    f"音频时长 {loaded.duration_sec:.2f}s，音色：{tts_res.used_spk}{instruct_info}）",
                )

                self.stage_changed.emit("status.speaking", brain_res.action)
                self.speak_started.emit(brain_res.text, brain_res.action)
                self.audio_player.play_loaded(loaded)
                self.speak_finished.emit(brain_res.text, brain_res.request_timestamp)
                self.cycle_outcome.emit("success", "")
            else:
                self.log_emitted.emit("INFO", "语音合成已关闭，仅以气泡展示吐槽。")
                self.stage_changed.emit("status.speaking", brain_res.action)
                self.speak_started.emit(brain_res.text, brain_res.action)
                self._cancel_event.wait(timeout=3.2)
                self.speak_finished.emit(brain_res.text, brain_res.request_timestamp)
                self.cycle_outcome.emit("success", "")

        except Exception as exc:
            if self._cancel_event.is_set():
                self.cycle_outcome.emit("cancelled", "")
                return
            tb = traceback.format_exc()
            self.log_emitted.emit("ERROR", f"看屏吐槽链路出错：{exc}\n{tb}")
            self.cycle_outcome.emit("error", str(exc))


@dataclass
class PendingChat:
    """排队中的用户主动对话任务（支持预截取提问瞬间的屏幕画面）。"""

    user_text: str
    attach_screenshot: bool
    pre_captured: Optional[CaptureResult] = None


class PreCaptureWorker(QThread):
    """用户排队提问时在后台立刻抓取当前画面，避免切屏后看错图。"""

    captured = Signal(object)

    def __init__(
        self,
        user_text: str,
        max_width: int,
        jpeg_quality: int,
        screen_watcher: ScreenWatcher,
    ) -> None:
        super().__init__()
        self.user_text = user_text
        self.max_width = max_width
        self.jpeg_quality = jpeg_quality
        self.screen_watcher = screen_watcher

    def run(self) -> None:
        cap: Optional[CaptureResult] = None
        try:
            cap = self.screen_watcher.capture_and_check(
                max_width=self.max_width,
                jpeg_quality=self.jpeg_quality,
                diff_threshold=0.0,
                force=True,
            )
        except Exception:
            cap = None
        self.captured.emit(
            PendingChat(
                user_text=self.user_text,
                attach_screenshot=True,
                pre_captured=cap,
            )
        )


class ChatPipelineWorker(QThread):
    """用户主动对话工作线程：跳过变化检测 -> 可选隐身截屏 -> VLM 对话 -> OpenAI 兼容 TTS -> 精准同步播报。"""

    log_emitted = Signal(str, str)
    stage_changed = Signal(str, str)
    speak_started = Signal(str, str)
    speak_finished = Signal(str, str, str)  # (user_text, reply_text, request_timestamp)
    usage_recorded = Signal(object)

    def __init__(
        self,
        pending: PendingChat,
        config_snapshot: dict,
        recent_history: List[MemoryEntry],
        screen_watcher: ScreenWatcher,
        brain_client: BrainClient,
        tts_router: TTSRouter,
        audio_player: AudioPlayer,
    ) -> None:
        super().__init__()
        self.pending = pending
        self.cfg = config_snapshot
        self.recent_history = list(recent_history)
        self.screen_watcher = screen_watcher
        self.brain_client = brain_client
        self.tts_router = tts_router
        self.audio_player = audio_player
        self._cancel_event = threading.Event()

    def request_cancel(self) -> None:
        self._cancel_event.set()
        self.audio_player.stop()

    def run(self) -> None:
        try:
            brain_cfg = self.cfg.get("brain", {})
            tts_cfg = self.cfg.get("tts", {})
            presets = self.cfg.get("presets", {})
            system_prompt = presets.get(self.cfg.get("active_preset", ""), "")

            user_text = self.pending.user_text.strip()
            attach = self.pending.attach_screenshot
            img_b64: Optional[str] = None

            self.log_emitted.emit(
                "CHAT",
                f"用户主动对话（{'附带当前屏幕截图' if attach else '纯文本快速模式'}）：{user_text}",
            )

            if attach:
                cap = self.pending.pre_captured
                if cap is not None and cap.image_base64:
                    img_b64 = cap.image_base64
                    self.log_emitted.emit(
                        "INFO",
                        f"[主动对话] 使用提问瞬间预截取画面：{cap.width}x{cap.height}（{cap.jpeg_kb:.1f} KB）",
                    )
                else:
                    cap = self.screen_watcher.capture_and_check(
                        max_width=int(brain_cfg.get("max_width", 1024)),
                        jpeg_quality=int(brain_cfg.get("jpeg_quality", 75)),
                        diff_threshold=0.0,
                        force=True,
                    )
                    img_b64 = cap.image_base64
                    self.log_emitted.emit(
                        "INFO",
                        f"[主动对话] 已跳过变化检测并隐身截屏：{cap.width}x{cap.height}"
                        f"（{cap.jpeg_kb:.1f} KB，耗时 {cap.elapsed_sec:.2f}s）",
                    )

            if self._cancel_event.is_set():
                return

            self.stage_changed.emit("status.chat_thinking", "think")
            brain_res = self.brain_client.chat_with_user(
                user_text=user_text,
                image_base64=img_b64,
                system_prompt=system_prompt,
                recent_history=self.recent_history,
                base_url=str(brain_cfg.get("base_url", "")),
                api_key=str(brain_cfg.get("api_key", "")),
                model=str(brain_cfg.get("model", "")),
                temperature=float(brain_cfg.get("temperature", 0.85)),
                disable_thinking=bool(brain_cfg.get("disable_thinking", True)),
                reasoning_effort=str(brain_cfg.get("reasoning_effort", "low")),
                timeout_sec=float(brain_cfg.get("timeout_sec", 45)),
                append_format_prompt=bool(brain_cfg.get("append_format_prompt", True)),
                format_prompt_text=str(brain_cfg.get("format_prompt_text", "")),
            )

            if self._cancel_event.is_set():
                return

            self.usage_recorded.emit(brain_res.usage)
            for warn_msg in brain_res.warnings:
                self.log_emitted.emit("WARN", f"[主动对话] {warn_msg}")

            fb_note = "（JSON 解析降级为纯文本）" if brain_res.used_fallback else ""
            meta_parts = [f"耗时 {brain_res.elapsed_sec:.2f}s", f"带图={'是' if attach else '否'}"]
            if brain_res.reasoning_chars > 0:
                meta_parts.append(f"思考 {brain_res.reasoning_chars} 字")
            if brain_res.finish_reason and brain_res.finish_reason != "stop":
                meta_parts.append(f"finish={brain_res.finish_reason}")
            usage_brief = brain_res.usage.format_brief()
            usage_line = f"\n  {usage_brief}" if usage_brief else ""
            self.log_emitted.emit(
                "VLM",
                f"[主动对话] 回复完成（{'，'.join(meta_parts)}）{fb_note}\n"
                f"  回复：{brain_res.text}\n"
                f"  情绪：{brain_res.emotion} | 动作：{brain_res.action}{usage_line}\n"
                f"  原始返回：{brain_res.raw_response.strip()}",
            )

            tts_enabled = bool(tts_cfg.get("enabled", True))
            if tts_enabled:
                self.stage_changed.emit("status.chat_tts_synth", "think")
                tts_res = self.tts_router.synthesize_from_config(
                    tts_text=brain_res.text,
                    emotion=brain_res.emotion,
                    tts_cfg=tts_cfg,
                )

                try:
                    if self._cancel_event.is_set():
                        return

                    for warn_msg in tts_res.warnings:
                        self.log_emitted.emit("WARN", f"[主动对话] {warn_msg}")

                    loaded = self.audio_player.load_audio(tts_res.wav_path)
                finally:
                    cleanup_tts_file(tts_res.wav_path)
                instruct_info = f" | 参数：{tts_res.instruct_used}" if tts_res.instruct_used else ""
                self.log_emitted.emit(
                    "TTS",
                    f"[主动对话/{tts_res.engine}] 合成完成（耗时 {tts_res.elapsed_sec:.2f}s，"
                    f"时长 {loaded.duration_sec:.2f}s，音色：{tts_res.used_spk}{instruct_info}）",
                )

                self.stage_changed.emit("status.chat_replying", brain_res.action)
                self.speak_started.emit(brain_res.text, brain_res.action)
                self.audio_player.play_loaded(loaded)
                self.speak_finished.emit(user_text, brain_res.text, brain_res.request_timestamp)
            else:
                self.log_emitted.emit("INFO", "[主动对话] 语音合成已关闭，仅以气泡展示回复。")
                self.stage_changed.emit("status.chat_replying", brain_res.action)
                self.speak_started.emit(brain_res.text, brain_res.action)
                self._cancel_event.wait(timeout=3.2)
                self.speak_finished.emit(user_text, brain_res.text, brain_res.request_timestamp)

        except Exception as exc:
            tb = traceback.format_exc()
            self.log_emitted.emit("ERROR", f"[主动对话] 处理失败：{exc}\n{tb}")


class TestVisionWorker(QThread):
    """Tab 2「立刻测试识图」独立工作线程。"""

    log_emitted = Signal(str, str)
    result_ready = Signal(str)
    usage_recorded = Signal(object)

    def __init__(
        self,
        config_snapshot: dict,
        recent_history: List[MemoryEntry],
        screen_watcher: ScreenWatcher,
        brain_client: BrainClient,
    ) -> None:
        super().__init__()
        self.cfg = config_snapshot
        self.recent_history = list(recent_history)
        self.screen_watcher = screen_watcher
        self.brain_client = brain_client

    def run(self) -> None:
        try:
            brain_cfg = self.cfg.get("brain", {})
            presets = self.cfg.get("presets", {})
            system_prompt = presets.get(self.cfg.get("active_preset", ""), "")

            cap = self.screen_watcher.capture_and_check(
                max_width=int(brain_cfg.get("max_width", 1024)),
                jpeg_quality=int(brain_cfg.get("jpeg_quality", 75)),
                diff_threshold=0.0,
                force=True,
            )
            self.log_emitted.emit(
                "INFO",
                f"[测试识图] 截屏 {cap.width}x{cap.height}（{cap.jpeg_kb:.1f} KB），正在请求 {brain_cfg.get('model')}…",
            )
            res = self.brain_client.analyze_screen(
                image_base64=cap.image_base64 or "",
                system_prompt=system_prompt,
                recent_history=self.recent_history,
                base_url=str(brain_cfg.get("base_url", "")),
                api_key=str(brain_cfg.get("api_key", "")),
                model=str(brain_cfg.get("model", "")),
                temperature=float(brain_cfg.get("temperature", 0.85)),
                disable_thinking=bool(brain_cfg.get("disable_thinking", True)),
                reasoning_effort=str(brain_cfg.get("reasoning_effort", "low")),
                timeout_sec=float(brain_cfg.get("timeout_sec", 45)),
                append_format_prompt=bool(brain_cfg.get("append_format_prompt", True)),
                format_prompt_text=str(brain_cfg.get("format_prompt_text", "")),
            )
            self.usage_recorded.emit(res.usage)
            for warn_msg in res.warnings:
                self.log_emitted.emit("WARN", f"[测试识图] {warn_msg}")

            extra_info = f"，思考 {res.reasoning_chars} 字" if res.reasoning_chars > 0 else ""
            usage_brief = res.usage.format_brief()
            usage_line = f"\n{usage_brief}" if usage_brief else ""
            summary = (
                f"测试成功！（耗时 {res.elapsed_sec:.2f}s{extra_info}"
                f"{'，触发纯文本降级' if res.used_fallback else ''}）\n"
                f"台词：{res.text}\n"
                f"情绪：{res.emotion}  |  动作：{res.action}{usage_line}\n"
                f"原始输出：{res.raw_response.strip()}"
            )
            self.log_emitted.emit("VLM", f"[测试识图] {summary}")
            self.result_ready.emit(summary)
        except Exception as exc:
            tb = traceback.format_exc()
            err_msg = f"测试识图失败：{exc}"
            self.log_emitted.emit("ERROR", f"[测试识图] {err_msg}\n{tb}")
            self.result_ready.emit(err_msg)


class FetchModelsWorker(QThread):
    """后台拉取 OpenAI 兼容 /models 列表（同时服务大脑 VLM 与嘴巴 OpenAI TTS）。"""

    models_ready = Signal(str, list, str, str)  # (kind, models, models_url, error_msg)

    def __init__(self, kind: str, base_url: str, api_key: str) -> None:
        super().__init__()
        self.kind = kind
        self.base_url = base_url
        self.api_key = api_key

    def run(self) -> None:
        try:
            models, models_url = fetch_openai_models(
                base_url=self.base_url,
                api_key=self.api_key,
                kind=self.kind,
                timeout_sec=15.0,
            )
            self.models_ready.emit(self.kind, models, models_url, "")
        except Exception as exc:
            self.models_ready.emit(self.kind, [], "", str(exc))


class FetchVoicesWorker(QThread):
    """后台探测 OpenAI 兼容 TTS 音色列表（支持硅基流动云端参考音色+预设及标准 OpenAI 兜底）。"""

    # (voices, source_url, cache_key, used_fallback, note_or_error, ok, warning_code, cloud_count, preset_count, voice_labels)
    voices_ready = Signal(list, str, str, bool, str, bool, str, int, int, dict)

    def __init__(self, base_url: str, api_key: str, model: str, tts_router: TTSRouter) -> None:
        super().__init__()
        self.base_url = base_url
        self.api_key = api_key
        self.model = model
        self.tts_router = tts_router

    def run(self) -> None:
        try:
            res = self.tts_router.fetch_openai_voices(
                base_url=self.base_url,
                api_key=self.api_key,
                timeout_sec=12.0,
                model=self.model,
            )
            self.voices_ready.emit(
                list(res.voices),
                res.source_url,
                res.cache_key,
                bool(res.used_fallback),
                res.note,
                True,
                res.warning_code,
                int(res.cloud_count),
                int(res.preset_count),
                dict(res.voice_labels or {}),
            )
        except Exception as exc:
            self.voices_ready.emit([], "", "", False, str(exc), False, "", 0, 0, {})


class FetchAliyunVoicesWorker(QThread):
    """后台拉取阿里云百炼账号下所有自定义（复刻 / 设计）音色列表。"""

    voices_ready = Signal(list, str, str, bool)  # (items, endpoint, error_msg, ok)

    def __init__(
        self,
        region: str,
        workspace_id: str,
        custom_url: str,
        api_key: str,
    ) -> None:
        super().__init__()
        self.region = region
        self.workspace_id = workspace_id
        self.custom_url = custom_url
        self.api_key = api_key

    def run(self) -> None:
        try:
            ensure_local_no_proxy()
            items, endpoint = list_aliyun_custom_voices(
                region=self.region,
                workspace_id=self.workspace_id,
                custom_url=self.custom_url,
                api_key=self.api_key,
                page_size=100,
                page_index=0,
                timeout_sec=15.0,
            )
            self.voices_ready.emit(list(items), endpoint, "", True)
        except Exception as exc:
            self.voices_ready.emit([], "", str(exc), False)


class RefreshWindowsVoicesWorker(QThread):
    """后台扫描本机已安装的 Windows 系统离线语音包（不阻塞主线程 UI）。"""

    voices_ready = Signal(list, str, bool)  # (voices, error_msg, silent)

    def __init__(self, tts_router: TTSRouter, silent: bool = False) -> None:
        super().__init__()
        self.tts_router = tts_router
        self.silent = silent

    def run(self) -> None:
        try:
            voices = self.tts_router.list_windows_voices(timeout_sec=15.0)
            self.voices_ready.emit(list(voices), "", self.silent)
        except Exception as exc:
            self.voices_ready.emit([], str(exc), self.silent)


class TestTTSWorker(QThread):
    """「测试发声」独立工作线程：支持当前所选 TTS 引擎（Windows 离线 / OpenAI 兼容）并联动桌宠气泡与音量。"""

    log_emitted = Signal(str, str)
    stage_changed = Signal(str, str)
    speak_started = Signal(str, str)
    speak_finished = Signal()

    def __init__(
        self,
        text: str,
        emotion: str,
        tts_cfg: dict,
        tts_router: TTSRouter,
        audio_player: AudioPlayer,
    ) -> None:
        super().__init__()
        self.text = text
        self.emotion = emotion
        self.tts_cfg = tts_cfg
        self.tts_router = tts_router
        self.audio_player = audio_player

    def run(self) -> None:
        try:
            engine = str(self.tts_cfg.get("engine", TTS_ENGINE_WINDOWS))
            self.stage_changed.emit("status.test_tts_synth", "think")
            self.log_emitted.emit("TTS", f"[测试发声/{engine}] 正在请求合成：{self.text}")
            res = self.tts_router.synthesize_from_config(
                tts_text=self.text,
                emotion=self.emotion,
                tts_cfg=self.tts_cfg,
            )
            try:
                for warn_msg in res.warnings:
                    self.log_emitted.emit("WARN", f"[测试发声] {warn_msg}")
                loaded = self.audio_player.load_audio(res.wav_path)
            finally:
                cleanup_tts_file(res.wav_path)
            instruct_info = f" | 参数：{res.instruct_used}" if res.instruct_used else ""
            self.log_emitted.emit(
                "TTS",
                f"[测试发声/{res.engine}] 合成成功（耗时 {res.elapsed_sec:.2f}s，"
                f"时长 {loaded.duration_sec:.2f}s，音色：{res.used_spk}{instruct_info}），开始播放。",
            )
            self.stage_changed.emit("status.test_tts_playing", "talk")
            self.speak_started.emit(self.text, "talk")
            self.audio_player.play_loaded(loaded)
            self.speak_finished.emit()
        except Exception as exc:
            tb = traceback.format_exc()
            self.log_emitted.emit("ERROR", f"[测试发声] 失败：{exc}\n{tb}")


class UpdateCheckWorker(QThread):
    """后台双源版本更新检测线程（优先国内免翻墙主源，失败自动回退 GitHub Releases）。"""

    result_ready = Signal(object, bool)  # (UpdateCheckResult, manual)

    def __init__(self, manual: bool = False) -> None:
        super().__init__()
        self.manual = bool(manual)

    def run(self) -> None:
        res = check_for_updates(current_version=APP_VERSION)
        self.result_ready.emit(res, self.manual)


# ==================== 主控制器 ====================


class AppController(QObject):
    """AIpet 全局状态机控制器：协调桌宠浮窗、控制台、系统托盘与非阻塞看屏吐槽循环。"""

    def __init__(self, app: QApplication) -> None:
        super().__init__()
        self.app = app
        self.config_mgr = ConfigManager()
        ui_cfg = self.config_mgr.get_section("ui")
        set_language(ui_cfg.get("language", LANG_ZH))

        self.screen_watcher = ScreenWatcher()
        self.brain_client = BrainClient()
        self.tts_router = TTSRouter()
        self.usage_tracker = UsageTracker()
        self.memory_store = MemoryStore()

        tts_cfg = self.config_mgr.get_section("tts")
        self.audio_player = AudioPlayer(volume_percent=int(tts_cfg.get("volume", 100)))

        # 严格状态锁、独立持久化的无上限双向对话记忆、高优先级用户对话队列、隐藏与临时挂起状态、连续报错熔断
        self._busy = False
        self._auto_watch = True
        self._pet_hidden = False
        self._auto_watch_before_hide: Optional[bool] = None
        self._suspend_reasons: Set[str] = set()
        self._consecutive_auto_errors: int = 0
        self._tripped_circuit_breaker: bool = False
        self._circuit_breaker_limit: int = 3
        self._memory: Deque[MemoryEntry] = deque(self.memory_store.load())
        self._pending_chats: Deque[PendingChat] = deque()
        self._shutting_down = False
        self._last_status_spec: tuple[str, dict, bool, bool] = ("status.idle", {}, False, False)

        # 活跃工作线程引用
        self._roast_worker: Optional[RoastPipelineWorker] = None
        self._chat_worker: Optional[ChatPipelineWorker] = None
        self._precapture_workers: List[PreCaptureWorker] = []
        self._vision_worker: Optional[TestVisionWorker] = None
        self._tts_test_worker: Optional[TestTTSWorker] = None
        self._fetch_models_workers: Dict[str, Optional[FetchModelsWorker]] = {
            "chat": None,
            "tts": None,
        }
        self._fetch_voices_worker: Optional[FetchVoicesWorker] = None
        self._fetch_aliyun_voices_worker: Optional[FetchAliyunVoicesWorker] = None
        self._refresh_win_voices_worker: Optional[RefreshWindowsVoicesWorker] = None
        self._update_worker: Optional[UpdateCheckWorker] = None

        self._watch_timer = QTimer(self)
        self._watch_timer.setSingleShot(True)
        self._watch_timer.timeout.connect(self._on_auto_watch_tick)

        # 初始化双窗口
        pet_cfg = self.config_mgr.get_section("pet")
        self.pet = PetWindow(
            exclude_from_capture=bool(pet_cfg.get("exclude_from_capture", True)),
            active_skin=str(pet_cfg.get("active_skin", "")),
            scale_percent=int(pet_cfg.get("scale_percent", 100)),
        )
        self.pet.place_initial_position(
            int(pet_cfg.get("pos_x", -1)),
            int(pet_cfg.get("pos_y", -1)),
        )

        self.panel = ControlPanel(self.config_mgr)

        self._tray_icon = create_app_icon()
        self.app.setWindowIcon(self._tray_icon)
        self.panel.setWindowIcon(self._tray_icon)
        self.pet.setWindowIcon(self._tray_icon)
        self._init_tray()

        self._connect_signals()

    def _init_tray(self) -> None:
        self.tray = QSystemTrayIcon(self._tray_icon, self)
        self.tray.setToolTip(t("tray.tooltip", app_name=APP_NAME))

        menu = QMenu()
        self._tray_act_toggle_pet = QAction(t("tray.hide_pet"), self)
        self._tray_act_toggle_pet.triggered.connect(self.toggle_pet_visibility)
        menu.addAction(self._tray_act_toggle_pet)

        menu.addSeparator()

        self._tray_act_chat = QAction(t("pet.menu_chat"), self)
        self._tray_act_chat.triggered.connect(self._open_chat_from_tray)
        menu.addAction(self._tray_act_chat)

        menu.addSeparator()

        self._tray_act_roast = QAction(t("pet.menu_roast"), self)
        self._tray_act_roast.triggered.connect(self.trigger_manual_roast)
        menu.addAction(self._tray_act_roast)

        self._tray_act_pause = QAction(t("pet.menu_pause"), self)
        self._tray_act_pause.triggered.connect(self.toggle_auto_watch)
        menu.addAction(self._tray_act_pause)

        self._tray_act_clear_mem = QAction(t("pet.menu_clear_mem"), self)
        self._tray_act_clear_mem.triggered.connect(self.clear_memory)
        menu.addAction(self._tray_act_clear_mem)

        menu.addSeparator()

        self._tray_act_panel = QAction(t("pet.menu_panel"), self)
        self._tray_act_panel.triggered.connect(self.show_control_panel)
        menu.addAction(self._tray_act_panel)

        self._tray_act_summon = QAction(t("tray.summon"), self)
        self._tray_act_summon.triggered.connect(self.summon_pet)
        menu.addAction(self._tray_act_summon)

        self._tray_act_reload = QAction(t("tray.reload"), self)
        self._tray_act_reload.triggered.connect(self.reload_pet_assets)
        menu.addAction(self._tray_act_reload)

        menu.addSeparator()

        self._tray_act_quit = QAction(t("pet.menu_quit", app_name=APP_NAME), self)
        self._tray_act_quit.triggered.connect(self.quit_app)
        menu.addAction(self._tray_act_quit)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _retranslate_tray(self) -> None:
        self.tray.setToolTip(t("tray.tooltip", app_name=APP_NAME))
        self._tray_act_toggle_pet.setText(t("tray.show_pet") if self._pet_hidden else t("tray.hide_pet"))
        self._tray_act_chat.setText(t("pet.menu_chat"))
        self._tray_act_roast.setText(t("pet.menu_roast"))
        self._tray_act_pause.setText(t("pet.menu_resume") if not self._auto_watch else t("pet.menu_pause"))
        self._tray_act_clear_mem.setText(t("pet.menu_clear_mem"))
        self._tray_act_panel.setText(t("pet.menu_panel"))
        self._tray_act_summon.setText(t("tray.summon"))
        self._tray_act_reload.setText(t("tray.reload"))
        self._tray_act_quit.setText(t("pet.menu_quit", app_name=APP_NAME))

    def _set_status_key(self, key: str, paused: bool = False, busy: bool = False, **kwargs) -> None:
        self._last_status_spec = (key, dict(kwargs), bool(paused), bool(busy))
        self.panel.set_runtime_status(t(key, **kwargs), paused=paused, busy=busy)

    def _on_language_changed(self, _lang: str) -> None:
        self.pet.retranslate_ui()
        self._retranslate_tray()
        key, kwargs, paused, busy = self._last_status_spec
        self.panel.set_runtime_status(t(key, **kwargs), paused=paused, busy=busy)

    def _connect_signals(self) -> None:
        # 桌宠信号
        self.pet.chat_message_submitted.connect(self.handle_user_chat)
        self.pet.trigger_now_requested.connect(self.trigger_manual_roast)
        self.pet.toggle_pause_requested.connect(self.toggle_auto_watch)
        self.pet.clear_memory_requested.connect(self.clear_memory)
        self.pet.open_panel_requested.connect(self.show_control_panel)
        self.pet.reload_assets_requested.connect(self.reload_pet_assets)
        self.pet.hide_pet_requested.connect(self.hide_pet)
        self.pet.quit_requested.connect(self.quit_app)
        self.pet.position_changed.connect(self._on_pet_moved)
        self.pet.context_menu_visibility_changed.connect(self._on_context_menu_visibility_changed)
        self.pet.chat_popup_visibility_changed.connect(self._on_chat_popup_visibility_changed)

        # 控制台信号
        self.panel.config_updated.connect(self._on_config_updated)
        self.panel.trigger_now_requested.connect(self.trigger_manual_roast)
        self.panel.toggle_pause_requested.connect(self.toggle_auto_watch)
        self.panel.toggle_pet_visibility_requested.connect(self.toggle_pet_visibility)
        self.panel.summon_pet_requested.connect(self.summon_pet)
        self.panel.test_vision_requested.connect(self.run_test_vision)
        self.panel.clear_memory_requested.connect(self.clear_memory)
        self.panel.fetch_models_requested.connect(self.run_fetch_models)
        self.panel.fetch_oai_voices_requested.connect(self.run_fetch_oai_voices)
        self.panel.fetch_aliyun_voices_requested.connect(self.run_fetch_aliyun_voices)
        self.panel.refresh_win_voices_requested.connect(lambda: self.run_refresh_win_voices(silent=False))
        self.panel.reset_usage_requested.connect(self.reset_usage_stats)
        self.panel.test_tts_requested.connect(self.run_test_tts)
        self.panel.volume_changed.connect(self._on_volume_changed)
        self.panel.skin_changed.connect(self._on_skin_changed)
        self.panel.pet_scale_changed.connect(self._on_pet_scale_changed)
        self.panel.minimized_to_tray.connect(self._on_minimized_to_tray)
        self.panel.language_changed.connect(self._on_language_changed)
        self.panel.check_updates_requested.connect(lambda: self.run_check_updates(manual=True))

    def start(self) -> None:
        self.pet.show()
        self.panel.show()

        self.panel.append_log("INFO", f"{APP_NAME} v{APP_VERSION} 已启动！")
        self.panel.append_log("INFO", f"素材状态：{self.pet.reload_assets()}")
        if self._memory:
            limit = self._get_memory_limit()
            used = min(len(self._memory), limit) if limit > 0 else 0
            self.panel.append_log(
                "INFO",
                f"已从 memory.json 载入历史记忆（共保存 {len(self._memory)} 轮，当前生效 {used}/{limit} 轮）。",
            )
        self._refresh_memory_badge()
        self.panel.update_usage_stats(self.usage_tracker.snapshot())
        self._sync_pet_visibility_ui()

        # 启动后在后台静默扫描一次本机 Windows 离线语音列表
        self.run_refresh_win_voices(silent=True)

        # 冷启动延迟 1.5s 后台静默检查新版本（失败静默不打扰）
        QTimer.singleShot(1500, lambda: self.run_check_updates(manual=False))

        brain_cfg = self.config_mgr.get_section("brain")
        if not str(brain_cfg.get("api_key", "")).strip():
            self.panel.append_log(
                "WARN",
                "检测到尚未填写大脑 VLM 的 API Key，请先在「大脑配置」Tab 中填入 API Key 并保存。",
            )
            self._auto_watch = False
            self._sync_pause_ui()
            self._set_status_key("status.paused_no_key", paused=True, busy=False)
        else:
            self._auto_watch = True
            self._sync_pause_ui()
            self._schedule_next_tick()
            self._set_status_key("status.auto_watching", paused=False, busy=False)

    # ---------------------- 状态与调度 ----------------------

    def _get_interval_ms(self) -> int:
        brain_cfg = self.config_mgr.get_section("brain")
        sec = max(5, min(120, int(brain_cfg.get("interval_sec", 15))))
        return sec * 1000

    def _get_memory_limit(self) -> int:
        brain_cfg = self.config_mgr.get_section("brain")
        return max(0, int(brain_cfg.get("memory_size", 8)))

    def _get_max_consecutive_errors(self) -> int:
        brain_cfg = self.config_mgr.get_section("brain")
        try:
            val = int(brain_cfg.get("max_consecutive_errors", 3))
        except Exception:
            val = 3
        return max(1, val)

    def _set_suspend_reason(self, reason: str, active: bool) -> None:
        """临时挂起/恢复自动看屏定时器（绝不覆写用户的 self._auto_watch 目标状态）。"""
        if active:
            self._suspend_reasons.add(reason)
            self._watch_timer.stop()
        else:
            self._suspend_reasons.discard(reason)
            if not self._suspend_reasons:
                self._schedule_next_tick()

    def _on_context_menu_visibility_changed(self, opened: bool) -> None:
        self._set_suspend_reason("context_menu", bool(opened))

    def _on_chat_popup_visibility_changed(self, opened: bool) -> None:
        self._set_suspend_reason("chat_popup", bool(opened))

    def _get_recent_memory(self) -> List[MemoryEntry]:
        limit = self._get_memory_limit()
        if limit <= 0:
            return []
        return list(self._memory)[-limit:]

    def _persist_memory(self) -> None:
        try:
            self.memory_store.save_entries(self._memory)
        except Exception as exc:
            self.panel.append_log("WARN", f"写入 memory.json 失败：{exc}")

    def _refresh_memory_badge(self) -> None:
        limit = self._get_memory_limit()
        self.panel.update_memory_count(len(self._memory), limit)

    def clear_memory(self) -> None:
        self._memory.clear()
        try:
            self.memory_store.clear()
        except Exception as exc:
            self.panel.append_log("WARN", f"清空 memory.json 失败：{exc}")
        self._refresh_memory_badge()
        self.panel.append_log("INFO", "已清空当前短期交互记忆（内存与 memory.json），接下来将作为新话题开始。")

    def _schedule_next_tick(self) -> None:
        self._watch_timer.stop()
        if (
            self._shutting_down
            or not self._auto_watch
            or self._suspend_reasons
            or self._busy
            or self._pending_chats
            or self._precapture_workers
        ):
            return
        self._watch_timer.start(self._get_interval_ms())

    def _sync_pause_ui(self) -> None:
        paused = not self._auto_watch
        self.pet.set_paused_flag(paused)
        self._tray_act_pause.setText(t("pet.menu_resume") if paused else t("pet.menu_pause"))
        if not self._busy:
            if self._pet_hidden:
                self._set_status_key(
                    "status.hidden_paused" if paused else "status.hidden",
                    paused=paused,
                    busy=False,
                )
            elif paused and self._tripped_circuit_breaker:
                self._set_status_key(
                    "status.circuit_breaker",
                    paused=paused,
                    busy=False,
                    limit=self._circuit_breaker_limit,
                )
            else:
                self._set_status_key(
                    "status.paused" if paused else "status.auto_watching",
                    paused=paused,
                    busy=False,
                )

    def _sync_pet_visibility_ui(self) -> None:
        self._tray_act_toggle_pet.setText(t("tray.show_pet") if self._pet_hidden else t("tray.hide_pet"))
        self.panel.set_pet_hidden_state(self._pet_hidden)

    def _open_chat_from_tray(self) -> None:
        if self._pet_hidden:
            self.show_pet(reset_position=False)
        self.pet.open_chat_popup()

    def hide_pet(self) -> None:
        """隐藏桌宠与气泡、暂停 30fps 动画与自动看屏，拦截在途看屏气泡并弹出托盘提示。"""
        if self._pet_hidden:
            return
        self._pet_hidden = True
        self._auto_watch_before_hide = self._auto_watch
        if self._auto_watch:
            self._auto_watch = False
            self._watch_timer.stop()

        # 拦截在途自动看屏任务，避免隐藏后又凭空响声音或弹气泡
        if self._roast_worker is not None and self._roast_worker.isRunning():
            self._roast_worker.request_cancel()

        self.pet.hide_pet()
        self._sync_pet_visibility_ui()
        self._sync_pause_ui()
        self.panel.append_log("INFO", "已隐藏桌宠并自动暂停看屏循环，可从系统托盘或控制台顶部按钮随时恢复。")
        self.tray.showMessage(
            t("tray.msg_hidden_title", app_name=APP_NAME),
            t("tray.msg_hidden_body"),
            QSystemTrayIcon.MessageIcon.Information,
            2600,
        )

    def show_pet(self, reset_position: bool = False) -> None:
        """召回桌宠并恢复隐藏前的自动看屏状态（保留原坐标，除非指定 reset_position=True）。"""
        was_hidden = self._pet_hidden
        self._pet_hidden = False
        self.pet.show_pet(reset_position=reset_position)

        if was_hidden:
            prev_watch = self._auto_watch_before_hide
            self._auto_watch_before_hide = None
            if prev_watch:
                brain_cfg = self.config_mgr.get_section("brain")
                if str(brain_cfg.get("api_key", "")).strip():
                    self._auto_watch = True
                    self._consecutive_auto_errors = 0
                    self._tripped_circuit_breaker = False
                    self._schedule_next_tick()
            self.panel.append_log(
                "INFO",
                "已恢复显示桌宠" + ("，并恢复自动看屏循环。" if self._auto_watch else "。"),
            )

        self._sync_pet_visibility_ui()
        self._sync_pause_ui()

    def toggle_pet_visibility(self) -> None:
        if self._pet_hidden:
            self.show_pet(reset_position=False)
        else:
            self.hide_pet()

    def _on_auto_watch_tick(self) -> None:
        if not self._auto_watch or self._shutting_down or self._suspend_reasons:
            return
        if self._pending_chats or self._precapture_workers:
            return
        self._start_roast_cycle(force=False)

    def trigger_manual_roast(self) -> None:
        self._start_roast_cycle(force=True)

    def toggle_auto_watch(self) -> None:
        self._auto_watch = not self._auto_watch
        if self._auto_watch:
            self._consecutive_auto_errors = 0
            self._tripped_circuit_breaker = False
            self.panel.append_log("INFO", f"已恢复自动看屏（间隔 {self._get_interval_ms() // 1000} 秒）")
            self._schedule_next_tick()
        else:
            self._tripped_circuit_breaker = False
            self._watch_timer.stop()
            self.panel.append_log("INFO", "已暂停自动看屏")
        self._sync_pause_ui()

    def _on_roast_cycle_outcome(self, outcome: str, detail: str, is_auto: bool) -> None:
        if outcome == "success":
            self._consecutive_auto_errors = 0
            return
        if outcome != "error" or not is_auto or self._shutting_down or not self._auto_watch:
            return

        self._consecutive_auto_errors += 1
        threshold = self._get_max_consecutive_errors()
        if self._consecutive_auto_errors < threshold:
            self.panel.append_log(
                "WARN",
                f"自动看屏连续失败 {self._consecutive_auto_errors}/{threshold} 次（满 {threshold} 次将自动暂停以防风控）。",
            )
            return

        # 触发防风控熔断：自动暂停看屏并同步所有 UI + 醒目提示
        self._auto_watch = False
        self._tripped_circuit_breaker = True
        self._circuit_breaker_limit = threshold
        self._watch_timer.stop()

        short_err = (detail or "").strip().splitlines()[0][:100] if detail else ""
        notice = t("tray.msg_cb_notice", limit=threshold)
        log_msg = f"⚠️ {notice}" + (f"（最近错误：{short_err}）" if short_err else "")
        self.panel.append_log("WARN", log_msg)
        self.panel.show_toast(notice, level="warning", duration_ms=4200)
        self.tray.showMessage(
            t("tray.msg_cb_title", app_name=APP_NAME),
            t("tray.msg_cb_body", notice=notice),
            QSystemTrayIcon.MessageIcon.Warning,
            4000,
        )
        self._sync_pause_ui()
        if self._busy:
            self._set_status_key(
                "status.circuit_breaker",
                paused=True,
                busy=False,
                limit=threshold,
            )

    def _start_roast_cycle(self, force: bool) -> None:
        if self._shutting_down:
            return
        if self._busy:
            self.panel.append_log("WARN", "当前正在思考或播报上一轮语音，跳过本次触发。")
            return

        snap = self.config_mgr.snapshot()
        api_key = str(snap.get("brain", {}).get("api_key", "")).strip()
        if not api_key:
            self.panel.append_log("WARN", "未填写大脑 API Key，无法看屏吐槽。请前往「大脑模型」填写。")
            if force:
                self.pet.show_bubble(t("pet.bubble_no_key"))
                self.pet.schedule_bubble_hide(3500)
                self.panel.show_toast(t("brain.toast_need_key"), level="warning", duration_ms=2600)
            else:
                self._schedule_next_tick()
            return

        self._watch_timer.stop()
        self._busy = True
        self._set_status_key("status.capturing", paused=not self._auto_watch, busy=True)

        recent = self._get_recent_memory()
        worker = RoastPipelineWorker(
            config_snapshot=snap,
            recent_history=recent,
            screen_watcher=self.screen_watcher,
            brain_client=self.brain_client,
            tts_router=self.tts_router,
            audio_player=self.audio_player,
            force=force,
        )
        is_auto = not force
        worker.log_emitted.connect(self.panel.append_log)
        worker.stage_changed.connect(self._on_worker_stage)
        worker.speak_started.connect(self._on_speak_started)
        worker.speak_finished.connect(self._on_roast_speak_finished)
        worker.usage_recorded.connect(self._on_vlm_usage)
        worker.cycle_outcome.connect(
            lambda outcome, detail, auto=is_auto: self._on_roast_cycle_outcome(outcome, detail, auto)
        )
        worker.finished.connect(self._on_roast_worker_finished)

        self._roast_worker = worker
        worker.start()

    # ---------------------- 用户主动对话（高优先级 + 排队不丢弃） ----------------------

    def handle_user_chat(self, user_text: str, attach_screenshot: bool) -> None:
        if self._shutting_down:
            return
        clean_text = (user_text or "").strip()
        if not clean_text:
            return

        snap = self.config_mgr.snapshot()
        api_key = str(snap.get("brain", {}).get("api_key", "")).strip()
        if not api_key:
            self.panel.append_log("WARN", "未填写大脑 API Key，无法回复消息。请前往「大脑配置」填写。")
            self.show_control_panel()
            self.panel.tabs.setCurrentIndex(1)
            return

        self._watch_timer.stop()

        if self._busy or self._precapture_workers:
            queue_pos = len(self._pending_chats) + len(self._precapture_workers) + 1
            self.panel.append_log(
                "CHAT",
                f"当前正在处理/播报上一句语音，已将你的消息加入优先队列（第 {queue_pos} 条），"
                f"播完后立刻回复：「{clean_text}」",
            )
            self._set_status_key(
                "status.chat_queued",
                paused=not self._auto_watch,
                busy=True,
                count=queue_pos,
            )
            if attach_screenshot:
                brain_cfg = snap.get("brain", {})
                pc_worker = PreCaptureWorker(
                    user_text=clean_text,
                    max_width=int(brain_cfg.get("max_width", 1024)),
                    jpeg_quality=int(brain_cfg.get("jpeg_quality", 75)),
                    screen_watcher=self.screen_watcher,
                )
                pc_worker.captured.connect(self._on_precapture_ready)
                pc_worker.finished.connect(lambda w=pc_worker: self._cleanup_precapture(w))
                self._precapture_workers.append(pc_worker)
                pc_worker.start()
            else:
                self._pending_chats.append(PendingChat(user_text=clean_text, attach_screenshot=False))
                self._maybe_dispatch_next_chat()
            return

        self._start_chat_cycle(PendingChat(user_text=clean_text, attach_screenshot=attach_screenshot))

    def _on_precapture_ready(self, pending: PendingChat) -> None:
        if self._shutting_down:
            return
        self._pending_chats.append(pending)
        self._maybe_dispatch_next_chat()

    def _cleanup_precapture(self, worker: PreCaptureWorker) -> None:
        if worker in self._precapture_workers:
            self._precapture_workers.remove(worker)
        if not self._busy:
            if not self._maybe_dispatch_next_chat():
                self._schedule_next_tick()

    def _maybe_dispatch_next_chat(self) -> bool:
        if self._shutting_down or self._busy:
            return False
        if not self._pending_chats:
            return False
        next_chat = self._pending_chats.popleft()
        self._start_chat_cycle(next_chat)
        return True

    def _start_chat_cycle(self, pending: PendingChat) -> None:
        if self._shutting_down or self._busy:
            return
        self._watch_timer.stop()
        self._busy = True
        self._set_status_key("status.chat_processing", paused=not self._auto_watch, busy=True)

        snap = self.config_mgr.snapshot()
        recent = self._get_recent_memory()

        worker = ChatPipelineWorker(
            pending=pending,
            config_snapshot=snap,
            recent_history=recent,
            screen_watcher=self.screen_watcher,
            brain_client=self.brain_client,
            tts_router=self.tts_router,
            audio_player=self.audio_player,
        )
        worker.log_emitted.connect(self.panel.append_log)
        worker.stage_changed.connect(self._on_worker_stage)
        worker.speak_started.connect(self._on_speak_started)
        worker.speak_finished.connect(self._on_chat_speak_finished)
        worker.usage_recorded.connect(self._on_vlm_usage)
        worker.finished.connect(self._on_chat_worker_finished)

        self._chat_worker = worker
        worker.start()

    def _on_worker_stage(self, status_key: str, pet_state: str) -> None:
        if not self._pet_hidden:
            self.pet.set_state(pet_state)
        self._set_status_key(status_key, paused=not self._auto_watch, busy=True)

    def _on_speak_started(self, text: str, action: str) -> None:
        if self._pet_hidden:
            return
        self.pet.set_state(action)
        self.pet.show_bubble(text)

    def _on_vlm_usage(self, usage: object) -> None:
        if isinstance(usage, TokenUsage):
            snap = self.usage_tracker.record(usage)
            self.panel.update_usage_stats(snap)

    def reset_usage_stats(self) -> None:
        snap = self.usage_tracker.reset()
        self.panel.update_usage_stats(snap)
        self.panel.append_log("INFO", "已清零本次会话与今日累计 Token 消耗统计。")

    def _on_roast_speak_finished(self, text: str, timestamp: str = "") -> None:
        if text:
            ts = (timestamp or "").strip() or format_local_timestamp()
            self._memory.append(MemoryEntry(kind="watch", assistant_text=text, timestamp=ts))
            self._persist_memory()
            self._refresh_memory_badge()
        self.pet.set_state("idle")
        self.pet.schedule_bubble_hide(2000)

    def _on_roast_worker_finished(self) -> None:
        self._roast_worker = None
        self._busy = False
        if self._maybe_dispatch_next_chat():
            return
        self.pet.set_state("idle")
        self._sync_pause_ui()
        self._schedule_next_tick()

    def _on_chat_speak_finished(self, user_text: str, reply_text: str, timestamp: str = "") -> None:
        if reply_text:
            ts = (timestamp or "").strip() or format_local_timestamp()
            self._memory.append(
                MemoryEntry(
                    kind="chat",
                    user_text=user_text,
                    assistant_text=reply_text,
                    timestamp=ts,
                )
            )
            self._persist_memory()
            self._refresh_memory_badge()
        self.pet.set_state("idle")
        self.pet.schedule_bubble_hide(2000)

    def _on_chat_worker_finished(self) -> None:
        self._chat_worker = None
        self._busy = False
        if self._maybe_dispatch_next_chat():
            return
        self.pet.set_state("idle")
        self._sync_pause_ui()
        self._schedule_next_tick()

    # ---------------------- 控制台联调与外观控制 ----------------------

    def run_test_vision(self) -> None:
        if self._vision_worker is not None and self._vision_worker.isRunning():
            return
        snap = self.config_mgr.snapshot()
        recent = self._get_recent_memory()

        worker = TestVisionWorker(snap, recent, self.screen_watcher, self.brain_client)
        worker.log_emitted.connect(self.panel.append_log)
        worker.result_ready.connect(self.panel.show_vision_test_result)
        worker.usage_recorded.connect(self._on_vlm_usage)
        worker.finished.connect(self._clear_vision_worker)
        self._vision_worker = worker
        worker.start()

    def _clear_vision_worker(self) -> None:
        self._vision_worker = None

    def run_fetch_models(self, kind: str, base_url: str, api_key: str) -> None:
        key = "tts" if (kind or "").strip().lower() == "tts" else "chat"
        existing = self._fetch_models_workers.get(key)
        if existing is not None and existing.isRunning():
            return
        worker = FetchModelsWorker(key, base_url, api_key)
        worker.models_ready.connect(self.panel.show_fetched_models)
        worker.finished.connect(lambda k=key: self._clear_fetch_models_worker(k))
        self._fetch_models_workers[key] = worker
        worker.start()

    def _clear_fetch_models_worker(self, key: str) -> None:
        self._fetch_models_workers[key] = None

    def run_fetch_oai_voices(self, base_url: str, api_key: str, model: str = "") -> None:
        if self._fetch_voices_worker is not None and self._fetch_voices_worker.isRunning():
            return
        worker = FetchVoicesWorker(base_url, api_key, model, self.tts_router)
        worker.voices_ready.connect(self.panel.show_fetched_oai_voices)
        worker.finished.connect(self._clear_fetch_voices_worker)
        self._fetch_voices_worker = worker
        worker.start()

    def _clear_fetch_voices_worker(self) -> None:
        self._fetch_voices_worker = None

    def run_fetch_aliyun_voices(
        self,
        region: str,
        workspace_id: str,
        custom_url: str,
        api_key: str,
    ) -> None:
        if (
            self._fetch_aliyun_voices_worker is not None
            and self._fetch_aliyun_voices_worker.isRunning()
        ):
            return
        worker = FetchAliyunVoicesWorker(region, workspace_id, custom_url, api_key)
        worker.voices_ready.connect(self.panel.show_fetched_aliyun_voices)
        worker.finished.connect(self._clear_fetch_aliyun_voices_worker)
        self._fetch_aliyun_voices_worker = worker
        worker.start()

    def _clear_fetch_aliyun_voices_worker(self) -> None:
        self._fetch_aliyun_voices_worker = None

    def run_refresh_win_voices(self, silent: bool = False) -> None:
        if self._refresh_win_voices_worker is not None and self._refresh_win_voices_worker.isRunning():
            return
        worker = RefreshWindowsVoicesWorker(self.tts_router, silent=silent)
        worker.voices_ready.connect(self.panel.show_windows_voices)
        worker.finished.connect(self._clear_refresh_win_voices_worker)
        self._refresh_win_voices_worker = worker
        worker.start()

    def _clear_refresh_win_voices_worker(self) -> None:
        self._refresh_win_voices_worker = None

    def run_check_updates(self, manual: bool = False) -> None:
        if self._shutting_down:
            return
        if self._update_worker is not None and self._update_worker.isRunning():
            return
        self.panel.set_update_checking(manual=manual)
        worker = UpdateCheckWorker(manual=manual)
        worker.result_ready.connect(self._on_update_check_ready)
        worker.finished.connect(self._clear_update_worker)
        self._update_worker = worker
        worker.start()

    def _on_update_check_ready(self, result: object, manual: bool) -> None:
        if not isinstance(result, UpdateCheckResult):
            return
        if result.ok:
            src_tag = "主源" if result.source == "primary" else "GitHub"
            if result.has_update:
                self.panel.append_log(
                    "INFO",
                    f"[版本检测/{src_tag}] 发现新版本 v{result.latest_version}（当前 v{result.current_version}）",
                )
            elif manual:
                self.panel.append_log(
                    "INFO",
                    f"[版本检测/{src_tag}] 当前已是最新版本 v{result.current_version}。",
                )
        elif manual:
            self.panel.append_log("WARN", f"[版本检测] 检查更新失败：{result.error}")
        self.panel.show_update_result(result, manual=manual)

    def _clear_update_worker(self) -> None:
        self._update_worker = None

    def run_test_tts(self, text: str, emotion: str) -> None:
        if self._busy:
            self.panel.append_log("WARN", "当前正在播放或处理上一轮语音，请播完后再点「测试发声」。")
            self.panel.finish_tts_test()
            return
        self._watch_timer.stop()
        self._busy = True
        tts_cfg = self.config_mgr.get_section("tts")

        worker = TestTTSWorker(text, emotion, tts_cfg, self.tts_router, self.audio_player)
        worker.log_emitted.connect(self.panel.append_log)
        worker.stage_changed.connect(self._on_worker_stage)
        worker.speak_started.connect(self._on_speak_started)
        worker.speak_finished.connect(self._on_test_tts_speak_finished)
        worker.finished.connect(self._on_test_tts_worker_finished)
        self._tts_test_worker = worker
        worker.start()

    def _on_test_tts_speak_finished(self) -> None:
        self.pet.set_state("idle")
        self.pet.schedule_bubble_hide(2000)

    def _on_test_tts_worker_finished(self) -> None:
        self._tts_test_worker = None
        self._busy = False
        self.panel.finish_tts_test()
        if self._maybe_dispatch_next_chat():
            return
        self.pet.set_state("idle")
        self._sync_pause_ui()
        self._schedule_next_tick()

    def _on_volume_changed(self, percent: int) -> None:
        self.audio_player.set_volume_percent(percent)

    def _on_skin_changed(self, skin_name: str) -> None:
        summary = self.pet.set_active_skin(skin_name)
        self.panel.append_log("INFO", f"切换桌宠立绘：{summary}")

    def _on_pet_scale_changed(self, scale_percent: int) -> None:
        self.pet.set_scale_percent(scale_percent)

    # ---------------------- 窗口与托盘事件 ----------------------

    def _on_config_updated(self) -> None:
        pet_cfg = self.config_mgr.get_section("pet")
        tts_cfg = self.config_mgr.get_section("tts")
        self.pet.set_exclude_from_capture(bool(pet_cfg.get("exclude_from_capture", True)))
        self.audio_player.set_volume_percent(int(tts_cfg.get("volume", 100)))
        self._refresh_memory_badge()
        if self._auto_watch and not self._busy:
            self._schedule_next_tick()

    def _on_pet_moved(self, x: int, y: int) -> None:
        self.config_mgr.update_section("pet", {"pos_x": int(x), "pos_y": int(y)}, save=True)

    def reload_pet_assets(self) -> None:
        summary = self.pet.reload_assets()
        self.panel.refresh_skin_gallery()
        self.panel.append_log("INFO", f"重新加载素材完成：{summary}")

    def summon_pet(self) -> None:
        self.show_pet(reset_position=True)
        self.panel.append_log("INFO", "已重新唤出并复位桌宠到主屏右下角。")

    def show_control_panel(self) -> None:
        self.panel.showNormal()
        self.panel.raise_()
        self.panel.activateWindow()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_control_panel()

    def _on_minimized_to_tray(self) -> None:
        self.tray.showMessage(
            t("tray.msg_minimized_title", app_name=APP_NAME),
            t("tray.msg_minimized_body"),
            QSystemTrayIcon.MessageIcon.Information,
            2500,
        )

    def quit_app(self) -> None:
        if self._shutting_down:
            return
        self._shutting_down = True
        self._watch_timer.stop()
        self._pending_chats.clear()
        self.audio_player.stop()

        if self._roast_worker is not None and self._roast_worker.isRunning():
            self._roast_worker.request_cancel()
            self._roast_worker.wait(1500)
        if self._chat_worker is not None and self._chat_worker.isRunning():
            self._chat_worker.request_cancel()
            self._chat_worker.wait(1500)
        for w in list(self._precapture_workers):
            if w.isRunning():
                w.wait(1000)
        for w in (
            self._vision_worker,
            self._tts_test_worker,
            self._fetch_models_workers.get("chat"),
            self._fetch_models_workers.get("tts"),
            self._fetch_voices_worker,
            self._fetch_aliyun_voices_worker,
            self._refresh_win_voices_worker,
            self._update_worker,
        ):
            if w is not None and w.isRunning():
                w.wait(1000)

        self.pet.hide_chat_popup()
        self.pet.hide_bubble()
        self.pet.hide()
        self.tray.hide()
        self.panel.allow_close_exit()
        self.panel.close()
        self.app.quit()


def main() -> int:
    _install_crash_hooks()
    try:
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
        app = QApplication(sys.argv)
        app.setApplicationName(APP_NAME)
        app.setQuitOnLastWindowClosed(False)
        install_native_edit_context_menu(app)

        controller = AppController(app)
        controller.start()
        return app.exec()
    except Exception:
        exc_type, exc_value, exc_tb = sys.exc_info()
        _append_crash_log("Fatal Startup Error", exc_type, exc_value, exc_tb)
        return 1


if __name__ == "__main__":
    sys.exit(main())
