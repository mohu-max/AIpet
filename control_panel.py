"""后台控制台窗口（AIpet）：Cherry Studio / Fluent 现代侧边栏双主题架构。"""

from __future__ import annotations

import html
import shutil
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Tuple

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QCloseEvent,
    QKeySequence,
    QMovie,
    QPixmap,
    QShortcut,
    QShowEvent,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QCompleter,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from config import (
    APP_NAME,
    ASSETS_DIR,
    ConfigManager,
    DEFAULT_CHANNEL_NAME,
    DEFAULT_FORMAT_PROMPT,
    DEFAULT_PRESET_PROMPT,
    REASONING_EFFORT_OPTIONS,
    SKINS_DIR,
    TTS_ENGINE_OPENAI,
    TTS_ENGINE_OPTIONS,
    TTS_ENGINE_WINDOWS,
)
from pet_window import (
    BUILTIN_SKIN_PREFIX,
    SUPPORTED_SKIN_EXTS,
    ensure_skins_seeded,
    list_builtin_skin_files,
    list_skin_files,
    render_builtin_mascot_pixmap,
)
from ui_theme import (
    THEME_DARK,
    THEME_LIGHT,
    apply_win11_titlebar_theme,
    build_stylesheet,
    get_palette,
    normalize_theme_name,
)
from ui_widgets import (
    CollapsibleCard,
    FlowContainer,
    KpiCard,
    SectionCard,
    SkinCard,
    ToastManager,
    ToggleSwitch,
    install_wheel_guard,
)
from url_utils import (
    format_endpoint_preview,
    get_openai_voices_cache_key,
    normalize_openai_url,
)

_NAV_ITEMS = [
    ("🎭  人设预设", "人设预设", "管理和编辑桌宠的角色提示词（System Prompt），支持多角色一键切换"),
    ("🧠  大脑模型", "大脑模型", "配置多模态视觉大模型接口、API 渠道方案、思考模式与看屏调度参数"),
    ("🗣️  嘴巴语音", "嘴巴语音", "切换 Windows 系统离线语音或 OpenAI 兼容 TTS API，支持音色探测、情绪透传与独立音量"),
    ("🖼️  外观立绘", "外观立绘", "可视化管理桌宠 PNG / GIF / WEBP 立绘素材，实时调节桌宠缩放比例"),
    ("📊  监控日志", "监控日志", "实时追踪本次会话与今日 Token 消耗统计，并按级别筛选运行日志"),
]

WIN_AUTO_VOICE_LABEL = "（自动选择：优先本机中文语音）"

_LOG_COLOR_MAP = {
    "INFO": "#93C5FD",
    "CHAT": "#A5B4FC",
    "VLM": "#86EFAC",
    "TTS": "#FDE68A",
    "WARN": "#FDBA74",
    "ERROR": "#FCA5A5",
    "SUCCESS": "#4ADE80",
}

_FORM_LABEL_WIDTH = 104


class _TabsCompatProxy:
    """兼容旧版 main.py 对 `self.panel.tabs.setCurrentIndex(i)` 的调用。"""

    def __init__(self, panel: "ControlPanel") -> None:
        self._panel = panel

    def setCurrentIndex(self, index: int) -> None:
        self._panel.switch_page(index)

    def currentIndex(self) -> int:
        return self._panel.current_page_index()


def _repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def _make_field_label(text: str, width: int = _FORM_LABEL_WIDTH) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("FieldLabel")
    lbl.setFixedWidth(width)
    lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return lbl


def _set_btn_variant(btn: QPushButton, variant: str) -> QPushButton:
    btn.setProperty("variant", variant)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    return btn


