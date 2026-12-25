"""硅基流动云端参考音色上传与管理弹窗（适配浅/深双主题与中英双语）。"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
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
    QVBoxLayout,
    QWidget,
)

from i18n import t
from tts_client import ensure_local_no_proxy
from ui_theme import THEME_DARK, apply_win11_titlebar_theme, build_stylesheet, normalize_theme_name
from ui_widgets import SectionCard, ToastManager
from url_utils import (
    SILICONFLOW_DEFAULT_TTS_MODEL,
    SILICONFLOW_VOICE_AUDIO_EXTS,
    SiliconFlowVoiceItem,
    delete_siliconflow_voice,
    list_siliconflow_voices,
    resolve_openai_tts_api_root,
    upload_siliconflow_voice,
    validate_siliconflow_custom_name,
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


class _ListVoicesWorker(QThread):
    finished_result = Signal(list, str, str, bool)  # (items, source_url, error_msg, ok)

    def __init__(self, base_url: str, api_key: str) -> None:
        super().__init__()
        self.base_url = base_url
        self.api_key = api_key

    def run(self) -> None:
        try:
            ensure_local_no_proxy()
            items, src = list_siliconflow_voices(
                base_url=self.base_url,
                api_key=self.api_key,
                timeout_sec=15.0,
            )
            self.finished_result.emit(items, src, "", True)
        except Exception as exc:
            self.finished_result.emit([], "", str(exc), False)


class _UploadVoiceWorker(QThread):
    finished_result = Signal(object, str, bool)  # (SiliconFlowVoiceItem | None, error_msg, ok)

    def __init__(
        self,
        base_url: str,
        api_key: str,
        file_path: str,
        model: str,
        custom_name: str,
        text: str,
    ) -> None:
        super().__init__()
        self.base_url = base_url
        self.api_key = api_key
        self.file_path = file_path
        self.model = model
        self.custom_name = custom_name
        self.text = text

    def run(self) -> None:
        try:
            ensure_local_no_proxy()
            item = upload_siliconflow_voice(
                base_url=self.base_url,
                api_key=self.api_key,
                file_path=self.file_path,
                model=self.model,
                custom_name=self.custom_name,
                text=self.text,
                timeout_sec=60.0,
            )
            self.finished_result.emit(item, "", True)
        except Exception as exc:
            self.finished_result.emit(None, str(exc), False)


class _DeleteVoiceWorker(QThread):
    finished_result = Signal(str, str, str, bool)  # (uri, name, error_msg, ok)

    def __init__(self, base_url: str, api_key: str, uri: str, name: str) -> None:
        super().__init__()
        self.base_url = base_url
        self.api_key = api_key
        self.uri = uri
        self.name = name

    def run(self) -> None:
        try:
            ensure_local_no_proxy()
            delete_siliconflow_voice(
                base_url=self.base_url,
                api_key=self.api_key,
                uri=self.uri,
                timeout_sec=15.0,
            )
            self.finished_result.emit(self.uri, self.name, "", True)
        except Exception as exc:
            self.finished_result.emit(self.uri, self.name, str(exc), False)


class SiliconFlowVoiceDialog(QDialog):
    """硅基流动云端参考音色上传、列表查看、一键选用与删除弹窗。"""

    voice_selected = Signal(str)    # 选中的音色 uri，回填主界面 Voice 下拉框
    voices_mutated = Signal(list)   # 最新的云端音色 uri 列表，用于同步主界面下拉框与缓存
    log_message = Signal(str, str)  # (level, message)

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        theme: str = "light",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("VoiceManagerDialog")
        self._base_url = (base_url or "").strip()
        self._api_key = (api_key or "").strip()
        self._model = (model or "").strip() or SILICONFLOW_DEFAULT_TTS_MODEL
        self._api_root = resolve_openai_tts_api_root(self._base_url)
        self._theme = normalize_theme_name(theme)
        self._closing = False

        self._voices: List[SiliconFlowVoiceItem] = []
        self._list_worker: Optional[_ListVoicesWorker] = None
        self._upload_worker: Optional[_UploadVoiceWorker] = None
        self._delete_worker: Optional[_DeleteVoiceWorker] = None
        self._busy_delete = False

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

        # 当前生效的接口与绑定模型信息条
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

        # 上半区：上传制作新音色
        self.card_upload = SectionCard("", "")
        self.card_upload.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        u_grid = QGridLayout()
        u_grid.setHorizontalSpacing(10)
        u_grid.setVerticalSpacing(9)
        u_grid.setColumnStretch(1, 1)

        file_row = QHBoxLayout()
        file_row.setSpacing(8)
        self.edit_audio_file = QLineEdit()
        self.edit_audio_file.setReadOnly(True)
        file_row.addWidget(self.edit_audio_file, 1)
        self.btn_browse = _set_btn_variant(QPushButton(), "secondary")
        self.btn_browse.clicked.connect(self._on_browse_file)
        file_row.addWidget(self.btn_browse)

        self.lbl_file = _make_field_label("")
        u_grid.addWidget(self.lbl_file, 0, 0)
        u_grid.addLayout(file_row, 0, 1)

        self.lbl_file_hint = QLabel()
        self.lbl_file_hint.setObjectName("HintLabel")
        self.lbl_file_hint.setWordWrap(True)
        u_grid.addWidget(self.lbl_file_hint, 1, 1)

        self.edit_custom_name = QLineEdit()
        self.edit_custom_name.setClearButtonEnabled(True)
        self.lbl_name = _make_field_label("")
        u_grid.addWidget(self.lbl_name, 2, 0)
        u_grid.addWidget(self.edit_custom_name, 2, 1)

        self.edit_ref_text = QPlainTextEdit()
        self.edit_ref_text.setFixedHeight(62)
        self.lbl_text = _make_field_label("")
        u_grid.addWidget(self.lbl_text, 3, 0, Qt.AlignmentFlag.AlignTop)
        u_grid.addWidget(self.edit_ref_text, 3, 1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self.lbl_upload_status = QLabel("")
        self.lbl_upload_status.setObjectName("WarnHintLabel")
        self.lbl_upload_status.setWordWrap(True)
        self.lbl_upload_status.setVisible(False)
        btn_row.addWidget(self.lbl_upload_status, 1)

        self.btn_upload = _set_btn_variant(QPushButton(), "primary")
        self.btn_upload.setMinimumWidth(160)
        self.btn_upload.clicked.connect(self._on_upload_clicked)
        btn_row.addWidget(self.btn_upload, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)

        u_grid.addLayout(btn_row, 4, 1)
        self.card_upload.body_layout.addLayout(u_grid)
        root.addWidget(self.card_upload)

        # 下半区：已上传音色列表与删除
        self.card_list = SectionCard("", "")
        self.card_list.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        list_bar = QHBoxLayout()
        list_bar.setContentsMargins(0, 0, 0, 0)
        list_bar.setSpacing(8)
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
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 128)
        self.table.setColumnWidth(1, 178)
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

    def retranslate_ui(self) -> None:
        self.setWindowTitle(t("sf_voice.win_title"))
        self.lbl_title.setText(t("sf_voice.header_title"))
        self.lbl_sub.setText(t("sf_voice.header_sub"))
        shown_root = self._api_root or self._base_url or "—"
        self.lbl_endpoint_info.setText(
            t("sf_voice.endpoint_info", api_root=shown_root, model=self._model)
        )

        self.card_upload.set_title(t("sf_voice.upload_card_title"))
        self.card_upload.set_subtitle(t("sf_voice.upload_card_sub"))
        self.lbl_file.setText(t("sf_voice.field_file"))
        self.edit_audio_file.setPlaceholderText(t("sf_voice.file_placeholder"))
        self.btn_browse.setText(t("sf_voice.btn_browse"))
        self.lbl_file_hint.setText(t("sf_voice.file_hint"))
        self.lbl_name.setText(t("sf_voice.field_name"))
        self.edit_custom_name.setPlaceholderText(t("sf_voice.name_placeholder"))
        self.lbl_text.setText(t("sf_voice.field_text"))
        self.edit_ref_text.setPlaceholderText(t("sf_voice.text_placeholder"))
        if self._upload_worker is not None and self._upload_worker.isRunning():
            self.btn_upload.setText(t("sf_voice.btn_uploading"))
        else:
            self.btn_upload.setText(t("sf_voice.btn_upload"))

        self.card_list.set_title(t("sf_voice.list_card_title"))
        self.card_list.set_subtitle(t("sf_voice.list_card_sub"))
        if self._list_worker is not None and self._list_worker.isRunning():
            self.btn_refresh.setText(t("common.refreshing"))
        else:
            self.btn_refresh.setText(t("sf_voice.btn_refresh"))

        self.table.setHorizontalHeaderLabels(
            [
                t("sf_voice.col_name"),
                t("sf_voice.col_model"),
                t("sf_voice.col_uri"),
                t("sf_voice.col_actions"),
            ]
        )
        self.btn_close.setText(t("sf_voice.btn_close"))
        self._render_voice_table()

    def _set_upload_status(self, message: str, ok: bool = False) -> None:
        msg = (message or "").strip()
        if not msg:
            self.lbl_upload_status.setVisible(False)
            self.lbl_upload_status.setText("")
            return
        self.lbl_upload_status.setObjectName("OkHintLabel" if ok else "WarnHintLabel")
        self.lbl_upload_status.style().unpolish(self.lbl_upload_status)
        self.lbl_upload_status.style().polish(self.lbl_upload_status)
        self.lbl_upload_status.setText(msg)
        self.lbl_upload_status.setVisible(True)

    def _on_browse_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            t("sf_voice.dlg_file_title"),
            "",
            t("sf_voice.dlg_file_filter"),
        )
        if not path:
            return
        self.edit_audio_file.setText(path)
        self._set_upload_status("")
        # 若音色名称为空，自动用清理后的文件名预填，减少手动输入
        if not self.edit_custom_name.text().strip():
            stem = Path(path).stem
            cleaned = "".join(ch if (ch.isalnum() or ch in ("_", "-")) else "_" for ch in stem).strip("_-")
            if cleaned and validate_siliconflow_custom_name(cleaned[:40]):
                self.edit_custom_name.setText(cleaned[:40])

    def _on_upload_clicked(self) -> None:
        if self._upload_worker is not None and self._upload_worker.isRunning():
            return
        self._set_upload_status("")

        if not self._api_root:
            msg = t("sf_voice.err_no_url")
            self._set_upload_status(msg, ok=False)
            self.toast.warning(msg)
            return
        if not self._api_key:
            msg = t("sf_voice.err_no_key")
            self._set_upload_status(msg, ok=False)
            self.toast.warning(msg)
            return

        audio_path = self.edit_audio_file.text().strip()
        if not audio_path or not Path(audio_path).is_file():
            msg = t("sf_voice.err_no_file")
            self._set_upload_status(msg, ok=False)
            self.toast.warning(msg)
            return
        if Path(audio_path).suffix.lower() not in SILICONFLOW_VOICE_AUDIO_EXTS:
            msg = t("sf_voice.err_bad_ext")
            self._set_upload_status(msg, ok=False)
            self.toast.warning(msg)
            return

        custom_name = self.edit_custom_name.text().strip()
        if not custom_name:
            msg = t("sf_voice.err_no_name")
            self._set_upload_status(msg, ok=False)
            self.toast.warning(msg)
            return
        if not validate_siliconflow_custom_name(custom_name):
            msg = t("sf_voice.err_bad_name")
            self._set_upload_status(msg, ok=False)
            self.toast.warning(msg)
            return

        ref_text = self.edit_ref_text.toPlainText().strip()
        if not ref_text:
            msg = t("sf_voice.err_no_text")
            self._set_upload_status(msg, ok=False)
            self.toast.warning(msg)
            return

        self.btn_upload.setEnabled(False)
        self.btn_upload.setText(t("sf_voice.btn_uploading"))
        worker = _UploadVoiceWorker(
            base_url=self._base_url,
            api_key=self._api_key,
            file_path=audio_path,
            model=self._model,
            custom_name=custom_name,
            text=ref_text,
        )
        worker.finished_result.connect(self._on_upload_finished)
        worker.finished.connect(lambda w=worker: self._cleanup_worker(w, "_upload_worker"))
        self._upload_worker = worker
        worker.start()

    def _on_upload_finished(self, item_obj: object, err_msg: str, ok: bool) -> None:
        if self._closing:
            return
        self.btn_upload.setEnabled(True)
        self.btn_upload.setText(t("sf_voice.btn_upload"))

        if not ok or not isinstance(item_obj, SiliconFlowVoiceItem):
            self._set_upload_status(err_msg, ok=False)
            self.log_message.emit("ERROR", f"[云端参考音色] 上传制作失败：{err_msg}")
            self.toast.error(t("sf_voice.toast_upload_fail", err=err_msg[:72]), duration_ms=4200)
            return

        self.edit_audio_file.clear()
        self.edit_custom_name.clear()
        self.edit_ref_text.clear()
        ok_msg = t("sf_voice.toast_upload_ok", uri=item_obj.uri)
        self._set_upload_status(ok_msg, ok=True)
        self.log_message.emit(
            "TTS",
            f"[云端参考音色] 上传制作成功：{item_obj.custom_name} -> {item_obj.uri}（模型：{item_obj.model}）",
        )
        self.toast.success(ok_msg, duration_ms=3400)
        self.voice_selected.emit(item_obj.uri)
        # 上传成功后自动刷新列表并同步主界面下拉框
        self.refresh_voices(emit_mutated=True)

    def refresh_voices(self, emit_mutated: bool = False) -> None:
        if self._list_worker is not None and self._list_worker.isRunning():
            return
        self._emit_mutated_after_list = bool(emit_mutated)

        if not self._api_root:
            self.lbl_list_status.setText(t("sf_voice.err_no_url"))
            self.lbl_list_status.setVisible(True)
            self.lbl_list_count.setText("")
            return
        if not self._api_key:
            self.lbl_list_status.setText(t("sf_voice.err_no_key"))
            self.lbl_list_status.setVisible(True)
            self.lbl_list_count.setText("")
            return

        self.btn_refresh.setEnabled(False)
        self.btn_refresh.setText(t("common.refreshing"))
        self.lbl_list_status.setText(t("sf_voice.list_loading"))
        self.lbl_list_status.setVisible(True)

        worker = _ListVoicesWorker(base_url=self._base_url, api_key=self._api_key)
        worker.finished_result.connect(self._on_list_finished)
        worker.finished.connect(lambda w=worker: self._cleanup_worker(w, "_list_worker"))
        self._list_worker = worker
        worker.start()

    def _on_list_finished(
        self,
        items: List[SiliconFlowVoiceItem],
        source_url: str,
        err_msg: str,
        ok: bool,
    ) -> None:
        if self._closing:
            return
        self.btn_refresh.setEnabled(True)
        self.btn_refresh.setText(t("sf_voice.btn_refresh"))

        if not ok:
            self.lbl_list_status.setText(t("sf_voice.toast_list_fail", err=err_msg))
            self.lbl_list_status.setVisible(True)
            self.log_message.emit("ERROR", f"[云端参考音色] 拉取列表失败：{err_msg}")
            self.toast.error(t("sf_voice.toast_list_fail", err=err_msg[:72]), duration_ms=3600)
            return

        self._voices = list(items)
        self._render_voice_table()
        self.log_message.emit(
            "INFO",
            f"[云端参考音色] 已加载 {len(self._voices)} 个云端音色（来源：{source_url}）",
        )
        if getattr(self, "_emit_mutated_after_list", False):
            self._emit_mutated_after_list = False
            self.voices_mutated.emit([v.uri for v in self._voices if v.uri])

    def _render_voice_table(self) -> None:
        self.table.setRowCount(0)
        count = len(self._voices)
        self.lbl_list_count.setText(t("sf_voice.list_count", count=count))

        if count == 0:
            if not (self._list_worker is not None and self._list_worker.isRunning()):
                if self._api_root and self._api_key:
                    self.lbl_list_status.setText(t("sf_voice.list_empty"))
                    self.lbl_list_status.setVisible(True)
            return

        self.lbl_list_status.setVisible(False)
        self.table.setRowCount(count)
        for row, item in enumerate(self._voices):
            name_cell = QTableWidgetItem(item.custom_name or "—")
            name_cell.setToolTip(item.custom_name)
            self.table.setItem(row, 0, name_cell)

            model_cell = QTableWidgetItem(item.model or "—")
            model_cell.setToolTip(item.model)
            self.table.setItem(row, 1, model_cell)

            uri_cell = QTableWidgetItem(item.uri)
            tip = item.uri if not item.text else f"{item.uri}\n{item.text}"
            uri_cell.setToolTip(tip)
            self.table.setItem(row, 2, uri_cell)

            act_widget = QWidget()
            act_lay = QHBoxLayout(act_widget)
            act_lay.setContentsMargins(6, 4, 6, 4)
            act_lay.setSpacing(6)

            btn_use = _set_btn_variant(QPushButton(t("sf_voice.btn_use")), "secondary", compact=True)
            btn_use.clicked.connect(lambda _=False, it=item: self._on_use_voice(it))
            act_lay.addWidget(btn_use)

            btn_del = _set_btn_variant(QPushButton(t("sf_voice.btn_delete")), "danger", compact=True)
            btn_del.setEnabled(not self._busy_delete)
            btn_del.clicked.connect(lambda _=False, it=item: self._on_delete_voice(it))
            act_lay.addWidget(btn_del)

            self.table.setCellWidget(row, 3, act_widget)

    def _on_use_voice(self, item: SiliconFlowVoiceItem) -> None:
        self.voice_selected.emit(item.uri)
        self.toast.success(t("sf_voice.toast_selected", name=item.custom_name or item.uri))
        self.log_message.emit("INFO", f"[云端参考音色] 已选用音色：{item.custom_name} ({item.uri})")

    def _on_delete_voice(self, item: SiliconFlowVoiceItem) -> None:
        if self._delete_worker is not None and self._delete_worker.isRunning():
            return
        reply = QMessageBox.question(
            self,
            t("sf_voice.dlg_del_title"),
            t("sf_voice.dlg_del_text", name=item.custom_name or item.uri, uri=item.uri),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self._busy_delete = True
        self._render_voice_table()
        worker = _DeleteVoiceWorker(
            base_url=self._base_url,
            api_key=self._api_key,
            uri=item.uri,
            name=item.custom_name or item.uri,
        )
        worker.finished_result.connect(self._on_delete_finished)
        worker.finished.connect(lambda w=worker: self._cleanup_worker(w, "_delete_worker"))
        self._delete_worker = worker
        worker.start()

    def _on_delete_finished(self, uri: str, name: str, err_msg: str, ok: bool) -> None:
        if self._closing:
            return
        self._busy_delete = False
        if not ok:
            self._render_voice_table()
            self.log_message.emit("ERROR", f"[云端参考音色] 删除失败（{uri}）：{err_msg}")
            self.toast.error(t("sf_voice.toast_del_fail", err=err_msg[:72]), duration_ms=3600)
            return

        self.log_message.emit("INFO", f"[云端参考音色] 已删除云端音色：{name} ({uri})")
        self.toast.success(t("sf_voice.toast_del_ok", name=name))
        self.refresh_voices(emit_mutated=True)

    def _cleanup_worker(self, worker: QThread, attr_name: str) -> None:
        if getattr(self, attr_name, None) is worker:
            setattr(self, attr_name, None)
        if worker in _DETACHED_WORKERS:
            _DETACHED_WORKERS.remove(worker)
        worker.deleteLater()

    def _detach_active_workers(self) -> None:
        self._closing = True
        for attr_name in ("_list_worker", "_upload_worker", "_delete_worker"):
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
