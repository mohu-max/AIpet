"""阿里云百炼音色复刻（Voice Clone）/ 文字捏音色（Voice Design）与云端音色库管理弹窗。"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from config import (
    ALIYUN_TTS_LANGUAGE_HINTS,
    ALIYUN_TTS_MODELS,
    aliyun_model_supports_voice_design,
)
from i18n import t
from tts_client import ensure_local_no_proxy
from ui_theme import THEME_DARK, apply_win11_titlebar_theme, build_stylesheet, normalize_theme_name
from ui_widgets import SectionCard, ToastManager, install_wheel_guard
from url_utils import (
    ALIYUN_VOICE_CLONE_AUDIO_EXTS,
    ALIYUN_VOICE_CLONE_MAX_BYTES,
    AliyunCustomVoiceItem,
    build_aliyun_customization_endpoint,
    create_aliyun_cloned_voice,
    create_aliyun_designed_voice,
    delete_aliyun_custom_voice,
    list_aliyun_custom_voices,
    validate_aliyun_voice_prefix,
)

# 防止用户在网络请求未完成时关闭弹窗导致 Qt 销毁仍在运行的 QThread
_DETACHED_WORKERS: List[QThread] = []


def _set_btn_variant(btn: QPushButton, variant: str, compact: bool = False) -> QPushButton:
    btn.setProperty("variant", variant)
    if compact:
        btn.setProperty("compact", "true")
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    return btn


def _make_field_label(text: str, width: int = 86) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("FieldLabel")
    lbl.setFixedWidth(width)
    lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return lbl


class _ListAliyunVoicesWorker(QThread):
    finished_result = Signal(list, str, str, bool)  # (items, endpoint, err_msg, ok)

    def __init__(self, region: str, workspace_id: str, custom_url: str, api_key: str) -> None:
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
            self.finished_result.emit(items, endpoint, "", True)
        except Exception as exc:
            self.finished_result.emit([], "", str(exc), False)


class _CloneAliyunVoiceWorker(QThread):
    finished_result = Signal(object, str, bool)  # (AliyunCustomVoiceItem | None, err_msg, ok)

    def __init__(
        self,
        region: str,
        workspace_id: str,
        custom_url: str,
        api_key: str,
        target_model: str,
        prefix: str,
        file_path: str,
        language_hints: str,
    ) -> None:
        super().__init__()
        self.region = region
        self.workspace_id = workspace_id
        self.custom_url = custom_url
        self.api_key = api_key
        self.target_model = target_model
        self.prefix = prefix
        self.file_path = file_path
        self.language_hints = language_hints

    def run(self) -> None:
        try:
            ensure_local_no_proxy()
            item = create_aliyun_cloned_voice(
                region=self.region,
                workspace_id=self.workspace_id,
                custom_url=self.custom_url,
                api_key=self.api_key,
                target_model=self.target_model,
                prefix=self.prefix,
                file_path=self.file_path,
                language_hints=self.language_hints,
                timeout_sec=60.0,
            )
            self.finished_result.emit(item, "", True)
        except Exception as exc:
            self.finished_result.emit(None, str(exc), False)


class _DesignAliyunVoiceWorker(QThread):
    finished_result = Signal(object, str, bool)  # (AliyunCustomVoiceItem | None, err_msg, ok)

    def __init__(
        self,
        region: str,
        workspace_id: str,
        custom_url: str,
        api_key: str,
        target_model: str,
        prefix: str,
        voice_prompt: str,
        preview_text: str,
        language_hints: str,
    ) -> None:
        super().__init__()
        self.region = region
        self.workspace_id = workspace_id
        self.custom_url = custom_url
        self.api_key = api_key
        self.target_model = target_model
        self.prefix = prefix
        self.voice_prompt = voice_prompt
        self.preview_text = preview_text
        self.language_hints = language_hints

    def run(self) -> None:
        try:
            ensure_local_no_proxy()
            item = create_aliyun_designed_voice(
                region=self.region,
                workspace_id=self.workspace_id,
                custom_url=self.custom_url,
                api_key=self.api_key,
                target_model=self.target_model,
                prefix=self.prefix,
                voice_prompt=self.voice_prompt,
                preview_text=self.preview_text,
                language_hints=self.language_hints,
                timeout_sec=60.0,
            )
            self.finished_result.emit(item, "", True)
        except Exception as exc:
            self.finished_result.emit(None, str(exc), False)


class _DeleteAliyunVoiceWorker(QThread):
    finished_result = Signal(str, str, bool)  # (voice_id, err_msg, ok)

    def __init__(
        self,
        region: str,
        workspace_id: str,
        custom_url: str,
        api_key: str,
        voice_id: str,
    ) -> None:
        super().__init__()
        self.region = region
        self.workspace_id = workspace_id
        self.custom_url = custom_url
        self.api_key = api_key
        self.voice_id = voice_id

    def run(self) -> None:
        try:
            ensure_local_no_proxy()
            delete_aliyun_custom_voice(
                region=self.region,
                workspace_id=self.workspace_id,
                custom_url=self.custom_url,
                api_key=self.api_key,
                voice_id=self.voice_id,
                timeout_sec=15.0,
            )
            self.finished_result.emit(self.voice_id, "", True)
        except Exception as exc:
            self.finished_result.emit(self.voice_id, str(exc), False)


class AliyunVoiceDialog(QDialog):
    """阿里云百炼音色复刻、文字捏音色与云端音色库管理弹窗。"""

    # (voice_id, target_model, status) -> 主界面同步切换 Model 并回填纯 voice_id
    voice_selected = Signal(str, str, str)
    # 最新的全部 AliyunCustomVoiceItem 列表，用于同步主界面缓存与下拉框
    voices_mutated = Signal(list)
    log_message = Signal(str, str)  # (level, message)

    def __init__(
        self,
        region: str,
        workspace_id: str,
        custom_url: str,
        api_key: str,
        model: str,
        theme: str = "light",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("VoiceManagerDialog")
        self._region = (region or "").strip()
        self._workspace_id = (workspace_id or "").strip()
        self._custom_url = (custom_url or "").strip()
        self._api_key = (api_key or "").strip()
        self._main_model = (model or "").strip() or ALIYUN_TTS_MODELS[0]
        self._endpoint, self._endpoint_valid, _ = build_aliyun_customization_endpoint(
            self._region,
            self._workspace_id,
            self._custom_url,
        )
        self._theme = normalize_theme_name(theme)
        self._closing = False

        self._voices: List[AliyunCustomVoiceItem] = []
        self._list_worker: Optional[_ListAliyunVoicesWorker] = None
        self._clone_worker: Optional[_CloneAliyunVoiceWorker] = None
        self._design_worker: Optional[_DesignAliyunVoiceWorker] = None
        self._delete_worker: Optional[_DeleteAliyunVoiceWorker] = None
        self._busy_delete = False
        self._emit_mutated_after_list = False

        self.setModal(True)
        self.setMinimumSize(680, 540)
        self.resize(760, 680)

        self._build_ui()
        self.toast = ToastManager(self)
        self.apply_theme(self._theme)
        self.retranslate_ui()

        QTimer.singleShot(0, self.refresh_voices)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        apply_win11_titlebar_theme(int(self.winId()), self._theme == THEME_DARK)

    def apply_theme(self, theme: str) -> None:
        self._theme = normalize_theme_name(theme)
        self.setStyleSheet(build_stylesheet(self._theme))
        if self.isVisible():
            apply_win11_titlebar_theme(int(self.winId()), self._theme == THEME_DARK)

    def _make_model_combo(self) -> QComboBox:
        combo = QComboBox()
        combo.setEditable(True)
        combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        combo.addItems(list(ALIYUN_TTS_MODELS))
        idx = combo.findText(self._main_model)
        if idx >= 0:
            combo.setCurrentIndex(idx)
        else:
            combo.setEditText(self._main_model)
        install_wheel_guard(combo)
        return combo

    def _make_lang_combo(self) -> QComboBox:
        combo = QComboBox()
        for code in ALIYUN_TTS_LANGUAGE_HINTS:
            label = t("tts.ali_lang_auto") if not code else code
            combo.addItem(label, code)
        combo.setMinimumWidth(120)
        install_wheel_guard(combo)
        return combo

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # 内容区外包清爽 QScrollArea，确保 100%/125%/150% DPI 下舒展不挤压
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        body = QWidget()
        root = QVBoxLayout(body)
        root.setContentsMargins(20, 18, 20, 10)
        root.setSpacing(12)

        # 顶部标题
        header_col = QVBoxLayout()
        header_col.setContentsMargins(0, 0, 0, 0)
        header_col.setSpacing(2)
        self.lbl_title = QLabel()
        self.lbl_title.setObjectName("PageTitle")
        self.lbl_title.setWordWrap(True)
        header_col.addWidget(self.lbl_title)
        self.lbl_sub = QLabel()
        self.lbl_sub.setObjectName("PageSubtitle")
        self.lbl_sub.setWordWrap(True)
        header_col.addWidget(self.lbl_sub)
        root.addLayout(header_col)

        # 信息条
        info_banner = QFrame()
        info_banner.setObjectName("VoiceInfoBanner")
        info_banner.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        info_lay = QHBoxLayout(info_banner)
        info_lay.setContentsMargins(12, 8, 12, 8)
        self.lbl_endpoint_info = QLabel()
        self.lbl_endpoint_info.setObjectName("VoiceInfoLabel")
        self.lbl_endpoint_info.setWordWrap(True)
        self.lbl_endpoint_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        info_lay.addWidget(self.lbl_endpoint_info, 1)
        root.addWidget(info_banner)

        # 上半区：Tab A 音频复刻 / Tab B 文字捏音色
        self.tabs = QTabWidget()
        self.tabs.setObjectName("VoiceTabWidget")
        self.tabs.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.tabs.addTab(self._build_tab_clone(), "")
        self.tabs.addTab(self._build_tab_design(), "")
        root.addWidget(self.tabs)

        # 下半区：云端自定义音色库
        self.card_list = SectionCard("", "")
        self.card_list.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        # 筛选与刷新独立成工具栏行，避免英文文案把卡片标题/副标题挤压成窄列
        list_bar = QHBoxLayout()
        list_bar.setContentsMargins(0, 0, 0, 0)
        list_bar.setSpacing(8)

        self.combo_filter = QComboBox()
        self.combo_filter.addItem("", "current")
        self.combo_filter.addItem("", "all")
        self.combo_filter.setCurrentIndex(0)
        install_wheel_guard(self.combo_filter)
        self.combo_filter.currentIndexChanged.connect(self._render_voice_table)
        list_bar.addWidget(self.combo_filter)

        self.lbl_list_count = QLabel("")
        self.lbl_list_count.setObjectName("HintLabel")
        list_bar.addWidget(self.lbl_list_count)
        list_bar.addStretch(1)

        self.btn_refresh = _set_btn_variant(QPushButton(), "secondary", compact=True)
        self.btn_refresh.clicked.connect(lambda: self.refresh_voices(emit_mutated=True))
        list_bar.addWidget(self.btn_refresh)
        self.card_list.body_layout.addLayout(list_bar)

        self.lbl_list_status = QLabel("")
        self.lbl_list_status.setObjectName("HintLabel")
        self.lbl_list_status.setWordWrap(True)
        self.card_list.body_layout.addWidget(self.lbl_list_status)

        self.table = QTableWidget(0, 4)
        self.table.setObjectName("VoiceTable")
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(38)
        self.table.setWordWrap(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(1, 185)
        self.table.setColumnWidth(2, 138)
        self.table.setColumnWidth(3, 134)
        self.table.setMinimumHeight(200)
        self.card_list.body_layout.addWidget(self.table, 1)
        root.addWidget(self.card_list, 1)

        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        # 底部固定关闭按钮
        footer_wrap = QWidget()
        footer = QHBoxLayout(footer_wrap)
        footer.setContentsMargins(20, 6, 20, 16)
        footer.addStretch(1)
        self.btn_close = _set_btn_variant(QPushButton(), "secondary")
        self.btn_close.setMinimumWidth(92)
        self.btn_close.clicked.connect(self.accept)
        footer.addWidget(self.btn_close)
        outer.addWidget(footer_wrap)

    def _build_tab_clone(self) -> QWidget:
        tab = QWidget()
        grid = QGridLayout(tab)
        grid.setContentsMargins(10, 10, 10, 8)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(9)
        grid.setColumnStretch(1, 1)

        file_row = QHBoxLayout()
        file_row.setSpacing(8)
        self.edit_clone_file = QLineEdit()
        self.edit_clone_file.setReadOnly(True)
        file_row.addWidget(self.edit_clone_file, 1)
        self.btn_clone_browse = _set_btn_variant(QPushButton(), "secondary")
        self.btn_clone_browse.clicked.connect(self._on_browse_clone_file)
        file_row.addWidget(self.btn_clone_browse)

        self.lbl_clone_file = _make_field_label("")
        grid.addWidget(self.lbl_clone_file, 0, 0)
        grid.addLayout(file_row, 0, 1)

        self.lbl_clone_file_hint = QLabel()
        self.lbl_clone_file_hint.setObjectName("HintLabel")
        self.lbl_clone_file_hint.setWordWrap(True)
        grid.addWidget(self.lbl_clone_file_hint, 1, 1)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(10)
        self.edit_clone_prefix = QLineEdit()
        self.edit_clone_prefix.setMaxLength(10)
        self.edit_clone_prefix.setClearButtonEnabled(True)
        meta_row.addWidget(self.edit_clone_prefix, 1)

        self.lbl_clone_lang = QLabel()
        self.lbl_clone_lang.setObjectName("FieldLabel")
        meta_row.addWidget(self.lbl_clone_lang)
        self.combo_clone_lang = self._make_lang_combo()
        meta_row.addWidget(self.combo_clone_lang)

        self.lbl_clone_prefix = _make_field_label("")
        grid.addWidget(self.lbl_clone_prefix, 2, 0)
        grid.addLayout(meta_row, 2, 1)

        self.combo_clone_model = self._make_model_combo()
        self.lbl_clone_model = _make_field_label("")
        grid.addWidget(self.lbl_clone_model, 3, 0)
        grid.addWidget(self.combo_clone_model, 3, 1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self.lbl_clone_status = QLabel("")
        self.lbl_clone_status.setObjectName("WarnHintLabel")
        self.lbl_clone_status.setWordWrap(True)
        self.lbl_clone_status.setVisible(False)
        btn_row.addWidget(self.lbl_clone_status, 1)

        self.btn_clone_submit = _set_btn_variant(QPushButton(), "primary")
        self.btn_clone_submit.setMinimumWidth(156)
        self.btn_clone_submit.clicked.connect(self._on_clone_clicked)
        btn_row.addWidget(self.btn_clone_submit, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        grid.addLayout(btn_row, 4, 1)

        return tab

    def _build_tab_design(self) -> QWidget:
        tab = QWidget()
        grid = QGridLayout(tab)
        grid.setContentsMargins(10, 10, 10, 8)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)

        self.lbl_design_unsup = QLabel("")
        self.lbl_design_unsup.setObjectName("WarnHintLabel")
        self.lbl_design_unsup.setWordWrap(True)
        self.lbl_design_unsup.setVisible(False)
        grid.addWidget(self.lbl_design_unsup, 0, 0, 1, 2)

        self.combo_design_model = self._make_model_combo()
        self.combo_design_model.currentTextChanged.connect(self._update_design_support_banner)
        self.lbl_design_model = _make_field_label("")
        grid.addWidget(self.lbl_design_model, 1, 0)
        grid.addWidget(self.combo_design_model, 1, 1)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(10)
        self.edit_design_prefix = QLineEdit()
        self.edit_design_prefix.setMaxLength(10)
        self.edit_design_prefix.setClearButtonEnabled(True)
        meta_row.addWidget(self.edit_design_prefix, 1)

        self.lbl_design_lang = QLabel()
        self.lbl_design_lang.setObjectName("FieldLabel")
        meta_row.addWidget(self.lbl_design_lang)
        self.combo_design_lang = self._make_lang_combo()
        meta_row.addWidget(self.combo_design_lang)

        self.lbl_design_prefix = _make_field_label("")
        grid.addWidget(self.lbl_design_prefix, 2, 0)
        grid.addLayout(meta_row, 2, 1)

        prompt_col = QVBoxLayout()
        prompt_col.setSpacing(3)
        self.edit_design_prompt = QPlainTextEdit()
        self.edit_design_prompt.setFixedHeight(58)
        self.edit_design_prompt.textChanged.connect(self._update_design_counters)
        prompt_col.addWidget(self.edit_design_prompt)
        self.lbl_design_prompt_count = QLabel("")
        self.lbl_design_prompt_count.setObjectName("HintLabel")
        self.lbl_design_prompt_count.setAlignment(Qt.AlignmentFlag.AlignRight)
        prompt_col.addWidget(self.lbl_design_prompt_count)

        self.lbl_design_prompt = _make_field_label("")
        grid.addWidget(self.lbl_design_prompt, 3, 0, Qt.AlignmentFlag.AlignTop)
        grid.addLayout(prompt_col, 3, 1)

        preview_col = QVBoxLayout()
        preview_col.setSpacing(3)
        self.edit_design_preview = QPlainTextEdit()
        self.edit_design_preview.setFixedHeight(54)
        self.edit_design_preview.textChanged.connect(self._update_design_counters)
        preview_col.addWidget(self.edit_design_preview)
        self.lbl_design_preview_count = QLabel("")
        self.lbl_design_preview_count.setObjectName("HintLabel")
        self.lbl_design_preview_count.setAlignment(Qt.AlignmentFlag.AlignRight)
        preview_col.addWidget(self.lbl_design_preview_count)

        self.lbl_design_preview = _make_field_label("")
        grid.addWidget(self.lbl_design_preview, 4, 0, Qt.AlignmentFlag.AlignTop)
        grid.addLayout(preview_col, 4, 1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self.lbl_design_status = QLabel("")
        self.lbl_design_status.setObjectName("WarnHintLabel")
        self.lbl_design_status.setWordWrap(True)
        self.lbl_design_status.setVisible(False)
        btn_row.addWidget(self.lbl_design_status, 1)

        self.btn_design_submit = _set_btn_variant(QPushButton(), "primary")
        self.btn_design_submit.setMinimumWidth(156)
        self.btn_design_submit.clicked.connect(self._on_design_clicked)
        btn_row.addWidget(self.btn_design_submit, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        grid.addLayout(btn_row, 5, 1)

        return tab

    def _update_design_support_banner(self) -> None:
        m = self.combo_design_model.currentText().strip()
        unsupported = bool(m) and not aliyun_model_supports_voice_design(m)
        if unsupported:
            self.lbl_design_unsup.setText(t("ali_voice.design_unsup_warn", model=m))
            self.lbl_design_unsup.setVisible(True)
        else:
            self.lbl_design_unsup.setVisible(False)

    def _update_design_counters(self) -> None:
        p_len = len(self.edit_design_prompt.toPlainText().strip())
        t_len = len(self.edit_design_preview.toPlainText().strip())
        self.lbl_design_prompt_count.setText(t("ali_voice.char_count", count=p_len, max=500))
        self.lbl_design_preview_count.setText(t("ali_voice.preview_count", count=t_len))

    def retranslate_ui(self) -> None:
        self.setWindowTitle(t("ali_voice.win_title"))
        self.lbl_title.setText(t("ali_voice.header_title"))
        self.lbl_sub.setText(t("ali_voice.header_sub"))
        shown_ep = self._endpoint if self._endpoint_valid and self._endpoint else "—"
        self.lbl_endpoint_info.setText(
            t("ali_voice.endpoint_info", endpoint=shown_ep, model=self._main_model)
        )

        self.tabs.setTabText(0, t("ali_voice.tab_clone"))
        self.tabs.setTabText(1, t("ali_voice.tab_design"))

        self.lbl_clone_file.setText(t("ali_voice.field_file"))
        self.edit_clone_file.setPlaceholderText(t("ali_voice.file_placeholder"))
        self.btn_clone_browse.setText(t("ali_voice.btn_browse"))
        self.lbl_clone_file_hint.setText(t("ali_voice.file_hint"))
        self.lbl_clone_prefix.setText(t("ali_voice.field_prefix"))
        self.edit_clone_prefix.setPlaceholderText(t("ali_voice.prefix_placeholder"))
        self.lbl_clone_lang.setText(t("ali_voice.field_lang"))
        self.lbl_clone_model.setText(t("ali_voice.field_target_model"))
        if self.combo_clone_lang.count() > 0:
            self.combo_clone_lang.setItemText(0, t("tts.ali_lang_auto"))
        if self._clone_worker is not None and self._clone_worker.isRunning():
            self.btn_clone_submit.setText(t("ali_voice.btn_cloning"))
        else:
            self.btn_clone_submit.setText(t("ali_voice.btn_clone"))

        self.lbl_design_model.setText(t("ali_voice.field_target_model"))
        self.lbl_design_prefix.setText(t("ali_voice.field_prefix"))
        self.edit_design_prefix.setPlaceholderText("mypet01")
        self.lbl_design_lang.setText(t("ali_voice.field_lang"))
        if self.combo_design_lang.count() > 0:
            self.combo_design_lang.setItemText(0, t("tts.ali_lang_auto"))
        self.lbl_design_prompt.setText(t("ali_voice.field_prompt"))
        self.edit_design_prompt.setPlaceholderText(t("ali_voice.prompt_placeholder"))
        self.lbl_design_preview.setText(t("ali_voice.field_preview"))
        self.edit_design_preview.setPlaceholderText(t("ali_voice.preview_placeholder"))
        if self._design_worker is not None and self._design_worker.isRunning():
            self.btn_design_submit.setText(t("ali_voice.btn_designing"))
        else:
            self.btn_design_submit.setText(t("ali_voice.btn_design"))
        self._update_design_support_banner()
        self._update_design_counters()

        self.card_list.set_title(t("ali_voice.list_card_title"))
        self.card_list.set_subtitle(t("ali_voice.list_card_sub"))
        self.combo_filter.setItemText(0, t("ali_voice.filter_current"))
        self.combo_filter.setItemText(1, t("ali_voice.filter_all"))
        if self._list_worker is not None and self._list_worker.isRunning():
            self.btn_refresh.setText(t("common.refreshing"))
        else:
            self.btn_refresh.setText(t("ali_voice.btn_refresh"))

        self.table.setHorizontalHeaderLabels(
            [
                t("ali_voice.col_voice_id"),
                t("ali_voice.col_model"),
                t("ali_voice.col_status"),
                t("ali_voice.col_actions"),
            ]
        )
        self.btn_close.setText(t("ali_voice.btn_close"))
        self._render_voice_table()

    @staticmethod
    def _set_status_label(label: QLabel, message: str, ok: bool = False) -> None:
        msg = (message or "").strip()
        if not msg:
            label.setVisible(False)
            label.setText("")
            return
        label.setObjectName("OkHintLabel" if ok else "WarnHintLabel")
        label.style().unpolish(label)
        label.style().polish(label)
        label.setText(msg)
        label.setVisible(True)

    def _on_browse_clone_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            t("ali_voice.dlg_file_title"),
            "",
            t("ali_voice.dlg_file_filter"),
        )
        if not path:
            return
        p = Path(path)
        try:
            size = p.stat().st_size
        except OSError:
            size = 0
        if size > ALIYUN_VOICE_CLONE_MAX_BYTES:
            msg = t("ali_voice.err_file_too_large", mb=size / (1024 * 1024))
            self._set_status_label(self.lbl_clone_status, msg, ok=False)
            self.toast.warning(msg)
            return

        self.edit_clone_file.setText(path)
        self._set_status_label(self.lbl_clone_status, "")
        if not self.edit_clone_prefix.text().strip():
            cleaned = "".join(ch for ch in p.stem.lower() if ch.isascii() and ch.isalnum())[:10]
            if cleaned and validate_aliyun_voice_prefix(cleaned):
                self.edit_clone_prefix.setText(cleaned)

    def _on_clone_clicked(self) -> None:
        if self._clone_worker is not None and self._clone_worker.isRunning():
            return
        self._set_status_label(self.lbl_clone_status, "")

        if not self._endpoint_valid or not self._endpoint:
            msg = t("ali_voice.err_no_endpoint")
            self._set_status_label(self.lbl_clone_status, msg, ok=False)
            self.toast.warning(msg)
            return
        if not self._api_key:
            msg = t("ali_voice.err_no_key")
            self._set_status_label(self.lbl_clone_status, msg, ok=False)
            self.toast.warning(msg)
            return

        file_path = self.edit_clone_file.text().strip()
        p = Path(file_path) if file_path else None
        if p is None or not p.is_file() or p.suffix.lower() not in ALIYUN_VOICE_CLONE_AUDIO_EXTS:
            msg = t("ali_voice.err_no_file")
            self._set_status_label(self.lbl_clone_status, msg, ok=False)
            self.toast.warning(msg)
            return
        size = p.stat().st_size
        if size > ALIYUN_VOICE_CLONE_MAX_BYTES:
            msg = t("ali_voice.err_file_too_large", mb=size / (1024 * 1024))
            self._set_status_label(self.lbl_clone_status, msg, ok=False)
            self.toast.warning(msg)
            return

        prefix = self.edit_clone_prefix.text().strip()
        if not validate_aliyun_voice_prefix(prefix):
            msg = t("ali_voice.err_bad_prefix")
            self._set_status_label(self.lbl_clone_status, msg, ok=False)
            self.toast.warning(msg)
            return

        target_model = self.combo_clone_model.currentText().strip() or self._main_model
        lang = str(self.combo_clone_lang.currentData() or "").strip()

        self.btn_clone_submit.setEnabled(False)
        self.btn_clone_submit.setText(t("ali_voice.btn_cloning"))
        worker = _CloneAliyunVoiceWorker(
            region=self._region,
            workspace_id=self._workspace_id,
            custom_url=self._custom_url,
            api_key=self._api_key,
            target_model=target_model,
            prefix=prefix,
            file_path=file_path,
            language_hints=lang,
        )
        worker.finished_result.connect(self._on_clone_finished)
        worker.finished.connect(lambda w=worker: self._cleanup_worker(w, "_clone_worker"))
        self._clone_worker = worker
        worker.start()

    def _on_clone_finished(self, item_obj: object, err_msg: str, ok: bool) -> None:
        if self._closing:
            return
        self.btn_clone_submit.setEnabled(True)
        self.btn_clone_submit.setText(t("ali_voice.btn_clone"))

        if not ok or not isinstance(item_obj, AliyunCustomVoiceItem):
            self._set_status_label(self.lbl_clone_status, err_msg, ok=False)
            self.log_message.emit("ERROR", f"[百炼音色复刻] 失败：{err_msg}")
            self.toast.error(t("ali_voice.toast_create_fail", err=err_msg[:72]), duration_ms=4200)
            return

        self.edit_clone_file.clear()
        self.edit_clone_prefix.clear()
        self._handle_voice_created(self.lbl_clone_status, item_obj, kind_label="音频复刻")

    def _on_design_clicked(self) -> None:
        if self._design_worker is not None and self._design_worker.isRunning():
            return
        self._set_status_label(self.lbl_design_status, "")

        if not self._endpoint_valid or not self._endpoint:
            msg = t("ali_voice.err_no_endpoint")
            self._set_status_label(self.lbl_design_status, msg, ok=False)
            self.toast.warning(msg)
            return
        if not self._api_key:
            msg = t("ali_voice.err_no_key")
            self._set_status_label(self.lbl_design_status, msg, ok=False)
            self.toast.warning(msg)
            return

        target_model = self.combo_design_model.currentText().strip() or self._main_model
        if not aliyun_model_supports_voice_design(target_model):
            msg = t("ali_voice.err_design_unsupported", model=target_model)
            self._set_status_label(self.lbl_design_status, msg, ok=False)
            self.toast.warning(msg)
            return

        prefix = self.edit_design_prefix.text().strip()
        if not validate_aliyun_voice_prefix(prefix):
            msg = t("ali_voice.err_bad_prefix")
            self._set_status_label(self.lbl_design_status, msg, ok=False)
            self.toast.warning(msg)
            return

        prompt = self.edit_design_prompt.toPlainText().strip()
        if not prompt or len(prompt) > 500:
            msg = t("ali_voice.err_bad_prompt")
            self._set_status_label(self.lbl_design_status, msg, ok=False)
            self.toast.warning(msg)
            return

        preview = self.edit_design_preview.toPlainText().strip()
        if len(preview) < 15 or len(preview) > 200:
            msg = t("ali_voice.err_bad_preview")
            self._set_status_label(self.lbl_design_status, msg, ok=False)
            self.toast.warning(msg)
            return

        lang = str(self.combo_design_lang.currentData() or "").strip()

        self.btn_design_submit.setEnabled(False)
        self.btn_design_submit.setText(t("ali_voice.btn_designing"))
        worker = _DesignAliyunVoiceWorker(
            region=self._region,
            workspace_id=self._workspace_id,
            custom_url=self._custom_url,
            api_key=self._api_key,
            target_model=target_model,
            prefix=prefix,
            voice_prompt=prompt,
            preview_text=preview,
            language_hints=lang,
        )
        worker.finished_result.connect(self._on_design_finished)
        worker.finished.connect(lambda w=worker: self._cleanup_worker(w, "_design_worker"))
        self._design_worker = worker
        worker.start()

    def _on_design_finished(self, item_obj: object, err_msg: str, ok: bool) -> None:
        if self._closing:
            return
        self.btn_design_submit.setEnabled(True)
        self.btn_design_submit.setText(t("ali_voice.btn_design"))

        if not ok or not isinstance(item_obj, AliyunCustomVoiceItem):
            self._set_status_label(self.lbl_design_status, err_msg, ok=False)
            self.log_message.emit("ERROR", f"[百炼音色设计] 失败：{err_msg}")
            self.toast.error(t("ali_voice.toast_create_fail", err=err_msg[:72]), duration_ms=4200)
            return

        self.edit_design_prefix.clear()
        self._handle_voice_created(self.lbl_design_status, item_obj, kind_label="文字捏音色")

    def _handle_voice_created(
        self,
        status_label: QLabel,
        item: AliyunCustomVoiceItem,
        kind_label: str,
    ) -> None:
        status_upper = (item.status or "").strip().upper()
        is_ready = status_upper == "OK"
        msg = (
            t("ali_voice.toast_create_ok", voice_id=item.voice_id)
            if is_ready
            else t("ali_voice.toast_create_deploying", voice_id=item.voice_id)
        )
        self._set_status_label(status_label, msg, ok=True)
        self.log_message.emit(
            "TTS",
            f"[百炼{kind_label}] 创建成功：{item.voice_id}（模型：{item.target_model}，状态：{status_upper or 'UNKNOWN'}）",
        )
        if is_ready:
            self.toast.success(msg, duration_ms=3400)
        else:
            self.toast.info(msg, duration_ms=4400)
        if item.target_model:
            self._main_model = item.target_model
            shown_ep = self._endpoint if self._endpoint_valid and self._endpoint else "—"
            self.lbl_endpoint_info.setText(
                t("ali_voice.endpoint_info", endpoint=shown_ep, model=self._main_model)
            )
        self.voice_selected.emit(item.voice_id, item.target_model, status_upper)
        self.refresh_voices(emit_mutated=True)

    def refresh_voices(self, emit_mutated: bool = False) -> None:
        if self._list_worker is not None and self._list_worker.isRunning():
            return
        self._emit_mutated_after_list = bool(emit_mutated)

        if not self._endpoint_valid or not self._endpoint:
            self.lbl_list_status.setText(t("ali_voice.err_no_endpoint"))
            self.lbl_list_status.setVisible(True)
            self.lbl_list_count.setText("")
            return
        if not self._api_key:
            self.lbl_list_status.setText(t("ali_voice.err_no_key"))
            self.lbl_list_status.setVisible(True)
            self.lbl_list_count.setText("")
            return

        self.btn_refresh.setEnabled(False)
        self.btn_refresh.setText(t("common.refreshing"))
        self.lbl_list_status.setText(t("ali_voice.list_loading"))
        self.lbl_list_status.setVisible(True)

        worker = _ListAliyunVoicesWorker(
            region=self._region,
            workspace_id=self._workspace_id,
            custom_url=self._custom_url,
            api_key=self._api_key,
        )
        worker.finished_result.connect(self._on_list_finished)
        worker.finished.connect(lambda w=worker: self._cleanup_worker(w, "_list_worker"))
        self._list_worker = worker
        worker.start()

    def _on_list_finished(
        self,
        items: List[AliyunCustomVoiceItem],
        endpoint: str,
        err_msg: str,
        ok: bool,
    ) -> None:
        if self._closing:
            return
        self.btn_refresh.setEnabled(True)
        self.btn_refresh.setText(t("ali_voice.btn_refresh"))

        if not ok:
            self.lbl_list_status.setText(t("ali_voice.toast_list_fail", err=err_msg))
            self.lbl_list_status.setVisible(True)
            self.log_message.emit("ERROR", f"[百炼云端音色] 拉取列表失败：{err_msg}")
            self.toast.error(t("ali_voice.toast_list_fail", err=err_msg[:72]), duration_ms=3600)
            return

        self._voices = list(items)
        self._render_voice_table()
        self.log_message.emit(
            "INFO",
            f"[百炼云端音色] 已加载 {len(self._voices)} 个自定义音色（来源：{endpoint}）",
        )
        if self._emit_mutated_after_list:
            self._emit_mutated_after_list = False
            self.voices_mutated.emit(list(self._voices))

    @staticmethod
    def _format_status_text(status: str) -> str:
        s = (status or "").strip().upper()
        if s == "OK":
            return t("ali_voice.status_ok")
        if s == "DEPLOYING":
            return t("ali_voice.status_deploying")
        if s == "UNDEPLOYED":
            return t("ali_voice.status_undeployed")
        return s or "—"

    def _filtered_voices(self) -> List[AliyunCustomVoiceItem]:
        mode = str(self.combo_filter.currentData() or "current")
        if mode == "all":
            return list(self._voices)
        return [
            v for v in self._voices
            if (not v.target_model) or v.target_model == self._main_model
        ]

    def _render_voice_table(self) -> None:
        self.table.setRowCount(0)
        visible = self._filtered_voices()
        total = len(self._voices)
        shown = len(visible)
        self.lbl_list_count.setText(t("ali_voice.list_count", shown=shown, total=total))

        if shown == 0:
            if not (self._list_worker is not None and self._list_worker.isRunning()):
                if self._endpoint_valid and self._api_key:
                    self.lbl_list_status.setText(t("ali_voice.list_empty"))
                    self.lbl_list_status.setVisible(True)
            return

        self.lbl_list_status.setVisible(False)
        self.table.setRowCount(shown)
        for row, item in enumerate(visible):
            vid_cell = QTableWidgetItem(item.voice_id)
            vid_cell.setToolTip(item.voice_id)
            self.table.setItem(row, 0, vid_cell)

            model_cell = QTableWidgetItem(item.target_model or "—")
            model_cell.setToolTip(item.target_model)
            self.table.setItem(row, 1, model_cell)

            status_txt = self._format_status_text(item.status)
            status_cell = QTableWidgetItem(status_txt)
            status_cell.setToolTip(item.status or status_txt)
            self.table.setItem(row, 2, status_cell)

            act_widget = QWidget()
            act_lay = QHBoxLayout(act_widget)
            act_lay.setContentsMargins(6, 4, 6, 4)
            act_lay.setSpacing(6)

            btn_use = _set_btn_variant(QPushButton(t("ali_voice.btn_use")), "secondary", compact=True)
            btn_use.clicked.connect(lambda _=False, it=item: self._on_use_voice(it))
            act_lay.addWidget(btn_use)

            btn_del = _set_btn_variant(QPushButton(t("ali_voice.btn_delete")), "danger", compact=True)
            btn_del.setEnabled(not self._busy_delete)
            btn_del.clicked.connect(lambda _=False, it=item: self._on_delete_voice(it))
            act_lay.addWidget(btn_del)

            self.table.setCellWidget(row, 3, act_widget)

    def _on_use_voice(self, item: AliyunCustomVoiceItem) -> None:
        target = item.target_model or self._main_model
        status_upper = (item.status or "").strip().upper()
        if target:
            self._main_model = target
            shown_ep = self._endpoint if self._endpoint_valid and self._endpoint else "—"
            self.lbl_endpoint_info.setText(
                t("ali_voice.endpoint_info", endpoint=shown_ep, model=self._main_model)
            )
        self.voice_selected.emit(item.voice_id, target, status_upper)
        if status_upper and status_upper != "OK":
            self.toast.info(
                t("ali_voice.toast_selected_deploying", voice_id=item.voice_id, status=status_upper),
                duration_ms=4200,
            )
        else:
            self.toast.success(
                t("ali_voice.toast_selected", voice_id=item.voice_id, model=target or "—")
            )
        self.log_message.emit(
            "INFO",
            f"[百炼云端音色] 已选用音色：{item.voice_id}（同步模型：{target}，状态：{status_upper or 'OK'}）",
        )

    def _on_delete_voice(self, item: AliyunCustomVoiceItem) -> None:
        if self._delete_worker is not None and self._delete_worker.isRunning():
            return
        reply = QMessageBox.question(
            self,
            t("ali_voice.confirm_del_title"),
            t(
                "ali_voice.confirm_del_text",
                voice_id=item.voice_id,
                model=item.target_model or "—",
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self._busy_delete = True
        self._render_voice_table()
        worker = _DeleteAliyunVoiceWorker(
            region=self._region,
            workspace_id=self._workspace_id,
            custom_url=self._custom_url,
            api_key=self._api_key,
            voice_id=item.voice_id,
        )
        worker.finished_result.connect(self._on_delete_finished)
        worker.finished.connect(lambda w=worker: self._cleanup_worker(w, "_delete_worker"))
        self._delete_worker = worker
        worker.start()

    def _on_delete_finished(self, voice_id: str, err_msg: str, ok: bool) -> None:
        if self._closing:
            return
        self._busy_delete = False
        if not ok:
            self._render_voice_table()
            self.log_message.emit("ERROR", f"[百炼云端音色] 删除失败（{voice_id}）：{err_msg}")
            self.toast.error(t("ali_voice.toast_del_fail", err=err_msg[:72]), duration_ms=3600)
            return

        self.log_message.emit("INFO", f"[百炼云端音色] 已删除云端音色：{voice_id}")
        self.toast.success(t("ali_voice.toast_del_ok", voice_id=voice_id))
        self.refresh_voices(emit_mutated=True)

    def _cleanup_worker(self, worker: QThread, attr_name: str) -> None:
        if getattr(self, attr_name, None) is worker:
            setattr(self, attr_name, None)
        if worker in _DETACHED_WORKERS:
            _DETACHED_WORKERS.remove(worker)
        worker.deleteLater()

    def _detach_active_workers(self) -> None:
        self._closing = True
        for attr_name in ("_list_worker", "_clone_worker", "_design_worker", "_delete_worker"):
            worker = getattr(self, attr_name, None)
            if worker is None:
                continue
            try:
                worker.finished_result.disconnect()
            except Exception:
                pass
            if worker.isRunning():
                if worker not in _DETACHED_WORKERS:
                    _DETACHED_WORKERS.append(worker)
            setattr(self, attr_name, None)

    def reject(self) -> None:
        self._detach_active_workers()
        super().reject()

    def accept(self) -> None:
        self._detach_active_workers()
        super().accept()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._detach_active_workers()
        super().closeEvent(event)