class ControlPanel(QMainWindow):
    """AIpet 现代后台控制台窗口。"""

    # 控制台核心信号契约
    config_updated = Signal()
    trigger_now_requested = Signal()
    toggle_pause_requested = Signal()
    toggle_pet_visibility_requested = Signal()
    summon_pet_requested = Signal()
    test_vision_requested = Signal()
    clear_memory_requested = Signal()
    fetch_models_requested = Signal(str, str, str)  # (kind: "chat"|"tts", base_url, api_key)
    fetch_oai_voices_requested = Signal(str, str)   # (base_url, api_key)
    refresh_win_voices_requested = Signal()
    reset_usage_requested = Signal()
    test_tts_requested = Signal(str, str)           # (text, emotion)
    volume_changed = Signal(int)                    # (0~100)
    skin_changed = Signal(str)                      # (skin filename or "")
    pet_scale_changed = Signal(int)                 # (30~200)
    minimized_to_tray = Signal()

    def __init__(self, config_mgr: ConfigManager) -> None:
        super().__init__()
        self.config_mgr = config_mgr
        self._really_quit = False
        self._notified_tray_once = False
        self._loading_ui = False
        self._syncing_runtime = False

        self._cached_memory_total = 0
        self._pet_hidden = False
        self._runtime_paused = False
        self._runtime_busy = False

        # 人设脏状态跟踪（避免切换预设时误丢未保存改动）
        self._current_preset_name = ""
        self._persona_saved_text = ""
        self._persona_dirty = False

        # 内存级模型/音色缓存与结构化日志缓冲（不写入 config.json，防止配置文件膨胀）
        self._models_cache: Dict[Tuple[str, str], List[str]] = {}
        self._oai_voices_cache: Dict[str, List[str]] = {}
        self._log_entries: Deque[Tuple[str, str, str]] = deque(maxlen=2000)
        self._log_filter_mode: str = "all"  # "all" | "warn_error"

        # 主题与可动态换肤的自定义控件注册表
        ui_cfg = self.config_mgr.get_section("ui")
        self._theme: str = normalize_theme_name(ui_cfg.get("theme", THEME_LIGHT))
        self._toggles: List[ToggleSwitch] = []
        self._skin_cards: List[SkinCard] = []
        self._nav_buttons: List[QPushButton] = []
        self._active_tts_engine: str = TTS_ENGINE_WINDOWS
        self._tts_engine_ids: List[str] = [eng_id for eng_id, _ in TTS_ENGINE_OPTIONS]

        # 防抖自动保存定时器（400ms）
        self._brain_autosave_timer = QTimer(self)
        self._brain_autosave_timer.setSingleShot(True)
        self._brain_autosave_timer.setInterval(400)
        self._brain_autosave_timer.timeout.connect(self._commit_brain_autosave)

        self._tts_autosave_timer = QTimer(self)
        self._tts_autosave_timer.setSingleShot(True)
        self._tts_autosave_timer.setInterval(400)
        self._tts_autosave_timer.timeout.connect(self._commit_tts_autosave)

        self._volume_save_timer = QTimer(self)
        self._volume_save_timer.setSingleShot(True)
        self._volume_save_timer.setInterval(400)
        self._volume_save_timer.timeout.connect(self._commit_volume_autosave)

        self._scale_save_timer = QTimer(self)
        self._scale_save_timer.setSingleShot(True)
        self._scale_save_timer.setInterval(400)
        self._scale_save_timer.timeout.connect(self._commit_scale_autosave)

        self._format_prompt_save_timer = QTimer(self)
        self._format_prompt_save_timer.setSingleShot(True)
        self._format_prompt_save_timer.setInterval(400)
        self._format_prompt_save_timer.timeout.connect(self._commit_format_prompt_autosave)

        # 兼容 main.py 的 self.panel.tabs.setCurrentIndex(...)
        self.tabs = _TabsCompatProxy(self)

        self.setWindowTitle(f"{APP_NAME} 控制台")
        self.resize(1040, 740)
        self.setMinimumSize(860, 600)

        self._build_ui()
        self.toast = ToastManager(self)

        # 全局 Ctrl+S 快捷键：保存当前页
        self._shortcut_save = QShortcut(QKeySequence("Ctrl+S"), self)
        self._shortcut_save.activated.connect(self._on_ctrl_s)

        self._apply_theme(self._theme, persist=False, show_toast=False)
        self.load_from_config()
        self.switch_page(0)

    # ---------------------- 控件构造辅助 ----------------------

    def _register_toggle(self, checked: bool = False) -> ToggleSwitch:
        sw = ToggleSwitch(checked=checked)
        sw.apply_theme(self._theme)
        self._toggles.append(sw)
        return sw

    @staticmethod
    def _make_searchable_model_combo(placeholder: str) -> QComboBox:
        combo = QComboBox()
        combo.setEditable(True)
        combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        combo.setMinimumWidth(220)
        le = combo.lineEdit()
        if le is not None:
            le.setPlaceholderText(placeholder)
            le.setClearButtonEnabled(True)
        completer = QCompleter(combo.model(), combo)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        combo.setCompleter(completer)
        install_wheel_guard(combo)
        return combo

    @staticmethod
    def _make_scroll_page(content: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        return scroll

    @staticmethod
    def _build_page_header(title: str, subtitle: str) -> Tuple[QWidget, QHBoxLayout]:
        header = QWidget()
        row = QHBoxLayout(header)
        row.setContentsMargins(0, 0, 0, 4)
        row.setSpacing(12)

        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(2)

        lbl_t = QLabel(title)
        lbl_t.setObjectName("PageTitle")
        col.addWidget(lbl_t)

        lbl_s = QLabel(subtitle)
        lbl_s.setObjectName("PageSubtitle")
        lbl_s.setWordWrap(True)
        col.addWidget(lbl_s)

        row.addLayout(col, 1)
        return header, row

    # ---------------------- 窗口生命周期 ----------------------

    def allow_close_exit(self) -> None:
        self._flush_pending_autosaves()
        self._really_quit = True

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        apply_win11_titlebar_theme(int(self.winId()), self._theme == THEME_DARK)
        QTimer.singleShot(0, self._sync_skin_flow_height)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._flush_pending_autosaves()
        if self._really_quit:
            event.accept()
            return
        event.ignore()
        self.hide()
        if not self._notified_tray_once:
            self._notified_tray_once = True
            self.minimized_to_tray.emit()

    # ---------------------- 主题热切换 ----------------------

    def _apply_theme(self, theme: str, persist: bool = True, show_toast: bool = False) -> None:
        norm = normalize_theme_name(theme)
        self._theme = norm
        self.setStyleSheet(build_stylesheet(norm))

        for sw in self._toggles:
            sw.apply_theme(norm)
        for card in self._skin_cards:
            card.set_theme(norm)

        self._update_status_dot_style()
        if norm == THEME_DARK:
            self.btn_theme_toggle.setText("☀️  切换浅色主题")
        else:
            self.btn_theme_toggle.setText("🌙  切换深色主题")

        if self.isVisible():
            apply_win11_titlebar_theme(int(self.winId()), norm == THEME_DARK)

        if persist:
            self.config_mgr.update_section("ui", {"theme": norm}, save=True)
        if show_toast:
            self.toast.info("已切换至深色主题" if norm == THEME_DARK else "已切换至浅色主题")

    def _on_toggle_theme(self) -> None:
        next_theme = THEME_LIGHT if self._theme == THEME_DARK else THEME_DARK
        self._apply_theme(next_theme, persist=True, show_toast=True)

    # ---------------------- 主布局（左侧导航栏 + 右侧内容栈） ----------------------

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("CentralRoot")
        self.setCentralWidget(root)

        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        outer.addWidget(self._build_sidebar())

        self.page_stack = QStackedWidget()
        self.page_stack.addWidget(self._build_page_persona())
        self.page_stack.addWidget(self._build_page_brain())
        self.page_stack.addWidget(self._build_page_tts())
        self.page_stack.addWidget(self._build_page_skins())
        self.page_stack.addWidget(self._build_page_logs())
        outer.addWidget(self.page_stack, 1)

    def _build_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(196)

        lay = QVBoxLayout(sidebar)
        lay.setContentsMargins(14, 18, 14, 14)
        lay.setSpacing(12)

        # 1. 顶部品牌与状态绿点
        brand_col = QVBoxLayout()
        brand_col.setContentsMargins(4, 0, 4, 0)
        brand_col.setSpacing(2)

        lbl_brand = QLabel(f"✨ {APP_NAME}")
        lbl_brand.setObjectName("BrandTitle")
        brand_col.addWidget(lbl_brand)

        lbl_sub = QLabel("AI 看屏陪玩桌宠")
        lbl_sub.setObjectName("BrandSub")
        brand_col.addWidget(lbl_sub)
        lay.addLayout(brand_col)

        status_pill = QFrame()
        status_pill.setObjectName("StatusPill")
        sp_row = QHBoxLayout(status_pill)
        sp_row.setContentsMargins(10, 7, 10, 7)
        sp_row.setSpacing(7)

        self.lbl_status_dot = QLabel()
        self.lbl_status_dot.setFixedSize(8, 8)
        sp_row.addWidget(self.lbl_status_dot)

        self.lbl_status_text = QLabel("待机中")
        self.lbl_status_text.setObjectName("StatusText")
        self.lbl_status_text.setWordWrap(True)
        sp_row.addWidget(self.lbl_status_text, 1)
        lay.addWidget(status_pill)

        # 2. 中部 5 个圆角导航按钮
        nav_col = QVBoxLayout()
        nav_col.setContentsMargins(0, 4, 0, 0)
        nav_col.setSpacing(4)

        self._nav_buttons.clear()
        for idx, (label, _, _) in enumerate(_NAV_ITEMS):
            btn = QPushButton(label)
            btn.setProperty("navItem", "true")
            btn.setProperty("active", "false")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, i=idx: self.switch_page(i))
            nav_col.addWidget(btn)
            self._nav_buttons.append(btn)
        lay.addLayout(nav_col)

        lay.addStretch(1)

        # 3. 底部常驻快捷控制区
        quick_box = QFrame()
        quick_box.setObjectName("SidebarQuickBox")
        q_lay = QVBoxLayout(quick_box)
        q_lay.setContentsMargins(11, 11, 11, 11)
        q_lay.setSpacing(9)

        watch_row = QHBoxLayout()
        watch_row.setContentsMargins(2, 0, 0, 0)
        lbl_watch = QLabel("自动看屏")
        lbl_watch.setObjectName("QuickLabel")
        watch_row.addWidget(lbl_watch)
        watch_row.addStretch(1)

        self.switch_auto_watch = self._register_toggle(checked=True)
        self.switch_auto_watch.setToolTip("开启或暂停后台定时自动看屏吐槽")
        self.switch_auto_watch.toggled.connect(self._on_auto_watch_switch_toggled)
        watch_row.addWidget(self.switch_auto_watch)
        q_lay.addLayout(watch_row)

        self.btn_quick_roast = _set_btn_variant(QPushButton("👀 立刻吐槽一次"), "primary")
        self.btn_quick_roast.setToolTip("立刻截屏并触发一次桌宠吐槽（无视变化阈值）")
        self.btn_quick_roast.clicked.connect(self._on_quick_roast_clicked)
        q_lay.addWidget(self.btn_quick_roast)

        self.btn_toggle_pet_visible = _set_btn_variant(QPushButton("🙈 隐藏桌宠"), "secondary")
        self.btn_toggle_pet_visible.setToolTip("隐藏或召回桌面小人（隐藏时自动暂停看屏，召回时恢复原状态）")
        self.btn_toggle_pet_visible.clicked.connect(self.toggle_pet_visibility_requested.emit)
        q_lay.addWidget(self.btn_toggle_pet_visible)

        self.btn_summon_pet = _set_btn_variant(QPushButton("🎯 复位桌宠位置"), "ghost")
        self.btn_summon_pet.setToolTip("重新置顶桌宠并复位到主屏右下角")
        self.btn_summon_pet.clicked.connect(self._on_summon_pet_clicked)
        q_lay.addWidget(self.btn_summon_pet)

        lay.addWidget(quick_box)

        # 4. 最底端浅色/深色主题热切换按钮
        self.btn_theme_toggle = _set_btn_variant(QPushButton("🌙  切换深色主题"), "ghost")
        self.btn_theme_toggle.clicked.connect(self._on_toggle_theme)
        lay.addWidget(self.btn_theme_toggle)

        return sidebar

    def switch_page(self, index: int) -> None:
        if index < 0 or index >= self.page_stack.count():
            return
        self.page_stack.setCurrentIndex(index)
        for i, btn in enumerate(self._nav_buttons):
            btn.setProperty("active", "true" if i == index else "false")
            _repolish(btn)
        if index == 3:
            QTimer.singleShot(0, self._sync_skin_flow_height)

    def current_page_index(self) -> int:
        return self.page_stack.currentIndex()

    # ---------------------- Page 0: 人设预设（左右分栏） ----------------------

    def _build_page_persona(self) -> QWidget:
        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        header, _ = self._build_page_header(_NAV_ITEMS[0][1], _NAV_ITEMS[0][2])
        root.addWidget(header)

        split = QHBoxLayout()
        split.setSpacing(14)

        # 左栏：人设卡片列表
        left_card = SectionCard("已保存预设")
        left_card.setFixedWidth(220)

        btn_new = _set_btn_variant(QPushButton("+ 新建预设"), "primary")
        btn_new.setToolTip("创建一套新的角色人设预设")
        btn_new.clicked.connect(self._on_new_preset)
        left_card.body_layout.addWidget(btn_new)

        self.list_presets = QListWidget()
        self.list_presets.setObjectName("PersonaList")
        self.list_presets.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_presets.itemClicked.connect(self._on_preset_item_clicked)
        left_card.body_layout.addWidget(self.list_presets, 1)

        left_actions = QHBoxLayout()
        left_actions.setSpacing(6)
        self.btn_rename_preset = _set_btn_variant(QPushButton("重命名"), "secondary")
        self.btn_rename_preset.clicked.connect(self._on_rename_preset)
        left_actions.addWidget(self.btn_rename_preset, 1)

        self.btn_del_preset = _set_btn_variant(QPushButton("删除"), "danger")
        self.btn_del_preset.clicked.connect(self._on_delete_preset)
        left_actions.addWidget(self.btn_del_preset, 1)
        left_card.body_layout.addLayout(left_actions)

        split.addWidget(left_card)

        # 右栏：沉浸式 System Prompt 编辑器 + 底部输出格式附加模板卡片
        right_col = QVBoxLayout()
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(12)

        right_card = SectionCard()
        editor_top = QHBoxLayout()
        editor_top.setContentsMargins(0, 0, 0, 0)
        editor_top.setSpacing(8)

        self.lbl_editor_preset_name = QLabel("当前人设")
        self.lbl_editor_preset_name.setObjectName("CardTitle")
        editor_top.addWidget(self.lbl_editor_preset_name)

        self.lbl_persona_state = QLabel("已保存")
        self.lbl_persona_state.setObjectName("SavedBadge")
        editor_top.addWidget(self.lbl_persona_state)

        self.lbl_prompt_chars = QLabel("0 字")
        self.lbl_prompt_chars.setObjectName("HintLabel")
        editor_top.addWidget(self.lbl_prompt_chars)
        editor_top.addStretch(1)

        btn_clone = _set_btn_variant(QPushButton("另存为"), "secondary")
        btn_clone.setToolTip("将当前编辑内容另存为一套新的人设预设")
        btn_clone.clicked.connect(self._on_save_as_preset)
        editor_top.addWidget(btn_clone)

        self.btn_save_preset = _set_btn_variant(QPushButton("💾 保存人设"), "primary")
        self.btn_save_preset.setToolTip("保存当前人设提示词（快捷键 Ctrl+S）")
        self.btn_save_preset.clicked.connect(self._on_save_current_preset)
        editor_top.addWidget(self.btn_save_preset)
        right_card.body_layout.addLayout(editor_top)

        hint = QLabel(
            "System Prompt 决定桌宠的性格与吐槽口吻。下方可按需开启「自动附加输出格式要求」，"
            "无需在每套人设中重复粘贴 JSON 约束。"
        )
        hint.setObjectName("HintLabel")
        hint.setWordWrap(True)
        right_card.body_layout.addWidget(hint)

        self.edit_prompt = QPlainTextEdit()
        self.edit_prompt.setPlaceholderText("在此输入 System Prompt……")
        self.edit_prompt.textChanged.connect(self._on_prompt_text_changed)
        right_card.body_layout.addWidget(self.edit_prompt, 1)

        right_col.addWidget(right_card, 1)

        # 输出格式要求附加开关与可自定义模板（折叠卡片，默认折叠保持编辑区宽敞）
        self.card_format_prompt = CollapsibleCard(
            "自动在人设末尾附加输出格式要求",
            expanded=False,
            parent=page,
        )
        self.switch_append_format = self._register_toggle(checked=True)
        self.switch_append_format.setToolTip(
            "开启：发送前自动将下方格式要求拼接到人设末尾（若人设中已含【输出格式要求】则自动防重复）；\n"
            "关闭：严格按人设原文发送，支持模型直接回复纯文本。"
        )
        self.switch_append_format.toggled.connect(self._on_append_format_toggled)
        self.card_format_prompt.add_header_widget(self.switch_append_format)

        fmt_top = QHBoxLayout()
        fmt_top.setContentsMargins(0, 0, 0, 0)
        fmt_top.setSpacing(8)
        fmt_hint = QLabel(
            "开启时自动以空行追加到 System Prompt 末尾（已有格式要求时防重复）；关闭时按原文直发并兼容纯文本回复。"
        )
        fmt_hint.setObjectName("HintLabel")
        fmt_hint.setWordWrap(True)
        fmt_top.addWidget(fmt_hint, 1)

        self.btn_reset_format_prompt = _set_btn_variant(QPushButton("↺ 恢复默认模板"), "secondary")
        self.btn_reset_format_prompt.clicked.connect(self._on_reset_format_prompt)
        fmt_top.addWidget(self.btn_reset_format_prompt)
        self.card_format_prompt.body_layout.addLayout(fmt_top)

        self.edit_format_prompt = QPlainTextEdit()
        self.edit_format_prompt.setFixedHeight(92)
        self.edit_format_prompt.setPlaceholderText("在此自定义附加到人设末尾的输出格式要求模板……")
        self.edit_format_prompt.textChanged.connect(self._on_format_prompt_text_changed)
        self.card_format_prompt.body_layout.addWidget(self.edit_format_prompt)

        right_col.addWidget(self.card_format_prompt)

        split.addLayout(right_col, 1)
        root.addLayout(split, 1)
        return page

    # ---------------------- Page 1: 大脑模型 ----------------------

    def _build_page_brain(self) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(14)

        header, _ = self._build_page_header(_NAV_ITEMS[1][1], _NAV_ITEMS[1][2])
        layout.addWidget(header)

        # 卡片 1：API 渠道方案管理
        card_ch = SectionCard("API 渠道方案", "在多套服务商 / 中转站配置间一键切换，保留各自独立的 Key 与模型参数")
        ch_row = QHBoxLayout()
        ch_row.setSpacing(8)
        ch_row.addWidget(_make_field_label("当前渠道："))

        self.combo_brain_channel = QComboBox()
        self.combo_brain_channel.setMinimumWidth(180)
        install_wheel_guard(self.combo_brain_channel)
        self.combo_brain_channel.currentTextChanged.connect(self._on_brain_channel_changed)
        ch_row.addWidget(self.combo_brain_channel, 1)

        btn_save_bch = _set_btn_variant(QPushButton("保存当前"), "secondary")
        btn_save_bch.setToolTip("将下方 URL / Key / 模型 / 思考参数同步写入当前渠道")
        btn_save_bch.clicked.connect(self._on_save_current_brain_channel)
        ch_row.addWidget(btn_save_bch)

        btn_new_bch = _set_btn_variant(QPushButton("另存为"), "secondary")
        btn_new_bch.clicked.connect(self._on_save_as_brain_channel)
        ch_row.addWidget(btn_new_bch)

        btn_rename_bch = _set_btn_variant(QPushButton("重命名"), "secondary")
        btn_rename_bch.setToolTip("重命名当前选中的大脑 API 渠道方案")
        btn_rename_bch.clicked.connect(self._on_rename_brain_channel)
        ch_row.addWidget(btn_rename_bch)

        btn_del_bch = _set_btn_variant(QPushButton("删除"), "danger")
        btn_del_bch.clicked.connect(self._on_delete_brain_channel)
        ch_row.addWidget(btn_del_bch)
        card_ch.body_layout.addLayout(ch_row)
        layout.addWidget(card_ch)

        # 卡片 2：接口与模型配置
        card_api = SectionCard("接口与模型配置", "兼容 OpenAI Chat Completions 视觉接口，支持自动补全 /v1 与末尾 # 原样请求")
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(11)
        grid.setColumnStretch(1, 1)

        # Row 0: Base URL + 实时预览
        url_col = QVBoxLayout()
        url_col.setSpacing(4)
        self.edit_base_url = QLineEdit()
        self.edit_base_url.setPlaceholderText("https://api.openai.com（支持自动补全 /v1，末尾加 # 按原样请求）")
        self.edit_base_url.textChanged.connect(self._update_brain_url_preview)
        url_col.addWidget(self.edit_base_url)

        self.lbl_brain_url_preview = QLabel("实际请求：https://api.openai.com/v1/chat/completions")
        self.lbl_brain_url_preview.setObjectName("UrlPreviewLabel")
        self.lbl_brain_url_preview.setWordWrap(True)
        self.lbl_brain_url_preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        url_col.addWidget(self.lbl_brain_url_preview)

        grid.addWidget(_make_field_label("Base URL："), 0, 0, Qt.AlignmentFlag.AlignTop)
        grid.addLayout(url_col, 0, 1)

        # Row 1: API Key + 小眼睛
        key_row = QHBoxLayout()
        key_row.setSpacing(8)
        self.edit_api_key = QLineEdit()
        self.edit_api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit_api_key.setPlaceholderText("sk-...")
        key_row.addWidget(self.edit_api_key, 1)

        self.btn_toggle_key = _set_btn_variant(QPushButton("👁 显示"), "secondary")
        self.btn_toggle_key.setCheckable(True)
        self.btn_toggle_key.setFixedWidth(84)
        self.btn_toggle_key.toggled.connect(self._on_toggle_key_visibility)
        key_row.addWidget(self.btn_toggle_key)

        grid.addWidget(_make_field_label("API Key："), 1, 0)
        grid.addLayout(key_row, 1, 1)

        # Row 2: Model 名称 + 获取模型
        model_row = QHBoxLayout()
        model_row.setSpacing(8)
        self.combo_brain_model = self._make_searchable_model_combo("gpt-4o-mini（支持直接输入或模糊搜索）")
        self.combo_brain_model.activated.connect(lambda _: self._schedule_brain_autosave())
        model_row.addWidget(self.combo_brain_model, 1)

        self.btn_fetch_brain_models = _set_btn_variant(QPushButton("🔄 获取模型"), "secondary")
        self.btn_fetch_brain_models.setToolTip("根据当前 Base URL 与 API Key 拉取可用模型列表")
        self.btn_fetch_brain_models.clicked.connect(self._on_fetch_brain_models_clicked)
        model_row.addWidget(self.btn_fetch_brain_models)

        grid.addWidget(_make_field_label("Model 名称："), 2, 0)
        grid.addLayout(model_row, 2, 1)

        # Row 3: Temperature + 思考模式 ToggleSwitch + 思考强度
        temp_row = QHBoxLayout()
        temp_row.setSpacing(10)
        self.spin_temp = QDoubleSpinBox()
        self.spin_temp.setRange(0.0, 2.0)
        self.spin_temp.setSingleStep(0.05)
        self.spin_temp.setDecimals(2)
        self.spin_temp.setFixedWidth(96)
        install_wheel_guard(self.spin_temp)
        self.spin_temp.valueChanged.connect(lambda _: self._schedule_brain_autosave())
        temp_row.addWidget(self.spin_temp)

        temp_row.addSpacing(8)
        lbl_think = QLabel("思考模式：")
        lbl_think.setObjectName("FieldLabel")
        temp_row.addWidget(lbl_think)

        self.switch_thinking_mode = self._register_toggle(checked=False)
        self.switch_thinking_mode.setToolTip(
            "开启：启用深度思考（max_tokens=8192 防截断，并按右侧强度传入 reasoning_effort）；\n"
            '关闭：请求附带 extra_body={"thinking": {"type": "disabled"}} 以降低响应延迟（适配 DeepSeek）。'
        )
        self.switch_thinking_mode.toggled.connect(self._on_thinking_mode_toggled)
        temp_row.addWidget(self.switch_thinking_mode)

        self.lbl_thinking_state = QLabel("已关闭")
        self.lbl_thinking_state.setObjectName("HintLabel")
        self.lbl_thinking_state.setFixedWidth(44)
        temp_row.addWidget(self.lbl_thinking_state)

        temp_row.addSpacing(6)
        self.lbl_reasoning_effort = QLabel("思考强度：")
        self.lbl_reasoning_effort.setObjectName("FieldLabel")
        temp_row.addWidget(self.lbl_reasoning_effort)

        self.combo_reasoning_effort = QComboBox()
        for val, label in REASONING_EFFORT_OPTIONS:
            self.combo_reasoning_effort.addItem(label, val)
        self.combo_reasoning_effort.setFixedWidth(124)
        install_wheel_guard(self.combo_reasoning_effort)
        self.combo_reasoning_effort.currentIndexChanged.connect(lambda _: self._schedule_brain_autosave())
        temp_row.addWidget(self.combo_reasoning_effort)
        temp_row.addStretch(1)

        grid.addWidget(_make_field_label("Temperature："), 3, 0)
        grid.addLayout(temp_row, 3, 1)

        card_api.body_layout.addLayout(grid)

        # 操作栏
        act_row = QHBoxLayout()
        act_row.setSpacing(10)
        self.btn_save_brain = _set_btn_variant(QPushButton("💾 保存大脑配置"), "primary")
        self.btn_save_brain.setToolTip("立即保存当前接口、模型与渠道设置（快捷键 Ctrl+S）")
        self.btn_save_brain.clicked.connect(self._on_save_brain)
        act_row.addWidget(self.btn_save_brain)

        self.btn_test_vision = _set_btn_variant(QPushButton("🧪 立刻测试识图"), "secondary")
        self.btn_test_vision.setToolTip("截取当前屏幕并测试大脑识图响应")
        self.btn_test_vision.clicked.connect(self._on_test_vision_clicked)
        act_row.addWidget(self.btn_test_vision)
        act_row.addStretch(1)
        card_api.body_layout.addLayout(act_row)

        self.vision_result_box = QPlainTextEdit()
        self.vision_result_box.setReadOnly(True)
        self.vision_result_box.setMaximumHeight(124)
        self.vision_result_box.setPlaceholderText(
            "点击「立刻测试识图」将截取当前屏幕并调用大脑 API，返回台词与 Token 统计会显示在此处……"
        )
        card_api.body_layout.addWidget(self.vision_result_box)
        layout.addWidget(card_api)

        # 卡片 3：折叠式看屏循环与画面变化检测设置
        self.card_watch_adv = CollapsibleCard("看屏循环与画面变化检测设置", expanded=False)
        w_grid = QGridLayout()
        w_grid.setHorizontalSpacing(12)
        w_grid.setVerticalSpacing(11)
        w_grid.setColumnStretch(1, 1)

        # 截屏间隔
        iv_row = QHBoxLayout()
        iv_row.setSpacing(10)
        self.slider_interval = QSlider(Qt.Orientation.Horizontal)
        self.slider_interval.setRange(5, 120)
        install_wheel_guard(self.slider_interval)
        self.spin_interval = QSpinBox()
        self.spin_interval.setRange(5, 120)
        self.spin_interval.setSuffix(" 秒")
        self.spin_interval.setFixedWidth(92)
        install_wheel_guard(self.spin_interval)
        self.slider_interval.valueChanged.connect(self.spin_interval.setValue)
        self.spin_interval.valueChanged.connect(self.slider_interval.setValue)
        self.spin_interval.valueChanged.connect(self._on_watch_param_changed)
        iv_row.addWidget(self.slider_interval, 1)
        iv_row.addWidget(self.spin_interval)
        w_grid.addWidget(_make_field_label("截屏间隔："), 0, 0)
        w_grid.addLayout(iv_row, 0, 1)

        # 画面压缩宽度 & JPEG 质量
        img_row = QHBoxLayout()
        img_row.setSpacing(10)
        self.spin_max_width = QSpinBox()
        self.spin_max_width.setRange(320, 2560)
        self.spin_max_width.setSingleStep(64)
        self.spin_max_width.setSuffix(" px")
        self.spin_max_width.setFixedWidth(112)
        install_wheel_guard(self.spin_max_width)
        self.spin_max_width.valueChanged.connect(lambda _: self._schedule_brain_autosave())
        img_row.addWidget(self.spin_max_width)

        lbl_jq = QLabel("JPEG 质量：")
        lbl_jq.setObjectName("FieldLabel")
        img_row.addWidget(lbl_jq)

        self.spin_jpeg_quality = QSpinBox()
        self.spin_jpeg_quality.setRange(35, 95)
        self.spin_jpeg_quality.setFixedWidth(84)
        install_wheel_guard(self.spin_jpeg_quality)
        self.spin_jpeg_quality.valueChanged.connect(lambda _: self._schedule_brain_autosave())
        img_row.addWidget(self.spin_jpeg_quality)
        img_row.addStretch(1)
        w_grid.addWidget(_make_field_label("画面压缩："), 1, 0)
        w_grid.addLayout(img_row, 1, 1)

        # 变化检测阈值
        diff_row = QHBoxLayout()
        diff_row.setSpacing(10)
        self.spin_diff_threshold = QDoubleSpinBox()
        self.spin_diff_threshold.setRange(0.0, 50.0)
        self.spin_diff_threshold.setSingleStep(0.5)
        self.spin_diff_threshold.setDecimals(1)
        self.spin_diff_threshold.setSuffix(" %")
        self.spin_diff_threshold.setFixedWidth(100)
        install_wheel_guard(self.spin_diff_threshold)
        self.spin_diff_threshold.valueChanged.connect(self._on_watch_param_changed)
        diff_row.addWidget(self.spin_diff_threshold)

        diff_hint = QLabel("画面明显变化比例低于该阈值时跳过请求，省钱防复读")
        diff_hint.setObjectName("HintLabel")
        diff_row.addWidget(diff_hint)
        diff_row.addStretch(1)
        w_grid.addWidget(_make_field_label("变化阈值："), 2, 0)
        w_grid.addLayout(diff_row, 2, 1)

        # 短期记忆条数 + 清空记忆 + 请求超时
        mem_row = QHBoxLayout()
        mem_row.setSpacing(8)
        self.spin_memory_size = QSpinBox()
        self.spin_memory_size.setRange(0, 999999)
        self.spin_memory_size.setSuffix(" 轮")
        self.spin_memory_size.setMinimumWidth(104)
        self.spin_memory_size.setToolTip("传给大脑模型的最近交互轮数（0 表示关闭记忆，无上限）")
        install_wheel_guard(self.spin_memory_size)
        self.spin_memory_size.valueChanged.connect(self._on_memory_spin_changed)
        mem_row.addWidget(self.spin_memory_size)

        self.btn_clear_memory = _set_btn_variant(QPushButton("🧹 清空记忆"), "secondary")
        self.btn_clear_memory.clicked.connect(self._on_clear_memory_clicked)
        mem_row.addWidget(self.btn_clear_memory)

        self.lbl_memory_count = QLabel("已缓存 0 / 8 轮")
        self.lbl_memory_count.setObjectName("HintLabel")
        mem_row.addWidget(self.lbl_memory_count)

        mem_row.addSpacing(10)
        lbl_to = QLabel("超时：")
        lbl_to.setObjectName("FieldLabel")
        mem_row.addWidget(lbl_to)

        self.spin_brain_timeout = QSpinBox()
        self.spin_brain_timeout.setRange(10, 180)
        self.spin_brain_timeout.setSuffix(" 秒")
        self.spin_brain_timeout.setFixedWidth(92)
        install_wheel_guard(self.spin_brain_timeout)
        self.spin_brain_timeout.valueChanged.connect(lambda _: self._schedule_brain_autosave())
        mem_row.addWidget(self.spin_brain_timeout)
        mem_row.addStretch(1)
        w_grid.addWidget(_make_field_label("短期记忆："), 3, 0)
        w_grid.addLayout(mem_row, 3, 1)

        # 防自拍入镜
        cap_row = QHBoxLayout()
        cap_row.setSpacing(10)
        self.switch_exclude_capture = self._register_toggle(checked=True)
        self.switch_exclude_capture.toggled.connect(lambda _: self._schedule_brain_autosave())
        cap_row.addWidget(self.switch_exclude_capture)

        cap_hint = QLabel("截屏时自动隐身桌宠与气泡（Windows 防自拍入镜）")
        cap_hint.setObjectName("HintLabel")
        cap_row.addWidget(cap_hint)
        cap_row.addStretch(1)
        w_grid.addWidget(_make_field_label("防自拍入镜："), 4, 0)
        w_grid.addLayout(cap_row, 4, 1)

        self.card_watch_adv.body_layout.addLayout(w_grid)
        layout.addWidget(self.card_watch_adv)
        layout.addStretch(1)

        return self._make_scroll_page(container)

    # ---------------------- Page 2: 嘴巴语音（双引擎：Windows 离线 / OpenAI 兼容 API） ----------------------

    def _build_page_tts(self) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(14)

        header, _ = self._build_page_header(_NAV_ITEMS[2][1], _NAV_ITEMS[2][2])
        layout.addWidget(header)

        # 卡片 1：全局语音与引擎切换
        card_common = SectionCard(
            "全局语音与引擎",
            "默认使用 Windows 系统离线语音开箱即用，随时可切换至 OpenAI 兼容 TTS API 获得高拟真音色",
        )

        sw_wrap = QWidget()
        sw_lay = QHBoxLayout(sw_wrap)
        sw_lay.setContentsMargins(0, 0, 0, 0)
        sw_lay.setSpacing(8)
        lbl_tts_en = QLabel("启用语音合成")
        lbl_tts_en.setObjectName("FieldLabel")
        sw_lay.addWidget(lbl_tts_en)
        self.switch_tts_enabled = self._register_toggle(checked=True)
        self.switch_tts_enabled.setToolTip("关闭后仅弹气泡展示台词，不触发语音合成")
        self.switch_tts_enabled.toggled.connect(self._on_tts_enabled_toggled)
        sw_lay.addWidget(self.switch_tts_enabled)
        card_common.add_header_widget(sw_wrap)

        c_grid = QGridLayout()
        c_grid.setHorizontalSpacing(12)
        c_grid.setVerticalSpacing(11)
        c_grid.setColumnStretch(1, 1)

        # 引擎下拉切换框
        self.combo_tts_engine = QComboBox()
        for eng_id, eng_label in TTS_ENGINE_OPTIONS:
            self.combo_tts_engine.addItem(eng_label, eng_id)
        install_wheel_guard(self.combo_tts_engine)
        self.combo_tts_engine.currentIndexChanged.connect(self._on_tts_engine_combo_changed)
        c_grid.addWidget(_make_field_label("TTS 引擎："), 0, 0)
        c_grid.addWidget(self.combo_tts_engine, 0, 1)

        # 独立音量滑块
        vol_row = QHBoxLayout()
        vol_row.setSpacing(10)
        self.slider_volume = QSlider(Qt.Orientation.Horizontal)
        self.slider_volume.setRange(0, 100)
        self.slider_volume.setValue(100)
        install_wheel_guard(self.slider_volume)
        self.slider_volume.valueChanged.connect(self._on_volume_slider_changed)
        vol_row.addWidget(self.slider_volume, 1)

        self.lbl_volume_pct = QLabel("100%")
        self.lbl_volume_pct.setObjectName("AccentValueLabel")
        self.lbl_volume_pct.setFixedWidth(48)
        self.lbl_volume_pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        vol_row.addWidget(self.lbl_volume_pct)

        c_grid.addWidget(_make_field_label("语音音量："), 1, 0)
        c_grid.addLayout(vol_row, 1, 1)

        # 快捷试听条
        test_row = QHBoxLayout()
        test_row.setSpacing(8)
        self.edit_test_tts_text = QLineEdit("你好呀！语音测试正常，我准备好陪你看屏幕啦！")
        self.edit_test_tts_text.setPlaceholderText("输入要试听的测试台词……")
        test_row.addWidget(self.edit_test_tts_text, 3)

        self.edit_test_tts_emo = QLineEdit("俏皮调侃")
        self.edit_test_tts_emo.setPlaceholderText("情绪词")
        self.edit_test_tts_emo.setFixedWidth(104)
        test_row.addWidget(self.edit_test_tts_emo)

        self.btn_test_tts = _set_btn_variant(QPushButton("🔊 测试发声"), "primary")
        self.btn_test_tts.clicked.connect(self._on_test_tts_clicked)
        test_row.addWidget(self.btn_test_tts)

        self.btn_save_tts = _set_btn_variant(QPushButton("💾 保存配置"), "secondary")
        self.btn_save_tts.setToolTip("立即保存当前 TTS 配置（快捷键 Ctrl+S）")
        self.btn_save_tts.clicked.connect(self._on_save_tts)
        test_row.addWidget(self.btn_save_tts)

        c_grid.addWidget(_make_field_label("快速试听："), 2, 0)
        c_grid.addLayout(test_row, 2, 1)

        card_common.body_layout.addLayout(c_grid)
        layout.addWidget(card_common)

        # 引擎专属配置栈（仅当前页决定高度，避免空白）
        self.tts_stack = QStackedWidget()
        self.tts_stack.addWidget(self._build_tts_page_windows())
        self.tts_stack.addWidget(self._build_tts_page_openai())
        layout.addWidget(self.tts_stack)

        layout.addStretch(1)
        return self._make_scroll_page(container)

    def _build_tts_page_windows(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        card = SectionCard(
            "Windows 系统语音 (离线兜底)",
            "调用本机已安装的 Windows 系统语音包离线合成，免 API Key、零费用、不占显存",
        )
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(11)
        grid.setColumnStretch(1, 1)

        # 系统音色选择 + 刷新按钮
        voice_row = QHBoxLayout()
        voice_row.setSpacing(8)
        self.combo_win_voice = QComboBox()
        self.combo_win_voice.setMinimumWidth(220)
        self.combo_win_voice.addItem(WIN_AUTO_VOICE_LABEL, "")
        install_wheel_guard(self.combo_win_voice)
        self.combo_win_voice.currentIndexChanged.connect(lambda _: self._schedule_tts_autosave())
        voice_row.addWidget(self.combo_win_voice, 1)

        self.btn_refresh_win_voices = _set_btn_variant(QPushButton("🔄 刷新系统音色"), "secondary")
        self.btn_refresh_win_voices.setToolTip("扫描本机 Windows 已安装的离线中文/英文语音包")
        self.btn_refresh_win_voices.clicked.connect(self._on_refresh_win_voices_clicked)
        voice_row.addWidget(self.btn_refresh_win_voices)

        grid.addWidget(_make_field_label("系统音色："), 0, 0)
        grid.addLayout(voice_row, 0, 1)

        # 语速滑块 (-5 ~ +5)
        rate_row = QHBoxLayout()
        rate_row.setSpacing(10)
        self.slider_win_rate = QSlider(Qt.Orientation.Horizontal)
        self.slider_win_rate.setRange(-5, 5)
        self.slider_win_rate.setValue(0)
        self.slider_win_rate.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.slider_win_rate.setTickInterval(1)
        install_wheel_guard(self.slider_win_rate)
        self.slider_win_rate.valueChanged.connect(self._on_win_rate_slider_changed)
        rate_row.addWidget(self.slider_win_rate, 1)

        self.lbl_win_rate = QLabel("0（标准）")
        self.lbl_win_rate.setObjectName("AccentValueLabel")
        self.lbl_win_rate.setFixedWidth(74)
        self.lbl_win_rate.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        rate_row.addWidget(self.lbl_win_rate)

        btn_reset_rate = _set_btn_variant(QPushButton("重置 0"), "ghost")
        btn_reset_rate.clicked.connect(lambda: self.slider_win_rate.setValue(0))
        rate_row.addWidget(btn_reset_rate)

        grid.addWidget(_make_field_label("朗读语速："), 1, 0)
        grid.addLayout(rate_row, 1, 1)

        tip = QLabel(
            "💡 离线语音会渲染为临时 WAV 后由统一播放器发声，完美支持独立音量与气泡精准同步；"
            "如需更自然或二次元克隆音色，可在上方下拉框切换至「OpenAI 兼容 TTS API」。"
        )
        tip.setObjectName("OkHintLabel")
        tip.setWordWrap(True)
        grid.addWidget(tip, 2, 1)

        card.body_layout.addLayout(grid)
        lay.addWidget(card)
        return page

    def _build_tts_page_openai(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        # 卡片 2：OpenAI TTS 渠道方案
        card_ch = SectionCard(
            "OpenAI TTS 渠道方案",
            "兼容 OpenAI / 硅基流动 / Kokoro-FastAPI / FishSpeech / 本地 CosyVoice OpenAI API 等服务",
        )
        ch_row = QHBoxLayout()
        ch_row.setSpacing(8)
        ch_row.addWidget(_make_field_label("当前渠道："))

        self.combo_oai_tts_channel = QComboBox()
        self.combo_oai_tts_channel.setMinimumWidth(175)
        install_wheel_guard(self.combo_oai_tts_channel)
        self.combo_oai_tts_channel.currentTextChanged.connect(self._on_oai_tts_channel_changed)
        ch_row.addWidget(self.combo_oai_tts_channel, 1)

        btn_save_tch = _set_btn_variant(QPushButton("保存当前"), "secondary")
        btn_save_tch.clicked.connect(self._on_save_current_oai_tts_channel)
        ch_row.addWidget(btn_save_tch)

        btn_new_tch = _set_btn_variant(QPushButton("另存为"), "secondary")
        btn_new_tch.clicked.connect(self._on_save_as_oai_tts_channel)
        ch_row.addWidget(btn_new_tch)

        btn_rename_tch = _set_btn_variant(QPushButton("重命名"), "secondary")
        btn_rename_tch.setToolTip("重命名当前选中的 OpenAI TTS 渠道方案")
        btn_rename_tch.clicked.connect(self._on_rename_oai_tts_channel)
        ch_row.addWidget(btn_rename_tch)

        btn_del_tch = _set_btn_variant(QPushButton("删除"), "danger")
        btn_del_tch.clicked.connect(self._on_delete_oai_tts_channel)
        ch_row.addWidget(btn_del_tch)
        card_ch.body_layout.addLayout(ch_row)
        lay.addWidget(card_ch)

        # 卡片 3：OpenAI 兼容 TTS 接口配置
        card_api = SectionCard("OpenAI 兼容 TTS 接口配置")
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(11)
        grid.setColumnStretch(1, 1)

        url_col = QVBoxLayout()
        url_col.setSpacing(4)
        self.edit_oai_tts_url = QLineEdit()
        self.edit_oai_tts_url.setPlaceholderText(
            "https://api.openai.com/v1（支持自动补全 /v1，末尾加 # 按原样请求）"
        )
        self.edit_oai_tts_url.textChanged.connect(self._update_oai_tts_url_preview)
        url_col.addWidget(self.edit_oai_tts_url)

        self.lbl_oai_tts_url_preview = QLabel("实际请求：https://api.openai.com/v1/audio/speech")
        self.lbl_oai_tts_url_preview.setObjectName("UrlPreviewLabel")
        self.lbl_oai_tts_url_preview.setWordWrap(True)
        self.lbl_oai_tts_url_preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        url_col.addWidget(self.lbl_oai_tts_url_preview)
        grid.addWidget(_make_field_label("Base URL："), 0, 0, Qt.AlignmentFlag.AlignTop)
        grid.addLayout(url_col, 0, 1)

        key_row = QHBoxLayout()
        key_row.setSpacing(8)
        self.edit_oai_tts_key = QLineEdit()
        self.edit_oai_tts_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit_oai_tts_key.setPlaceholderText("sk-...（本地免鉴权服务可留空）")
        key_row.addWidget(self.edit_oai_tts_key, 1)

        self.btn_toggle_oai_key = _set_btn_variant(QPushButton("👁 显示"), "secondary")
        self.btn_toggle_oai_key.setCheckable(True)
        self.btn_toggle_oai_key.setFixedWidth(84)
        self.btn_toggle_oai_key.toggled.connect(self._on_toggle_oai_key_visibility)
        key_row.addWidget(self.btn_toggle_oai_key)
        grid.addWidget(_make_field_label("API Key："), 1, 0)
        grid.addLayout(key_row, 1, 1)

        model_row = QHBoxLayout()
        model_row.setSpacing(8)
        self.combo_oai_tts_model = self._make_searchable_model_combo(
            "tts-1 / gpt-4o-mini-tts / FunAudioLLM/CosyVoice2-0.5B（支持模糊搜索）"
        )
        self.combo_oai_tts_model.activated.connect(lambda _: self._schedule_tts_autosave())
        model_row.addWidget(self.combo_oai_tts_model, 1)

        self.btn_fetch_oai_tts_models = _set_btn_variant(QPushButton("🔄 获取模型"), "secondary")
        self.btn_fetch_oai_tts_models.setToolTip("拉取服务商模型列表，优先置顶语音相关模型")
        self.btn_fetch_oai_tts_models.clicked.connect(self._on_fetch_oai_tts_models_clicked)
        model_row.addWidget(self.btn_fetch_oai_tts_models)
        grid.addWidget(_make_field_label("Model："), 2, 0)
        grid.addLayout(model_row, 2, 1)

        voice_row = QHBoxLayout()
        voice_row.setSpacing(8)
        self.combo_oai_tts_voice = self._make_searchable_model_combo(
            "alloy / nova / shimmer（支持直接输入或模糊搜索）"
        )
        self.combo_oai_tts_voice.activated.connect(lambda _: self._schedule_tts_autosave())
        voice_row.addWidget(self.combo_oai_tts_voice, 1)

        self.btn_fetch_oai_tts_voices = _set_btn_variant(QPushButton("🔄 获取音色"), "secondary")
        self.btn_fetch_oai_tts_voices.setToolTip(
            "按 /audio/voices → /voices → /audio/voice/list 顺序智能探测可用音色；无接口时自动填入 OpenAI 通用音色"
        )
        self.btn_fetch_oai_tts_voices.clicked.connect(self._on_fetch_oai_tts_voices_clicked)
        voice_row.addWidget(self.btn_fetch_oai_tts_voices)
        grid.addWidget(_make_field_label("Voice："), 3, 0)
        grid.addLayout(voice_row, 3, 1)

        opt_row = QHBoxLayout()
        opt_row.setSpacing(10)
        self.spin_oai_tts_speed = QDoubleSpinBox()
        self.spin_oai_tts_speed.setRange(0.25, 4.0)
        self.spin_oai_tts_speed.setSingleStep(0.05)
        self.spin_oai_tts_speed.setDecimals(2)
        self.spin_oai_tts_speed.setFixedWidth(90)
        install_wheel_guard(self.spin_oai_tts_speed)
        self.spin_oai_tts_speed.valueChanged.connect(lambda _: self._schedule_tts_autosave())
        opt_row.addWidget(self.spin_oai_tts_speed)

        lbl_fmt = QLabel("响应格式：")
        lbl_fmt.setObjectName("FieldLabel")
        opt_row.addWidget(lbl_fmt)
        self.combo_oai_tts_fmt = QComboBox()
        self.combo_oai_tts_fmt.addItems(["mp3", "wav", "opus", "flac"])
        self.combo_oai_tts_fmt.setFixedWidth(92)
        install_wheel_guard(self.combo_oai_tts_fmt)
        self.combo_oai_tts_fmt.currentIndexChanged.connect(lambda _: self._schedule_tts_autosave())
        opt_row.addWidget(self.combo_oai_tts_fmt)

        lbl_ot = QLabel("超时：")
        lbl_ot.setObjectName("FieldLabel")
        opt_row.addWidget(lbl_ot)
        self.spin_oai_tts_timeout = QSpinBox()
        self.spin_oai_tts_timeout.setRange(10, 180)
        self.spin_oai_tts_timeout.setSuffix(" 秒")
        self.spin_oai_tts_timeout.setFixedWidth(92)
        install_wheel_guard(self.spin_oai_tts_timeout)
        self.spin_oai_tts_timeout.valueChanged.connect(lambda _: self._schedule_tts_autosave())
        opt_row.addWidget(self.spin_oai_tts_timeout)
        opt_row.addStretch(1)
        grid.addWidget(_make_field_label("语速与格式："), 4, 0)
        grid.addLayout(opt_row, 4, 1)

        card_api.body_layout.addLayout(grid)
        lay.addWidget(card_api)

        # 卡片 4：折叠式高级设置：情绪指令 instructions 透传
        self.card_oai_adv = CollapsibleCard("高级设置（情绪指令 instructions 透传）", expanded=False)
        adv_grid = QGridLayout()
        adv_grid.setHorizontalSpacing(12)
        adv_grid.setVerticalSpacing(8)
        adv_grid.setColumnStretch(1, 1)

        self.edit_oai_tts_instructions = QLineEdit()
        self.edit_oai_tts_instructions.setPlaceholderText(
            "留空表示不传；如填 {emotion} 或 用{emotion}的语气说（自动替换 VLM 情绪词）"
        )
        self.edit_oai_tts_instructions.textChanged.connect(self._on_oai_instructions_changed)
        adv_grid.addWidget(_make_field_label("情绪指令模板："), 0, 0)
        adv_grid.addWidget(self.edit_oai_tts_instructions, 0, 1)

        inst_hint = QLabel(
            "适配 gpt-4o-mini-tts 及支持 instructions 字段的本地/云端 OpenAI 兼容 TTS 接口；"
            "若目标渠道不支持并返回 400/422，会自动移除该字段重试并记录 WARN。"
        )
        inst_hint.setObjectName("HintLabel")
        inst_hint.setWordWrap(True)
        adv_grid.addWidget(inst_hint, 1, 1)

        self.card_oai_adv.body_layout.addLayout(adv_grid)
        lay.addWidget(self.card_oai_adv)
        return page

    # ---------------------- Page 3: 外观立绘 ----------------------

    def _build_page_skins(self) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(14)

        header, _ = self._build_page_header(_NAV_ITEMS[3][1], _NAV_ITEMS[3][2])
        layout.addWidget(header)

        # 顶部工具卡片：导入 + 缩放滑块 + 重置 + 刷新
        card_tools = SectionCard("立绘操作与缩放", "支持透明 PNG / 动态 GIF / WEBP，拖动滑块可实时预览缩放")
        tool_row = QHBoxLayout()
        tool_row.setSpacing(10)

        btn_import = _set_btn_variant(QPushButton("➕ 导入立绘"), "primary")
        btn_import.setToolTip("单选或多选 .png / .gif / .webp 导入到立绘库并立即启用")
        btn_import.clicked.connect(self._on_import_skins)
        tool_row.addWidget(btn_import)

        btn_refresh = _set_btn_variant(QPushButton("🔄 刷新立绘库"), "secondary")
        btn_refresh.clicked.connect(self._on_manual_refresh_skins)
        tool_row.addWidget(btn_refresh)

        tool_row.addSpacing(10)
        lbl_scale = QLabel("桌宠缩放：")
        lbl_scale.setObjectName("FieldLabel")
        tool_row.addWidget(lbl_scale)

        self.slider_pet_scale = QSlider(Qt.Orientation.Horizontal)
        self.slider_pet_scale.setRange(30, 200)
        self.slider_pet_scale.setValue(100)
        install_wheel_guard(self.slider_pet_scale)
        self.slider_pet_scale.valueChanged.connect(self._on_pet_scale_slider_changed)
        tool_row.addWidget(self.slider_pet_scale, 1)

        self.lbl_pet_scale = QLabel("100%")
        self.lbl_pet_scale.setObjectName("AccentValueLabel")
        self.lbl_pet_scale.setFixedWidth(48)
        self.lbl_pet_scale.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        tool_row.addWidget(self.lbl_pet_scale)

        btn_reset_scale = _set_btn_variant(QPushButton("重置 100%"), "secondary")
        btn_reset_scale.clicked.connect(self._on_reset_pet_scale)
        tool_row.addWidget(btn_reset_scale)

        card_tools.body_layout.addLayout(tool_row)
        layout.addWidget(card_tools)

        # 下方立绘卡片墙
        card_wall = SectionCard(
            "立绘库（点击任意卡片立即切换）",
            f"目录：{SKINS_DIR} · 选择「多状态目录 (assets/)」可按 idle/talk/happy/think 自动切图",
        )
        self.skin_flow_container = FlowContainer(h_spacing=14, v_spacing=14)
        card_wall.body_layout.addWidget(self.skin_flow_container)
        layout.addWidget(card_wall)
        layout.addStretch(1)

        return self._make_scroll_page(container)

    # ---------------------- Page 4: 监控日志 ----------------------

    def _build_page_logs(self) -> QWidget:
        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        header, _ = self._build_page_header(_NAV_ITEMS[4][1], _NAV_ITEMS[4][2])
        root.addWidget(header)

        # 顶部并排 2 张 KPI 统计卡片
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(14)

        self.kpi_session = KpiCard("本次会话消耗")
        kpi_row.addWidget(self.kpi_session, 1)

        self.kpi_today = KpiCard("今日累计消耗")
        self.btn_reset_usage = _set_btn_variant(QPushButton("🔄 重置统计"), "ghost")
        self.btn_reset_usage.setToolTip("清零本次会话与今日累计 Token 消耗统计")
        self.btn_reset_usage.clicked.connect(self._on_reset_usage_clicked)
        self.kpi_today.header_right.addWidget(self.btn_reset_usage)
        kpi_row.addWidget(self.kpi_today, 1)

        root.addLayout(kpi_row)

        # 下方终端日志卡片
        log_card = SectionCard("实时运行日志")

        bar = QHBoxLayout()
        bar.setSpacing(8)

        # 日志级别筛选分段按钮
        flt_frame = QFrame()
        flt_frame.setObjectName("SegmentGroup")
        flt_lay = QHBoxLayout(flt_frame)
        flt_lay.setContentsMargins(3, 3, 3, 3)
        flt_lay.setSpacing(3)

        self.btn_filter_all = QPushButton("全部日志")
        self.btn_filter_all.setProperty("segment", "true")
        self.btn_filter_all.setProperty("selected", "true")
        self.btn_filter_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_filter_all.clicked.connect(lambda: self._set_log_filter("all"))
        flt_lay.addWidget(self.btn_filter_all)

        self.btn_filter_warn = QPushButton("仅警告与错误")
        self.btn_filter_warn.setProperty("segment", "true")
        self.btn_filter_warn.setProperty("selected", "false")
        self.btn_filter_warn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_filter_warn.clicked.connect(lambda: self._set_log_filter("warn_error"))
        flt_lay.addWidget(self.btn_filter_warn)
        bar.addWidget(flt_frame)

        bar.addSpacing(10)
        lbl_as = QLabel("自动滚动")
        lbl_as.setObjectName("FieldLabel")
        bar.addWidget(lbl_as)

        self.switch_autoscroll = self._register_toggle(checked=True)
        bar.addWidget(self.switch_autoscroll)

        bar.addStretch(1)

        btn_copy = _set_btn_variant(QPushButton("📋 复制全部"), "secondary")
        btn_copy.clicked.connect(self._on_copy_logs)
        bar.addWidget(btn_copy)

        btn_clear = _set_btn_variant(QPushButton("🧹 清空日志"), "ghost")
        btn_clear.clicked.connect(self._on_clear_logs)
        bar.addWidget(btn_clear)

        log_card.body_layout.addLayout(bar)

        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("MonoBox")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(2000)
        log_card.body_layout.addWidget(self.log_view, 1)

        root.addWidget(log_card, 1)
        self.update_usage_stats({})
        return page

    # ---------------------- 配置加载与同步 ----------------------

    def load_from_config(self) -> None:
        self._loading_ui = True
        try:
            snap = self.config_mgr.snapshot()

            # Page 0: 人设
            presets = snap.get("presets", {})
            active_name = str(snap.get("active_preset", ""))
            self._rebuild_preset_list(list(presets.keys()), active_name)
            self._current_preset_name = active_name
            prompt_text = str(presets.get(active_name, ""))
            self.edit_prompt.blockSignals(True)
            self.edit_prompt.setPlainText(prompt_text)
            self.edit_prompt.blockSignals(False)
            self._persona_saved_text = prompt_text
            self._set_persona_dirty(False)
            self.lbl_editor_preset_name.setText(active_name or "未命名预设")
            self._update_prompt_counter()

            # Page 1: 大脑（含多套渠道方案）
            brain = snap.get("brain", {})
            pet = snap.get("pet", {})
            b_channels = brain.get("channels", {})
            active_b_ch = str(brain.get("active_channel", DEFAULT_CHANNEL_NAME))
            self.combo_brain_channel.blockSignals(True)
            self.combo_brain_channel.clear()
            self.combo_brain_channel.addItems(list(b_channels.keys()))
            b_idx = self.combo_brain_channel.findText(active_b_ch)
            if b_idx >= 0:
                self.combo_brain_channel.setCurrentIndex(b_idx)
            self.combo_brain_channel.blockSignals(False)

            self._apply_brain_channel_fields(brain)
            self.spin_interval.setValue(int(brain.get("interval_sec", 15)))
            self.spin_max_width.setValue(int(brain.get("max_width", 1024)))
            self.spin_jpeg_quality.setValue(int(brain.get("jpeg_quality", 75)))
            self.spin_diff_threshold.setValue(float(brain.get("diff_threshold", 3.0)))
            self.spin_memory_size.setValue(int(brain.get("memory_size", 8)))
            self.spin_brain_timeout.setValue(int(brain.get("timeout_sec", 45)))
            self.switch_exclude_capture.set_checked_instant(bool(pet.get("exclude_from_capture", True)))

            # 输出格式附加开关与自定义模板
            self.switch_append_format.set_checked_instant(bool(brain.get("append_format_prompt", True)))
            fmt_text = str(brain.get("format_prompt_text", DEFAULT_FORMAT_PROMPT))
            self.edit_format_prompt.blockSignals(True)
            self.edit_format_prompt.setPlainText(fmt_text)
            self.edit_format_prompt.blockSignals(False)

            # Page 2: 嘴巴（双引擎：Windows 系统离线语音 / OpenAI 兼容 TTS）
            tts = snap.get("tts", {})
            self.switch_tts_enabled.set_checked_instant(bool(tts.get("enabled", True)))
            vol = max(0, min(100, int(tts.get("volume", 100))))
            self.slider_volume.setValue(vol)
            self.lbl_volume_pct.setText(f"{vol}%")

            engine = str(tts.get("engine", TTS_ENGINE_WINDOWS))
            eng_idx = self._tts_engine_ids.index(engine) if engine in self._tts_engine_ids else 0
            self._apply_tts_engine_ui(eng_idx)

            # Windows 系统语音
            win_cfg = tts.get("windows", {})
            win_voice = str(win_cfg.get("voice", "")).strip()
            self._select_win_voice_in_combo(win_voice)
            win_rate = max(-5, min(5, int(win_cfg.get("rate", 0))))
            self.slider_win_rate.setValue(win_rate)
            self.lbl_win_rate.setText(self._format_win_rate_label(win_rate))

            # OpenAI 兼容 TTS
            oai = tts.get("openai", {})
            t_channels = oai.get("channels", {})
            active_t_ch = str(oai.get("active_channel", DEFAULT_CHANNEL_NAME))
            self.combo_oai_tts_channel.blockSignals(True)
            self.combo_oai_tts_channel.clear()
            self.combo_oai_tts_channel.addItems(list(t_channels.keys()))
            t_idx = self.combo_oai_tts_channel.findText(active_t_ch)
            if t_idx >= 0:
                self.combo_oai_tts_channel.setCurrentIndex(t_idx)
            self.combo_oai_tts_channel.blockSignals(False)

            self._apply_oai_tts_channel_fields(oai)
            self.spin_oai_tts_timeout.setValue(int(oai.get("timeout_sec", 60)))

            # Page 3: 外观立绘
            scale_pct = max(30, min(200, int(pet.get("scale_percent", 100))))
            self.slider_pet_scale.setValue(scale_pct)
            self.lbl_pet_scale.setText(f"{scale_pct}%")
        finally:
            self._loading_ui = False

        self._update_brain_url_preview()
        self._update_oai_tts_url_preview()
        self._update_watch_summary()
        self._update_oai_adv_summary()
        self._update_format_prompt_summary()
        self.refresh_skin_gallery()

    def _apply_brain_channel_fields(self, data: Dict[str, Any]) -> None:
        base_url = str(data.get("base_url", "https://api.openai.com"))
        model_name = str(data.get("model", "gpt-4o-mini"))
        self.edit_base_url.setText(base_url)
        self.edit_api_key.setText(str(data.get("api_key", "")))
        self._restore_cached_models_for_combo("chat", base_url, self.combo_brain_model, model_name)
        self.spin_temp.setValue(float(data.get("temperature", 0.85)))

        disable_thinking = bool(data.get("disable_thinking", True))
        thinking_enabled = not disable_thinking
        self.switch_thinking_mode.set_checked_instant(thinking_enabled)
        self._sync_thinking_controls(thinking_enabled)

        effort = str(data.get("reasoning_effort", "low")).strip().lower()
        e_idx = self.combo_reasoning_effort.findData(effort)
        self.combo_reasoning_effort.setCurrentIndex(e_idx if e_idx >= 0 else 0)
        self._update_brain_url_preview()

    def _apply_oai_tts_channel_fields(self, data: Dict[str, Any]) -> None:
        base_url = str(data.get("base_url", "https://api.openai.com/v1"))
        model_name = str(data.get("model", "tts-1"))
        voice_name = str(data.get("voice", "alloy"))
        self.edit_oai_tts_url.setText(base_url)
        self.edit_oai_tts_key.setText(str(data.get("api_key", "")))
        self._restore_cached_models_for_combo("tts", base_url, self.combo_oai_tts_model, model_name)
        self._restore_cached_voices_for_combo(base_url, voice_name)
        self.spin_oai_tts_speed.setValue(float(data.get("speed", 1.0)))
        fmt = str(data.get("response_format", "mp3")).strip().lower()
        f_idx = self.combo_oai_tts_fmt.findText(fmt)
        if f_idx >= 0:
            self.combo_oai_tts_fmt.setCurrentIndex(f_idx)
        self.edit_oai_tts_instructions.setText(str(data.get("instructions_template", "")))
        self._update_oai_adv_summary()
        self._update_oai_tts_url_preview()

    def _collect_brain_channel_payload(self) -> Dict[str, Any]:
        return {
            "base_url": self.edit_base_url.text().strip(),
            "api_key": self.edit_api_key.text().strip(),
            "model": self.combo_brain_model.currentText().strip(),
            "temperature": float(self.spin_temp.value()),
            "disable_thinking": not bool(self.switch_thinking_mode.isChecked()),
            "reasoning_effort": str(self.combo_reasoning_effort.currentData() or "low"),
        }

    def _collect_oai_tts_channel_payload(self) -> Dict[str, Any]:
        return {
            "base_url": self.edit_oai_tts_url.text().strip(),
            "api_key": self.edit_oai_tts_key.text().strip(),
            "model": self.combo_oai_tts_model.currentText().strip() or "tts-1",
            "voice": self.combo_oai_tts_voice.currentText().strip() or "alloy",
            "speed": float(self.spin_oai_tts_speed.value()),
            "response_format": self.combo_oai_tts_fmt.currentText(),
            "instructions_template": self.edit_oai_tts_instructions.text().strip(),
        }

    def _save_brain_fields_to_config(self) -> None:
        ch_payload = self._collect_brain_channel_payload()
        ch_name = self.combo_brain_channel.currentText().strip() or self.config_mgr.get_active_brain_channel_name()
        self.config_mgr.save_brain_channel(ch_name, ch_payload, set_active=True, save=False)
        self.config_mgr.update_section(
            "brain",
            {
                "interval_sec": int(self.spin_interval.value()),
                "max_width": int(self.spin_max_width.value()),
                "jpeg_quality": int(self.spin_jpeg_quality.value()),
                "diff_threshold": float(self.spin_diff_threshold.value()),
                "memory_size": int(self.spin_memory_size.value()),
                "timeout_sec": int(self.spin_brain_timeout.value()),
            },
            save=False,
        )
        self.config_mgr.update_section(
            "pet",
            {"exclude_from_capture": bool(self.switch_exclude_capture.isChecked())},
            save=True,
        )

    def _save_tts_fields_to_config(self) -> None:
        oai_payload = self._collect_oai_tts_channel_payload()
        oai_ch_name = (
            self.combo_oai_tts_channel.currentText().strip()
            or self.config_mgr.get_active_oai_tts_channel_name()
        )
        self.config_mgr.save_oai_tts_channel(oai_ch_name, oai_payload, set_active=True, save=False)
        win_voice = str(self.combo_win_voice.currentData() or "").strip()
        self.config_mgr.update_section(
            "tts",
            {
                "enabled": bool(self.switch_tts_enabled.isChecked()),
                "engine": self._active_tts_engine,
                "volume": int(self.slider_volume.value()),
                "windows": {
                    "voice": win_voice,
                    "rate": int(self.slider_win_rate.value()),
                },
                "openai": {
                    **oai_payload,
                    "timeout_sec": int(self.spin_oai_tts_timeout.value()),
                },
            },
            save=True,
        )

    # ---------------------- 防抖自动保存与立即 Flush ----------------------

    def _schedule_brain_autosave(self) -> None:
        if self._loading_ui:
            return
        self._brain_autosave_timer.start()

    def _schedule_tts_autosave(self) -> None:
        if self._loading_ui:
            return
        self._tts_autosave_timer.start()

    def _commit_brain_autosave(self) -> None:
        if self._loading_ui:
            return
        self._save_brain_fields_to_config()
        self.config_updated.emit()

    def _commit_tts_autosave(self) -> None:
        if self._loading_ui:
            return
        self._save_tts_fields_to_config()
        self.config_updated.emit()

    def _commit_volume_autosave(self) -> None:
        if self._loading_ui:
            return
        self.config_mgr.update_section("tts", {"volume": int(self.slider_volume.value())}, save=True)

    def _commit_scale_autosave(self) -> None:
        if self._loading_ui:
            return
        self.config_mgr.update_section("pet", {"scale_percent": int(self.slider_pet_scale.value())}, save=True)

    def _commit_format_prompt_autosave(self) -> None:
        if self._loading_ui:
            return
        self.config_mgr.update_section(
            "brain",
            {
                "append_format_prompt": bool(self.switch_append_format.isChecked()),
                "format_prompt_text": self.edit_format_prompt.toPlainText().strip() or DEFAULT_FORMAT_PROMPT,
            },
            save=True,
        )
        self.config_updated.emit()

    def _flush_pending_autosaves(self) -> None:
        """在执行测试/探测/切渠道/退出前立刻落盘所有挂起的防抖保存，避免后台线程读旧值。"""
        if self._brain_autosave_timer.isActive():
            self._brain_autosave_timer.stop()
            self._commit_brain_autosave()
        if self._tts_autosave_timer.isActive():
            self._tts_autosave_timer.stop()
            self._commit_tts_autosave()
        if self._volume_save_timer.isActive():
            self._volume_save_timer.stop()
            self._commit_volume_autosave()
        if self._scale_save_timer.isActive():
            self._scale_save_timer.stop()
            self._commit_scale_autosave()
        if self._format_prompt_save_timer.isActive():
            self._format_prompt_save_timer.stop()
            self._commit_format_prompt_autosave()

    # ---------------------- 全局快捷键 Ctrl+S ----------------------

    def _on_ctrl_s(self) -> None:
        idx = self.current_page_index()
        if idx == 0:
            if self._format_prompt_save_timer.isActive():
                self._format_prompt_save_timer.stop()
                self._commit_format_prompt_autosave()
            self._on_save_current_preset()
        elif idx == 1:
            self._on_save_brain()
        elif idx == 2:
            self._on_save_tts()
        elif idx == 3:
            self._flush_pending_autosaves()
            self.toast.success("外观配置已保存")
        else:
            self._flush_pending_autosaves()
            self.toast.info("当前页无需手动保存")

    # ---------------------- 侧边栏快捷控制 ----------------------

    def _on_auto_watch_switch_toggled(self, checked: bool) -> None:
        if self._syncing_runtime or self._loading_ui:
            return
        want_paused = not bool(checked)
        if want_paused != self._runtime_paused:
            self.toggle_pause_requested.emit()

    def _on_quick_roast_clicked(self) -> None:
        self._flush_pending_autosaves()
        self.trigger_now_requested.emit()

    def _on_summon_pet_clicked(self) -> None:
        self.summon_pet_requested.emit()
        self.toast.info("已唤出并复位桌宠位置")

    def _update_status_dot_style(self) -> None:
        p = get_palette(self._theme)
        if self._pet_hidden or self._runtime_paused:
            color = p["text_subtle"]
        elif self._runtime_busy:
            color = p["warn"]
        else:
            color = p["success"]
        self.lbl_status_dot.setStyleSheet(
            f"background-color: {color}; border-radius: 4px; border: none;"
        )

    # ---------------------- 人设预设交互（含未保存三选一防误丢） ----------------------

    def _rebuild_preset_list(self, names: List[str], active_name: str) -> None:
        self.list_presets.blockSignals(True)
        self.list_presets.clear()
        target_row = 0
        for i, name in enumerate(names):
            item = QListWidgetItem(name)
            item.setToolTip(name)
            self.list_presets.addItem(item)
            if name == active_name:
                target_row = i
        if self.list_presets.count() > 0:
            self.list_presets.setCurrentRow(target_row)
        self.list_presets.blockSignals(False)

    def _select_preset_row_silently(self, name: str) -> None:
        self.list_presets.blockSignals(True)
        for i in range(self.list_presets.count()):
            if self.list_presets.item(i).text() == name:
                self.list_presets.setCurrentRow(i)
                break
        self.list_presets.blockSignals(False)

    def _set_persona_dirty(self, dirty: bool) -> None:
        self._persona_dirty = bool(dirty)
        if self._persona_dirty:
            self.lbl_persona_state.setText("● 未保存")
            self.lbl_persona_state.setObjectName("DirtyBadge")
        else:
            self.lbl_persona_state.setText("✓ 已保存")
            self.lbl_persona_state.setObjectName("SavedBadge")
        _repolish(self.lbl_persona_state)

    def _update_prompt_counter(self) -> None:
        self.lbl_prompt_chars.setText(f"{len(self.edit_prompt.toPlainText()):,} 字")

    def _on_prompt_text_changed(self) -> None:
        self._update_prompt_counter()
        if self._loading_ui:
            return
        dirty = self.edit_prompt.toPlainText() != self._persona_saved_text
        if dirty != self._persona_dirty:
            self._set_persona_dirty(dirty)

    def _confirm_leave_dirty_persona(self) -> bool:
        """若当前人设有未保存改动，弹出三选一确认；返回 True 表示允许继续切换。"""
        if not self._persona_dirty:
            return True
        box = QMessageBox(self)
        box.setWindowTitle("未保存的人设修改")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(f"人设「{self._current_preset_name}」有未保存的修改，切换前要如何处理？")
        btn_save = box.addButton("保存并切换", QMessageBox.ButtonRole.AcceptRole)
        btn_discard = box.addButton("放弃修改", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_save)
        box.exec()
        clicked = box.clickedButton()
        if clicked == btn_save:
            return self._save_current_preset_core(show_toast=False)
        if clicked == btn_discard:
            return True
        return False

    def _on_preset_item_clicked(self, item: QListWidgetItem) -> None:
        if self._loading_ui or item is None:
            return
        target_name = item.text().strip()
        if not target_name or target_name == self._current_preset_name:
            return
        if not self._confirm_leave_dirty_persona():
            self._select_preset_row_silently(self._current_preset_name)
            return
        if self.config_mgr.set_active_preset(target_name, save=True):
            self._current_preset_name = target_name
            prompt_text = self.config_mgr.get_active_prompt()
            self.edit_prompt.blockSignals(True)
            self.edit_prompt.setPlainText(prompt_text)
            self.edit_prompt.blockSignals(False)
            self._persona_saved_text = prompt_text
            self._set_persona_dirty(False)
            self.lbl_editor_preset_name.setText(target_name)
            self._update_prompt_counter()
            self.append_log("INFO", f"已切换人设预设：「{target_name}」")
            self.toast.success(f"已切换人设「{target_name}」")
            self.config_updated.emit()

    def _save_current_preset_core(self, show_toast: bool = True) -> bool:
        name = self._current_preset_name.strip()
        if not name:
            return False
        prompt = self.edit_prompt.toPlainText().strip()
        if not prompt:
            self.toast.warning("System Prompt 不能为空")
            return False
        self.config_mgr.save_preset(name, prompt, set_active=True, save=True)
        self._persona_saved_text = self.edit_prompt.toPlainText()
        self._set_persona_dirty(False)
        self.append_log("INFO", f"已保存人设「{name}」到 config.json")
        if show_toast:
            self.toast.success(f"人设「{name}」已保存")
        self.config_updated.emit()
        return True

    def _on_save_current_preset(self) -> None:
        self._save_current_preset_core(show_toast=True)

    def _on_new_preset(self) -> None:
        if not self._confirm_leave_dirty_persona():
            return
        new_name, ok = QInputDialog.getText(self, "新建人设预设", "请输入新人设名称：")
        if not ok:
            return
        new_name = new_name.strip()
        if not new_name:
            self.toast.warning("预设名称不能为空")
            return
        presets = self.config_mgr.get_presets()
        if new_name in presets:
            self.toast.warning(f"预设「{new_name}」已存在，请换一个名称")
            return
        template = DEFAULT_PRESET_PROMPT
        self.config_mgr.save_preset(new_name, template, set_active=True, save=True)
        self.load_from_config()
        self.edit_prompt.setFocus()
        self.append_log("INFO", f"已新建并切换到人设预设：「{new_name}」")
        self.toast.success(f"已新建人设「{new_name}」")
        self.config_updated.emit()

    def _on_save_as_preset(self) -> None:
        new_name, ok = QInputDialog.getText(self, "另存为新人设", "请输入新人设预设名称：")
        if not ok:
            return
        new_name = new_name.strip()
        if not new_name:
            self.toast.warning("预设名称不能为空")
            return
        prompt = self.edit_prompt.toPlainText().strip()
        if not prompt:
            self.toast.warning("System Prompt 不能为空")
            return
        self.config_mgr.save_preset(new_name, prompt, set_active=True, save=True)
        self.load_from_config()
        self.append_log("INFO", f"已另存并切换到人设预设：「{new_name}」")
        self.toast.success(f"已另存为人设「{new_name}」")
        self.config_updated.emit()

    def _on_rename_preset(self) -> None:
        old_name = self._current_preset_name.strip()
        if not old_name:
            return
        new_name, ok = QInputDialog.getText(
            self, "重命名人设", f"将「{old_name}」重命名为：", text=old_name
        )
        if not ok:
            return
        new_name = new_name.strip()
        if not new_name or new_name == old_name:
            return
        if new_name in self.config_mgr.get_presets():
            self.toast.warning(f"预设「{new_name}」已存在")
            return
        # 若编辑区有未保存改动，一并随新名称保留
        unsaved_text = self.edit_prompt.toPlainText() if self._persona_dirty else None
        if self.config_mgr.rename_preset(old_name, new_name, save=True):
            self._current_preset_name = new_name
            self._rebuild_preset_list(list(self.config_mgr.get_presets().keys()), new_name)
            self.lbl_editor_preset_name.setText(new_name)
            if unsaved_text is not None:
                self.edit_prompt.blockSignals(True)
                self.edit_prompt.setPlainText(unsaved_text)
                self.edit_prompt.blockSignals(False)
                self._set_persona_dirty(True)
            self.append_log("INFO", f"已将人设「{old_name}」重命名为「{new_name}」")
            self.toast.success(f"已重命名为「{new_name}」")
            self.config_updated.emit()

    def _on_delete_preset(self) -> None:
        name = self._current_preset_name.strip()
        if len(self.config_mgr.get_presets()) <= 1:
            self.toast.warning("至少保留一套人设预设，无法删除最后一套")
            return
        reply = QMessageBox.question(
            self,
            "确认删除人设",
            f"确定要永久删除人设预设「{name}」吗？此操作不可撤销。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        if self.config_mgr.delete_preset(name, save=True):
            self.load_from_config()
            self.append_log("INFO", f"已删除人设预设：「{name}」")
            self.toast.success(f"已删除人设「{name}」")
            self.config_updated.emit()

    def _update_format_prompt_summary(self) -> None:
        enabled = bool(self.switch_append_format.isChecked())
        self.edit_format_prompt.setEnabled(enabled)
        self.btn_reset_format_prompt.setEnabled(enabled)
        if enabled:
            self.card_format_prompt.set_summary("已开启 · 自动防重复")
        else:
            self.card_format_prompt.set_summary("已关闭 · 原文直发")

    def _on_append_format_toggled(self, checked: bool) -> None:
        self._update_format_prompt_summary()
        if self._loading_ui:
            return
        self._format_prompt_save_timer.stop()
        self._commit_format_prompt_autosave()
        self.toast.info("已开启自动附加输出格式要求" if checked else "已关闭自动附加输出格式要求（按人设原文发送）")

    def _on_format_prompt_text_changed(self) -> None:
        if self._loading_ui:
            return
        self._format_prompt_save_timer.start()

    def _on_reset_format_prompt(self) -> None:
        self.edit_format_prompt.blockSignals(True)
        self.edit_format_prompt.setPlainText(DEFAULT_FORMAT_PROMPT)
        self.edit_format_prompt.blockSignals(False)
        self._format_prompt_save_timer.stop()
        self._commit_format_prompt_autosave()
        self.toast.success("已恢复默认输出格式模板")

    # ---------------------- 大脑模型交互 ----------------------

    def _on_toggle_key_visibility(self, checked: bool) -> None:
        self.edit_api_key.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )
        self.btn_toggle_key.setText("🙈 隐藏" if checked else "👁 显示")

    def _sync_thinking_controls(self, thinking_enabled: bool) -> None:
        self.lbl_thinking_state.setText("已开启" if thinking_enabled else "已关闭")
        self.lbl_reasoning_effort.setEnabled(thinking_enabled)
        self.combo_reasoning_effort.setEnabled(thinking_enabled)

    def _on_thinking_mode_toggled(self, checked: bool) -> None:
        self._sync_thinking_controls(bool(checked))
        self._schedule_brain_autosave()

    def _update_brain_url_preview(self) -> None:
        self.lbl_brain_url_preview.setText(
            format_endpoint_preview(self.edit_base_url.text(), kind="chat")
        )

    def _on_watch_param_changed(self) -> None:
        self._update_watch_summary()
        self._schedule_brain_autosave()

    def _update_watch_summary(self) -> None:
        interval = int(self.spin_interval.value())
        diff = float(self.spin_diff_threshold.value())
        mem_limit = int(self.spin_memory_size.value())
        used = min(self._cached_memory_total, mem_limit) if mem_limit > 0 else 0
        self.card_watch_adv.set_summary(f"每 {interval}s · 阈值 {diff:.1f}% · 记忆 {used}/{mem_limit} 轮")

    def _on_memory_spin_changed(self, value: int) -> None:
        used = min(self._cached_memory_total, value) if value > 0 else 0
        self.lbl_memory_count.setText(f"已缓存 {used} / {value} 轮")
        self._update_watch_summary()
        self._schedule_brain_autosave()

    def _on_clear_memory_clicked(self) -> None:
        self.clear_memory_requested.emit()
        self.toast.success("已清空当前对话记忆")

    def _on_brain_channel_changed(self, name: str) -> None:
        if self._loading_ui or not name:
            return
        self._brain_autosave_timer.stop()
        ch = self.config_mgr.set_active_brain_channel(name, save=True)
        if ch is None:
            return
        self._loading_ui = True
        try:
            self._apply_brain_channel_fields(ch)
        finally:
            self._loading_ui = False
        self.append_log("INFO", f"已切换大脑 API 渠道：「{name}」（模型：{ch.get('model', '')}）")
        self.toast.success(f"已切换渠道「{name}」")
        self.config_updated.emit()

    def _on_save_current_brain_channel(self) -> None:
        self._brain_autosave_timer.stop()
        name = self.combo_brain_channel.currentText().strip() or DEFAULT_CHANNEL_NAME
        payload = self._collect_brain_channel_payload()
        self.config_mgr.save_brain_channel(name, payload, set_active=True, save=True)
        self.append_log("INFO", f"已更新并保存大脑 API 渠道：「{name}」")
        self.toast.success(f"渠道「{name}」已保存")
        self.config_updated.emit()

    def _on_save_as_brain_channel(self) -> None:
        new_name, ok = QInputDialog.getText(self, "另存为大脑 API 渠道", "请输入新渠道方案名称：")
        if not ok:
            return
        new_name = new_name.strip()
        if not new_name:
            self.toast.warning("渠道名称不能为空")
            return
        self._brain_autosave_timer.stop()
        payload = self._collect_brain_channel_payload()
        self.config_mgr.save_brain_channel(new_name, payload, set_active=True, save=True)
        self._loading_ui = True
        try:
            if self.combo_brain_channel.findText(new_name) < 0:
                self.combo_brain_channel.addItem(new_name)
            self.combo_brain_channel.setCurrentText(new_name)
        finally:
            self._loading_ui = False
        self.append_log("INFO", f"已新建并切换到大脑 API 渠道：「{new_name}」")
        self.toast.success(f"已另存为渠道「{new_name}」")
        self.config_updated.emit()

    def _on_rename_brain_channel(self) -> None:
        old_name = self.combo_brain_channel.currentText().strip()
        if not old_name:
            return
        new_name, ok = QInputDialog.getText(
            self, "重命名大脑 API 渠道", f"将渠道「{old_name}」重命名为：", text=old_name
        )
        if not ok:
            return
        new_name = new_name.strip()
        if not new_name:
            self.toast.warning("渠道名称不能为空")
            return
        if new_name == old_name:
            return
        if new_name in self.config_mgr.get_brain_channels():
            self.toast.warning(f"渠道「{new_name}」已存在，请换一个名称")
            return
        if self.config_mgr.rename_brain_channel(old_name, new_name, save=True):
            # 保留表单中正在编辑的字段，仅原位更新下拉框条目与当前选中名
            self.combo_brain_channel.blockSignals(True)
            idx = self.combo_brain_channel.findText(old_name)
            if idx >= 0:
                self.combo_brain_channel.setItemText(idx, new_name)
                self.combo_brain_channel.setCurrentIndex(idx)
            self.combo_brain_channel.blockSignals(False)
            self.append_log("INFO", f"已将大脑 API 渠道「{old_name}」重命名为「{new_name}」")
            self.toast.success(f"渠道已重命名为「{new_name}」")
            self.config_updated.emit()

    def _on_delete_brain_channel(self) -> None:
        name = self.combo_brain_channel.currentText().strip()
        if len(self.config_mgr.get_brain_channels()) <= 1:
            self.toast.warning("至少保留一套大脑 API 渠道方案，无法删除最后一套")
            return
        reply = QMessageBox.question(
            self,
            "确认删除渠道",
            f"确定要删除大脑 API 渠道「{name}」吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._brain_autosave_timer.stop()
        if self.config_mgr.delete_brain_channel(name, save=True):
            self.load_from_config()
            self.append_log("INFO", f"已删除大脑 API 渠道：「{name}」")
            self.toast.success(f"已删除渠道「{name}」")
            self.config_updated.emit()

    def _on_fetch_brain_models_clicked(self) -> None:
        url = self.edit_base_url.text().strip()
        key = self.edit_api_key.text().strip()
        if not url:
            self.toast.warning("请先填写大脑 VLM 的 Base URL")
            return
        self._flush_pending_autosaves()
        self.btn_fetch_brain_models.setEnabled(False)
        self.btn_fetch_brain_models.setText("获取中…")
        self.fetch_models_requested.emit("chat", url, key)

    def _on_save_brain(self) -> None:
        self._brain_autosave_timer.stop()
        self._save_brain_fields_to_config()
        ch_name = self.combo_brain_channel.currentText().strip() or DEFAULT_CHANNEL_NAME
        self.append_log("INFO", f"已保存大脑配置（同步至渠道「{ch_name}」）与看屏参数到 config.json")
        self.toast.success("大脑配置已保存")
        self.config_updated.emit()

    def _on_test_vision_clicked(self) -> None:
        self._brain_autosave_timer.stop()
        self._save_brain_fields_to_config()
        self.config_updated.emit()
        self.vision_result_box.setPlainText("正在截屏并请求多模态模型，请稍候……")
        self.btn_test_vision.setEnabled(False)
        self.toast.info("正在截取当前屏幕并测试识图…")
        self.test_vision_requested.emit()

    # ---------------------- 嘴巴语音交互 ----------------------

    @staticmethod
    def _format_win_rate_label(rate: int) -> str:
        val = int(rate)
        if val == 0:
            return "0（标准）"
        if val > 0:
            return f"+{val}（加快）"
        return f"{val}（放慢）"

    def _select_win_voice_in_combo(self, voice_name: str) -> None:
        target = (voice_name or "").strip()
        self.combo_win_voice.blockSignals(True)
        idx = self.combo_win_voice.findData(target)
        if idx >= 0:
            self.combo_win_voice.setCurrentIndex(idx)
        elif target:
            self.combo_win_voice.addItem(target, target)
            self.combo_win_voice.setCurrentIndex(self.combo_win_voice.count() - 1)
        else:
            self.combo_win_voice.setCurrentIndex(0)
        self.combo_win_voice.blockSignals(False)

    def _apply_tts_engine_ui(self, index: int) -> None:
        if index < 0 or index >= len(self._tts_engine_ids):
            index = 0
        self._active_tts_engine = self._tts_engine_ids[index]
        self.combo_tts_engine.blockSignals(True)
        self.combo_tts_engine.setCurrentIndex(index)
        self.combo_tts_engine.blockSignals(False)
        for i in range(self.tts_stack.count()):
            w = self.tts_stack.widget(i)
            policy = QSizePolicy.Policy.Preferred if i == index else QSizePolicy.Policy.Ignored
            w.setSizePolicy(QSizePolicy.Policy.Expanding, policy)
        self.tts_stack.setCurrentIndex(index)
        self.tts_stack.adjustSize()

    def _on_tts_engine_combo_changed(self, index: int) -> None:
        if index < 0 or index >= len(self._tts_engine_ids):
            return
        changed = self._tts_engine_ids[index] != self._active_tts_engine
        self._apply_tts_engine_ui(index)
        if not self._loading_ui and changed:
            self._tts_autosave_timer.stop()
            self._save_tts_fields_to_config()
            self.config_updated.emit()
            label = TTS_ENGINE_OPTIONS[index][1]
            self.toast.success(f"已切换语音引擎：{label}")

    def _on_win_rate_slider_changed(self, value: int) -> None:
        self.lbl_win_rate.setText(self._format_win_rate_label(value))
        if self._loading_ui:
            return
        self._schedule_tts_autosave()

    def _on_refresh_win_voices_clicked(self) -> None:
        self.btn_refresh_win_voices.setEnabled(False)
        self.btn_refresh_win_voices.setText("刷新中…")
        self.refresh_win_voices_requested.emit()

    def _on_tts_enabled_toggled(self, checked: bool) -> None:
        if self._loading_ui:
            return
        self._schedule_tts_autosave()
        self.toast.info("已开启语音合成" if checked else "已关闭语音合成（仅气泡模式）")

    def _on_volume_slider_changed(self, value: int) -> None:
        self.lbl_volume_pct.setText(f"{value}%")
        if self._loading_ui:
            return
        self.volume_changed.emit(int(value))
        self._volume_save_timer.start()

    def _on_toggle_oai_key_visibility(self, checked: bool) -> None:
        self.edit_oai_tts_key.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )
        self.btn_toggle_oai_key.setText("🙈 隐藏" if checked else "👁 显示")

    def _update_oai_tts_url_preview(self) -> None:
        self.lbl_oai_tts_url_preview.setText(
            format_endpoint_preview(self.edit_oai_tts_url.text(), kind="tts")
        )

    def _on_fetch_oai_tts_models_clicked(self) -> None:
        url = self.edit_oai_tts_url.text().strip()
        key = self.edit_oai_tts_key.text().strip()
        if not url:
            self.toast.warning("请先填写 OpenAI 兼容 TTS 的 Base URL")
            return
        self._flush_pending_autosaves()
        self.btn_fetch_oai_tts_models.setEnabled(False)
        self.btn_fetch_oai_tts_models.setText("获取中…")
        self.fetch_models_requested.emit("tts", url, key)

    def _on_fetch_oai_tts_voices_clicked(self) -> None:
        url = self.edit_oai_tts_url.text().strip()
        key = self.edit_oai_tts_key.text().strip()
        if not url:
            self.toast.warning("请先填写 OpenAI 兼容 TTS 的 Base URL")
            return
        self._flush_pending_autosaves()
        self.btn_fetch_oai_tts_voices.setEnabled(False)
        self.btn_fetch_oai_tts_voices.setText("获取中…")
        self.fetch_oai_voices_requested.emit(url, key)

    def _on_oai_instructions_changed(self) -> None:
        self._update_oai_adv_summary()
        self._schedule_tts_autosave()

    def _update_oai_adv_summary(self) -> None:
        tmpl = self.edit_oai_tts_instructions.text().strip()
        if tmpl:
            shown = tmpl if len(tmpl) <= 22 else tmpl[:20] + "…"
            self.card_oai_adv.set_summary(f"已启用 · {shown}")
        else:
            self.card_oai_adv.set_summary("未启用（不传 instructions）")

    def _on_oai_tts_channel_changed(self, name: str) -> None:
        if self._loading_ui or not name:
            return
        self._tts_autosave_timer.stop()
        ch = self.config_mgr.set_active_oai_tts_channel(name, save=True)
        if ch is None:
            return
        self._loading_ui = True
        try:
            self._apply_oai_tts_channel_fields(ch)
        finally:
            self._loading_ui = False
        self.append_log("INFO", f"已切换 OpenAI TTS 渠道：「{name}」（模型：{ch.get('model', '')}）")
        self.toast.success(f"已切换 TTS 渠道「{name}」")
        self.config_updated.emit()

    def _on_save_current_oai_tts_channel(self) -> None:
        self._tts_autosave_timer.stop()
        name = self.combo_oai_tts_channel.currentText().strip() or DEFAULT_CHANNEL_NAME
        payload = self._collect_oai_tts_channel_payload()
        self.config_mgr.save_oai_tts_channel(name, payload, set_active=True, save=True)
        self.append_log("INFO", f"已更新并保存 OpenAI TTS 渠道：「{name}」")
        self.toast.success(f"TTS 渠道「{name}」已保存")
        self.config_updated.emit()

    def _on_save_as_oai_tts_channel(self) -> None:
        new_name, ok = QInputDialog.getText(self, "另存为 OpenAI TTS 渠道", "请输入新 TTS 渠道名称：")
        if not ok:
            return
        new_name = new_name.strip()
        if not new_name:
            self.toast.warning("渠道名称不能为空")
            return
        self._tts_autosave_timer.stop()
        payload = self._collect_oai_tts_channel_payload()
        self.config_mgr.save_oai_tts_channel(new_name, payload, set_active=True, save=True)
        self._loading_ui = True
        try:
            if self.combo_oai_tts_channel.findText(new_name) < 0:
                self.combo_oai_tts_channel.addItem(new_name)
            self.combo_oai_tts_channel.setCurrentText(new_name)
        finally:
            self._loading_ui = False
        self.append_log("INFO", f"已新建并切换到 OpenAI TTS 渠道：「{new_name}」")
        self.toast.success(f"已另存为 TTS 渠道「{new_name}」")
        self.config_updated.emit()

    def _on_rename_oai_tts_channel(self) -> None:
        old_name = self.combo_oai_tts_channel.currentText().strip()
        if not old_name:
            return
        new_name, ok = QInputDialog.getText(
            self, "重命名 OpenAI TTS 渠道", f"将渠道「{old_name}」重命名为：", text=old_name
        )
        if not ok:
            return
        new_name = new_name.strip()
        if not new_name:
            self.toast.warning("渠道名称不能为空")
            return
        if new_name == old_name:
            return
        if new_name in self.config_mgr.get_oai_tts_channels():
            self.toast.warning(f"TTS 渠道「{new_name}」已存在，请换一个名称")
            return
        if self.config_mgr.rename_oai_tts_channel(old_name, new_name, save=True):
            self.combo_oai_tts_channel.blockSignals(True)
            idx = self.combo_oai_tts_channel.findText(old_name)
            if idx >= 0:
                self.combo_oai_tts_channel.setItemText(idx, new_name)
                self.combo_oai_tts_channel.setCurrentIndex(idx)
            self.combo_oai_tts_channel.blockSignals(False)
            self.append_log("INFO", f"已将 OpenAI TTS 渠道「{old_name}」重命名为「{new_name}」")
            self.toast.success(f"渠道已重命名为「{new_name}」")
            self.config_updated.emit()

    def _on_delete_oai_tts_channel(self) -> None:
        name = self.combo_oai_tts_channel.currentText().strip()
        if len(self.config_mgr.get_oai_tts_channels()) <= 1:
            self.toast.warning("至少保留一套 OpenAI TTS 渠道方案，无法删除最后一套")
            return
        reply = QMessageBox.question(
            self,
            "确认删除渠道",
            f"确定要删除 OpenAI TTS 渠道「{name}」吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._tts_autosave_timer.stop()
        if self.config_mgr.delete_oai_tts_channel(name, save=True):
            self.load_from_config()
            self.append_log("INFO", f"已删除 OpenAI TTS 渠道：「{name}」")
            self.toast.success(f"已删除 TTS 渠道「{name}」")
            self.config_updated.emit()

    def _on_save_tts(self) -> None:
        self._tts_autosave_timer.stop()
        self._volume_save_timer.stop()
        self._save_tts_fields_to_config()
        self.append_log("INFO", "已保存嘴巴配置到 config.json")
        self.toast.success("语音配置已保存")
        self.config_updated.emit()

    def _on_test_tts_clicked(self) -> None:
        self._tts_autosave_timer.stop()
        self._volume_save_timer.stop()
        self._save_tts_fields_to_config()
        self.config_updated.emit()
        text = self.edit_test_tts_text.text().strip()
        emo = self.edit_test_tts_emo.text().strip() or "俏皮调侃"
        if not text:
            self.toast.warning("请输入测试发声台词")
            return
        self.btn_test_tts.setEnabled(False)
        self.toast.info("正在合成试听语音…")
        self.test_tts_requested.emit(text, emo)

    def _populate_model_combo(self, combo: QComboBox, models: List[str], preserve_text: str) -> None:
        current = (preserve_text or "").strip()
        combo.blockSignals(True)
        combo.clear()
        if models:
            combo.addItems(models)
        if current:
            idx = combo.findText(current)
            if idx >= 0:
                combo.setCurrentIndex(idx)
            else:
                combo.setEditText(current)
        combo.blockSignals(False)

    def _restore_cached_models_for_combo(
        self,
        kind: str,
        base_url: str,
        combo: QComboBox,
        current_model: str,
    ) -> None:
        ep = normalize_openai_url(base_url, kind=kind)
        cached = self._models_cache.get((kind, ep.models_url), []) if ep.models_url else []
        self._populate_model_combo(combo, cached, current_model)

    def _restore_cached_voices_for_combo(self, base_url: str, current_voice: str) -> None:
        cache_key = get_openai_voices_cache_key(base_url)
        cached = self._oai_voices_cache.get(cache_key, []) if cache_key else []
        self._populate_model_combo(self.combo_oai_tts_voice, cached, current_voice)

    # ---------------------- 外观立绘管理（自适应网格卡片墙） ----------------------

    @staticmethod
    def _load_skin_pixmap(img_path: Path) -> QPixmap:
        if img_path.suffix.lower() == ".gif":
            mv = QMovie(str(img_path))
            mv.jumpToFrame(0)
            return mv.currentPixmap()
        return QPixmap(str(img_path))

    def _sync_skin_flow_height(self) -> None:
        if hasattr(self, "skin_flow_container"):
            self.skin_flow_container.sync_height()

    def refresh_skin_gallery(self) -> None:
        ensure_skins_seeded(ASSETS_DIR, SKINS_DIR)
        active_skin = str(self.config_mgr.get_section("pet").get("active_skin", "")).strip()

        self.skin_flow_container.flow.clear()
        self._skin_cards.clear()

        # 1. 内置默认小人 / 多状态目录卡片（不可删除）
        multi_pm = QPixmap()
        for ext in (".png", ".gif", ".webp"):
            p = ASSETS_DIR / f"idle{ext}"
            if p.is_file():
                multi_pm = self._load_skin_pixmap(p)
                break
        if multi_pm.isNull():
            multi_pm = render_builtin_mascot_pixmap(128)
        multi_card = SkinCard(
            skin_key="",
            display_name="内置小人 / 多状态目录",
            pixmap=multi_pm,
            active=(active_skin == ""),
            deletable=False,
            tooltip="默认展示内置 Q 版小人；若在 assets/ 放入 idle/talk/happy/think 等素材则按状态自动切换",
            theme=self._theme,
            parent=self.skin_flow_container,
        )
        multi_card.selected_clicked.connect(self._on_skin_card_selected)
        self.skin_flow_container.flow.addWidget(multi_card)
        self._skin_cards.append(multi_card)

        # 2. 内置默认立绘卡片（随发行版附带，不可删除）
        matched_selected = active_skin == ""
        for builtin_path in list_builtin_skin_files():
            tag = " [GIF]" if builtin_path.suffix.lower() == ".gif" else ""
            label = f"默认 · {builtin_path.stem}{tag}"
            skin_key = f"{BUILTIN_SKIN_PREFIX}{builtin_path.name}"
            is_active = skin_key == active_skin
            if is_active:
                matched_selected = True
            card = SkinCard(
                skin_key=skin_key,
                display_name=label,
                pixmap=self._load_skin_pixmap(builtin_path),
                active=is_active,
                deletable=False,
                tooltip=f"内置默认立绘：{builtin_path.name}",
                theme=self._theme,
                parent=self.skin_flow_container,
            )
            card.selected_clicked.connect(self._on_skin_card_selected)
            self.skin_flow_container.flow.addWidget(card)
            self._skin_cards.append(card)

        # 3. 用户自定义立绘库卡片
        for skin_path in list_skin_files(SKINS_DIR):
            tag = " [GIF]" if skin_path.suffix.lower() == ".gif" else ""
            label = f"{skin_path.stem}{tag}"
            is_active = skin_path.name == active_skin
            if is_active:
                matched_selected = True
            card = SkinCard(
                skin_key=skin_path.name,
                display_name=label,
                pixmap=self._load_skin_pixmap(skin_path),
                active=is_active,
                deletable=True,
                tooltip=f"{skin_path.name}\n路径：{skin_path}",
                theme=self._theme,
                parent=self.skin_flow_container,
            )
            card.selected_clicked.connect(self._on_skin_card_selected)
            card.delete_clicked.connect(self._on_delete_skin_card)
            self.skin_flow_container.flow.addWidget(card)
            self._skin_cards.append(card)

        if active_skin and not matched_selected:
            multi_card.set_active(True)

        QTimer.singleShot(0, self._sync_skin_flow_height)

    def _on_manual_refresh_skins(self) -> None:
        self.refresh_skin_gallery()
        self.toast.success(f"立绘库已刷新（共 {len(self._skin_cards)} 项）")

    def _on_skin_card_selected(self, skin_key: str) -> None:
        for card in self._skin_cards:
            card.set_active(card.skin_key == skin_key)
        self.config_mgr.update_section("pet", {"active_skin": skin_key}, save=True)
        self.skin_changed.emit(skin_key)
        if not skin_key:
            display = "内置小人 / 多状态目录"
        elif skin_key.startswith(BUILTIN_SKIN_PREFIX):
            display = f"默认 · {Path(skin_key[len(BUILTIN_SKIN_PREFIX):]).stem}"
        else:
            display = Path(skin_key).stem
        self.toast.success(f"已切换立绘「{display}」")

    def _on_import_skins(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "导入桌宠立绘（支持多选）",
            "",
            "图片与动图 (*.png *.gif *.webp);;所有文件 (*.*)",
        )
        if not files:
            return

        SKINS_DIR.mkdir(parents=True, exist_ok=True)
        imported: List[str] = []
        for raw_path in files:
            src = Path(raw_path)
            if not src.is_file() or src.suffix.lower() not in SUPPORTED_SKIN_EXTS:
                continue
            target = SKINS_DIR / src.name
            counter = 1
            while target.exists():
                target = SKINS_DIR / f"{src.stem}_{counter}{src.suffix}"
                counter += 1
            shutil.copy2(src, target)
            imported.append(target.name)

        if not imported:
            self.toast.warning("未导入有效立绘（仅支持 .png / .gif / .webp）")
            return

        first_skin = imported[0]
        self.config_mgr.update_section("pet", {"active_skin": first_skin}, save=True)
        self.refresh_skin_gallery()
        self.skin_changed.emit(first_skin)
        self.append_log("INFO", f"已导入 {len(imported)} 个立绘：{', '.join(imported)}，并切换至「{first_skin}」")
        self.toast.success(f"已导入 {len(imported)} 个立绘并切换至「{Path(first_skin).stem}」")

    def _on_delete_skin_card(self, skin_name: str) -> None:
        if not skin_name or skin_name.startswith(BUILTIN_SKIN_PREFIX):
            self.toast.info("内置默认立绘无法删除")
            return
        reply = QMessageBox.question(
            self,
            "确认删除立绘",
            f"确定要从立绘库永久删除「{skin_name}」吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        target = SKINS_DIR / skin_name
        try:
            if target.exists():
                target.unlink()
        except Exception as exc:
            self.toast.error(f"删除文件失败：{exc}")
            return

        active_skin = str(self.config_mgr.get_section("pet").get("active_skin", ""))
        if active_skin == skin_name:
            remaining = list_skin_files(SKINS_DIR)
            fallback = remaining[0].name if remaining else ""
            self.config_mgr.update_section("pet", {"active_skin": fallback}, save=True)
            self.skin_changed.emit(fallback)

        self.refresh_skin_gallery()
        self.append_log("INFO", f"已删除立绘：「{skin_name}」")
        self.toast.success(f"已删除立绘「{Path(skin_name).stem}」")

    def _on_pet_scale_slider_changed(self, value: int) -> None:
        self.lbl_pet_scale.setText(f"{value}%")
        if self._loading_ui:
            return
        self.pet_scale_changed.emit(int(value))
        self._scale_save_timer.start()

    def _on_reset_pet_scale(self) -> None:
        self._scale_save_timer.stop()
        self.slider_pet_scale.setValue(100)
        self.config_mgr.update_section("pet", {"scale_percent": 100}, save=True)
        self.pet_scale_changed.emit(100)
        self.toast.info("桌宠缩放已重置为 100%")

    # ---------------------- 监控日志交互 ----------------------

    def _set_log_filter(self, mode: str) -> None:
        self._log_filter_mode = "warn_error" if mode == "warn_error" else "all"
        is_all = self._log_filter_mode == "all"
        self.btn_filter_all.setProperty("selected", "true" if is_all else "false")
        self.btn_filter_warn.setProperty("selected", "false" if is_all else "true")
        _repolish(self.btn_filter_all)
        _repolish(self.btn_filter_warn)
        self._rerender_logs()

    def _matches_log_filter(self, lvl: str) -> bool:
        if self._log_filter_mode == "warn_error":
            return lvl in ("WARN", "ERROR")
        return True

    @staticmethod
    def _format_log_html(ts: str, lvl: str, message: str) -> str:
        color = _LOG_COLOR_MAP.get(lvl, "#E5E7EB")
        escaped = html.escape(message).replace("\n", "<br>")
        return (
            f'<span style="color:#71717A;">[{ts}]</span> '
            f'<span style="color:{color}; font-weight:700;">[{lvl}]</span> '
            f'<span style="color:#E4E4E7;">{escaped}</span>'
        )

    def _rerender_logs(self) -> None:
        self.log_view.clear()
        for ts, lvl, msg in self._log_entries:
            if self._matches_log_filter(lvl):
                self.log_view.appendHtml(self._format_log_html(ts, lvl, msg))
        if self.switch_autoscroll.isChecked():
            cursor = self.log_view.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.End)
            self.log_view.setTextCursor(cursor)

    def _on_copy_logs(self) -> None:
        QApplication.clipboard().setText(self.log_view.toPlainText())
        self.toast.success("当前日志已复制到剪贴板")

    def _on_clear_logs(self) -> None:
        self._log_entries.clear()
        self.log_view.clear()
        self.toast.info("日志已清空")

    def _on_reset_usage_clicked(self) -> None:
        reply = QMessageBox.question(
            self,
            "确认重置统计",
            "确定要清零「本次会话」和「今日累计」的 Token 消耗统计吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.reset_usage_requested.emit()
            self.toast.success("Token 消耗统计已清零")

    # ---------------------- 外部更新槽（100% 兼容 main.py） ----------------------

    def show_toast(self, message: str, level: str = "info", duration_ms: int = 2400) -> None:
        """供主控制器调用的轻量浮层提示（仅在控制台可见时展示，避免抢焦点）。"""
        if self.isVisible():
            self.toast.show(message, level=level, duration_ms=duration_ms)

    def set_pet_hidden_state(self, hidden: bool) -> None:
        self._pet_hidden = bool(hidden)
        if self._pet_hidden:
            self.btn_toggle_pet_visible.setText("👻 显示桌宠")
            self.btn_toggle_pet_visible.setToolTip("召回桌面小人并恢复隐藏前的自动看屏状态")
        else:
            self.btn_toggle_pet_visible.setText("🙈 隐藏桌宠")
            self.btn_toggle_pet_visible.setToolTip("隐藏桌面小人与气泡，并自动暂停后台看屏循环")
        self._update_status_dot_style()

    def set_runtime_status(self, status_text: str, paused: bool = False, busy: bool = False) -> None:
        self._runtime_paused = bool(paused)
        self._runtime_busy = bool(busy)
        self.lbl_status_text.setText(status_text)
        self._update_status_dot_style()

        # 静默同步侧边栏自动看屏开关，杜绝回环触发 toggle_pause_requested
        self._syncing_runtime = True
        try:
            self.switch_auto_watch.set_checked_instant(not self._runtime_paused)
        finally:
            self._syncing_runtime = False

    def update_usage_stats(self, stats: Dict[str, Any]) -> None:
        date_str = str(stats.get("date") or datetime.now().strftime("%Y-%m-%d"))
        session_b = stats.get("session") if isinstance(stats.get("session"), dict) else {}
        today_b = stats.get("today") if isinstance(stats.get("today"), dict) else {}
        self.kpi_session.set_title("本次会话消耗")
        self.kpi_session.update_bucket(session_b)
        self.kpi_today.set_title(f"今日累计消耗 · {date_str}")
        self.kpi_today.update_bucket(today_b)

    def show_fetched_models(self, kind: str, models: List[str], models_url: str, error_msg: str) -> None:
        is_tts = (kind or "").strip().lower() == "tts"
        btn = self.btn_fetch_oai_tts_models if is_tts else self.btn_fetch_brain_models
        combo = self.combo_oai_tts_model if is_tts else self.combo_brain_model
        label_name = "OpenAI TTS" if is_tts else "大脑 VLM"

        btn.setEnabled(True)
        btn.setText("🔄 获取模型")

        if error_msg:
            self.append_log("ERROR", f"[获取模型/{label_name}] {error_msg}")
            self.toast.error(f"获取 {label_name} 模型失败：{error_msg[:60]}")
            return

        if models_url:
            self._models_cache[("tts" if is_tts else "chat", models_url)] = list(models)
        current_text = combo.currentText().strip()
        self._populate_model_combo(combo, models, current_text)
        self.append_log(
            "INFO",
            f"[获取模型/{label_name}] 成功拉取 {len(models)} 个模型（来源：{models_url}）",
        )
        self.toast.success(f"成功获取 {len(models)} 个 {label_name} 模型")
        if self.isVisible():
            combo.setFocus()
            combo.showPopup()

    def show_fetched_oai_voices(
        self,
        voices: List[str],
        source_url: str,
        cache_key: str,
        used_fallback: bool,
        message: str,
        ok: bool,
    ) -> None:
        self.btn_fetch_oai_tts_voices.setEnabled(True)
        self.btn_fetch_oai_tts_voices.setText("🔄 获取音色")

        if not ok:
            self.append_log("ERROR", f"[获取音色/OpenAI TTS] {message}")
            self.toast.error(f"获取音色失败：{message[:64]}")
            return

        if cache_key and voices:
            self._oai_voices_cache[cache_key] = list(voices)

        current_text = self.combo_oai_tts_voice.currentText().strip()
        self._populate_model_combo(self.combo_oai_tts_voice, voices, current_text)

        if used_fallback:
            note = message or "该接口未提供音色列表，已填入 OpenAI 通用音色，也可直接手动输入"
            self.append_log("INFO", f"[获取音色/OpenAI TTS] {note}（共 {len(voices)} 个通用音色）")
            self.toast.info(note, duration_ms=3200)
        else:
            self.append_log(
                "INFO",
                f"[获取音色/OpenAI TTS] 成功获取 {len(voices)} 个音色（来源：{source_url}）",
            )
            self.toast.success(f"成功获取 {len(voices)} 个音色")

        if self.isVisible():
            self.combo_oai_tts_voice.setFocus()
            self.combo_oai_tts_voice.showPopup()

    def show_windows_voices(self, voices: List[Any], error_msg: str, silent: bool = False) -> None:
        self.btn_refresh_win_voices.setEnabled(True)
        self.btn_refresh_win_voices.setText("🔄 刷新系统音色")

        if error_msg:
            if not silent:
                self.append_log("ERROR", f"[系统音色] {error_msg}")
                self.toast.error(f"刷新系统音色失败：{error_msg[:60]}")
            return

        current_voice = str(self.combo_win_voice.currentData() or "").strip()
        self.combo_win_voice.blockSignals(True)
        self.combo_win_voice.clear()
        self.combo_win_voice.addItem(WIN_AUTO_VOICE_LABEL, "")
        names: List[str] = []
        for item in voices:
            if isinstance(item, dict):
                v_name = str(item.get("name") or "").strip()
                v_culture = str(item.get("culture") or "").strip()
            else:
                v_name = str(getattr(item, "name", item) or "").strip()
                v_culture = str(getattr(item, "culture", "") or "").strip()
            if not v_name:
                continue
            names.append(v_name)
            label = f"{v_name} ({v_culture})" if v_culture else v_name
            self.combo_win_voice.addItem(label, v_name)

        idx = self.combo_win_voice.findData(current_voice)
        if idx >= 0:
            self.combo_win_voice.setCurrentIndex(idx)
        elif current_voice:
            self.combo_win_voice.addItem(f"{current_voice}（未在本机检测到）", current_voice)
            self.combo_win_voice.setCurrentIndex(self.combo_win_voice.count() - 1)
        else:
            self.combo_win_voice.setCurrentIndex(0)
        self.combo_win_voice.blockSignals(False)

        if not silent:
            self.append_log(
                "TTS",
                f"[系统音色] 发现 {len(names)} 个本机 Windows 语音：{', '.join(names) or '无'}",
            )
            if names:
                self.toast.success(f"已刷新本机系统音色（共 {len(names)} 个）")
            else:
                self.toast.warning("未检测到已启用的 Windows 系统语音包")
        elif names:
            self.append_log("TTS", f"已自动检测本机 Windows 系统语音（共 {len(names)} 个）：{', '.join(names)}")

    def show_vision_test_result(self, text: str) -> None:
        self.btn_test_vision.setEnabled(True)
        self.vision_result_box.setPlainText(text)
        if text.startswith("测试成功"):
            self.toast.success("识图测试成功")
        else:
            self.toast.error("识图测试失败，请查看详情")

    def finish_tts_test(self) -> None:
        self.btn_test_tts.setEnabled(True)

    def update_memory_count(self, total_cached: int, limit: int) -> None:
        self._cached_memory_total = max(0, int(total_cached))
        shown_limit = int(self.spin_memory_size.value()) if not self._loading_ui else max(0, int(limit))
        used = min(self._cached_memory_total, shown_limit) if shown_limit > 0 else 0
        self.lbl_memory_count.setText(f"已缓存 {used} / {shown_limit} 轮")
        self._update_watch_summary()

    def append_log(self, level: str, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        lvl = (level or "INFO").upper()
        self._log_entries.append((ts, lvl, message))
        if not self._matches_log_filter(lvl):
            return
        self.log_view.appendHtml(self._format_log_html(ts, lvl, message))
        if self.switch_autoscroll.isChecked():
            cursor = self.log_view.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.End)
            self.log_view.setTextCursor(cursor)
