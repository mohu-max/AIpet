"""后台控制台窗口（AIpet）：Cherry Studio / Fluent 现代侧边栏双主题架构。"""

from __future__ import annotations

import html
import shutil
import webbrowser
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Tuple

from PySide6.QtCore import QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QCloseEvent,
    QDesktopServices,
    QIcon,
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

from aliyun_voice_dialog import AliyunVoiceDialog
from config import (
    ALIYUN_TTS_FORMATS,
    ALIYUN_TTS_LANGUAGE_HINTS,
    ALIYUN_TTS_MODELS,
    ALIYUN_TTS_PRESET_VOICES,
    ALIYUN_TTS_RATE_MAX,
    ALIYUN_TTS_RATE_MIN,
    ALIYUN_TTS_REGION_BEIJING,
    ALIYUN_TTS_REGION_CUSTOM,
    ALIYUN_TTS_REGION_FRANKFURT,
    ALIYUN_TTS_REGION_SINGAPORE,
    ALIYUN_TTS_SAMPLE_RATES,
    ALIYUN_TTS_TIMEOUT_MAX,
    ALIYUN_TTS_TIMEOUT_MIN,
    APP_NAME,
    APP_VERSION,
    ASSETS_DIR,
    BUNDLE_DIR,
    ConfigManager,
    DEFAULT_ALIYUN_TTS_TIMEOUT_SEC,
    DEFAULT_CHANNEL_NAME,
    DEFAULT_FORMAT_PROMPT,
    DEFAULT_OAI_TTS_TIMEOUT_SEC,
    DEFAULT_PRESET_PROMPT,
    OAI_TTS_EMOTION_MODE_INSTRUCTIONS,
    OAI_TTS_EMOTION_MODE_PREFIX,
    OAI_TTS_TIMEOUT_MAX,
    OAI_TTS_TIMEOUT_MIN,
    PET_SCALE_MAX,
    PET_SCALE_MIN,
    REASONING_EFFORT_OPTIONS,
    SKINS_DIR,
    TTS_ENGINE_ALIYUN,
    TTS_ENGINE_OPENAI,
    TTS_ENGINE_OPTIONS,
    TTS_ENGINE_WINDOWS,
    aliyun_model_has_no_system_voices,
    get_aliyun_system_voice_ids,
    get_aliyun_system_voices,
    is_aliyun_voice_incompatible_system_voice,
    normalize_oai_emotion_mode,
)
from i18n import LANG_EN, LANG_ZH, TRANSLATIONS, get_language, normalize_language, set_language, t
from pet_window import (
    BUILTIN_SKIN_PREFIX,
    SUPPORTED_SKIN_EXTS,
    ensure_skins_seeded,
    list_builtin_skin_files,
    list_skin_files,
    render_builtin_mascot_pixmap,
)
from siliconflow_voice_dialog import SiliconFlowVoiceDialog
from ui_theme import (
    THEME_DARK,
    THEME_LIGHT,
    apply_win11_titlebar_theme,
    build_stylesheet,
    get_palette,
    normalize_theme_name,
)
from ui_widgets import (
    AutoHeightStackedWidget,
    CollapsibleCard,
    FlowContainer,
    KpiCard,
    SectionCard,
    SkinCard,
    ToastManager,
    ToggleSwitch,
    install_wheel_guard,
)
from update_checker import UpdateCheckResult
from url_utils import (
    AliyunCustomVoiceItem,
    SILICONFLOW_DEFAULT_TTS_MODEL,
    SILICONFLOW_PRESET_VOICE_NAMES,
    build_aliyun_customization_endpoint,
    build_siliconflow_preset_voices,
    format_aliyun_endpoint_preview,
    format_endpoint_preview,
    get_openai_voices_cache_key,
    is_siliconflow_url,
    normalize_openai_url,
)

_NAV_KEYS = [
    ("nav.persona", "nav.persona.title", "nav.persona.sub"),
    ("nav.brain", "nav.brain.title", "nav.brain.sub"),
    ("nav.tts", "nav.tts.title", "nav.tts.sub"),
    ("nav.skins", "nav.skins.title", "nav.skins.sub"),
    ("nav.logs", "nav.logs.title", "nav.logs.sub"),
]

_LOG_COLOR_MAP = {
    "INFO": "#93C5FD",
    "CHAT": "#A5B4FC",
    "VLM": "#86EFAC",
    "TTS": "#FDE68A",
    "WARN": "#FDBA74",
    "ERROR": "#FCA5A5",
    "SUCCESS": "#4ADE80",
}

_FORM_LABEL_WIDTH = 108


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
    fetch_oai_voices_requested = Signal(str, str, str)   # (base_url, api_key, model)
    fetch_aliyun_voices_requested = Signal(str, str, str, str)  # (region, workspace_id, custom_url, api_key)
    refresh_win_voices_requested = Signal()
    reset_usage_requested = Signal()
    test_tts_requested = Signal(str, str)           # (text, emotion)
    volume_changed = Signal(int)                    # (0~100)
    skin_changed = Signal(str)                      # (skin filename or "")
    pet_scale_changed = Signal(int)                 # (30~400)
    minimized_to_tray = Signal()
    language_changed = Signal(str)                  # ("zh" | "en")
    check_updates_requested = Signal()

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
        self._last_usage_date: str = datetime.now().strftime("%Y-%m-%d")

        # 版本更新状态
        self._update_state: str = "idle"  # "idle" | "checking" | "latest" | "available"
        self._last_update_result: Optional[UpdateCheckResult] = None

        # 人设脏状态跟踪（避免切换预设时误丢未保存改动）
        self._current_preset_name = ""
        self._persona_saved_text = ""
        self._persona_dirty = False

        # 内存级模型/音色缓存与结构化日志缓冲（不写入 config.json，防止配置文件膨胀）
        self._models_cache: Dict[Tuple[str, str], List[str]] = {}
        self._oai_voices_cache: Dict[str, List[str]] = {}
        self._oai_voice_labels: Dict[str, str] = {}
        self._last_oai_tts_model: str = ""
        self._ali_custom_voices_cache: Dict[str, List[AliyunCustomVoiceItem]] = {}
        self._last_ali_tts_model: str = ""
        self._log_entries: Deque[Tuple[str, str, str]] = deque(maxlen=2000)
        self._log_filter_mode: str = "all"  # "all" | "warn_error"

        # 主题、语言与可动态换肤的自定义控件注册表
        ui_cfg = self.config_mgr.get_section("ui")
        self._theme: str = normalize_theme_name(ui_cfg.get("theme", THEME_LIGHT))
        self._lang: str = set_language(ui_cfg.get("language", LANG_ZH))
        self._toggles: List[ToggleSwitch] = []
        self._skin_cards: List[SkinCard] = []
        self._nav_buttons: List[QPushButton] = []
        self._page_headers: List[Tuple[QLabel, QLabel]] = []
        self._active_tts_engine: str = TTS_ENGINE_WINDOWS
        self._tts_engine_ids: List[str] = [eng_id for eng_id, _ in TTS_ENGINE_OPTIONS]
        self._win_voices_list: List[Tuple[str, str]] = []  # (name, culture)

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

        self._app_icon = self._load_app_icon()
        if not self._app_icon.isNull():
            self.setWindowIcon(self._app_icon)

        self.setWindowTitle(t("window.title", app_name=APP_NAME))
        self.resize(1040, 740)
        self.setMinimumSize(860, 600)

        self._build_ui()
        self.toast = ToastManager(self)

        # 全局 Ctrl+S 快捷键：保存当前页
        self._shortcut_save = QShortcut(QKeySequence("Ctrl+S"), self)
        self._shortcut_save.activated.connect(self._on_ctrl_s)

        self._apply_theme(self._theme, persist=False, show_toast=False)
        self.load_from_config()
        self.retranslate_ui()
        self.switch_page(0)

    # ---------------------- 控件构造辅助 ----------------------

    @staticmethod
    def _load_app_icon() -> QIcon:
        for candidate in (
            ASSETS_DIR / "app_icon.ico",
            BUNDLE_DIR / "assets" / "app_icon.ico",
        ):
            if candidate.is_file():
                ico = QIcon(str(candidate))
                if not ico.isNull():
                    return ico
        return QIcon()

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

    def _build_page_header(self, title: str, subtitle: str) -> Tuple[QWidget, QHBoxLayout]:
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

        self._page_headers.append((lbl_t, lbl_s))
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

    # ---------------------- 主题与语言热切换 ----------------------

    def _update_theme_toggle_text(self) -> None:
        if self._theme == THEME_DARK:
            self.btn_theme_toggle.setText(t("sidebar.theme_light"))
            self.btn_theme_toggle.setToolTip(t("sidebar.theme_tip_to_light"))
        else:
            self.btn_theme_toggle.setText(t("sidebar.theme_dark"))
            self.btn_theme_toggle.setToolTip(t("sidebar.theme_tip_to_dark"))

    def _apply_theme(self, theme: str, persist: bool = True, show_toast: bool = False) -> None:
        norm = normalize_theme_name(theme)
        self._theme = norm
        self.setStyleSheet(build_stylesheet(norm))

        for sw in self._toggles:
            sw.apply_theme(norm)
        for card in self._skin_cards:
            card.set_theme(norm)

        self._update_status_dot_style()
        self._update_theme_toggle_text()

        if self.isVisible():
            apply_win11_titlebar_theme(int(self.winId()), norm == THEME_DARK)

        if persist:
            self.config_mgr.update_section("ui", {"theme": norm}, save=True)
        if show_toast:
            self.toast.info(t("toast.theme_dark") if norm == THEME_DARK else t("toast.theme_light"))

    def _on_toggle_theme(self) -> None:
        next_theme = THEME_LIGHT if self._theme == THEME_DARK else THEME_DARK
        self._apply_theme(next_theme, persist=True, show_toast=True)

    def _apply_language(self, lang: str, persist: bool = True, show_toast: bool = False) -> None:
        prev_lang = self._lang
        norm = set_language(lang)
        self._lang = norm

        # 若测试发声输入框仍是旧语言默认示例文案，则顺带同步；用户自定义内容绝不覆盖
        prev_default_text = TRANSLATIONS.get(prev_lang, {}).get("tts.test_text_default", "")
        prev_default_emo = TRANSLATIONS.get(prev_lang, {}).get("tts.test_emo_default", "")
        if self.edit_test_tts_text.text().strip() == prev_default_text:
            self.edit_test_tts_text.setText(t("tts.test_text_default"))
        if self.edit_test_tts_emo.text().strip() == prev_default_emo:
            self.edit_test_tts_emo.setText(t("tts.test_emo_default"))

        self.retranslate_ui()
        if persist:
            self.config_mgr.update_section("ui", {"language": norm}, save=True)
        self.language_changed.emit(norm)
        if show_toast:
            self.toast.info(t("toast.lang_switched"))

    def _on_toggle_language(self) -> None:
        next_lang = LANG_EN if self._lang == LANG_ZH else LANG_ZH
        self._apply_language(next_lang, persist=True, show_toast=True)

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
        sidebar.setFixedWidth(208)

        lay = QVBoxLayout(sidebar)
        lay.setContentsMargins(14, 14, 14, 16)
        lay.setSpacing(10)

        # 1. 顶部品牌（与安卓版/exe 同款圆角靛蓝图标）与状态绿点
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(2, 0, 2, 0)
        brand_row.setSpacing(9)

        self.lbl_brand_icon = QLabel()
        self.lbl_brand_icon.setFixedSize(30, 30)
        self.lbl_brand_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if not self._app_icon.isNull():
            brand_pm = self._app_icon.pixmap(QSize(60, 60)).scaled(
                30,
                30,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.lbl_brand_icon.setPixmap(brand_pm)
        brand_row.addWidget(self.lbl_brand_icon, 0, Qt.AlignmentFlag.AlignVCenter)

        brand_col = QVBoxLayout()
        brand_col.setContentsMargins(0, 0, 0, 0)
        brand_col.setSpacing(1)

        lbl_brand = QLabel(APP_NAME)
        lbl_brand.setObjectName("BrandTitle")
        brand_col.addWidget(lbl_brand)

        self.lbl_brand_sub = QLabel(t("sidebar.brand_sub"))
        self.lbl_brand_sub.setObjectName("BrandSub")
        brand_col.addWidget(self.lbl_brand_sub)
        brand_row.addLayout(brand_col, 1)
        lay.addLayout(brand_row)

        status_pill = QFrame()
        status_pill.setObjectName("StatusPill")
        sp_row = QHBoxLayout(status_pill)
        sp_row.setContentsMargins(10, 6, 10, 6)
        sp_row.setSpacing(7)

        self.lbl_status_dot = QLabel()
        self.lbl_status_dot.setFixedSize(8, 8)
        sp_row.addWidget(self.lbl_status_dot)

        self.lbl_status_text = QLabel(t("status.idle"))
        self.lbl_status_text.setObjectName("StatusText")
        self.lbl_status_text.setWordWrap(True)
        sp_row.addWidget(self.lbl_status_text, 1)
        lay.addWidget(status_pill)

        # 2. 中部 5 个圆角导航按钮
        nav_col = QVBoxLayout()
        nav_col.setContentsMargins(0, 2, 0, 0)
        nav_col.setSpacing(3)

        self._nav_buttons.clear()
        for idx, (nav_key, _, _) in enumerate(_NAV_KEYS):
            btn = QPushButton(t(nav_key))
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
        q_lay.setContentsMargins(10, 10, 10, 10)
        q_lay.setSpacing(7)

        watch_row = QHBoxLayout()
        watch_row.setContentsMargins(2, 0, 0, 0)
        self.lbl_auto_watch = QLabel(t("sidebar.auto_watch"))
        self.lbl_auto_watch.setObjectName("QuickLabel")
        watch_row.addWidget(self.lbl_auto_watch)
        watch_row.addStretch(1)

        self.switch_auto_watch = self._register_toggle(checked=True)
        self.switch_auto_watch.setToolTip(t("sidebar.auto_watch_tip"))
        self.switch_auto_watch.toggled.connect(self._on_auto_watch_switch_toggled)
        watch_row.addWidget(self.switch_auto_watch)
        q_lay.addLayout(watch_row)

        self.btn_quick_roast = _set_btn_variant(QPushButton(t("sidebar.quick_roast")), "primary")
        self.btn_quick_roast.setToolTip(t("sidebar.quick_roast_tip"))
        self.btn_quick_roast.clicked.connect(self._on_quick_roast_clicked)
        q_lay.addWidget(self.btn_quick_roast)

        self.btn_toggle_pet_visible = _set_btn_variant(QPushButton(t("sidebar.hide_pet")), "secondary")
        self.btn_toggle_pet_visible.setToolTip(t("sidebar.hide_pet_tip"))
        self.btn_toggle_pet_visible.clicked.connect(self.toggle_pet_visibility_requested.emit)
        q_lay.addWidget(self.btn_toggle_pet_visible)

        self.btn_summon_pet = _set_btn_variant(QPushButton(t("sidebar.summon_pet")), "ghost")
        self.btn_summon_pet.setToolTip(t("sidebar.summon_pet_tip"))
        self.btn_summon_pet.clicked.connect(self._on_summon_pet_clicked)
        q_lay.addWidget(self.btn_summon_pet)

        lay.addWidget(quick_box)

        # 4. 最底端主题切换 + 中/EN 语言切换同行紧凑双按钮（预留充足底边距防裁切）
        bottom_row = QHBoxLayout()
        bottom_row.setContentsMargins(0, 2, 0, 0)
        bottom_row.setSpacing(6)

        self.btn_theme_toggle = _set_btn_variant(QPushButton(t("sidebar.theme_dark")), "ghost")
        self.btn_theme_toggle.setProperty("compactFooter", "true")
        self.btn_theme_toggle.setFixedHeight(32)
        self.btn_theme_toggle.clicked.connect(self._on_toggle_theme)
        bottom_row.addWidget(self.btn_theme_toggle, 1)

        self.btn_lang_toggle = _set_btn_variant(QPushButton(t("sidebar.lang_btn")), "ghost")
        self.btn_lang_toggle.setProperty("compactFooter", "true")
        self.btn_lang_toggle.setFixedHeight(32)
        self.btn_lang_toggle.setToolTip(t("sidebar.lang_tip"))
        self.btn_lang_toggle.clicked.connect(self._on_toggle_language)
        bottom_row.addWidget(self.btn_lang_toggle, 1)

        lay.addLayout(bottom_row)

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

        header, _ = self._build_page_header(t(_NAV_KEYS[0][1]), t(_NAV_KEYS[0][2]))
        root.addWidget(header)

        split = QHBoxLayout()
        split.setSpacing(14)

        # 左栏：人设卡片列表
        self.card_persona_list = SectionCard(t("persona.saved_list"))
        self.card_persona_list.setFixedWidth(220)

        self.btn_new_preset = _set_btn_variant(QPushButton(t("persona.new_btn")), "primary")
        self.btn_new_preset.setToolTip(t("persona.new_btn_tip"))
        self.btn_new_preset.clicked.connect(self._on_new_preset)
        self.card_persona_list.body_layout.addWidget(self.btn_new_preset)

        self.list_presets = QListWidget()
        self.list_presets.setObjectName("PersonaList")
        self.list_presets.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_presets.itemClicked.connect(self._on_preset_item_clicked)
        self.card_persona_list.body_layout.addWidget(self.list_presets, 1)

        left_actions = QHBoxLayout()
        left_actions.setSpacing(6)
        self.btn_rename_preset = _set_btn_variant(QPushButton(t("common.rename")), "secondary")
        self.btn_rename_preset.clicked.connect(self._on_rename_preset)
        left_actions.addWidget(self.btn_rename_preset, 1)

        self.btn_del_preset = _set_btn_variant(QPushButton(t("common.delete")), "danger")
        self.btn_del_preset.clicked.connect(self._on_delete_preset)
        left_actions.addWidget(self.btn_del_preset, 1)
        self.card_persona_list.body_layout.addLayout(left_actions)

        split.addWidget(self.card_persona_list)

        # 右栏：沉浸式 System Prompt 编辑器 + 底部输出格式附加模板卡片
        right_col = QVBoxLayout()
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(12)

        right_card = SectionCard()
        editor_top = QHBoxLayout()
        editor_top.setContentsMargins(0, 0, 0, 0)
        editor_top.setSpacing(8)

        self.lbl_editor_preset_name = QLabel(t("persona.current_fallback"))
        self.lbl_editor_preset_name.setObjectName("CardTitle")
        editor_top.addWidget(self.lbl_editor_preset_name)

        self.lbl_persona_state = QLabel(t("persona.state_saved"))
        self.lbl_persona_state.setObjectName("SavedBadge")
        editor_top.addWidget(self.lbl_persona_state)

        self.lbl_prompt_chars = QLabel(t("persona.char_count", count=0))
        self.lbl_prompt_chars.setObjectName("HintLabel")
        editor_top.addWidget(self.lbl_prompt_chars)
        editor_top.addStretch(1)

        self.btn_clone_preset = _set_btn_variant(QPushButton(t("common.save_as")), "secondary")
        self.btn_clone_preset.setToolTip(t("persona.clone_tip"))
        self.btn_clone_preset.clicked.connect(self._on_save_as_preset)
        editor_top.addWidget(self.btn_clone_preset)

        self.btn_save_preset = _set_btn_variant(QPushButton(t("persona.save_btn")), "primary")
        self.btn_save_preset.setToolTip(t("persona.save_btn_tip"))
        self.btn_save_preset.clicked.connect(self._on_save_current_preset)
        editor_top.addWidget(self.btn_save_preset)
        right_card.body_layout.addLayout(editor_top)

        self.lbl_persona_hint = QLabel(t("persona.hint"))
        self.lbl_persona_hint.setObjectName("HintLabel")
        self.lbl_persona_hint.setWordWrap(True)
        right_card.body_layout.addWidget(self.lbl_persona_hint)

        self.edit_prompt = QPlainTextEdit()
        self.edit_prompt.setPlaceholderText(t("persona.placeholder"))
        self.edit_prompt.textChanged.connect(self._on_prompt_text_changed)
        right_card.body_layout.addWidget(self.edit_prompt, 1)

        right_col.addWidget(right_card, 1)

        # 输出格式要求附加开关与可自定义模板（折叠卡片，默认折叠保持编辑区宽敞）
        self.card_format_prompt = CollapsibleCard(
            t("persona.format_card_title"),
            expanded=False,
            parent=page,
        )
        self.switch_append_format = self._register_toggle(checked=True)
        self.switch_append_format.setToolTip(t("persona.format_switch_tip"))
        self.switch_append_format.toggled.connect(self._on_append_format_toggled)
        self.card_format_prompt.add_header_widget(self.switch_append_format)

        fmt_top = QHBoxLayout()
        fmt_top.setContentsMargins(0, 0, 0, 0)
        fmt_top.setSpacing(8)
        self.lbl_format_hint = QLabel(t("persona.format_hint"))
        self.lbl_format_hint.setObjectName("HintLabel")
        self.lbl_format_hint.setWordWrap(True)
        fmt_top.addWidget(self.lbl_format_hint, 1)

        self.btn_reset_format_prompt = _set_btn_variant(QPushButton(t("persona.format_reset_btn")), "secondary")
        self.btn_reset_format_prompt.clicked.connect(self._on_reset_format_prompt)
        fmt_top.addWidget(self.btn_reset_format_prompt)
        self.card_format_prompt.body_layout.addLayout(fmt_top)

        self.edit_format_prompt = QPlainTextEdit()
        self.edit_format_prompt.setFixedHeight(92)
        self.edit_format_prompt.setPlaceholderText(t("persona.format_placeholder"))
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

        header, _ = self._build_page_header(t(_NAV_KEYS[1][1]), t(_NAV_KEYS[1][2]))
        layout.addWidget(header)

        # 卡片 1：API 渠道方案管理
        self.card_brain_ch = SectionCard(t("brain.ch_card_title"), t("brain.ch_card_sub"))
        ch_row = QHBoxLayout()
        ch_row.setSpacing(8)
        self.lbl_brain_channel = _make_field_label(t("brain.field_channel"))
        ch_row.addWidget(self.lbl_brain_channel)

        self.combo_brain_channel = QComboBox()
        self.combo_brain_channel.setMinimumWidth(180)
        install_wheel_guard(self.combo_brain_channel)
        self.combo_brain_channel.currentTextChanged.connect(self._on_brain_channel_changed)
        ch_row.addWidget(self.combo_brain_channel, 1)

        self.btn_save_bch = _set_btn_variant(QPushButton(t("common.save_current")), "secondary")
        self.btn_save_bch.setToolTip(t("brain.btn_save_ch_tip"))
        self.btn_save_bch.clicked.connect(self._on_save_current_brain_channel)
        ch_row.addWidget(self.btn_save_bch)

        self.btn_new_bch = _set_btn_variant(QPushButton(t("common.save_as")), "secondary")
        self.btn_new_bch.clicked.connect(self._on_save_as_brain_channel)
        ch_row.addWidget(self.btn_new_bch)

        self.btn_rename_bch = _set_btn_variant(QPushButton(t("common.rename")), "secondary")
        self.btn_rename_bch.setToolTip(t("brain.btn_rename_ch_tip"))
        self.btn_rename_bch.clicked.connect(self._on_rename_brain_channel)
        ch_row.addWidget(self.btn_rename_bch)

        self.btn_del_bch = _set_btn_variant(QPushButton(t("common.delete")), "danger")
        self.btn_del_bch.clicked.connect(self._on_delete_brain_channel)
        ch_row.addWidget(self.btn_del_bch)
        self.card_brain_ch.body_layout.addLayout(ch_row)
        layout.addWidget(self.card_brain_ch)

        # 卡片 2：接口与模型配置
        self.card_brain_api = SectionCard(t("brain.api_card_title"), t("brain.api_card_sub"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(11)
        grid.setColumnStretch(1, 1)

        # Row 0: Base URL + 实时预览
        url_col = QVBoxLayout()
        url_col.setSpacing(4)
        self.edit_base_url = QLineEdit()
        self.edit_base_url.setPlaceholderText(t("brain.url_placeholder"))
        self.edit_base_url.textChanged.connect(self._update_brain_url_preview)
        url_col.addWidget(self.edit_base_url)

        self.lbl_brain_url_preview = QLabel("")
        self.lbl_brain_url_preview.setObjectName("UrlPreviewLabel")
        self.lbl_brain_url_preview.setWordWrap(True)
        self.lbl_brain_url_preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        url_col.addWidget(self.lbl_brain_url_preview)

        self.lbl_brain_base_url = _make_field_label(t("brain.field_base_url"))
        grid.addWidget(self.lbl_brain_base_url, 0, 0, Qt.AlignmentFlag.AlignTop)
        grid.addLayout(url_col, 0, 1)

        # Row 1: API Key + 小眼睛
        key_row = QHBoxLayout()
        key_row.setSpacing(8)
        self.edit_api_key = QLineEdit()
        self.edit_api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit_api_key.setPlaceholderText("sk-...")
        key_row.addWidget(self.edit_api_key, 1)

        self.btn_toggle_key = _set_btn_variant(QPushButton(t("common.show")), "secondary")
        self.btn_toggle_key.setCheckable(True)
        self.btn_toggle_key.setFixedWidth(86)
        self.btn_toggle_key.toggled.connect(self._on_toggle_key_visibility)
        key_row.addWidget(self.btn_toggle_key)

        self.lbl_brain_api_key = _make_field_label(t("brain.field_api_key"))
        grid.addWidget(self.lbl_brain_api_key, 1, 0)
        grid.addLayout(key_row, 1, 1)

        # Row 2: Model 名称 + 获取模型
        model_row = QHBoxLayout()
        model_row.setSpacing(8)
        self.combo_brain_model = self._make_searchable_model_combo(t("brain.model_placeholder"))
        self.combo_brain_model.activated.connect(lambda _: self._schedule_brain_autosave())
        model_row.addWidget(self.combo_brain_model, 1)

        self.btn_fetch_brain_models = _set_btn_variant(QPushButton(t("common.fetch_models")), "secondary")
        self.btn_fetch_brain_models.setToolTip(t("brain.fetch_models_tip"))
        self.btn_fetch_brain_models.clicked.connect(self._on_fetch_brain_models_clicked)
        model_row.addWidget(self.btn_fetch_brain_models)

        self.lbl_brain_model = _make_field_label(t("brain.field_model"))
        grid.addWidget(self.lbl_brain_model, 2, 0)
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
        self.lbl_brain_think = QLabel(t("brain.field_thinking"))
        self.lbl_brain_think.setObjectName("FieldLabel")
        temp_row.addWidget(self.lbl_brain_think)

        self.switch_thinking_mode = self._register_toggle(checked=False)
        self.switch_thinking_mode.setToolTip(t("brain.thinking_tip"))
        self.switch_thinking_mode.toggled.connect(self._on_thinking_mode_toggled)
        temp_row.addWidget(self.switch_thinking_mode)

        self.lbl_thinking_state = QLabel(t("brain.thinking_off"))
        self.lbl_thinking_state.setObjectName("HintLabel")
        self.lbl_thinking_state.setFixedWidth(48)
        temp_row.addWidget(self.lbl_thinking_state)

        temp_row.addSpacing(6)
        self.lbl_reasoning_effort = QLabel(t("brain.field_effort"))
        self.lbl_reasoning_effort.setObjectName("FieldLabel")
        temp_row.addWidget(self.lbl_reasoning_effort)

        self.combo_reasoning_effort = QComboBox()
        for val, _ in REASONING_EFFORT_OPTIONS:
            self.combo_reasoning_effort.addItem(t(f"brain.effort_{val}"), val)
        self.combo_reasoning_effort.setFixedWidth(134)
        install_wheel_guard(self.combo_reasoning_effort)
        self.combo_reasoning_effort.currentIndexChanged.connect(lambda _: self._schedule_brain_autosave())
        temp_row.addWidget(self.combo_reasoning_effort)
        temp_row.addStretch(1)

        self.lbl_brain_temp = _make_field_label(t("brain.field_temp"))
        grid.addWidget(self.lbl_brain_temp, 3, 0)
        grid.addLayout(temp_row, 3, 1)

        self.card_brain_api.body_layout.addLayout(grid)

        # 操作栏
        act_row = QHBoxLayout()
        act_row.setSpacing(10)
        self.btn_save_brain = _set_btn_variant(QPushButton(t("brain.btn_save")), "primary")
        self.btn_save_brain.setToolTip(t("brain.btn_save_tip"))
        self.btn_save_brain.clicked.connect(self._on_save_brain)
        act_row.addWidget(self.btn_save_brain)

        self.btn_test_vision = _set_btn_variant(QPushButton(t("brain.btn_test")), "secondary")
        self.btn_test_vision.setToolTip(t("brain.btn_test_tip"))
        self.btn_test_vision.clicked.connect(self._on_test_vision_clicked)
        act_row.addWidget(self.btn_test_vision)
        act_row.addStretch(1)
        self.card_brain_api.body_layout.addLayout(act_row)

        self.vision_result_box = QPlainTextEdit()
        self.vision_result_box.setReadOnly(True)
        self.vision_result_box.setMaximumHeight(124)
        self.vision_result_box.setPlaceholderText(t("brain.test_placeholder"))
        self.card_brain_api.body_layout.addWidget(self.vision_result_box)
        layout.addWidget(self.card_brain_api)

        # 卡片 3：折叠式看屏循环与画面变化检测设置
        self.card_watch_adv = CollapsibleCard(t("brain.adv_card_title"), expanded=False)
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
        self.spin_interval.setSuffix(t("common.unit_sec"))
        self.spin_interval.setFixedWidth(92)
        install_wheel_guard(self.spin_interval)
        self.slider_interval.valueChanged.connect(self.spin_interval.setValue)
        self.spin_interval.valueChanged.connect(self.slider_interval.setValue)
        self.spin_interval.valueChanged.connect(self._on_watch_param_changed)
        iv_row.addWidget(self.slider_interval, 1)
        iv_row.addWidget(self.spin_interval)
        self.lbl_watch_interval = _make_field_label(t("brain.field_interval"))
        w_grid.addWidget(self.lbl_watch_interval, 0, 0)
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

        self.lbl_watch_jq = QLabel(t("brain.field_jpeg"))
        self.lbl_watch_jq.setObjectName("FieldLabel")
        img_row.addWidget(self.lbl_watch_jq)

        self.spin_jpeg_quality = QSpinBox()
        self.spin_jpeg_quality.setRange(35, 95)
        self.spin_jpeg_quality.setFixedWidth(84)
        install_wheel_guard(self.spin_jpeg_quality)
        self.spin_jpeg_quality.valueChanged.connect(lambda _: self._schedule_brain_autosave())
        img_row.addWidget(self.spin_jpeg_quality)
        img_row.addStretch(1)
        self.lbl_watch_compress = _make_field_label(t("brain.field_compress"))
        w_grid.addWidget(self.lbl_watch_compress, 1, 0)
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

        self.lbl_diff_hint = QLabel(t("brain.diff_hint"))
        self.lbl_diff_hint.setObjectName("HintLabel")
        diff_row.addWidget(self.lbl_diff_hint)
        diff_row.addStretch(1)
        self.lbl_watch_diff = _make_field_label(t("brain.field_diff"))
        w_grid.addWidget(self.lbl_watch_diff, 2, 0)
        w_grid.addLayout(diff_row, 2, 1)

        # 短期记忆条数 + 清空记忆 + 请求超时
        mem_row = QHBoxLayout()
        mem_row.setSpacing(8)
        self.spin_memory_size = QSpinBox()
        self.spin_memory_size.setRange(0, 999999)
        self.spin_memory_size.setSuffix(t("common.unit_rounds"))
        self.spin_memory_size.setMinimumWidth(108)
        self.spin_memory_size.setToolTip(t("brain.memory_tip"))
        install_wheel_guard(self.spin_memory_size)
        self.spin_memory_size.valueChanged.connect(self._on_memory_spin_changed)
        mem_row.addWidget(self.spin_memory_size)

        self.btn_clear_memory = _set_btn_variant(QPushButton(t("brain.btn_clear_mem")), "secondary")
        self.btn_clear_memory.clicked.connect(self._on_clear_memory_clicked)
        mem_row.addWidget(self.btn_clear_memory)

        self.lbl_memory_count = QLabel(t("brain.mem_cached", used=0, limit=8))
        self.lbl_memory_count.setObjectName("HintLabel")
        mem_row.addWidget(self.lbl_memory_count)

        mem_row.addSpacing(10)
        self.lbl_watch_timeout = QLabel(t("brain.field_timeout"))
        self.lbl_watch_timeout.setObjectName("FieldLabel")
        mem_row.addWidget(self.lbl_watch_timeout)

        self.spin_brain_timeout = QSpinBox()
        self.spin_brain_timeout.setRange(10, 180)
        self.spin_brain_timeout.setSuffix(t("common.unit_sec"))
        self.spin_brain_timeout.setFixedWidth(92)
        install_wheel_guard(self.spin_brain_timeout)
        self.spin_brain_timeout.valueChanged.connect(lambda _: self._schedule_brain_autosave())
        mem_row.addWidget(self.spin_brain_timeout)
        mem_row.addStretch(1)
        self.lbl_watch_memory = _make_field_label(t("brain.field_memory"))
        w_grid.addWidget(self.lbl_watch_memory, 3, 0)
        w_grid.addLayout(mem_row, 3, 1)

        # 防自拍入镜
        cap_row = QHBoxLayout()
        cap_row.setSpacing(10)
        self.switch_exclude_capture = self._register_toggle(checked=True)
        self.switch_exclude_capture.toggled.connect(lambda _: self._schedule_brain_autosave())
        cap_row.addWidget(self.switch_exclude_capture)

        self.lbl_cap_hint = QLabel(t("brain.exclude_hint"))
        self.lbl_cap_hint.setObjectName("HintLabel")
        cap_row.addWidget(self.lbl_cap_hint)
        cap_row.addStretch(1)
        self.lbl_watch_exclude = _make_field_label(t("brain.field_exclude"))
        w_grid.addWidget(self.lbl_watch_exclude, 4, 0)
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
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        header, _ = self._build_page_header(t(_NAV_KEYS[2][1]), t(_NAV_KEYS[2][2]))
        layout.addWidget(header)

        # 卡片 1：全局语音与引擎切换
        self.card_tts_common = SectionCard(t("tts.common_title"), t("tts.common_sub"))
        self.card_tts_common.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)

        sw_wrap = QWidget()
        sw_lay = QHBoxLayout(sw_wrap)
        sw_lay.setContentsMargins(0, 0, 0, 0)
        sw_lay.setSpacing(8)
        self.lbl_tts_en = QLabel(t("tts.enable_label"))
        self.lbl_tts_en.setObjectName("FieldLabel")
        sw_lay.addWidget(self.lbl_tts_en)
        self.switch_tts_enabled = self._register_toggle(checked=True)
        self.switch_tts_enabled.setToolTip(t("tts.enable_tip"))
        self.switch_tts_enabled.toggled.connect(self._on_tts_enabled_toggled)
        sw_lay.addWidget(self.switch_tts_enabled)
        self.card_tts_common.add_header_widget(sw_wrap)

        c_grid = QGridLayout()
        c_grid.setHorizontalSpacing(12)
        c_grid.setVerticalSpacing(11)
        c_grid.setColumnStretch(1, 1)

        # 引擎下拉切换框
        self.combo_tts_engine = QComboBox()
        for eng_id, _ in TTS_ENGINE_OPTIONS:
            self.combo_tts_engine.addItem(self._tts_engine_display_label(eng_id), eng_id)
        install_wheel_guard(self.combo_tts_engine)
        self.combo_tts_engine.currentIndexChanged.connect(self._on_tts_engine_combo_changed)
        self.lbl_tts_engine = _make_field_label(t("tts.field_engine"))
        c_grid.addWidget(self.lbl_tts_engine, 0, 0)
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

        self.lbl_tts_volume = _make_field_label(t("tts.field_volume"))
        c_grid.addWidget(self.lbl_tts_volume, 1, 0)
        c_grid.addLayout(vol_row, 1, 1)

        # 快捷试听条
        test_row = QHBoxLayout()
        test_row.setSpacing(8)
        self.edit_test_tts_text = QLineEdit(t("tts.test_text_default"))
        self.edit_test_tts_text.setPlaceholderText(t("tts.test_text_placeholder"))
        test_row.addWidget(self.edit_test_tts_text, 3)

        self.edit_test_tts_emo = QLineEdit(t("tts.test_emo_default"))
        self.edit_test_tts_emo.setPlaceholderText(t("tts.test_emo_placeholder"))
        self.edit_test_tts_emo.setFixedWidth(104)
        test_row.addWidget(self.edit_test_tts_emo)

        self.btn_test_tts = _set_btn_variant(QPushButton(t("tts.btn_test")), "primary")
        self.btn_test_tts.clicked.connect(self._on_test_tts_clicked)
        test_row.addWidget(self.btn_test_tts)

        self.btn_save_tts = _set_btn_variant(QPushButton(t("tts.btn_save")), "secondary")
        self.btn_save_tts.setToolTip(t("tts.btn_save_tip"))
        self.btn_save_tts.clicked.connect(self._on_save_tts)
        test_row.addWidget(self.btn_save_tts)

        self.lbl_tts_quick_test = _make_field_label(t("tts.field_quick_test"))
        c_grid.addWidget(self.lbl_tts_quick_test, 2, 0)
        c_grid.addLayout(test_row, 2, 1)

        self.card_tts_common.body_layout.addLayout(c_grid)
        layout.addWidget(self.card_tts_common)

        # 引擎专属配置栈（仅当前页决定高度与最小高度，彻底避免矮页被高页拉伸）
        self.tts_stack = AutoHeightStackedWidget()
        self.tts_stack.addWidget(self._build_tts_page_windows())
        self.tts_stack.addWidget(self._build_tts_page_openai())
        self.tts_stack.addWidget(self._build_tts_page_aliyun())
        layout.addWidget(self.tts_stack)

        layout.addStretch(1)
        return self._make_scroll_page(container)

    def _build_tts_page_windows(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        lay.setAlignment(Qt.AlignmentFlag.AlignTop)

        self.card_tts_win = SectionCard(t("tts.win_card_title"), t("tts.win_card_sub"))
        self.card_tts_win.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(11)
        grid.setColumnStretch(1, 1)

        # 系统音色选择 + 刷新按钮
        voice_row = QHBoxLayout()
        voice_row.setSpacing(8)
        self.combo_win_voice = QComboBox()
        self.combo_win_voice.setMinimumWidth(220)
        self.combo_win_voice.addItem(t("tts.win_auto_voice"), "")
        install_wheel_guard(self.combo_win_voice)
        self.combo_win_voice.currentIndexChanged.connect(lambda _: self._schedule_tts_autosave())
        voice_row.addWidget(self.combo_win_voice, 1)

        self.btn_refresh_win_voices = _set_btn_variant(QPushButton(t("tts.win_btn_refresh")), "secondary")
        self.btn_refresh_win_voices.setToolTip(t("tts.win_btn_refresh_tip"))
        self.btn_refresh_win_voices.clicked.connect(self._on_refresh_win_voices_clicked)
        voice_row.addWidget(self.btn_refresh_win_voices)

        self.lbl_win_voice = _make_field_label(t("tts.win_field_voice"))
        grid.addWidget(self.lbl_win_voice, 0, 0)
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

        self.lbl_win_rate = QLabel(self._format_win_rate_label(0))
        self.lbl_win_rate.setObjectName("AccentValueLabel")
        self.lbl_win_rate.setFixedWidth(84)
        self.lbl_win_rate.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        rate_row.addWidget(self.lbl_win_rate)

        self.btn_reset_win_rate = _set_btn_variant(QPushButton(t("tts.win_btn_reset_rate")), "ghost")
        self.btn_reset_win_rate.clicked.connect(lambda: self.slider_win_rate.setValue(0))
        rate_row.addWidget(self.btn_reset_win_rate)

        self.lbl_win_rate_field = _make_field_label(t("tts.win_field_rate"))
        grid.addWidget(self.lbl_win_rate_field, 1, 0)
        grid.addLayout(rate_row, 1, 1)

        self.lbl_win_tip = QLabel(t("tts.win_tip"))
        self.lbl_win_tip.setObjectName("OkHintLabel")
        self.lbl_win_tip.setWordWrap(True)
        grid.addWidget(self.lbl_win_tip, 2, 1)

        self.card_tts_win.body_layout.addLayout(grid)
        lay.addWidget(self.card_tts_win)
        lay.addStretch(1)
        return page

    def _build_tts_page_openai(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        lay.setAlignment(Qt.AlignmentFlag.AlignTop)

        # 卡片 2：OpenAI TTS 渠道方案
        self.card_oai_ch = SectionCard(t("tts.oai_ch_title"), t("tts.oai_ch_sub"))
        self.card_oai_ch.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        ch_row = QHBoxLayout()
        ch_row.setSpacing(8)
        self.lbl_oai_channel = _make_field_label(t("brain.field_channel"))
        ch_row.addWidget(self.lbl_oai_channel)

        self.combo_oai_tts_channel = QComboBox()
        self.combo_oai_tts_channel.setMinimumWidth(175)
        install_wheel_guard(self.combo_oai_tts_channel)
        self.combo_oai_tts_channel.currentTextChanged.connect(self._on_oai_tts_channel_changed)
        ch_row.addWidget(self.combo_oai_tts_channel, 1)

        self.btn_save_tch = _set_btn_variant(QPushButton(t("common.save_current")), "secondary")
        self.btn_save_tch.clicked.connect(self._on_save_current_oai_tts_channel)
        ch_row.addWidget(self.btn_save_tch)

        self.btn_new_tch = _set_btn_variant(QPushButton(t("common.save_as")), "secondary")
        self.btn_new_tch.clicked.connect(self._on_save_as_oai_tts_channel)
        ch_row.addWidget(self.btn_new_tch)

        self.btn_rename_tch = _set_btn_variant(QPushButton(t("common.rename")), "secondary")
        self.btn_rename_tch.setToolTip(t("tts.oai_btn_rename_tip"))
        self.btn_rename_tch.clicked.connect(self._on_rename_oai_tts_channel)
        ch_row.addWidget(self.btn_rename_tch)

        self.btn_del_tch = _set_btn_variant(QPushButton(t("common.delete")), "danger")
        self.btn_del_tch.clicked.connect(self._on_delete_oai_tts_channel)
        ch_row.addWidget(self.btn_del_tch)
        self.card_oai_ch.body_layout.addLayout(ch_row)
        lay.addWidget(self.card_oai_ch)

        # 卡片 3：OpenAI 兼容 TTS 接口配置
        self.card_oai_api = SectionCard(t("tts.oai_api_title"))
        self.card_oai_api.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(11)
        grid.setColumnStretch(1, 1)

        url_col = QVBoxLayout()
        url_col.setSpacing(4)
        self.edit_oai_tts_url = QLineEdit()
        self.edit_oai_tts_url.setPlaceholderText(t("tts.oai_url_placeholder"))
        self.edit_oai_tts_url.textChanged.connect(self._update_oai_tts_url_preview)
        url_col.addWidget(self.edit_oai_tts_url)

        self.lbl_oai_tts_url_preview = QLabel("")
        self.lbl_oai_tts_url_preview.setObjectName("UrlPreviewLabel")
        self.lbl_oai_tts_url_preview.setWordWrap(True)
        self.lbl_oai_tts_url_preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        url_col.addWidget(self.lbl_oai_tts_url_preview)
        self.lbl_oai_url = _make_field_label(t("brain.field_base_url"))
        grid.addWidget(self.lbl_oai_url, 0, 0, Qt.AlignmentFlag.AlignTop)
        grid.addLayout(url_col, 0, 1)

        key_row = QHBoxLayout()
        key_row.setSpacing(8)
        self.edit_oai_tts_key = QLineEdit()
        self.edit_oai_tts_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit_oai_tts_key.setPlaceholderText(t("tts.oai_key_placeholder"))
        key_row.addWidget(self.edit_oai_tts_key, 1)

        self.btn_toggle_oai_key = _set_btn_variant(QPushButton(t("common.show")), "secondary")
        self.btn_toggle_oai_key.setCheckable(True)
        self.btn_toggle_oai_key.setFixedWidth(86)
        self.btn_toggle_oai_key.toggled.connect(self._on_toggle_oai_key_visibility)
        key_row.addWidget(self.btn_toggle_oai_key)
        self.lbl_oai_key = _make_field_label(t("brain.field_api_key"))
        grid.addWidget(self.lbl_oai_key, 1, 0)
        grid.addLayout(key_row, 1, 1)

        model_row = QHBoxLayout()
        model_row.setSpacing(8)
        self.combo_oai_tts_model = self._make_searchable_model_combo(t("tts.oai_model_placeholder"))
        self.combo_oai_tts_model.activated.connect(self._on_oai_tts_model_committed)
        if self.combo_oai_tts_model.lineEdit() is not None:
            self.combo_oai_tts_model.lineEdit().editingFinished.connect(
                self._on_oai_tts_model_committed
            )
        model_row.addWidget(self.combo_oai_tts_model, 1)

        self.btn_fetch_oai_tts_models = _set_btn_variant(QPushButton(t("common.fetch_models")), "secondary")
        self.btn_fetch_oai_tts_models.setToolTip(t("tts.oai_fetch_models_tip"))
        self.btn_fetch_oai_tts_models.clicked.connect(self._on_fetch_oai_tts_models_clicked)
        model_row.addWidget(self.btn_fetch_oai_tts_models)
        self.lbl_oai_model = _make_field_label(t("tts.oai_field_model"))
        grid.addWidget(self.lbl_oai_model, 2, 0)
        grid.addLayout(model_row, 2, 1)

        voice_row = QHBoxLayout()
        voice_row.setSpacing(8)
        self.combo_oai_tts_voice = self._make_searchable_model_combo(t("tts.oai_voice_placeholder"))
        self.combo_oai_tts_voice.activated.connect(self._on_oai_tts_voice_activated)
        if self.combo_oai_tts_voice.completer() is not None:
            self.combo_oai_tts_voice.completer().activated.connect(
                lambda _txt: self._normalize_combo_voice_edit(self.combo_oai_tts_voice)
            )
        voice_row.addWidget(self.combo_oai_tts_voice, 1)

        self.btn_fetch_oai_tts_voices = _set_btn_variant(QPushButton(t("tts.oai_btn_fetch_voices")), "secondary")
        self.btn_fetch_oai_tts_voices.setToolTip(t("tts.oai_fetch_voices_tip"))
        self.btn_fetch_oai_tts_voices.clicked.connect(self._on_fetch_oai_tts_voices_clicked)
        voice_row.addWidget(self.btn_fetch_oai_tts_voices)
        self.lbl_oai_voice = _make_field_label(t("tts.oai_field_voice"))
        grid.addWidget(self.lbl_oai_voice, 3, 0)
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

        self.lbl_oai_fmt = QLabel(t("tts.oai_field_format"))
        self.lbl_oai_fmt.setObjectName("FieldLabel")
        opt_row.addWidget(self.lbl_oai_fmt)
        self.combo_oai_tts_fmt = QComboBox()
        self.combo_oai_tts_fmt.addItems(["mp3", "wav", "opus", "flac"])
        self.combo_oai_tts_fmt.setFixedWidth(92)
        install_wheel_guard(self.combo_oai_tts_fmt)
        self.combo_oai_tts_fmt.currentIndexChanged.connect(lambda _: self._schedule_tts_autosave())
        opt_row.addWidget(self.combo_oai_tts_fmt)

        self.lbl_oai_timeout = QLabel(t("tts.oai_field_timeout"))
        self.lbl_oai_timeout.setObjectName("FieldLabel")
        opt_row.addWidget(self.lbl_oai_timeout)
        self.spin_oai_tts_timeout = QSpinBox()
        self.spin_oai_tts_timeout.setRange(OAI_TTS_TIMEOUT_MIN, OAI_TTS_TIMEOUT_MAX)
        self.spin_oai_tts_timeout.setValue(DEFAULT_OAI_TTS_TIMEOUT_SEC)
        self.spin_oai_tts_timeout.setSuffix(t("common.unit_sec"))
        self.spin_oai_tts_timeout.setToolTip(t("tts.oai_timeout_tip"))
        self.spin_oai_tts_timeout.setFixedWidth(98)
        install_wheel_guard(self.spin_oai_tts_timeout)
        self.spin_oai_tts_timeout.valueChanged.connect(lambda _: self._schedule_tts_autosave())
        opt_row.addWidget(self.spin_oai_tts_timeout)
        opt_row.addStretch(1)
        self.lbl_oai_speed_fmt = _make_field_label(t("tts.oai_field_speed_fmt"))
        grid.addWidget(self.lbl_oai_speed_fmt, 4, 0)
        grid.addLayout(opt_row, 4, 1)

        self.card_oai_api.body_layout.addLayout(grid)
        lay.addWidget(self.card_oai_api)

        # 卡片 4：折叠式高级设置：情绪注入方式 + 情绪指令模板 + 硅基流动云端参考音色管理
        self.card_oai_adv = CollapsibleCard(t("tts.oai_adv_title"), expanded=False)
        adv_grid = QGridLayout()
        adv_grid.setHorizontalSpacing(12)
        adv_grid.setVerticalSpacing(9)
        adv_grid.setColumnStretch(1, 1)

        self.combo_oai_emotion_mode = QComboBox()
        self.combo_oai_emotion_mode.addItem(
            t("tts.oai_emotion_mode_instructions"), OAI_TTS_EMOTION_MODE_INSTRUCTIONS
        )
        self.combo_oai_emotion_mode.addItem(
            t("tts.oai_emotion_mode_prefix"), OAI_TTS_EMOTION_MODE_PREFIX
        )
        install_wheel_guard(self.combo_oai_emotion_mode)
        self.combo_oai_emotion_mode.currentIndexChanged.connect(self._on_oai_emotion_mode_changed)
        self.lbl_oai_emotion_mode = _make_field_label(t("tts.oai_field_emotion_mode"))
        adv_grid.addWidget(self.lbl_oai_emotion_mode, 0, 0)
        adv_grid.addWidget(self.combo_oai_emotion_mode, 0, 1)

        self.edit_oai_tts_instructions = QLineEdit()
        self.edit_oai_tts_instructions.setPlaceholderText(t("tts.oai_instructions_placeholder"))
        self.edit_oai_tts_instructions.textChanged.connect(self._on_oai_instructions_changed)
        self.lbl_oai_instructions = _make_field_label(t("tts.oai_field_instructions"))
        adv_grid.addWidget(self.lbl_oai_instructions, 1, 0)
        adv_grid.addWidget(self.edit_oai_tts_instructions, 1, 1)

        self.lbl_oai_inst_hint = QLabel(t("tts.oai_instructions_hint"))
        self.lbl_oai_inst_hint.setObjectName("HintLabel")
        self.lbl_oai_inst_hint.setWordWrap(True)
        adv_grid.addWidget(self.lbl_oai_inst_hint, 2, 1)

        sf_row = QHBoxLayout()
        sf_row.setSpacing(8)
        self.btn_sf_manage_voices = _set_btn_variant(
            QPushButton(t("tts.oai_btn_sf_voices")), "secondary"
        )
        self.btn_sf_manage_voices.setToolTip(t("tts.oai_btn_sf_voices_tip"))
        self.btn_sf_manage_voices.clicked.connect(self._on_open_sf_voice_dialog)
        sf_row.addWidget(self.btn_sf_manage_voices)
        sf_row.addStretch(1)
        adv_grid.addLayout(sf_row, 3, 1)

        self.card_oai_adv.body_layout.addLayout(adv_grid)
        lay.addWidget(self.card_oai_adv)
        lay.addStretch(1)
        return page

    def _build_tts_page_aliyun(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        lay.setAlignment(Qt.AlignmentFlag.AlignTop)

        # 卡片 1：阿里云百炼 TTS 渠道方案
        self.card_ali_ch = SectionCard(t("tts.ali_ch_title"), t("tts.ali_ch_sub"))
        self.card_ali_ch.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        ch_row = QHBoxLayout()
        ch_row.setSpacing(8)
        self.lbl_ali_channel = _make_field_label(t("brain.field_channel"))
        ch_row.addWidget(self.lbl_ali_channel)

        self.combo_ali_tts_channel = QComboBox()
        self.combo_ali_tts_channel.setMinimumWidth(175)
        install_wheel_guard(self.combo_ali_tts_channel)
        self.combo_ali_tts_channel.currentTextChanged.connect(self._on_ali_tts_channel_changed)
        ch_row.addWidget(self.combo_ali_tts_channel, 1)

        self.btn_save_ach = _set_btn_variant(QPushButton(t("common.save_current")), "secondary")
        self.btn_save_ach.clicked.connect(self._on_save_current_ali_tts_channel)
        ch_row.addWidget(self.btn_save_ach)

        self.btn_new_ach = _set_btn_variant(QPushButton(t("common.save_as")), "secondary")
        self.btn_new_ach.clicked.connect(self._on_save_as_ali_tts_channel)
        ch_row.addWidget(self.btn_new_ach)

        self.btn_rename_ach = _set_btn_variant(QPushButton(t("common.rename")), "secondary")
        self.btn_rename_ach.setToolTip(t("tts.ali_btn_rename_tip"))
        self.btn_rename_ach.clicked.connect(self._on_rename_ali_tts_channel)
        ch_row.addWidget(self.btn_rename_ach)

        self.btn_del_ach = _set_btn_variant(QPushButton(t("common.delete")), "danger")
        self.btn_del_ach.clicked.connect(self._on_delete_ali_tts_channel)
        ch_row.addWidget(self.btn_del_ach)
        self.card_ali_ch.body_layout.addLayout(ch_row)
        lay.addWidget(self.card_ali_ch)

        # 卡片 2：阿里云百炼 Qwen-Audio-TTS 接口配置
        self.card_ali_api = SectionCard(t("tts.ali_api_title"))
        self.card_ali_api.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(11)
        grid.setColumnStretch(1, 1)

        self.combo_ali_region = QComboBox()
        self.combo_ali_region.addItem(t("tts.ali_region_beijing"), ALIYUN_TTS_REGION_BEIJING)
        self.combo_ali_region.addItem(t("tts.ali_region_singapore"), ALIYUN_TTS_REGION_SINGAPORE)
        self.combo_ali_region.addItem(t("tts.ali_region_frankfurt"), ALIYUN_TTS_REGION_FRANKFURT)
        self.combo_ali_region.addItem(t("tts.ali_region_custom"), ALIYUN_TTS_REGION_CUSTOM)
        install_wheel_guard(self.combo_ali_region)
        self.combo_ali_region.currentIndexChanged.connect(self._on_ali_region_changed)
        self.lbl_ali_region = _make_field_label(t("tts.ali_field_region"))
        grid.addWidget(self.lbl_ali_region, 0, 0)
        grid.addWidget(self.combo_ali_region, 0, 1)

        ep_col = QVBoxLayout()
        ep_col.setSpacing(4)
        self.edit_ali_workspace = QLineEdit()
        self.edit_ali_workspace.setPlaceholderText(t("tts.ali_workspace_placeholder"))
        self.edit_ali_workspace.textChanged.connect(self._on_ali_endpoint_changed)
        ep_col.addWidget(self.edit_ali_workspace)

        self.edit_ali_custom_url = QLineEdit()
        self.edit_ali_custom_url.setPlaceholderText(t("tts.ali_custom_url_placeholder"))
        self.edit_ali_custom_url.textChanged.connect(self._on_ali_endpoint_changed)
        self.edit_ali_custom_url.setVisible(False)
        ep_col.addWidget(self.edit_ali_custom_url)

        self.lbl_ali_url_preview = QLabel("")
        self.lbl_ali_url_preview.setObjectName("UrlPreviewLabel")
        self.lbl_ali_url_preview.setWordWrap(True)
        self.lbl_ali_url_preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ep_col.addWidget(self.lbl_ali_url_preview)

        self.lbl_ali_endpoint_field = _make_field_label(t("tts.ali_field_workspace"))
        grid.addWidget(self.lbl_ali_endpoint_field, 1, 0, Qt.AlignmentFlag.AlignTop)
        grid.addLayout(ep_col, 1, 1)

        key_row = QHBoxLayout()
        key_row.setSpacing(8)
        self.edit_ali_key = QLineEdit()
        self.edit_ali_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit_ali_key.setPlaceholderText(t("tts.ali_key_placeholder"))
        self.edit_ali_key.textChanged.connect(lambda _: self._schedule_tts_autosave())
        key_row.addWidget(self.edit_ali_key, 1)

        self.btn_toggle_ali_key = _set_btn_variant(QPushButton(t("common.show")), "secondary")
        self.btn_toggle_ali_key.setCheckable(True)
        self.btn_toggle_ali_key.setFixedWidth(86)
        self.btn_toggle_ali_key.toggled.connect(self._on_toggle_ali_key_visibility)
        key_row.addWidget(self.btn_toggle_ali_key)
        self.lbl_ali_key = _make_field_label(t("brain.field_api_key"))
        grid.addWidget(self.lbl_ali_key, 2, 0)
        grid.addLayout(key_row, 2, 1)

        self.combo_ali_model = self._make_searchable_model_combo(t("tts.ali_model_placeholder"))
        self.combo_ali_model.addItems(list(ALIYUN_TTS_MODELS))
        self.combo_ali_model.activated.connect(self._on_ali_model_committed)
        if self.combo_ali_model.lineEdit() is not None:
            self.combo_ali_model.lineEdit().editingFinished.connect(self._on_ali_model_committed)
        self.combo_ali_model.editTextChanged.connect(lambda _: self._schedule_tts_autosave())
        self.lbl_ali_model = _make_field_label(t("tts.oai_field_model"))
        grid.addWidget(self.lbl_ali_model, 3, 0)
        grid.addWidget(self.combo_ali_model, 3, 1)

        voice_col = QVBoxLayout()
        voice_col.setSpacing(4)
        ali_voice_row = QHBoxLayout()
        ali_voice_row.setSpacing(8)
        self.combo_ali_voice = self._make_searchable_model_combo(t("tts.ali_voice_placeholder"))
        self.combo_ali_voice.activated.connect(self._on_ali_voice_activated)
        if self.combo_ali_voice.completer() is not None:
            self.combo_ali_voice.completer().activated.connect(
                lambda _txt: self._normalize_combo_voice_edit(self.combo_ali_voice)
            )
        self.combo_ali_voice.editTextChanged.connect(lambda _: self._schedule_tts_autosave())
        ali_voice_row.addWidget(self.combo_ali_voice, 1)

        self.btn_fetch_ali_voices = _set_btn_variant(
            QPushButton(t("tts.ali_btn_fetch_voices")), "secondary"
        )
        self.btn_fetch_ali_voices.setToolTip(t("tts.ali_fetch_voices_tip"))
        self.btn_fetch_ali_voices.clicked.connect(self._on_fetch_ali_voices_clicked)
        ali_voice_row.addWidget(self.btn_fetch_ali_voices)
        voice_col.addLayout(ali_voice_row)

        self.lbl_ali_voice_hint = QLabel(t("tts.ali_voice_hint"))
        self.lbl_ali_voice_hint.setObjectName("HintLabel")
        self.lbl_ali_voice_hint.setWordWrap(True)
        voice_col.addWidget(self.lbl_ali_voice_hint)

        self.lbl_ali_voice = _make_field_label(t("tts.oai_field_voice"))
        grid.addWidget(self.lbl_ali_voice, 4, 0, Qt.AlignmentFlag.AlignTop)
        grid.addLayout(voice_col, 4, 1)

        opt_row = QHBoxLayout()
        opt_row.setSpacing(10)
        self.spin_ali_rate = QDoubleSpinBox()
        self.spin_ali_rate.setRange(ALIYUN_TTS_RATE_MIN, ALIYUN_TTS_RATE_MAX)
        self.spin_ali_rate.setSingleStep(0.05)
        self.spin_ali_rate.setDecimals(2)
        self.spin_ali_rate.setValue(1.0)
        self.spin_ali_rate.setFixedWidth(90)
        install_wheel_guard(self.spin_ali_rate)
        self.spin_ali_rate.valueChanged.connect(lambda _: self._schedule_tts_autosave())
        opt_row.addWidget(self.spin_ali_rate)

        self.lbl_ali_fmt = QLabel(t("tts.ali_field_format"))
        self.lbl_ali_fmt.setObjectName("FieldLabel")
        opt_row.addWidget(self.lbl_ali_fmt)
        self.combo_ali_fmt = QComboBox()
        self.combo_ali_fmt.addItems(list(ALIYUN_TTS_FORMATS))
        self.combo_ali_fmt.setFixedWidth(92)
        install_wheel_guard(self.combo_ali_fmt)
        self.combo_ali_fmt.currentIndexChanged.connect(lambda _: self._schedule_tts_autosave())
        opt_row.addWidget(self.combo_ali_fmt)

        self.lbl_ali_timeout = QLabel(t("tts.ali_field_timeout"))
        self.lbl_ali_timeout.setObjectName("FieldLabel")
        opt_row.addWidget(self.lbl_ali_timeout)
        self.spin_ali_timeout = QSpinBox()
        self.spin_ali_timeout.setRange(ALIYUN_TTS_TIMEOUT_MIN, ALIYUN_TTS_TIMEOUT_MAX)
        self.spin_ali_timeout.setValue(DEFAULT_ALIYUN_TTS_TIMEOUT_SEC)
        self.spin_ali_timeout.setSuffix(t("common.unit_sec"))
        self.spin_ali_timeout.setToolTip(t("tts.ali_timeout_tip"))
        self.spin_ali_timeout.setFixedWidth(98)
        install_wheel_guard(self.spin_ali_timeout)
        self.spin_ali_timeout.valueChanged.connect(lambda _: self._schedule_tts_autosave())
        opt_row.addWidget(self.spin_ali_timeout)
        opt_row.addStretch(1)

        self.lbl_ali_params = _make_field_label(t("tts.ali_field_params"))
        grid.addWidget(self.lbl_ali_params, 5, 0)
        grid.addLayout(opt_row, 5, 1)

        self.card_ali_api.body_layout.addLayout(grid)
        lay.addWidget(self.card_ali_api)

        # 卡片 3：默认折叠的高级设置
        self.card_ali_adv = CollapsibleCard(t("tts.ali_adv_title"), expanded=False)
        adv_grid = QGridLayout()
        adv_grid.setHorizontalSpacing(12)
        adv_grid.setVerticalSpacing(9)
        adv_grid.setColumnStretch(1, 1)

        self.edit_ali_instruction = QLineEdit()
        self.edit_ali_instruction.setPlaceholderText(t("tts.ali_instruction_placeholder"))
        self.edit_ali_instruction.textChanged.connect(self._on_ali_adv_changed)
        self.lbl_ali_instruction = _make_field_label(t("tts.ali_field_instruction"))
        adv_grid.addWidget(self.lbl_ali_instruction, 0, 0)
        adv_grid.addWidget(self.edit_ali_instruction, 0, 1)

        self.lbl_ali_inst_hint = QLabel(t("tts.ali_instruction_hint"))
        self.lbl_ali_inst_hint.setObjectName("HintLabel")
        self.lbl_ali_inst_hint.setWordWrap(True)
        adv_grid.addWidget(self.lbl_ali_inst_hint, 1, 1)

        lang_sr_row = QHBoxLayout()
        lang_sr_row.setSpacing(10)
        self.combo_ali_lang = QComboBox()
        for code in ALIYUN_TTS_LANGUAGE_HINTS:
            label = t("tts.ali_lang_auto") if not code else code
            self.combo_ali_lang.addItem(label, code)
        self.combo_ali_lang.setMinimumWidth(132)
        install_wheel_guard(self.combo_ali_lang)
        self.combo_ali_lang.currentIndexChanged.connect(self._on_ali_adv_changed)
        lang_sr_row.addWidget(self.combo_ali_lang)

        self.lbl_ali_sr = QLabel(t("tts.ali_field_sr"))
        self.lbl_ali_sr.setObjectName("FieldLabel")
        lang_sr_row.addWidget(self.lbl_ali_sr)
        self.combo_ali_sr = QComboBox()
        for sr in ALIYUN_TTS_SAMPLE_RATES:
            label = t("tts.ali_sr_default") if sr == 0 else f"{sr} Hz"
            self.combo_ali_sr.addItem(label, sr)
        self.combo_ali_sr.setMinimumWidth(132)
        install_wheel_guard(self.combo_ali_sr)
        self.combo_ali_sr.currentIndexChanged.connect(self._on_ali_adv_changed)
        lang_sr_row.addWidget(self.combo_ali_sr)
        lang_sr_row.addStretch(1)

        self.lbl_ali_lang = _make_field_label(t("tts.ali_field_lang"))
        adv_grid.addWidget(self.lbl_ali_lang, 2, 0)
        adv_grid.addLayout(lang_sr_row, 2, 1)

        md_row = QHBoxLayout()
        md_row.setSpacing(10)
        self.switch_ali_md_filter = self._register_toggle(checked=True)
        self.switch_ali_md_filter.toggled.connect(self._on_ali_adv_changed)
        md_row.addWidget(self.switch_ali_md_filter)
        self.lbl_ali_md_hint = QLabel(t("tts.ali_md_filter_hint"))
        self.lbl_ali_md_hint.setObjectName("HintLabel")
        self.lbl_ali_md_hint.setWordWrap(True)
        md_row.addWidget(self.lbl_ali_md_hint, 1)

        self.lbl_ali_md = _make_field_label(t("tts.ali_field_md_filter"))
        adv_grid.addWidget(self.lbl_ali_md, 3, 0)
        adv_grid.addLayout(md_row, 3, 1)

        ali_mgr_row = QHBoxLayout()
        ali_mgr_row.setSpacing(8)
        self.btn_ali_manage_voices = _set_btn_variant(
            QPushButton(t("tts.ali_btn_manage_voices")), "secondary"
        )
        self.btn_ali_manage_voices.setToolTip(t("tts.ali_btn_manage_voices_tip"))
        self.btn_ali_manage_voices.clicked.connect(self._on_open_ali_voice_dialog)
        ali_mgr_row.addWidget(self.btn_ali_manage_voices)
        ali_mgr_row.addStretch(1)
        adv_grid.addLayout(ali_mgr_row, 4, 1)

        self.card_ali_adv.body_layout.addLayout(adv_grid)
        lay.addWidget(self.card_ali_adv)
        lay.addStretch(1)
        return page

    # ---------------------- Page 3: 外观立绘 ----------------------

    def _build_page_skins(self) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(14)

        header, _ = self._build_page_header(t(_NAV_KEYS[3][1]), t(_NAV_KEYS[3][2]))
        layout.addWidget(header)

        # 顶部工具卡片：导入 + 缩放滑块 + 重置 + 刷新
        self.card_skin_tools = SectionCard(t("skins.tools_title"), t("skins.tools_sub"))
        tool_row = QHBoxLayout()
        tool_row.setSpacing(10)

        self.btn_import_skins = _set_btn_variant(QPushButton(t("skins.btn_import")), "primary")
        self.btn_import_skins.setToolTip(t("skins.btn_import_tip"))
        self.btn_import_skins.clicked.connect(self._on_import_skins)
        tool_row.addWidget(self.btn_import_skins)

        self.btn_refresh_skins = _set_btn_variant(QPushButton(t("skins.btn_refresh")), "secondary")
        self.btn_refresh_skins.clicked.connect(self._on_manual_refresh_skins)
        tool_row.addWidget(self.btn_refresh_skins)

        tool_row.addSpacing(10)
        self.lbl_pet_scale_field = QLabel(t("skins.field_scale"))
        self.lbl_pet_scale_field.setObjectName("FieldLabel")
        tool_row.addWidget(self.lbl_pet_scale_field)

        self.slider_pet_scale = QSlider(Qt.Orientation.Horizontal)
        self.slider_pet_scale.setRange(PET_SCALE_MIN, PET_SCALE_MAX)
        self.slider_pet_scale.setValue(100)
        install_wheel_guard(self.slider_pet_scale)
        self.slider_pet_scale.valueChanged.connect(self._on_pet_scale_slider_changed)
        tool_row.addWidget(self.slider_pet_scale, 1)

        self.lbl_pet_scale = QLabel("100%")
        self.lbl_pet_scale.setObjectName("AccentValueLabel")
        self.lbl_pet_scale.setFixedWidth(52)
        self.lbl_pet_scale.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        tool_row.addWidget(self.lbl_pet_scale)

        self.btn_reset_scale = _set_btn_variant(QPushButton(t("skins.btn_reset_scale")), "secondary")
        self.btn_reset_scale.clicked.connect(self._on_reset_pet_scale)
        tool_row.addWidget(self.btn_reset_scale)

        self.card_skin_tools.body_layout.addLayout(tool_row)
        layout.addWidget(self.card_skin_tools)

        # 下方立绘卡片墙
        self.card_skin_wall = SectionCard(
            t("skins.wall_title"),
            t("skins.wall_sub", path=SKINS_DIR),
        )
        self.skin_flow_container = FlowContainer(h_spacing=14, v_spacing=14)
        self.card_skin_wall.body_layout.addWidget(self.skin_flow_container)
        layout.addWidget(self.card_skin_wall)
        layout.addStretch(1)

        return self._make_scroll_page(container)

    # ---------------------- Page 4: 监控日志 ----------------------

    def _build_page_logs(self) -> QWidget:
        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(12)

        header, _ = self._build_page_header(t(_NAV_KEYS[4][1]), t(_NAV_KEYS[4][2]))
        root.addWidget(header)

        # 顶部并排 2 张 KPI 统计卡片
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(14)

        self.kpi_session = KpiCard(t("logs.kpi_session"))
        kpi_row.addWidget(self.kpi_session, 1)

        self.kpi_today = KpiCard(t("logs.kpi_today"))
        self.btn_reset_usage = _set_btn_variant(QPushButton(t("logs.btn_reset_usage")), "ghost")
        self.btn_reset_usage.setToolTip(t("logs.btn_reset_usage_tip"))
        self.btn_reset_usage.clicked.connect(self._on_reset_usage_clicked)
        self.kpi_today.header_right.addWidget(self.btn_reset_usage)
        kpi_row.addWidget(self.kpi_today, 1)

        root.addLayout(kpi_row)

        # 中部终端日志卡片
        self.card_logs = SectionCard(t("logs.card_title"))

        bar = QHBoxLayout()
        bar.setSpacing(8)

        # 日志级别筛选分段按钮
        flt_frame = QFrame()
        flt_frame.setObjectName("SegmentGroup")
        flt_lay = QHBoxLayout(flt_frame)
        flt_lay.setContentsMargins(3, 3, 3, 3)
        flt_lay.setSpacing(3)

        self.btn_filter_all = QPushButton(t("logs.filter_all"))
        self.btn_filter_all.setProperty("segment", "true")
        self.btn_filter_all.setProperty("selected", "true")
        self.btn_filter_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_filter_all.clicked.connect(lambda: self._set_log_filter("all"))
        flt_lay.addWidget(self.btn_filter_all)

        self.btn_filter_warn = QPushButton(t("logs.filter_warn"))
        self.btn_filter_warn.setProperty("segment", "true")
        self.btn_filter_warn.setProperty("selected", "false")
        self.btn_filter_warn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_filter_warn.clicked.connect(lambda: self._set_log_filter("warn_error"))
        flt_lay.addWidget(self.btn_filter_warn)
        bar.addWidget(flt_frame)

        bar.addSpacing(10)
        self.lbl_autoscroll = QLabel(t("logs.autoscroll"))
        self.lbl_autoscroll.setObjectName("FieldLabel")
        bar.addWidget(self.lbl_autoscroll)

        self.switch_autoscroll = self._register_toggle(checked=True)
        bar.addWidget(self.switch_autoscroll)

        bar.addStretch(1)

        self.btn_copy_logs = _set_btn_variant(QPushButton(t("logs.btn_copy")), "secondary")
        self.btn_copy_logs.clicked.connect(self._on_copy_logs)
        bar.addWidget(self.btn_copy_logs)

        self.btn_clear_logs = _set_btn_variant(QPushButton(t("logs.btn_clear")), "ghost")
        self.btn_clear_logs.clicked.connect(self._on_clear_logs)
        bar.addWidget(self.btn_clear_logs)

        self.card_logs.body_layout.addLayout(bar)

        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("MonoBox")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(2000)
        self.card_logs.body_layout.addWidget(self.log_view, 1)

        root.addWidget(self.card_logs, 1)

        # 底部：新版本更新推送通知栏
        self.update_banner = QFrame()
        self.update_banner.setObjectName("UpdateBanner")
        self.update_banner.setProperty("hasUpdate", "false")
        ub_row = QHBoxLayout(self.update_banner)
        ub_row.setContentsMargins(14, 10, 14, 10)
        ub_row.setSpacing(10)

        self.lbl_update_badge = QLabel(t("update.current_badge", version=APP_VERSION))
        self.lbl_update_badge.setObjectName("UpdateVersionBadge")
        ub_row.addWidget(self.lbl_update_badge)

        ub_text_col = QVBoxLayout()
        ub_text_col.setContentsMargins(0, 0, 0, 0)
        ub_text_col.setSpacing(2)

        self.lbl_update_title = QLabel(t("update.idle_text"))
        self.lbl_update_title.setObjectName("UpdateTitleLabel")
        ub_text_col.addWidget(self.lbl_update_title)

        self.lbl_update_notes = QLabel("")
        self.lbl_update_notes.setObjectName("UpdateNotesLabel")
        self.lbl_update_notes.hide()
        ub_text_col.addWidget(self.lbl_update_notes)

        ub_row.addLayout(ub_text_col, 1)

        self.btn_check_updates = _set_btn_variant(QPushButton(t("update.btn_check")), "secondary")
        self.btn_check_updates.clicked.connect(self._on_check_updates_clicked)
        ub_row.addWidget(self.btn_check_updates)

        self.btn_download_update = _set_btn_variant(QPushButton(t("update.btn_download")), "primary")
        self.btn_download_update.clicked.connect(self._on_download_update_clicked)
        self.btn_download_update.hide()
        ub_row.addWidget(self.btn_download_update)

        root.addWidget(self.update_banner)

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
            self.lbl_editor_preset_name.setText(active_name or t("persona.current_fallback"))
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

            # 阿里云百炼 (Qwen-TTS)
            ali = tts.get("aliyun", {})
            a_channels = ali.get("channels", {})
            active_a_ch = str(ali.get("active_channel", DEFAULT_CHANNEL_NAME))
            self.combo_ali_tts_channel.blockSignals(True)
            self.combo_ali_tts_channel.clear()
            self.combo_ali_tts_channel.addItems(list(a_channels.keys()))
            a_idx = self.combo_ali_tts_channel.findText(active_a_ch)
            if a_idx >= 0:
                self.combo_ali_tts_channel.setCurrentIndex(a_idx)
            self.combo_ali_tts_channel.blockSignals(False)

            self._apply_aliyun_tts_channel_fields(ali)

            # Page 3: 外观立绘
            scale_pct = max(PET_SCALE_MIN, min(PET_SCALE_MAX, int(pet.get("scale_percent", 100))))
            self.slider_pet_scale.setValue(scale_pct)
            self.lbl_pet_scale.setText(f"{scale_pct}%")
        finally:
            self._loading_ui = False

        self._update_brain_url_preview()
        self._update_oai_tts_url_preview()
        self._update_ali_url_preview()
        self._update_watch_summary()
        self._update_oai_adv_summary()
        self._update_ali_adv_summary()
        self._update_format_prompt_summary()
        self.tts_stack.sync_height()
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
        self._last_oai_tts_model = model_name.strip()
        self._restore_cached_models_for_combo("tts", base_url, self.combo_oai_tts_model, model_name)
        self._restore_cached_voices_for_combo(base_url, voice_name, model=model_name)
        self.spin_oai_tts_speed.setValue(float(data.get("speed", 1.0)))
        fmt = str(data.get("response_format", "mp3")).strip().lower()
        f_idx = self.combo_oai_tts_fmt.findText(fmt)
        if f_idx >= 0:
            self.combo_oai_tts_fmt.setCurrentIndex(f_idx)
        emo_mode = normalize_oai_emotion_mode(
            data.get("emotion_mode", OAI_TTS_EMOTION_MODE_INSTRUCTIONS)
        )
        m_idx = self.combo_oai_emotion_mode.findData(emo_mode)
        self.combo_oai_emotion_mode.blockSignals(True)
        self.combo_oai_emotion_mode.setCurrentIndex(m_idx if m_idx >= 0 else 0)
        self.combo_oai_emotion_mode.blockSignals(False)
        self.edit_oai_tts_instructions.setText(str(data.get("instructions_template", "")))
        timeout_val = max(
            OAI_TTS_TIMEOUT_MIN,
            min(OAI_TTS_TIMEOUT_MAX, int(data.get("timeout_sec", DEFAULT_OAI_TTS_TIMEOUT_SEC))),
        )
        self.spin_oai_tts_timeout.setValue(timeout_val)
        self._update_oai_adv_summary()
        self._update_oai_tts_url_preview()

    def _apply_aliyun_tts_channel_fields(self, data: Dict[str, Any]) -> None:
        region = str(data.get("region", ALIYUN_TTS_REGION_BEIJING)).strip().lower()
        r_idx = self.combo_ali_region.findData(region)
        self.combo_ali_region.blockSignals(True)
        self.combo_ali_region.setCurrentIndex(r_idx if r_idx >= 0 else 0)
        self.combo_ali_region.blockSignals(False)

        self.edit_ali_workspace.setText(str(data.get("workspace_id", "")))
        self.edit_ali_custom_url.setText(str(data.get("custom_url", "")))
        self.edit_ali_key.setText(str(data.get("api_key", "")))
        self._sync_ali_endpoint_mode_ui()

        model_name = str(data.get("model", ALIYUN_TTS_MODELS[0])).strip() or ALIYUN_TTS_MODELS[0]
        self._last_ali_tts_model = model_name
        self._populate_model_combo(self.combo_ali_model, list(ALIYUN_TTS_MODELS), model_name)

        if "voice" in data:
            voice_name = str(data.get("voice") or "").strip()
        else:
            compat = get_aliyun_system_voice_ids(model_name)
            voice_name = compat[0] if compat else ("" if aliyun_model_has_no_system_voices(model_name) else ALIYUN_TTS_PRESET_VOICES[0])
        self._refresh_ali_voice_combo(model_name, preserve_voice=voice_name, allow_auto_switch=False)

        self.spin_ali_rate.setValue(
            max(ALIYUN_TTS_RATE_MIN, min(ALIYUN_TTS_RATE_MAX, float(data.get("rate", 1.0))))
        )
        fmt = str(data.get("format", "mp3")).strip().lower()
        f_idx = self.combo_ali_fmt.findText(fmt)
        self.combo_ali_fmt.setCurrentIndex(f_idx if f_idx >= 0 else 0)

        timeout_val = max(
            ALIYUN_TTS_TIMEOUT_MIN,
            min(ALIYUN_TTS_TIMEOUT_MAX, int(data.get("timeout_sec", DEFAULT_ALIYUN_TTS_TIMEOUT_SEC))),
        )
        self.spin_ali_timeout.setValue(timeout_val)

        self.edit_ali_instruction.setText(str(data.get("instruction_template", "")))

        raw_lang = data.get("language_hints", "")
        if isinstance(raw_lang, list):
            lang_hint = str(raw_lang[0]).strip().lower() if raw_lang else ""
        else:
            lang_hint = str(raw_lang or "").strip().lower()
        l_idx = self.combo_ali_lang.findData(lang_hint)
        self.combo_ali_lang.blockSignals(True)
        self.combo_ali_lang.setCurrentIndex(l_idx if l_idx >= 0 else 0)
        self.combo_ali_lang.blockSignals(False)

        try:
            sr_val = int(data.get("sample_rate", 0) or 0)
        except Exception:
            sr_val = 0
        s_idx = self.combo_ali_sr.findData(sr_val)
        self.combo_ali_sr.blockSignals(True)
        self.combo_ali_sr.setCurrentIndex(s_idx if s_idx >= 0 else 0)
        self.combo_ali_sr.blockSignals(False)

        self.switch_ali_md_filter.set_checked_instant(bool(data.get("enable_markdown_filter", True)))
        self._update_ali_url_preview()
        self._update_ali_adv_summary()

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
            "voice": self._extract_combo_voice_id(self.combo_oai_tts_voice) or "alloy",
            "speed": float(self.spin_oai_tts_speed.value()),
            "response_format": self.combo_oai_tts_fmt.currentText(),
            "emotion_mode": normalize_oai_emotion_mode(
                self.combo_oai_emotion_mode.currentData()
            ),
            "instructions_template": self.edit_oai_tts_instructions.text().strip(),
            "timeout_sec": int(self.spin_oai_tts_timeout.value()),
        }

    def _collect_aliyun_tts_channel_payload(self) -> Dict[str, Any]:
        model_name = self.combo_ali_model.currentText().strip() or ALIYUN_TTS_MODELS[0]
        raw_voice = self._extract_combo_voice_id(self.combo_ali_voice)
        if raw_voice:
            voice_val = raw_voice
        elif aliyun_model_has_no_system_voices(model_name):
            voice_val = ""
        else:
            compat = get_aliyun_system_voice_ids(model_name)
            voice_val = compat[0] if compat else ALIYUN_TTS_PRESET_VOICES[0]
        return {
            "region": str(self.combo_ali_region.currentData() or ALIYUN_TTS_REGION_BEIJING),
            "workspace_id": self.edit_ali_workspace.text().strip(),
            "custom_url": self.edit_ali_custom_url.text().strip(),
            "api_key": self.edit_ali_key.text().strip(),
            "model": model_name,
            "voice": voice_val,
            "rate": float(self.spin_ali_rate.value()),
            "format": self.combo_ali_fmt.currentText() or "mp3",
            "timeout_sec": int(self.spin_ali_timeout.value()),
            "instruction_template": self.edit_ali_instruction.text().strip(),
            "language_hints": str(self.combo_ali_lang.currentData() or "").strip(),
            "sample_rate": int(self.combo_ali_sr.currentData() or 0),
            "enable_markdown_filter": bool(self.switch_ali_md_filter.isChecked()),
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

        ali_payload = self._collect_aliyun_tts_channel_payload()
        ali_ch_name = (
            self.combo_ali_tts_channel.currentText().strip()
            or self.config_mgr.get_active_aliyun_tts_channel_name()
        )
        self.config_mgr.save_aliyun_tts_channel(ali_ch_name, ali_payload, set_active=True, save=False)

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
                "aliyun": {
                    **ali_payload,
                    "timeout_sec": int(self.spin_ali_timeout.value()),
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
            self.toast.success(t("toast.skins_saved"))
        else:
            self._flush_pending_autosaves()
            self.toast.info(t("toast.no_manual_save"))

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
        self.toast.info(t("toast.summon_pet"))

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
            self.lbl_persona_state.setText(t("persona.state_dirty"))
            self.lbl_persona_state.setObjectName("DirtyBadge")
        else:
            self.lbl_persona_state.setText(t("persona.state_saved"))
            self.lbl_persona_state.setObjectName("SavedBadge")
        _repolish(self.lbl_persona_state)

    def _update_prompt_counter(self) -> None:
        self.lbl_prompt_chars.setText(t("persona.char_count", count=len(self.edit_prompt.toPlainText())))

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
        box.setWindowTitle(t("persona.dlg_dirty_title"))
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(t("persona.dlg_dirty_text", name=self._current_preset_name))
        btn_save = box.addButton(t("persona.dlg_dirty_save"), QMessageBox.ButtonRole.AcceptRole)
        btn_discard = box.addButton(t("persona.dlg_dirty_discard"), QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(t("persona.dlg_dirty_cancel"), QMessageBox.ButtonRole.RejectRole)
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
            self.toast.success(t("persona.toast_switched", name=target_name))
            self.config_updated.emit()

    def _save_current_preset_core(self, show_toast: bool = True) -> bool:
        name = self._current_preset_name.strip()
        if not name:
            return False
        prompt = self.edit_prompt.toPlainText().strip()
        if not prompt:
            self.toast.warning(t("persona.toast_empty_prompt"))
            return False
        self.config_mgr.save_preset(name, prompt, set_active=True, save=True)
        self._persona_saved_text = self.edit_prompt.toPlainText()
        self._set_persona_dirty(False)
        self.append_log("INFO", f"已保存人设「{name}」到 config.json")
        if show_toast:
            self.toast.success(t("persona.toast_saved", name=name))
        self.config_updated.emit()
        return True

    def _on_save_current_preset(self) -> None:
        self._save_current_preset_core(show_toast=True)

    def _on_new_preset(self) -> None:
        if not self._confirm_leave_dirty_persona():
            return
        new_name, ok = QInputDialog.getText(self, t("persona.dlg_new_title"), t("persona.dlg_new_label"))
        if not ok:
            return
        new_name = new_name.strip()
        if not new_name:
            self.toast.warning(t("persona.toast_empty_name"))
            return
        presets = self.config_mgr.get_presets()
        if new_name in presets:
            self.toast.warning(t("persona.toast_exists", name=new_name))
            return
        template = DEFAULT_PRESET_PROMPT
        self.config_mgr.save_preset(new_name, template, set_active=True, save=True)
        self.load_from_config()
        self.edit_prompt.setFocus()
        self.append_log("INFO", f"已新建并切换到人设预设：「{new_name}」")
        self.toast.success(t("persona.toast_created", name=new_name))
        self.config_updated.emit()

    def _on_save_as_preset(self) -> None:
        new_name, ok = QInputDialog.getText(self, t("persona.dlg_save_as_title"), t("persona.dlg_save_as_label"))
        if not ok:
            return
        new_name = new_name.strip()
        if not new_name:
            self.toast.warning(t("persona.toast_empty_name"))
            return
        prompt = self.edit_prompt.toPlainText().strip()
        if not prompt:
            self.toast.warning(t("persona.toast_empty_prompt"))
            return
        self.config_mgr.save_preset(new_name, prompt, set_active=True, save=True)
        self.load_from_config()
        self.append_log("INFO", f"已另存并切换到人设预设：「{new_name}」")
        self.toast.success(t("persona.toast_cloned", name=new_name))
        self.config_updated.emit()

    def _on_rename_preset(self) -> None:
        old_name = self._current_preset_name.strip()
        if not old_name:
            return
        new_name, ok = QInputDialog.getText(
            self, t("persona.dlg_rename_title"), t("persona.dlg_rename_label", name=old_name), text=old_name
        )
        if not ok:
            return
        new_name = new_name.strip()
        if not new_name or new_name == old_name:
            return
        if new_name in self.config_mgr.get_presets():
            self.toast.warning(t("persona.toast_exists_short", name=new_name))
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
            self.toast.success(t("persona.toast_renamed", name=new_name))
            self.config_updated.emit()

    def _on_delete_preset(self) -> None:
        name = self._current_preset_name.strip()
        if len(self.config_mgr.get_presets()) <= 1:
            self.toast.warning(t("persona.toast_keep_one"))
            return
        reply = QMessageBox.question(
            self,
            t("persona.dlg_del_title"),
            t("persona.dlg_del_text", name=name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        if self.config_mgr.delete_preset(name, save=True):
            self.load_from_config()
            self.append_log("INFO", f"已删除人设预设：「{name}」")
            self.toast.success(t("persona.toast_deleted", name=name))
            self.config_updated.emit()

    def _update_format_prompt_summary(self) -> None:
        enabled = bool(self.switch_append_format.isChecked())
        self.edit_format_prompt.setEnabled(enabled)
        self.btn_reset_format_prompt.setEnabled(enabled)
        if enabled:
            self.card_format_prompt.set_summary(t("persona.format_summary_on"))
        else:
            self.card_format_prompt.set_summary(t("persona.format_summary_off"))

    def _on_append_format_toggled(self, checked: bool) -> None:
        self._update_format_prompt_summary()
        if self._loading_ui:
            return
        self._format_prompt_save_timer.stop()
        self._commit_format_prompt_autosave()
        self.toast.info(t("persona.toast_format_on") if checked else t("persona.toast_format_off"))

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
        self.toast.success(t("persona.toast_format_reset"))

    # ---------------------- 大脑模型交互 ----------------------

    def _on_toggle_key_visibility(self, checked: bool) -> None:
        self.edit_api_key.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )
        self.btn_toggle_key.setText(t("common.hide") if checked else t("common.show"))

    def _sync_thinking_controls(self, thinking_enabled: bool) -> None:
        self.lbl_thinking_state.setText(t("brain.thinking_on") if thinking_enabled else t("brain.thinking_off"))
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
        self.card_watch_adv.set_summary(
            t("brain.adv_summary", interval=interval, diff=diff, used=used, limit=mem_limit)
        )

    def _on_memory_spin_changed(self, value: int) -> None:
        used = min(self._cached_memory_total, value) if value > 0 else 0
        self.lbl_memory_count.setText(t("brain.mem_cached", used=used, limit=value))
        self._update_watch_summary()
        self._schedule_brain_autosave()

    def _on_clear_memory_clicked(self) -> None:
        self.clear_memory_requested.emit()
        self.toast.success(t("brain.toast_clear_mem"))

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
        self.toast.success(t("brain.toast_ch_switched", name=name))
        self.config_updated.emit()

    def _on_save_current_brain_channel(self) -> None:
        self._brain_autosave_timer.stop()
        name = self.combo_brain_channel.currentText().strip() or DEFAULT_CHANNEL_NAME
        payload = self._collect_brain_channel_payload()
        self.config_mgr.save_brain_channel(name, payload, set_active=True, save=True)
        self.append_log("INFO", f"已更新并保存大脑 API 渠道：「{name}」")
        self.toast.success(t("brain.toast_ch_saved", name=name))
        self.config_updated.emit()

    def _on_save_as_brain_channel(self) -> None:
        new_name, ok = QInputDialog.getText(self, t("brain.dlg_save_as_title"), t("brain.dlg_save_as_label"))
        if not ok:
            return
        new_name = new_name.strip()
        if not new_name:
            self.toast.warning(t("brain.toast_ch_empty"))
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
        self.toast.success(t("brain.toast_ch_cloned", name=new_name))
        self.config_updated.emit()

    def _on_rename_brain_channel(self) -> None:
        old_name = self.combo_brain_channel.currentText().strip()
        if not old_name:
            return
        new_name, ok = QInputDialog.getText(
            self, t("brain.dlg_rename_title"), t("brain.dlg_rename_label", name=old_name), text=old_name
        )
        if not ok:
            return
        new_name = new_name.strip()
        if not new_name:
            self.toast.warning(t("brain.toast_ch_empty"))
            return
        if new_name == old_name:
            return
        if new_name in self.config_mgr.get_brain_channels():
            self.toast.warning(t("brain.toast_ch_exists", name=new_name))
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
            self.toast.success(t("brain.toast_ch_renamed", name=new_name))
            self.config_updated.emit()

    def _on_delete_brain_channel(self) -> None:
        name = self.combo_brain_channel.currentText().strip()
        if len(self.config_mgr.get_brain_channels()) <= 1:
            self.toast.warning(t("brain.toast_ch_keep_one"))
            return
        reply = QMessageBox.question(
            self,
            t("brain.dlg_del_title"),
            t("brain.dlg_del_text", name=name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._brain_autosave_timer.stop()
        if self.config_mgr.delete_brain_channel(name, save=True):
            self.load_from_config()
            self.append_log("INFO", f"已删除大脑 API 渠道：「{name}」")
            self.toast.success(t("brain.toast_ch_deleted", name=name))
            self.config_updated.emit()

    def _on_fetch_brain_models_clicked(self) -> None:
        url = self.edit_base_url.text().strip()
        key = self.edit_api_key.text().strip()
        if not url:
            self.toast.warning(t("brain.toast_need_url"))
            return
        self._flush_pending_autosaves()
        self.btn_fetch_brain_models.setEnabled(False)
        self.btn_fetch_brain_models.setText(t("common.fetching"))
        self.fetch_models_requested.emit("chat", url, key)

    def _on_save_brain(self) -> None:
        self._brain_autosave_timer.stop()
        self._save_brain_fields_to_config()
        ch_name = self.combo_brain_channel.currentText().strip() or DEFAULT_CHANNEL_NAME
        self.append_log("INFO", f"已保存大脑配置（同步至渠道「{ch_name}」）与看屏参数到 config.json")
        self.toast.success(t("brain.toast_saved"))
        self.config_updated.emit()

    def _on_test_vision_clicked(self) -> None:
        self._brain_autosave_timer.stop()
        self._save_brain_fields_to_config()
        self.config_updated.emit()
        self.vision_result_box.setPlainText(t("brain.test_running"))
        self.btn_test_vision.setEnabled(False)
        self.toast.info(t("brain.toast_testing"))
        self.test_vision_requested.emit()

    # ---------------------- 嘴巴语音交互 ----------------------

    @staticmethod
    def _tts_engine_display_label(engine_id: str) -> str:
        if engine_id == TTS_ENGINE_OPENAI:
            return t("tts.engine_openai")
        if engine_id == TTS_ENGINE_ALIYUN:
            return t("tts.engine_aliyun")
        return t("tts.engine_windows")

    @staticmethod
    def _format_win_rate_label(rate: int) -> str:
        val = int(rate)
        if val == 0:
            return t("tts.win_rate_zero")
        if val > 0:
            return t("tts.win_rate_fast", val=val)
        return t("tts.win_rate_slow", val=val)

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

    def _retranslate_win_voice_combo(self) -> None:
        current_voice = str(self.combo_win_voice.currentData() or "").strip()
        self.combo_win_voice.blockSignals(True)
        self.combo_win_voice.clear()
        self.combo_win_voice.addItem(t("tts.win_auto_voice"), "")
        for v_name, v_culture in self._win_voices_list:
            label = f"{v_name} ({v_culture})" if v_culture else v_name
            self.combo_win_voice.addItem(label, v_name)
        idx = self.combo_win_voice.findData(current_voice)
        if idx >= 0:
            self.combo_win_voice.setCurrentIndex(idx)
        elif current_voice:
            if self._win_voices_list:
                self.combo_win_voice.addItem(t("tts.win_voice_missing", voice=current_voice), current_voice)
            else:
                self.combo_win_voice.addItem(current_voice, current_voice)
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
        self.tts_stack.setCurrentIndex(index)

    def _on_tts_engine_combo_changed(self, index: int) -> None:
        if index < 0 or index >= len(self._tts_engine_ids):
            return
        changed = self._tts_engine_ids[index] != self._active_tts_engine
        self._apply_tts_engine_ui(index)
        if not self._loading_ui and changed:
            self._tts_autosave_timer.stop()
            self._save_tts_fields_to_config()
            self.config_updated.emit()
            label = self._tts_engine_display_label(self._tts_engine_ids[index])
            self.toast.success(t("tts.toast_engine_switched", label=label))

    def _on_win_rate_slider_changed(self, value: int) -> None:
        self.lbl_win_rate.setText(self._format_win_rate_label(value))
        if self._loading_ui:
            return
        self._schedule_tts_autosave()

    def _on_refresh_win_voices_clicked(self) -> None:
        self.btn_refresh_win_voices.setEnabled(False)
        self.btn_refresh_win_voices.setText(t("common.refreshing"))
        self.refresh_win_voices_requested.emit()

    def _on_tts_enabled_toggled(self, checked: bool) -> None:
        if self._loading_ui:
            return
        self._schedule_tts_autosave()
        self.toast.info(t("tts.toast_enabled") if checked else t("tts.toast_disabled"))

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
        self.btn_toggle_oai_key.setText(t("common.hide") if checked else t("common.show"))

    def _update_oai_tts_url_preview(self) -> None:
        self.lbl_oai_tts_url_preview.setText(
            format_endpoint_preview(self.edit_oai_tts_url.text(), kind="tts")
        )

    def _on_fetch_oai_tts_models_clicked(self) -> None:
        url = self.edit_oai_tts_url.text().strip()
        key = self.edit_oai_tts_key.text().strip()
        if not url:
            self.toast.warning(t("tts.toast_need_url"))
            return
        self._flush_pending_autosaves()
        self.btn_fetch_oai_tts_models.setEnabled(False)
        self.btn_fetch_oai_tts_models.setText(t("common.fetching"))
        self.fetch_models_requested.emit("tts", url, key)

    def _on_fetch_oai_tts_voices_clicked(self) -> None:
        url = self.edit_oai_tts_url.text().strip()
        key = self.edit_oai_tts_key.text().strip()
        model = self.combo_oai_tts_model.currentText().strip()
        if not url:
            self.toast.warning(t("tts.toast_need_url"))
            return
        self._flush_pending_autosaves()
        self.btn_fetch_oai_tts_voices.setEnabled(False)
        self.btn_fetch_oai_tts_voices.setText(t("common.fetching"))
        self.fetch_oai_voices_requested.emit(url, key, model)

    def _on_oai_emotion_mode_changed(self) -> None:
        self._update_oai_adv_summary()
        self._schedule_tts_autosave()

    def _on_oai_instructions_changed(self) -> None:
        self._update_oai_adv_summary()
        self._schedule_tts_autosave()

    def _update_oai_adv_summary(self) -> None:
        mode = normalize_oai_emotion_mode(self.combo_oai_emotion_mode.currentData())
        tmpl = self.edit_oai_tts_instructions.text().strip()
        if tmpl:
            shown = tmpl if len(tmpl) <= 20 else tmpl[:18] + "…"
            if mode == OAI_TTS_EMOTION_MODE_PREFIX:
                self.card_oai_adv.set_summary(t("tts.oai_adv_summary_prefix_on", shown=shown))
            else:
                self.card_oai_adv.set_summary(t("tts.oai_adv_summary_inst_on", shown=shown))
        else:
            if mode == OAI_TTS_EMOTION_MODE_PREFIX:
                self.card_oai_adv.set_summary(t("tts.oai_adv_summary_prefix_off"))
            else:
                self.card_oai_adv.set_summary(t("tts.oai_adv_summary_off"))

    def _on_oai_tts_voice_activated(self, index: int) -> None:
        if 0 <= index < self.combo_oai_tts_voice.count():
            data = self.combo_oai_tts_voice.itemData(index)
            if isinstance(data, str) and data.strip():
                self.combo_oai_tts_voice.blockSignals(True)
                self.combo_oai_tts_voice.setEditText(data.strip())
                self.combo_oai_tts_voice.blockSignals(False)
        self._schedule_tts_autosave()

    def _on_oai_tts_model_committed(self, *_args) -> None:
        if self._loading_ui:
            return
        url = self.edit_oai_tts_url.text().strip()
        new_model = self.combo_oai_tts_model.currentText().strip()
        old_model = self._last_oai_tts_model
        if new_model != old_model and is_siliconflow_url(url):
            effective_new = new_model or SILICONFLOW_DEFAULT_TTS_MODEL
            cur_voice = self._extract_combo_voice_id(self.combo_oai_tts_voice)
            # 若当前音色属于旧模型的硅基流动官方 8 预设，自动同步更新为新模型前缀
            updated_voice = cur_voice
            if ":" in cur_voice and not cur_voice.lower().startswith("speech:"):
                _prefix, suffix = cur_voice.rsplit(":", 1)
                if suffix in SILICONFLOW_PRESET_VOICE_NAMES:
                    updated_voice = f"{effective_new}:{suffix}"

            # 保留当前下拉里的云端自定义音色，仅刷新 8 个官方预设前缀
            existing_cloud: List[str] = []
            seen = set()
            for i in range(self.combo_oai_tts_voice.count()):
                raw_val = self.combo_oai_tts_voice.itemData(i)
                val = str(raw_val).strip() if isinstance(raw_val, str) and raw_val.strip() else self.combo_oai_tts_voice.itemText(i).strip()
                if not val or val in seen:
                    continue
                is_old_preset = (
                    ":" in val
                    and not val.lower().startswith("speech:")
                    and val.rsplit(":", 1)[1] in SILICONFLOW_PRESET_VOICE_NAMES
                )
                if not is_old_preset:
                    seen.add(val)
                    existing_cloud.append(val)

            merged = list(existing_cloud)
            for preset in build_siliconflow_preset_voices(effective_new):
                if preset not in seen:
                    seen.add(preset)
                    merged.append(preset)

            cache_key = get_openai_voices_cache_key(url, model=effective_new)
            if cache_key:
                self._oai_voices_cache[cache_key] = list(merged)
            self._populate_oai_voice_combo(merged, updated_voice)
        self._last_oai_tts_model = new_model
        self._schedule_tts_autosave()

    def _on_open_sf_voice_dialog(self) -> None:
        url = self.edit_oai_tts_url.text().strip()
        key = self.edit_oai_tts_key.text().strip()
        model = self.combo_oai_tts_model.currentText().strip()
        dlg = SiliconFlowVoiceDialog(
            base_url=url,
            api_key=key,
            model=model,
            theme=self._theme,
            parent=self,
        )
        dlg.voice_selected.connect(self._on_sf_voice_selected)
        dlg.voices_mutated.connect(self._on_sf_voices_mutated)
        dlg.log_message.connect(self.append_log)
        dlg.exec()

    def _on_sf_voice_selected(self, uri: str) -> None:
        clean_uri = (uri or "").strip()
        if not clean_uri:
            return
        self.combo_oai_tts_voice.blockSignals(True)
        found = False
        for i in range(self.combo_oai_tts_voice.count()):
            val = self.combo_oai_tts_voice.itemData(i)
            if val == clean_uri or self.combo_oai_tts_voice.itemText(i) == clean_uri:
                found = True
                break
        if not found:
            label = self._oai_voice_labels.get(clean_uri, clean_uri)
            self.combo_oai_tts_voice.insertItem(0, label, clean_uri)
        self.combo_oai_tts_voice.setCurrentIndex(-1)
        self.combo_oai_tts_voice.setEditText(clean_uri)
        self.combo_oai_tts_voice.blockSignals(False)
        self._schedule_tts_autosave()

    def _on_sf_voices_mutated(self, cloud_uris: List[str]) -> None:
        url = self.edit_oai_tts_url.text().strip()
        model = self.combo_oai_tts_model.currentText().strip()
        cache_key = get_openai_voices_cache_key(url, model=model)
        merged: List[str] = []
        seen = set()
        for uri in cloud_uris:
            u = str(uri or "").strip()
            if u and u not in seen:
                seen.add(u)
                merged.append(u)
        if is_siliconflow_url(url):
            for preset in build_siliconflow_preset_voices(model):
                if preset not in seen:
                    seen.add(preset)
                    merged.append(preset)
        if cache_key:
            self._oai_voices_cache[cache_key] = list(merged)
        current_text = self._extract_combo_voice_id(self.combo_oai_tts_voice)
        self._populate_oai_voice_combo(merged, current_text)

    # ---------------------- 阿里云百炼 (Qwen / CosyVoice TTS) 交互 ----------------------

    def _get_ali_customization_cache_key(self) -> str:
        region = str(self.combo_ali_region.currentData() or ALIYUN_TTS_REGION_BEIJING)
        ws = self.edit_ali_workspace.text().strip()
        custom_url = self.edit_ali_custom_url.text().strip()
        endpoint, valid, _ = build_aliyun_customization_endpoint(region, ws, custom_url)
        return endpoint if valid and endpoint else ""

    def _get_cached_ali_custom_voices(self) -> List[AliyunCustomVoiceItem]:
        key = self._get_ali_customization_cache_key()
        if not key:
            return []
        return list(self._ali_custom_voices_cache.get(key, []))

    def _build_ali_voice_entries(self, model: str) -> List[Tuple[str, str]]:
        """
        构建百炼 Voice 下拉条目 [(display_label, pure_voice_id)]：
        1. 匹配当前 model 的已拉取云端自定义音色置顶；
        2. 拼接当前 model 兼容的内置系统音色（附带简洁可读备注）。
        """
        clean_model = (model or "").strip()
        entries: List[Tuple[str, str]] = []
        seen = set()
        custom_tag = t("tts.ali_custom_voice_tag")

        for item in self._get_cached_ali_custom_voices():
            if not item.voice_id or item.voice_id in seen:
                continue
            if item.target_model and clean_model and item.target_model != clean_model:
                continue
            seen.add(item.voice_id)
            status_suffix = f" · {item.status}" if item.status and item.status != "OK" else ""
            label = f"{item.voice_id} · [{custom_tag}{status_suffix}]"
            entries.append((label, item.voice_id))

        is_en = get_language() == LANG_EN
        for vid, zh_desc, en_desc in get_aliyun_system_voices(clean_model):
            if vid in seen:
                continue
            seen.add(vid)
            desc = en_desc if is_en else zh_desc
            label = f"{vid} · {desc}" if desc else vid
            entries.append((label, vid))

        return entries

    def _update_ali_voice_hint(self, model: str) -> None:
        if aliyun_model_has_no_system_voices(model):
            self.lbl_ali_voice_hint.setObjectName("WarnHintLabel")
            self.lbl_ali_voice_hint.setText(t("tts.ali_voice_hint_no_sys"))
        else:
            self.lbl_ali_voice_hint.setObjectName("HintLabel")
            self.lbl_ali_voice_hint.setText(t("tts.ali_voice_hint"))
        self.lbl_ali_voice_hint.style().unpolish(self.lbl_ali_voice_hint)
        self.lbl_ali_voice_hint.style().polish(self.lbl_ali_voice_hint)

    def _refresh_ali_voice_combo(
        self,
        model: str,
        preserve_voice: str,
        allow_auto_switch: bool = False,
    ) -> str:
        """
        刷新百炼 Voice 下拉框为「当前模型匹配的云端自定义音色 + 当前模型兼容系统音色」。
        当 allow_auto_switch=True 且当前音色明显属于其他旧模型的系统音色时，
        平滑切换到新模型首个默认合法音色（无系统音色模型则选首个匹配自定义音色或清空）并弹柔和 Toast。
        返回最终生效的纯 voice_id。
        """
        clean_model = (model or "").strip()
        clean_voice = (preserve_voice or "").strip()
        entries = self._build_ali_voice_entries(clean_model)
        self._update_ali_voice_hint(clean_model)

        final_voice = clean_voice
        toast_msg = ""
        if allow_auto_switch and clean_model:
            # 判断是否跨模型不兼容：1) 属于其他模型的系统音色；2) 属于缓存里绑定其他模型的云端自定义音色
            incompatible = is_aliyun_voice_incompatible_system_voice(clean_model, clean_voice)
            if not incompatible and clean_voice:
                for item in self._get_cached_ali_custom_voices():
                    if item.voice_id == clean_voice and item.target_model and item.target_model != clean_model:
                        incompatible = True
                        break
            if incompatible or (not clean_voice and entries):
                if entries:
                    final_voice = entries[0][1]
                    if final_voice != clean_voice:
                        toast_msg = t(
                            "tts.ali_toast_voice_auto_switched",
                            model=clean_model,
                            voice=final_voice,
                        )
                elif aliyun_model_has_no_system_voices(clean_model):
                    final_voice = ""
                    if clean_voice:
                        toast_msg = t("tts.ali_toast_voice_cleared_no_sys", model=clean_model)

        self._populate_voice_combo(self.combo_ali_voice, entries, final_voice)
        if toast_msg:
            self.toast.info(toast_msg, duration_ms=3400)
        return final_voice

    def _on_ali_model_committed(self, *_args) -> None:
        if self._loading_ui:
            return
        new_model = self.combo_ali_model.currentText().strip()
        if new_model == self._last_ali_tts_model:
            return
        self._last_ali_tts_model = new_model
        cur_voice = self._extract_combo_voice_id(self.combo_ali_voice)
        self._refresh_ali_voice_combo(new_model, preserve_voice=cur_voice, allow_auto_switch=True)
        self._schedule_tts_autosave()

    def _on_ali_voice_activated(self, index: int) -> None:
        if 0 <= index < self.combo_ali_voice.count():
            data = self.combo_ali_voice.itemData(index)
            if isinstance(data, str) and data.strip():
                self.combo_ali_voice.blockSignals(True)
                self.combo_ali_voice.setEditText(data.strip())
                self.combo_ali_voice.blockSignals(False)
        self._schedule_tts_autosave()

    def _on_fetch_ali_voices_clicked(self) -> None:
        region = str(self.combo_ali_region.currentData() or ALIYUN_TTS_REGION_BEIJING)
        ws = self.edit_ali_workspace.text().strip()
        custom_url = self.edit_ali_custom_url.text().strip()
        key = self.edit_ali_key.text().strip()
        model = self.combo_ali_model.currentText().strip() or ALIYUN_TTS_MODELS[0]
        cur_voice = self._extract_combo_voice_id(self.combo_ali_voice)

        endpoint, valid, _ = build_aliyun_customization_endpoint(region, ws, custom_url)
        if not valid or not endpoint:
            self._refresh_ali_voice_combo(model, preserve_voice=cur_voice, allow_auto_switch=False)
            self.toast.warning(t("tts.ali_toast_need_endpoint"))
            return
        if not key:
            self._refresh_ali_voice_combo(model, preserve_voice=cur_voice, allow_auto_switch=False)
            self.toast.warning(t("tts.ali_toast_need_key"))
            return

        self._flush_pending_autosaves()
        self.btn_fetch_ali_voices.setEnabled(False)
        self.btn_fetch_ali_voices.setText(t("common.fetching"))
        self.fetch_aliyun_voices_requested.emit(region, ws, custom_url, key)

    def _on_open_ali_voice_dialog(self) -> None:
        region = str(self.combo_ali_region.currentData() or ALIYUN_TTS_REGION_BEIJING)
        ws = self.edit_ali_workspace.text().strip()
        custom_url = self.edit_ali_custom_url.text().strip()
        key = self.edit_ali_key.text().strip()
        model = self.combo_ali_model.currentText().strip() or ALIYUN_TTS_MODELS[0]
        dlg = AliyunVoiceDialog(
            region=region,
            workspace_id=ws,
            custom_url=custom_url,
            api_key=key,
            model=model,
            theme=self._theme,
            parent=self,
        )
        dlg.voice_selected.connect(self._on_ali_voice_selected)
        dlg.voices_mutated.connect(self._on_ali_voices_mutated)
        dlg.log_message.connect(self.append_log)
        dlg.exec()

    def _on_ali_voice_selected(self, voice_id: str, target_model: str, status: str = "") -> None:
        clean_vid = (voice_id or "").strip()
        clean_model = (target_model or "").strip()
        if not clean_vid:
            return
        if clean_model:
            self.combo_ali_model.blockSignals(True)
            idx = self.combo_ali_model.findText(clean_model)
            if idx >= 0:
                self.combo_ali_model.setCurrentIndex(idx)
            else:
                self.combo_ali_model.setEditText(clean_model)
            self.combo_ali_model.blockSignals(False)
            self._last_ali_tts_model = clean_model
        effective_model = self.combo_ali_model.currentText().strip() or ALIYUN_TTS_MODELS[0]
        # 确保该新音色也在内存缓存中可见，方便下拉立刻列出
        cache_key = self._get_ali_customization_cache_key()
        if cache_key:
            cached = list(self._ali_custom_voices_cache.get(cache_key, []))
            if not any(v.voice_id == clean_vid for v in cached):
                cached.insert(
                    0,
                    AliyunCustomVoiceItem(
                        voice_id=clean_vid,
                        target_model=clean_model or effective_model,
                        status=(status or "").strip().upper(),
                    ),
                )
                self._ali_custom_voices_cache[cache_key] = cached
        self._refresh_ali_voice_combo(effective_model, preserve_voice=clean_vid, allow_auto_switch=False)
        status_upper = (status or "").strip().upper()
        if status_upper and status_upper != "OK":
            self.toast.info(
                t("tts.ali_toast_voice_deploying", voice=clean_vid, status=status_upper),
                duration_ms=4200,
            )
        self._schedule_tts_autosave()

    def _on_ali_voices_mutated(self, items: List[Any]) -> None:
        cache_key = self._get_ali_customization_cache_key()
        parsed = [it for it in items if isinstance(it, AliyunCustomVoiceItem)]
        if cache_key:
            self._ali_custom_voices_cache[cache_key] = parsed
        model = self.combo_ali_model.currentText().strip() or ALIYUN_TTS_MODELS[0]
        cur_voice = self._extract_combo_voice_id(self.combo_ali_voice)
        self._refresh_ali_voice_combo(model, preserve_voice=cur_voice, allow_auto_switch=False)

    def _sync_ali_endpoint_mode_ui(self) -> None:
        is_custom = str(self.combo_ali_region.currentData() or "") == ALIYUN_TTS_REGION_CUSTOM
        self.edit_ali_workspace.setVisible(not is_custom)
        self.edit_ali_custom_url.setVisible(is_custom)
        self.lbl_ali_endpoint_field.setText(
            t("tts.ali_field_custom_url") if is_custom else t("tts.ali_field_workspace")
        )
        self.tts_stack.sync_height()

    def _on_ali_region_changed(self) -> None:
        self._sync_ali_endpoint_mode_ui()
        self._update_ali_url_preview()
        self._schedule_tts_autosave()

    def _on_ali_endpoint_changed(self) -> None:
        self._update_ali_url_preview()
        self._schedule_tts_autosave()

    def _update_ali_url_preview(self) -> None:
        region = str(self.combo_ali_region.currentData() or ALIYUN_TTS_REGION_BEIJING)
        ws = self.edit_ali_workspace.text().strip()
        custom_url = self.edit_ali_custom_url.text().strip()
        self.lbl_ali_url_preview.setText(format_aliyun_endpoint_preview(region, ws, custom_url))

    def _on_toggle_ali_key_visibility(self, checked: bool) -> None:
        self.edit_ali_key.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )
        self.btn_toggle_ali_key.setText(t("common.hide") if checked else t("common.show"))

    def _on_ali_adv_changed(self) -> None:
        self._update_ali_adv_summary()
        self._schedule_tts_autosave()

    def _update_ali_adv_summary(self) -> None:
        parts: List[str] = []
        inst = self.edit_ali_instruction.text().strip()
        if inst:
            shown = inst if len(inst) <= 14 else inst[:12] + "…"
            parts.append(t("tts.ali_adv_summary_inst", shown=shown))
        lang = str(self.combo_ali_lang.currentData() or "").strip()
        if lang:
            parts.append(lang)
        sr = int(self.combo_ali_sr.currentData() or 0)
        if sr > 0:
            parts.append(f"{sr}Hz")
        if self.switch_ali_md_filter.isChecked():
            parts.append(t("tts.ali_adv_summary_md"))
        self.card_ali_adv.set_summary(" · ".join(parts) if parts else t("tts.ali_adv_summary_default"))

    def _on_ali_tts_channel_changed(self, name: str) -> None:
        if self._loading_ui or not name:
            return
        self._tts_autosave_timer.stop()
        ch = self.config_mgr.set_active_aliyun_tts_channel(name, save=True)
        if ch is None:
            return
        self._loading_ui = True
        try:
            self._apply_aliyun_tts_channel_fields(ch)
        finally:
            self._loading_ui = False
        self.append_log("INFO", f"已切换阿里云百炼 TTS 渠道：「{name}」（模型：{ch.get('model', '')}）")
        self.toast.success(t("tts.toast_ch_switched", name=name))
        self.config_updated.emit()

    def _on_save_current_ali_tts_channel(self) -> None:
        self._tts_autosave_timer.stop()
        name = self.combo_ali_tts_channel.currentText().strip() or DEFAULT_CHANNEL_NAME
        payload = self._collect_aliyun_tts_channel_payload()
        self.config_mgr.save_aliyun_tts_channel(name, payload, set_active=True, save=True)
        self.append_log("INFO", f"已更新并保存阿里云百炼 TTS 渠道：「{name}」")
        self.toast.success(t("tts.toast_ch_saved", name=name))
        self.config_updated.emit()

    def _on_save_as_ali_tts_channel(self) -> None:
        new_name, ok = QInputDialog.getText(
            self, t("tts.ali_dlg_save_as_title"), t("tts.ali_dlg_save_as_label")
        )
        if not ok:
            return
        new_name = new_name.strip()
        if not new_name:
            self.toast.warning(t("brain.toast_ch_empty"))
            return
        self._tts_autosave_timer.stop()
        payload = self._collect_aliyun_tts_channel_payload()
        self.config_mgr.save_aliyun_tts_channel(new_name, payload, set_active=True, save=True)
        self._loading_ui = True
        try:
            if self.combo_ali_tts_channel.findText(new_name) < 0:
                self.combo_ali_tts_channel.addItem(new_name)
            self.combo_ali_tts_channel.setCurrentText(new_name)
        finally:
            self._loading_ui = False
        self.append_log("INFO", f"已新建并切换到阿里云百炼 TTS 渠道：「{new_name}」")
        self.toast.success(t("tts.toast_ch_cloned", name=new_name))
        self.config_updated.emit()

    def _on_rename_ali_tts_channel(self) -> None:
        old_name = self.combo_ali_tts_channel.currentText().strip()
        if not old_name:
            return
        new_name, ok = QInputDialog.getText(
            self,
            t("tts.ali_dlg_rename_title"),
            t("tts.ali_dlg_rename_label", name=old_name),
            text=old_name,
        )
        if not ok:
            return
        new_name = new_name.strip()
        if not new_name:
            self.toast.warning(t("brain.toast_ch_empty"))
            return
        if new_name == old_name:
            return
        if new_name in self.config_mgr.get_aliyun_tts_channels():
            self.toast.warning(t("tts.toast_ch_exists", name=new_name))
            return
        if self.config_mgr.rename_aliyun_tts_channel(old_name, new_name, save=True):
            self.combo_ali_tts_channel.blockSignals(True)
            idx = self.combo_ali_tts_channel.findText(old_name)
            if idx >= 0:
                self.combo_ali_tts_channel.setItemText(idx, new_name)
                self.combo_ali_tts_channel.setCurrentIndex(idx)
            self.combo_ali_tts_channel.blockSignals(False)
            self.append_log("INFO", f"已将阿里云百炼 TTS 渠道「{old_name}」重命名为「{new_name}」")
            self.toast.success(t("brain.toast_ch_renamed", name=new_name))
            self.config_updated.emit()

    def _on_delete_ali_tts_channel(self) -> None:
        name = self.combo_ali_tts_channel.currentText().strip()
        if len(self.config_mgr.get_aliyun_tts_channels()) <= 1:
            self.toast.warning(t("tts.ali_toast_ch_keep_one"))
            return
        reply = QMessageBox.question(
            self,
            t("brain.dlg_del_title"),
            t("tts.ali_dlg_del_text", name=name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._tts_autosave_timer.stop()
        if self.config_mgr.delete_aliyun_tts_channel(name, save=True):
            self.load_from_config()
            self.append_log("INFO", f"已删除阿里云百炼 TTS 渠道：「{name}」")
            self.toast.success(t("tts.toast_ch_deleted", name=name))
            self.config_updated.emit()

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
        self.toast.success(t("tts.toast_ch_switched", name=name))
        self.config_updated.emit()

    def _on_save_current_oai_tts_channel(self) -> None:
        self._tts_autosave_timer.stop()
        name = self.combo_oai_tts_channel.currentText().strip() or DEFAULT_CHANNEL_NAME
        payload = self._collect_oai_tts_channel_payload()
        self.config_mgr.save_oai_tts_channel(name, payload, set_active=True, save=True)
        self.append_log("INFO", f"已更新并保存 OpenAI TTS 渠道：「{name}」")
        self.toast.success(t("tts.toast_ch_saved", name=name))
        self.config_updated.emit()

    def _on_save_as_oai_tts_channel(self) -> None:
        new_name, ok = QInputDialog.getText(self, t("tts.dlg_save_as_title"), t("tts.dlg_save_as_label"))
        if not ok:
            return
        new_name = new_name.strip()
        if not new_name:
            self.toast.warning(t("brain.toast_ch_empty"))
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
        self.toast.success(t("tts.toast_ch_cloned", name=new_name))
        self.config_updated.emit()

    def _on_rename_oai_tts_channel(self) -> None:
        old_name = self.combo_oai_tts_channel.currentText().strip()
        if not old_name:
            return
        new_name, ok = QInputDialog.getText(
            self, t("tts.dlg_rename_title"), t("tts.dlg_rename_label", name=old_name), text=old_name
        )
        if not ok:
            return
        new_name = new_name.strip()
        if not new_name:
            self.toast.warning(t("brain.toast_ch_empty"))
            return
        if new_name == old_name:
            return
        if new_name in self.config_mgr.get_oai_tts_channels():
            self.toast.warning(t("tts.toast_ch_exists", name=new_name))
            return
        if self.config_mgr.rename_oai_tts_channel(old_name, new_name, save=True):
            self.combo_oai_tts_channel.blockSignals(True)
            idx = self.combo_oai_tts_channel.findText(old_name)
            if idx >= 0:
                self.combo_oai_tts_channel.setItemText(idx, new_name)
                self.combo_oai_tts_channel.setCurrentIndex(idx)
            self.combo_oai_tts_channel.blockSignals(False)
            self.append_log("INFO", f"已将 OpenAI TTS 渠道「{old_name}」重命名为「{new_name}」")
            self.toast.success(t("brain.toast_ch_renamed", name=new_name))
            self.config_updated.emit()

    def _on_delete_oai_tts_channel(self) -> None:
        name = self.combo_oai_tts_channel.currentText().strip()
        if len(self.config_mgr.get_oai_tts_channels()) <= 1:
            self.toast.warning(t("tts.toast_ch_keep_one"))
            return
        reply = QMessageBox.question(
            self,
            t("brain.dlg_del_title"),
            t("tts.dlg_del_text", name=name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._tts_autosave_timer.stop()
        if self.config_mgr.delete_oai_tts_channel(name, save=True):
            self.load_from_config()
            self.append_log("INFO", f"已删除 OpenAI TTS 渠道：「{name}」")
            self.toast.success(t("tts.toast_ch_deleted", name=name))
            self.config_updated.emit()

    def _on_save_tts(self) -> None:
        self._tts_autosave_timer.stop()
        self._volume_save_timer.stop()
        self._save_tts_fields_to_config()
        self.append_log("INFO", "已保存嘴巴配置到 config.json")
        self.toast.success(t("tts.toast_saved"))
        self.config_updated.emit()

    def _on_test_tts_clicked(self) -> None:
        self._tts_autosave_timer.stop()
        self._volume_save_timer.stop()
        self._save_tts_fields_to_config()
        self.config_updated.emit()
        text = self.edit_test_tts_text.text().strip()
        emo = self.edit_test_tts_emo.text().strip() or t("tts.test_emo_default")
        if not text:
            self.toast.warning(t("tts.toast_need_test_text"))
            return
        self.btn_test_tts.setEnabled(False)
        self.toast.info(t("tts.toast_testing"))
        self.test_tts_requested.emit(text, emo)

    @staticmethod
    def _extract_combo_voice_id(combo: QComboBox) -> str:
        """从带可读备注的音色下拉框安全提取纯 voice_id / uri，确保输入框与 config.json 绝对干净。"""
        text = combo.currentText().strip()
        if not text:
            return ""
        for i in range(combo.count()):
            if combo.itemText(i) == text:
                data = combo.itemData(i)
                if isinstance(data, str) and data.strip():
                    return data.strip()
        # 兜底：若仍保留了 " · " 格式化展示，识别硅基流动 ("昵称 · speech:...") 或百炼 ("voice_id · 描述")
        if " · " in text:
            left, right = text.split(" · ", 1)
            if right.strip().lower().startswith("speech:"):
                return right.strip()
            return left.strip()
        return text

    def _normalize_combo_voice_edit(self, combo: QComboBox) -> None:
        pure = self._extract_combo_voice_id(combo)
        if pure and pure != combo.currentText().strip():
            combo.blockSignals(True)
            combo.setEditText(pure)
            combo.blockSignals(False)

    @staticmethod
    def _populate_voice_combo(
        combo: QComboBox,
        entries: List[Tuple[str, str]],
        preserve_voice: str,
    ) -> None:
        """填充带可读备注的音色下拉框：下拉项展示可读文案、Qt.UserRole 存纯 ID、输入框始终保持纯 ID。"""
        current = (preserve_voice or "").strip()
        combo.blockSignals(True)
        combo.clear()
        for label, pure_id in entries:
            combo.addItem(label, pure_id)
        combo.setCurrentIndex(-1)
        combo.setEditText(current)
        combo.blockSignals(False)

    def _populate_oai_voice_combo(self, voices: List[str], preserve_voice: str) -> None:
        entries: List[Tuple[str, str]] = []
        for vid in voices:
            clean = str(vid or "").strip()
            if not clean:
                continue
            label = self._oai_voice_labels.get(clean, clean)
            entries.append((label, clean))
        self._populate_voice_combo(self.combo_oai_tts_voice, entries, preserve_voice)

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

    def _restore_cached_voices_for_combo(
        self,
        base_url: str,
        current_voice: str,
        model: str = "",
    ) -> None:
        cache_key = get_openai_voices_cache_key(base_url, model=model)
        cached = self._oai_voices_cache.get(cache_key, []) if cache_key else []
        self._populate_oai_voice_combo(cached, current_voice)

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
            display_name=t("skins.multi_name"),
            pixmap=multi_pm,
            active=(active_skin == ""),
            deletable=False,
            tooltip=t("skins.multi_tip"),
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
            label = t("skins.builtin_prefix", name=f"{builtin_path.stem}{tag}")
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
                tooltip=t("skins.builtin_tip", name=builtin_path.name),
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
                tooltip=t("skins.custom_tip", name=skin_path.name, path=skin_path),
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
        self.toast.success(t("skins.toast_refreshed", count=len(self._skin_cards)))

    def _on_skin_card_selected(self, skin_key: str) -> None:
        for card in self._skin_cards:
            card.set_active(card.skin_key == skin_key)
        self.config_mgr.update_section("pet", {"active_skin": skin_key}, save=True)
        self.skin_changed.emit(skin_key)
        if not skin_key:
            display = t("skins.multi_name")
        elif skin_key.startswith(BUILTIN_SKIN_PREFIX):
            display = t("skins.builtin_prefix", name=Path(skin_key[len(BUILTIN_SKIN_PREFIX):]).stem)
        else:
            display = Path(skin_key).stem
        self.toast.success(t("skins.toast_switched", name=display))

    def _on_import_skins(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            t("skins.dlg_import_title"),
            "",
            t("skins.dlg_import_filter"),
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
            self.toast.warning(t("skins.toast_import_invalid"))
            return

        first_skin = imported[0]
        self.config_mgr.update_section("pet", {"active_skin": first_skin}, save=True)
        self.refresh_skin_gallery()
        self.skin_changed.emit(first_skin)
        self.append_log("INFO", f"已导入 {len(imported)} 个立绘：{', '.join(imported)}，并切换至「{first_skin}」")
        self.toast.success(t("skins.toast_imported", count=len(imported), name=Path(first_skin).stem))

    def _on_delete_skin_card(self, skin_name: str) -> None:
        if not skin_name or skin_name.startswith(BUILTIN_SKIN_PREFIX):
            self.toast.info(t("skins.toast_builtin_readonly"))
            return
        reply = QMessageBox.question(
            self,
            t("skins.dlg_del_title"),
            t("skins.dlg_del_text", name=skin_name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        target = SKINS_DIR / skin_name
        try:
            if target.exists():
                target.unlink()
        except Exception as exc:
            self.toast.error(t("skins.toast_del_fail", err=exc))
            return

        active_skin = str(self.config_mgr.get_section("pet").get("active_skin", ""))
        if active_skin == skin_name:
            remaining = list_skin_files(SKINS_DIR)
            fallback = remaining[0].name if remaining else ""
            self.config_mgr.update_section("pet", {"active_skin": fallback}, save=True)
            self.skin_changed.emit(fallback)

        self.refresh_skin_gallery()
        self.append_log("INFO", f"已删除立绘：「{skin_name}」")
        self.toast.success(t("skins.toast_deleted", name=Path(skin_name).stem))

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
        self.toast.info(t("skins.toast_scale_reset"))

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
        self.toast.success(t("logs.toast_copied"))

    def _on_clear_logs(self) -> None:
        self._log_entries.clear()
        self.log_view.clear()
        self.toast.info(t("logs.toast_cleared"))

    def _on_reset_usage_clicked(self) -> None:
        reply = QMessageBox.question(
            self,
            t("logs.dlg_reset_title"),
            t("logs.dlg_reset_text"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.reset_usage_requested.emit()
            self.toast.success(t("logs.toast_usage_reset"))

    # ---------------------- 版本更新推送通知栏 ----------------------

    def _on_check_updates_clicked(self) -> None:
        self.check_updates_requested.emit()

    def _on_download_update_clicked(self) -> None:
        if self._last_update_result is not None:
            target_url = self._last_update_result.get_download_url(get_language())
        else:
            target_url = (
                "https://github.com/mohu-max/AIpet/releases/latest"
                if get_language() == LANG_EN
                else "https://22339999.xyz/aipet/"
            )
        opened = QDesktopServices.openUrl(QUrl(target_url))
        if not opened:
            try:
                webbrowser.open(target_url)
            except Exception:
                pass
        self.toast.info(t("update.toast_opening_url"))

    def _render_update_banner(self) -> None:
        self.lbl_update_badge.setText(t("update.current_badge", version=APP_VERSION))
        is_checking = self._update_state == "checking"
        self.btn_check_updates.setEnabled(not is_checking)
        self.btn_check_updates.setText(t("update.btn_checking") if is_checking else t("update.btn_check"))
        self.btn_download_update.setText(t("update.btn_download"))
        self.btn_download_update.setToolTip(
            t("update.btn_download_tip_en") if get_language() == LANG_EN else t("update.btn_download_tip_zh")
        )

        has_update = (
            self._update_state == "available"
            and self._last_update_result is not None
            and self._last_update_result.has_update
        )
        self.update_banner.setProperty("hasUpdate", "true" if has_update else "false")
        _repolish(self.update_banner)

        if is_checking:
            self.lbl_update_title.setText(t("update.checking_text"))
            self.lbl_update_notes.hide()
            self.btn_download_update.hide()
        elif has_update and self._last_update_result is not None:
            res = self._last_update_result
            self.lbl_update_title.setText(
                t("update.available_title", latest=res.latest_version, current=res.current_version)
            )
            notes_raw = (res.notes or "").strip()
            if notes_raw:
                single_line = " ".join(notes_raw.splitlines()).strip()
                shown = single_line if len(single_line) <= 96 else single_line[:94] + "…"
                self.lbl_update_notes.setText(t("update.available_notes", notes=shown))
                self.lbl_update_notes.setToolTip(notes_raw)
                self.lbl_update_notes.show()
            else:
                self.lbl_update_notes.hide()
            self.btn_download_update.show()
        elif self._update_state == "latest":
            self.lbl_update_title.setText(t("update.latest_text", version=APP_VERSION))
            self.lbl_update_notes.hide()
            self.btn_download_update.hide()
        else:
            self.lbl_update_title.setText(t("update.idle_text"))
            self.lbl_update_notes.hide()
            self.btn_download_update.hide()

    def set_update_checking(self, manual: bool = False) -> None:
        if manual:
            self._update_state = "checking"
            self._render_update_banner()

    def show_update_result(self, result: UpdateCheckResult, manual: bool = False) -> None:
        if not result.ok:
            # 恢复此前有效状态（静默检测失败不打扰；手动点击失败弹 Toast）
            if self._last_update_result is not None and self._last_update_result.ok:
                self._update_state = "available" if self._last_update_result.has_update else "latest"
            else:
                self._update_state = "idle"
            self._render_update_banner()
            if manual:
                short_err = (result.error or "").strip().splitlines()[0][:64]
                self.toast.error(t("update.toast_failed", err=short_err))
            return

        self._last_update_result = result
        if result.has_update:
            self._update_state = "available"
            self._render_update_banner()
            if manual:
                self.toast.success(t("update.toast_available", latest=result.latest_version), duration_ms=3200)
        else:
            self._update_state = "latest"
            self._render_update_banner()
            if manual:
                self.toast.info(t("update.toast_latest", version=APP_VERSION))

    # ---------------------- 全局国际化实时刷新 ----------------------

    def retranslate_ui(self) -> None:
        """切换语言后即时刷新全控制台所有 UI 文案（绝不改写已保存人设正文、预设名、渠道名或旧日志）。"""
        self.setWindowTitle(t("window.title", app_name=APP_NAME))

        # 侧边栏
        self.lbl_brand_sub.setText(t("sidebar.brand_sub"))
        for idx, (nav_key, title_key, sub_key) in enumerate(_NAV_KEYS):
            if idx < len(self._nav_buttons):
                self._nav_buttons[idx].setText(t(nav_key))
            if idx < len(self._page_headers):
                lbl_t, lbl_s = self._page_headers[idx]
                lbl_t.setText(t(title_key))
                lbl_s.setText(t(sub_key))

        self.lbl_auto_watch.setText(t("sidebar.auto_watch"))
        self.switch_auto_watch.setToolTip(t("sidebar.auto_watch_tip"))
        self.btn_quick_roast.setText(t("sidebar.quick_roast"))
        self.btn_quick_roast.setToolTip(t("sidebar.quick_roast_tip"))
        self.set_pet_hidden_state(self._pet_hidden)
        self.btn_summon_pet.setText(t("sidebar.summon_pet"))
        self.btn_summon_pet.setToolTip(t("sidebar.summon_pet_tip"))
        self._update_theme_toggle_text()
        self.btn_lang_toggle.setText(t("sidebar.lang_btn"))
        self.btn_lang_toggle.setToolTip(t("sidebar.lang_tip"))

        # Page 0: 人设预设
        self.card_persona_list.set_title(t("persona.saved_list"))
        self.btn_new_preset.setText(t("persona.new_btn"))
        self.btn_new_preset.setToolTip(t("persona.new_btn_tip"))
        self.btn_rename_preset.setText(t("common.rename"))
        self.btn_del_preset.setText(t("common.delete"))
        if not self._current_preset_name:
            self.lbl_editor_preset_name.setText(t("persona.current_fallback"))
        self._set_persona_dirty(self._persona_dirty)
        self._update_prompt_counter()
        self.btn_clone_preset.setText(t("common.save_as"))
        self.btn_clone_preset.setToolTip(t("persona.clone_tip"))
        self.btn_save_preset.setText(t("persona.save_btn"))
        self.btn_save_preset.setToolTip(t("persona.save_btn_tip"))
        self.lbl_persona_hint.setText(t("persona.hint"))
        self.edit_prompt.setPlaceholderText(t("persona.placeholder"))
        self.card_format_prompt.set_title(t("persona.format_card_title"))
        self.switch_append_format.setToolTip(t("persona.format_switch_tip"))
        self.lbl_format_hint.setText(t("persona.format_hint"))
        self.btn_reset_format_prompt.setText(t("persona.format_reset_btn"))
        self.edit_format_prompt.setPlaceholderText(t("persona.format_placeholder"))
        self._update_format_prompt_summary()

        # Page 1: 大脑模型
        self.card_brain_ch.set_title(t("brain.ch_card_title"))
        self.card_brain_ch.set_subtitle(t("brain.ch_card_sub"))
        self.lbl_brain_channel.setText(t("brain.field_channel"))
        self.btn_save_bch.setText(t("common.save_current"))
        self.btn_save_bch.setToolTip(t("brain.btn_save_ch_tip"))
        self.btn_new_bch.setText(t("common.save_as"))
        self.btn_rename_bch.setText(t("common.rename"))
        self.btn_rename_bch.setToolTip(t("brain.btn_rename_ch_tip"))
        self.btn_del_bch.setText(t("common.delete"))

        self.card_brain_api.set_title(t("brain.api_card_title"))
        self.card_brain_api.set_subtitle(t("brain.api_card_sub"))
        self.lbl_brain_base_url.setText(t("brain.field_base_url"))
        self.edit_base_url.setPlaceholderText(t("brain.url_placeholder"))
        self._update_brain_url_preview()
        self.lbl_brain_api_key.setText(t("brain.field_api_key"))
        self.btn_toggle_key.setText(t("common.hide") if self.btn_toggle_key.isChecked() else t("common.show"))
        self.lbl_brain_model.setText(t("brain.field_model"))
        if self.combo_brain_model.lineEdit() is not None:
            self.combo_brain_model.lineEdit().setPlaceholderText(t("brain.model_placeholder"))
        if self.btn_fetch_brain_models.isEnabled():
            self.btn_fetch_brain_models.setText(t("common.fetch_models"))
        else:
            self.btn_fetch_brain_models.setText(t("common.fetching"))
        self.btn_fetch_brain_models.setToolTip(t("brain.fetch_models_tip"))
        self.lbl_brain_temp.setText(t("brain.field_temp"))
        self.lbl_brain_think.setText(t("brain.field_thinking"))
        self.switch_thinking_mode.setToolTip(t("brain.thinking_tip"))
        self._sync_thinking_controls(bool(self.switch_thinking_mode.isChecked()))
        self.lbl_reasoning_effort.setText(t("brain.field_effort"))
        self.combo_reasoning_effort.blockSignals(True)
        for i in range(self.combo_reasoning_effort.count()):
            val = str(self.combo_reasoning_effort.itemData(i) or "low")
            self.combo_reasoning_effort.setItemText(i, t(f"brain.effort_{val}"))
        self.combo_reasoning_effort.blockSignals(False)
        self.btn_save_brain.setText(t("brain.btn_save"))
        self.btn_save_brain.setToolTip(t("brain.btn_save_tip"))
        self.btn_test_vision.setText(t("brain.btn_test"))
        self.btn_test_vision.setToolTip(t("brain.btn_test_tip"))
        self.vision_result_box.setPlaceholderText(t("brain.test_placeholder"))

        self.card_watch_adv.set_title(t("brain.adv_card_title"))
        self.lbl_watch_interval.setText(t("brain.field_interval"))
        self.spin_interval.setSuffix(t("common.unit_sec"))
        self.lbl_watch_compress.setText(t("brain.field_compress"))
        self.lbl_watch_jq.setText(t("brain.field_jpeg"))
        self.lbl_watch_diff.setText(t("brain.field_diff"))
        self.lbl_diff_hint.setText(t("brain.diff_hint"))
        self.lbl_watch_memory.setText(t("brain.field_memory"))
        self.spin_memory_size.setSuffix(t("common.unit_rounds"))
        self.spin_memory_size.setToolTip(t("brain.memory_tip"))
        self.btn_clear_memory.setText(t("brain.btn_clear_mem"))
        self.lbl_watch_timeout.setText(t("brain.field_timeout"))
        self.spin_brain_timeout.setSuffix(t("common.unit_sec"))
        self.lbl_watch_exclude.setText(t("brain.field_exclude"))
        self.lbl_cap_hint.setText(t("brain.exclude_hint"))
        self.update_memory_count(self._cached_memory_total, int(self.spin_memory_size.value()))

        # Page 2: 嘴巴语音
        self.card_tts_common.set_title(t("tts.common_title"))
        self.card_tts_common.set_subtitle(t("tts.common_sub"))
        self.lbl_tts_en.setText(t("tts.enable_label"))
        self.switch_tts_enabled.setToolTip(t("tts.enable_tip"))
        self.lbl_tts_engine.setText(t("tts.field_engine"))
        self.combo_tts_engine.blockSignals(True)
        for i, eng_id in enumerate(self._tts_engine_ids):
            if i < self.combo_tts_engine.count():
                self.combo_tts_engine.setItemText(i, self._tts_engine_display_label(eng_id))
        self.combo_tts_engine.blockSignals(False)
        self.lbl_tts_volume.setText(t("tts.field_volume"))
        self.lbl_tts_quick_test.setText(t("tts.field_quick_test"))
        self.edit_test_tts_text.setPlaceholderText(t("tts.test_text_placeholder"))
        self.edit_test_tts_emo.setPlaceholderText(t("tts.test_emo_placeholder"))
        self.btn_test_tts.setText(t("tts.btn_test"))
        self.btn_save_tts.setText(t("tts.btn_save"))
        self.btn_save_tts.setToolTip(t("tts.btn_save_tip"))

        self.card_tts_win.set_title(t("tts.win_card_title"))
        self.card_tts_win.set_subtitle(t("tts.win_card_sub"))
        self.lbl_win_voice.setText(t("tts.win_field_voice"))
        self._retranslate_win_voice_combo()
        if self.btn_refresh_win_voices.isEnabled():
            self.btn_refresh_win_voices.setText(t("tts.win_btn_refresh"))
        else:
            self.btn_refresh_win_voices.setText(t("common.refreshing"))
        self.btn_refresh_win_voices.setToolTip(t("tts.win_btn_refresh_tip"))
        self.lbl_win_rate_field.setText(t("tts.win_field_rate"))
        self.lbl_win_rate.setText(self._format_win_rate_label(int(self.slider_win_rate.value())))
        self.btn_reset_win_rate.setText(t("tts.win_btn_reset_rate"))
        self.lbl_win_tip.setText(t("tts.win_tip"))

        self.card_oai_ch.set_title(t("tts.oai_ch_title"))
        self.card_oai_ch.set_subtitle(t("tts.oai_ch_sub"))
        self.lbl_oai_channel.setText(t("brain.field_channel"))
        self.btn_save_tch.setText(t("common.save_current"))
        self.btn_new_tch.setText(t("common.save_as"))
        self.btn_rename_tch.setText(t("common.rename"))
        self.btn_rename_tch.setToolTip(t("tts.oai_btn_rename_tip"))
        self.btn_del_tch.setText(t("common.delete"))

        self.card_oai_api.set_title(t("tts.oai_api_title"))
        self.lbl_oai_url.setText(t("brain.field_base_url"))
        self.edit_oai_tts_url.setPlaceholderText(t("tts.oai_url_placeholder"))
        self._update_oai_tts_url_preview()
        self.lbl_oai_key.setText(t("brain.field_api_key"))
        self.edit_oai_tts_key.setPlaceholderText(t("tts.oai_key_placeholder"))
        self.btn_toggle_oai_key.setText(t("common.hide") if self.btn_toggle_oai_key.isChecked() else t("common.show"))
        self.lbl_oai_model.setText(t("tts.oai_field_model"))
        if self.combo_oai_tts_model.lineEdit() is not None:
            self.combo_oai_tts_model.lineEdit().setPlaceholderText(t("tts.oai_model_placeholder"))
        if self.btn_fetch_oai_tts_models.isEnabled():
            self.btn_fetch_oai_tts_models.setText(t("common.fetch_models"))
        else:
            self.btn_fetch_oai_tts_models.setText(t("common.fetching"))
        self.btn_fetch_oai_tts_models.setToolTip(t("tts.oai_fetch_models_tip"))
        self.lbl_oai_voice.setText(t("tts.oai_field_voice"))
        if self.combo_oai_tts_voice.lineEdit() is not None:
            self.combo_oai_tts_voice.lineEdit().setPlaceholderText(t("tts.oai_voice_placeholder"))
        if self.btn_fetch_oai_tts_voices.isEnabled():
            self.btn_fetch_oai_tts_voices.setText(t("tts.oai_btn_fetch_voices"))
        else:
            self.btn_fetch_oai_tts_voices.setText(t("common.fetching"))
        self.btn_fetch_oai_tts_voices.setToolTip(t("tts.oai_fetch_voices_tip"))
        self.lbl_oai_speed_fmt.setText(t("tts.oai_field_speed_fmt"))
        self.lbl_oai_fmt.setText(t("tts.oai_field_format"))
        self.lbl_oai_timeout.setText(t("tts.oai_field_timeout"))
        self.spin_oai_tts_timeout.setSuffix(t("common.unit_sec"))
        self.spin_oai_tts_timeout.setToolTip(t("tts.oai_timeout_tip"))

        self.card_oai_adv.set_title(t("tts.oai_adv_title"))
        self.lbl_oai_emotion_mode.setText(t("tts.oai_field_emotion_mode"))
        self.combo_oai_emotion_mode.blockSignals(True)
        for i in range(self.combo_oai_emotion_mode.count()):
            m_val = self.combo_oai_emotion_mode.itemData(i)
            if m_val == OAI_TTS_EMOTION_MODE_PREFIX:
                self.combo_oai_emotion_mode.setItemText(i, t("tts.oai_emotion_mode_prefix"))
            else:
                self.combo_oai_emotion_mode.setItemText(i, t("tts.oai_emotion_mode_instructions"))
        self.combo_oai_emotion_mode.blockSignals(False)
        self.lbl_oai_instructions.setText(t("tts.oai_field_instructions"))
        self.edit_oai_tts_instructions.setPlaceholderText(t("tts.oai_instructions_placeholder"))
        self.lbl_oai_inst_hint.setText(t("tts.oai_instructions_hint"))
        self.btn_sf_manage_voices.setText(t("tts.oai_btn_sf_voices"))
        self.btn_sf_manage_voices.setToolTip(t("tts.oai_btn_sf_voices_tip"))
        self._update_oai_adv_summary()

        # Page 2-3: 阿里云百炼 (Qwen-TTS)
        self.card_ali_ch.set_title(t("tts.ali_ch_title"))
        self.card_ali_ch.set_subtitle(t("tts.ali_ch_sub"))
        self.lbl_ali_channel.setText(t("brain.field_channel"))
        self.btn_save_ach.setText(t("common.save_current"))
        self.btn_new_ach.setText(t("common.save_as"))
        self.btn_rename_ach.setText(t("common.rename"))
        self.btn_rename_ach.setToolTip(t("tts.ali_btn_rename_tip"))
        self.btn_del_ach.setText(t("common.delete"))

        self.card_ali_api.set_title(t("tts.ali_api_title"))
        self.lbl_ali_region.setText(t("tts.ali_field_region"))
        self.combo_ali_region.blockSignals(True)
        _region_i18n = {
            ALIYUN_TTS_REGION_BEIJING: "tts.ali_region_beijing",
            ALIYUN_TTS_REGION_SINGAPORE: "tts.ali_region_singapore",
            ALIYUN_TTS_REGION_FRANKFURT: "tts.ali_region_frankfurt",
            ALIYUN_TTS_REGION_CUSTOM: "tts.ali_region_custom",
        }
        for i in range(self.combo_ali_region.count()):
            r_val = self.combo_ali_region.itemData(i)
            if r_val in _region_i18n:
                self.combo_ali_region.setItemText(i, t(_region_i18n[r_val]))
        self.combo_ali_region.blockSignals(False)
        self.edit_ali_workspace.setPlaceholderText(t("tts.ali_workspace_placeholder"))
        self.edit_ali_custom_url.setPlaceholderText(t("tts.ali_custom_url_placeholder"))
        self._sync_ali_endpoint_mode_ui()
        self._update_ali_url_preview()

        self.lbl_ali_key.setText(t("brain.field_api_key"))
        self.edit_ali_key.setPlaceholderText(t("tts.ali_key_placeholder"))
        self.btn_toggle_ali_key.setText(
            t("common.hide") if self.btn_toggle_ali_key.isChecked() else t("common.show")
        )
        self.lbl_ali_model.setText(t("tts.oai_field_model"))
        if self.combo_ali_model.lineEdit() is not None:
            self.combo_ali_model.lineEdit().setPlaceholderText(t("tts.ali_model_placeholder"))
        self.lbl_ali_voice.setText(t("tts.oai_field_voice"))
        if self.combo_ali_voice.lineEdit() is not None:
            self.combo_ali_voice.lineEdit().setPlaceholderText(t("tts.ali_voice_placeholder"))
        if self.btn_fetch_ali_voices.isEnabled():
            self.btn_fetch_ali_voices.setText(t("tts.ali_btn_fetch_voices"))
        else:
            self.btn_fetch_ali_voices.setText(t("common.fetching"))
        self.btn_fetch_ali_voices.setToolTip(t("tts.ali_fetch_voices_tip"))
        cur_ali_model = self.combo_ali_model.currentText().strip() or ALIYUN_TTS_MODELS[0]
        cur_ali_voice = self._extract_combo_voice_id(self.combo_ali_voice)
        self._refresh_ali_voice_combo(cur_ali_model, preserve_voice=cur_ali_voice, allow_auto_switch=False)
        self.lbl_ali_params.setText(t("tts.ali_field_params"))
        self.lbl_ali_fmt.setText(t("tts.ali_field_format"))
        self.lbl_ali_timeout.setText(t("tts.ali_field_timeout"))
        self.spin_ali_timeout.setSuffix(t("common.unit_sec"))
        self.spin_ali_timeout.setToolTip(t("tts.ali_timeout_tip"))

        self.card_ali_adv.set_title(t("tts.ali_adv_title"))
        self.lbl_ali_instruction.setText(t("tts.ali_field_instruction"))
        self.edit_ali_instruction.setPlaceholderText(t("tts.ali_instruction_placeholder"))
        self.lbl_ali_inst_hint.setText(t("tts.ali_instruction_hint"))
        self.lbl_ali_lang.setText(t("tts.ali_field_lang"))
        self.combo_ali_lang.blockSignals(True)
        for i in range(self.combo_ali_lang.count()):
            code = str(self.combo_ali_lang.itemData(i) or "")
            self.combo_ali_lang.setItemText(i, t("tts.ali_lang_auto") if not code else code)
        self.combo_ali_lang.blockSignals(False)
        self.lbl_ali_sr.setText(t("tts.ali_field_sr"))
        self.combo_ali_sr.blockSignals(True)
        for i in range(self.combo_ali_sr.count()):
            sr = int(self.combo_ali_sr.itemData(i) or 0)
            self.combo_ali_sr.setItemText(i, t("tts.ali_sr_default") if sr == 0 else f"{sr} Hz")
        self.combo_ali_sr.blockSignals(False)
        self.lbl_ali_md.setText(t("tts.ali_field_md_filter"))
        self.lbl_ali_md_hint.setText(t("tts.ali_md_filter_hint"))
        self.btn_ali_manage_voices.setText(t("tts.ali_btn_manage_voices"))
        self.btn_ali_manage_voices.setToolTip(t("tts.ali_btn_manage_voices_tip"))
        self._update_ali_adv_summary()
        self.tts_stack.sync_height()

        # Page 3: 外观立绘
        self.card_skin_tools.set_title(t("skins.tools_title"))
        self.card_skin_tools.set_subtitle(t("skins.tools_sub"))
        self.btn_import_skins.setText(t("skins.btn_import"))
        self.btn_import_skins.setToolTip(t("skins.btn_import_tip"))
        self.btn_refresh_skins.setText(t("skins.btn_refresh"))
        self.lbl_pet_scale_field.setText(t("skins.field_scale"))
        self.btn_reset_scale.setText(t("skins.btn_reset_scale"))
        self.card_skin_wall.set_title(t("skins.wall_title"))
        self.card_skin_wall.set_subtitle(t("skins.wall_sub", path=SKINS_DIR))
        self.refresh_skin_gallery()

        # Page 4: 监控日志与更新栏
        self.kpi_session.set_title(t("logs.kpi_session"))
        self.kpi_session.retranslate_ui()
        self.kpi_today.set_title(t("logs.kpi_today_date", date=self._last_usage_date))
        self.kpi_today.retranslate_ui()
        self.btn_reset_usage.setText(t("logs.btn_reset_usage"))
        self.btn_reset_usage.setToolTip(t("logs.btn_reset_usage_tip"))
        self.card_logs.set_title(t("logs.card_title"))
        self.btn_filter_all.setText(t("logs.filter_all"))
        self.btn_filter_warn.setText(t("logs.filter_warn"))
        self.lbl_autoscroll.setText(t("logs.autoscroll"))
        self.btn_copy_logs.setText(t("logs.btn_copy"))
        self.btn_clear_logs.setText(t("logs.btn_clear"))
        self._render_update_banner()

    # ---------------------- 外部更新槽（100% 兼容 main.py） ----------------------

    def show_toast(self, message: str, level: str = "info", duration_ms: int = 2400) -> None:
        """供主控制器调用的轻量浮层提示（仅在控制台可见时展示，避免抢焦点）。"""
        if self.isVisible():
            self.toast.show(message, level=level, duration_ms=duration_ms)

    def set_pet_hidden_state(self, hidden: bool) -> None:
        self._pet_hidden = bool(hidden)
        if self._pet_hidden:
            self.btn_toggle_pet_visible.setText(t("sidebar.show_pet"))
            self.btn_toggle_pet_visible.setToolTip(t("sidebar.show_pet_tip"))
        else:
            self.btn_toggle_pet_visible.setText(t("sidebar.hide_pet"))
            self.btn_toggle_pet_visible.setToolTip(t("sidebar.hide_pet_tip"))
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
        self._last_usage_date = date_str
        session_b = stats.get("session") if isinstance(stats.get("session"), dict) else {}
        today_b = stats.get("today") if isinstance(stats.get("today"), dict) else {}
        self.kpi_session.set_title(t("logs.kpi_session"))
        self.kpi_session.update_bucket(session_b)
        self.kpi_today.set_title(t("logs.kpi_today_date", date=date_str))
        self.kpi_today.update_bucket(today_b)

    def show_fetched_models(self, kind: str, models: List[str], models_url: str, error_msg: str) -> None:
        is_tts = (kind or "").strip().lower() == "tts"
        btn = self.btn_fetch_oai_tts_models if is_tts else self.btn_fetch_brain_models
        combo = self.combo_oai_tts_model if is_tts else self.combo_brain_model
        label_name = "OpenAI TTS" if is_tts else t("brain.model_kind_label")

        btn.setEnabled(True)
        btn.setText(t("common.fetch_models"))

        if error_msg:
            self.append_log("ERROR", f"[获取模型/{label_name}] {error_msg}")
            self.toast.error(t("brain.toast_fetch_models_fail", kind=label_name, err=error_msg[:60]))
            return

        if models_url:
            # 统一使用剥离查询串的归一化 models_url 做缓存键，避免 ?type=audio 等参数导致切渠道缓存失效
            cache_url = models_url.split("?", 1)[0]
            self._models_cache[("tts" if is_tts else "chat", cache_url)] = list(models)
        current_text = combo.currentText().strip()
        self._populate_model_combo(combo, models, current_text)
        self.append_log(
            "INFO",
            f"[获取模型/{label_name}] 成功拉取 {len(models)} 个模型（来源：{models_url}）",
        )
        self.toast.success(t("brain.toast_fetch_models_ok", count=len(models), kind=label_name))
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
        warning_code: str = "",
        cloud_count: int = 0,
        preset_count: int = 0,
        voice_labels: Optional[Dict[str, str]] = None,
    ) -> None:
        self.btn_fetch_oai_tts_voices.setEnabled(True)
        self.btn_fetch_oai_tts_voices.setText(t("tts.oai_btn_fetch_voices"))

        if not ok:
            self.append_log("ERROR", f"[获取音色/OpenAI TTS] {message}")
            self.toast.error(t("tts.toast_fetch_voices_fail", err=message[:64]))
            return

        if isinstance(voice_labels, dict) and voice_labels:
            self._oai_voice_labels.update(voice_labels)

        if cache_key and voices:
            self._oai_voices_cache[cache_key] = list(voices)

        current_text = self._extract_combo_voice_id(self.combo_oai_tts_voice)
        self._populate_oai_voice_combo(voices, current_text)

        if warning_code == "sf_no_key":
            note = t("tts.toast_sf_voices_no_key", count=preset_count or len(voices))
            self.append_log("WARN", f"[获取音色/硅基流动] {note}")
            self.toast.warning(note, duration_ms=3400)
        elif warning_code == "sf_auth_failed":
            note = t("tts.toast_sf_voices_auth_fail", count=preset_count or len(voices))
            self.append_log("WARN", f"[获取音色/硅基流动] {note}（详情：{message}）")
            self.toast.warning(note, duration_ms=3600)
        elif warning_code == "sf_ok":
            note = t("tts.toast_sf_voices_ok", cloud=cloud_count, preset=preset_count)
            self.append_log(
                "INFO",
                f"[获取音色/硅基流动] 成功加载 {cloud_count} 个云端参考音色 + {preset_count} 个官方预设（来源：{source_url}）",
            )
            self.toast.success(note)
        elif used_fallback:
            note = t("tts.toast_fetch_voices_fallback")
            self.append_log("INFO", f"[获取音色/OpenAI TTS] {message or note}（共 {len(voices)} 个通用音色）")
            self.toast.info(note, duration_ms=3200)
        else:
            self.append_log(
                "INFO",
                f"[获取音色/OpenAI TTS] 成功获取 {len(voices)} 个音色（来源：{source_url}）",
            )
            self.toast.success(t("tts.toast_fetch_voices_ok", count=len(voices)))

        if self.isVisible():
            self.combo_oai_tts_voice.setFocus()
            self.combo_oai_tts_voice.showPopup()

    def show_fetched_aliyun_voices(
        self,
        items: List[Any],
        endpoint: str,
        error_msg: str,
        ok: bool,
    ) -> None:
        self.btn_fetch_ali_voices.setEnabled(True)
        self.btn_fetch_ali_voices.setText(t("tts.ali_btn_fetch_voices"))

        model = self.combo_ali_model.currentText().strip() or ALIYUN_TTS_MODELS[0]
        cur_voice = self._extract_combo_voice_id(self.combo_ali_voice)

        if not ok:
            self._refresh_ali_voice_combo(model, preserve_voice=cur_voice, allow_auto_switch=False)
            self.append_log("ERROR", f"[获取音色/阿里云百炼] {error_msg}")
            self.toast.error(t("tts.ali_toast_fetch_voices_fail", err=error_msg[:64]))
            return

        parsed = [it for it in items if isinstance(it, AliyunCustomVoiceItem)]
        cache_key = endpoint or self._get_ali_customization_cache_key()
        if cache_key:
            self._ali_custom_voices_cache[cache_key] = parsed

        self._refresh_ali_voice_combo(model, preserve_voice=cur_voice, allow_auto_switch=False)
        matched_cloud = sum(
            1 for it in parsed if (not it.target_model) or it.target_model == model
        )
        sys_count = len(get_aliyun_system_voices(model))
        self.append_log(
            "INFO",
            f"[获取音色/阿里云百炼] 拉取到 {len(parsed)} 个云端自定义音色"
            f"（当前模型 {model} 匹配 {matched_cloud} 个 + 系统音色 {sys_count} 个，来源：{endpoint}）",
        )
        self.toast.success(
            t(
                "tts.ali_toast_fetch_voices_ok",
                cloud=matched_cloud,
                sys=sys_count,
                total=len(parsed),
            )
        )
        if self.isVisible():
            self.combo_ali_voice.setFocus()
            self.combo_ali_voice.showPopup()

    def show_windows_voices(self, voices: List[Any], error_msg: str, silent: bool = False) -> None:
        self.btn_refresh_win_voices.setEnabled(True)
        self.btn_refresh_win_voices.setText(t("tts.win_btn_refresh"))

        if error_msg:
            if not silent:
                self.append_log("ERROR", f"[系统音色] {error_msg}")
                self.toast.error(t("tts.toast_win_voices_fail", err=error_msg[:60]))
            return

        parsed: List[Tuple[str, str]] = []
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
            parsed.append((v_name, v_culture))

        self._win_voices_list = parsed
        self._retranslate_win_voice_combo()

        if not silent:
            self.append_log(
                "TTS",
                f"[系统音色] 发现 {len(names)} 个本机 Windows 语音：{', '.join(names) or '无'}",
            )
            if names:
                self.toast.success(t("tts.toast_win_voices_ok", count=len(names)))
            else:
                self.toast.warning(t("tts.toast_win_voices_empty"))
        elif names:
            self.append_log("TTS", f"已自动检测本机 Windows 系统语音（共 {len(names)} 个）：{', '.join(names)}")

    def show_vision_test_result(self, text: str) -> None:
        self.btn_test_vision.setEnabled(True)
        self.vision_result_box.setPlainText(text)
        if text.startswith("测试成功"):
            self.toast.success(t("brain.toast_test_ok"))
        else:
            self.toast.error(t("brain.toast_test_fail"))

    def finish_tts_test(self) -> None:
        self.btn_test_tts.setEnabled(True)

    def update_memory_count(self, total_cached: int, limit: int) -> None:
        self._cached_memory_total = max(0, int(total_cached))
        shown_limit = int(self.spin_memory_size.value()) if not self._loading_ui else max(0, int(limit))
        used = min(self._cached_memory_total, shown_limit) if shown_limit > 0 else 0
        self.lbl_memory_count.setText(t("brain.mem_cached", used=used, limit=shown_limit))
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
