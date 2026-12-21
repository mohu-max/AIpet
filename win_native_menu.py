"""Windows 原生文本编辑右键菜单模块：通过 ctypes Win32 API 替换 Qt 输入框默认英文/自绘右键菜单。"""

from __future__ import annotations

import ctypes
from ctypes import POINTER, Structure, byref, c_int, c_size_t, c_void_p, wintypes
import sys
from dataclasses import dataclass
from typing import Optional, Union

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QLineEdit,
    QPlainTextEdit,
    QTextEdit,
    QWidget,
)

from i18n import t

EditWidget = Union[QLineEdit, QTextEdit, QPlainTextEdit]

# Win32 菜单常量
MF_STRING = 0x00000000
MF_GRAYED = 0x00000001
MF_DISABLED = 0x00000002
MF_SEPARATOR = 0x00000800

TPM_LEFTALIGN = 0x0000
TPM_TOPALIGN = 0x0000
TPM_RIGHTBUTTON = 0x0002
TPM_NONOTIFY = 0x0080
TPM_RETURNCMD = 0x0100

WM_NULL = 0x0000

# 菜单命令 ID
CMD_UNDO = 1
CMD_CUT = 2
CMD_COPY = 3
CMD_PASTE = 4
CMD_DELETE = 5
CMD_SELECT_ALL = 6


class _POINT(Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


_user32 = None
if sys.platform == "win32":
    _user32 = ctypes.WinDLL("user32", use_last_error=True)

    # 显式声明全部 64 位安全 argtypes 与 restype，杜绝 64 位句柄截断崩溃
    _user32.CreatePopupMenu.argtypes = []
    _user32.CreatePopupMenu.restype = wintypes.HMENU

    _user32.AppendMenuW.argtypes = [
        wintypes.HMENU,
        wintypes.UINT,
        c_size_t,
        wintypes.LPCWSTR,
    ]
    _user32.AppendMenuW.restype = wintypes.BOOL

    _user32.TrackPopupMenuEx.argtypes = [
        wintypes.HMENU,
        wintypes.UINT,
        c_int,
        c_int,
        wintypes.HWND,
        c_void_p,
    ]
    _user32.TrackPopupMenuEx.restype = c_int

    _user32.DestroyMenu.argtypes = [wintypes.HMENU]
    _user32.DestroyMenu.restype = wintypes.BOOL

    _user32.GetCursorPos.argtypes = [POINTER(_POINT)]
    _user32.GetCursorPos.restype = wintypes.BOOL

    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.SetForegroundWindow.restype = wintypes.BOOL

    _user32.PostMessageW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    _user32.PostMessageW.restype = wintypes.BOOL


@dataclass(frozen=True)
class EditMenuState:
    """文本框右键菜单各命令项的精准可用状态。"""

    can_undo: bool
    can_cut: bool
    can_copy: bool
    can_paste: bool
    can_delete: bool
    can_select_all: bool
    is_read_only: bool
    is_password: bool


def _is_password_line_edit(widget: QWidget) -> bool:
    if not isinstance(widget, QLineEdit):
        return False
    return widget.echoMode() in (
        QLineEdit.EchoMode.Password,
        QLineEdit.EchoMode.PasswordEchoOnEdit,
    )


def _clipboard_has_text() -> bool:
    clipboard = QApplication.clipboard()
    if clipboard is None:
        return False
    try:
        return bool(clipboard.text())
    except Exception:
        return False


def compute_edit_menu_state(widget: EditWidget, clipboard_has_text: Optional[bool] = None) -> EditMenuState:
    """根据当前文本框类型、只读态、密码框态、选区、撤销栈与剪贴板计算精准置灰状态。"""
    read_only = bool(widget.isReadOnly())
    is_password = _is_password_line_edit(widget)
    has_clip = _clipboard_has_text() if clipboard_has_text is None else bool(clipboard_has_text)

    if isinstance(widget, QLineEdit):
        has_selection = bool(widget.hasSelectedText())
        has_text = bool(widget.text())
        undo_available = bool(widget.isUndoAvailable())
    else:
        cursor = widget.textCursor()
        has_selection = bool(cursor.hasSelection())
        doc = widget.document()
        has_text = bool(doc is not None and not doc.isEmpty())
        undo_available = bool(doc is not None and doc.isUndoAvailable())

    return EditMenuState(
        can_undo=(not read_only) and undo_available,
        can_cut=(not read_only) and has_selection and (not is_password),
        can_copy=has_selection and (not is_password),
        can_paste=(not read_only) and has_clip,
        can_delete=(not read_only) and has_selection,
        can_select_all=has_text,
        is_read_only=read_only,
        is_password=is_password,
    )


def execute_edit_menu_command(widget: EditWidget, cmd_id: int) -> bool:
    """执行选中的原生右键菜单命令（二次校验只读与密码框安全保护）。"""
    state = compute_edit_menu_state(widget)

    if cmd_id == CMD_UNDO and state.can_undo:
        widget.undo()
        return True
    if cmd_id == CMD_CUT and state.can_cut:
        widget.cut()
        return True
    if cmd_id == CMD_COPY and state.can_copy:
        widget.copy()
        return True
    if cmd_id == CMD_PASTE and state.can_paste:
        widget.paste()
        return True
    if cmd_id == CMD_DELETE and state.can_delete:
        if isinstance(widget, QLineEdit):
            widget.del_()
        else:
            cursor = widget.textCursor()
            cursor.removeSelectedText()
            widget.setTextCursor(cursor)
        return True
    if cmd_id == CMD_SELECT_ALL and state.can_select_all:
        widget.selectAll()
        return True
    return False


def _resolve_target_edit(watched: QObject) -> Optional[EditWidget]:
    """
    解析接收 ContextMenu 事件的目标编辑控件：
    - QLineEdit（含可编辑 QComboBox / QSpinBox / QDoubleSpinBox 内部把策略设为 NoContextMenu 的 lineEdit）；
    - 可编辑 QComboBox / QAbstractSpinBox 本体；
    - QTextEdit / QPlainTextEdit 及其 viewport()。
    仅在目标控件（或宿主复合控件）使用 DefaultContextMenu 策略时拦截，不破坏 CustomContextMenu。
    """
    if isinstance(watched, QLineEdit):
        if watched.contextMenuPolicy() == Qt.ContextMenuPolicy.DefaultContextMenu:
            return watched
        parent = watched.parentWidget()
        if (
            isinstance(parent, QComboBox)
            and parent.isEditable()
            and parent.lineEdit() is watched
            and parent.contextMenuPolicy() == Qt.ContextMenuPolicy.DefaultContextMenu
        ):
            return watched
        if (
            isinstance(parent, QAbstractSpinBox)
            and parent.lineEdit() is watched
            and parent.contextMenuPolicy() == Qt.ContextMenuPolicy.DefaultContextMenu
        ):
            return watched
        return None

    if isinstance(watched, QComboBox):
        if (
            watched.isEditable()
            and watched.contextMenuPolicy() == Qt.ContextMenuPolicy.DefaultContextMenu
        ):
            return watched.lineEdit()
        return None

    if isinstance(watched, QAbstractSpinBox):
        if watched.contextMenuPolicy() == Qt.ContextMenuPolicy.DefaultContextMenu:
            return watched.lineEdit()
        return None

    if isinstance(watched, (QTextEdit, QPlainTextEdit)):
        if watched.contextMenuPolicy() == Qt.ContextMenuPolicy.DefaultContextMenu:
            return watched
        return None

    if isinstance(watched, QWidget):
        parent = watched.parentWidget()
        if (
            isinstance(parent, (QTextEdit, QPlainTextEdit))
            and parent.viewport() is watched
            and parent.contextMenuPolicy() == Qt.ContextMenuPolicy.DefaultContextMenu
        ):
            return parent

    return None


def _get_top_level_hwnd(widget: QWidget) -> int:
    """获取顶层窗口原生 HWND，避免对子控件直接调用 winId() 破坏半透明/无边框窗口渲染。"""
    top = widget.window() if widget is not None else None
    if top is not None:
        return int(top.winId())
    return int(widget.winId())


def show_native_edit_context_menu(widget: EditWidget) -> bool:
    """在鼠标当前物理像素坐标弹出 Windows 原生编辑右键菜单；非 Windows 平台返回 False 走默认菜单。"""
    if sys.platform != "win32" or _user32 is None:
        return False

    state = compute_edit_menu_state(widget)
    hmenu = _user32.CreatePopupMenu()
    if not hmenu:
        return False

    try:
        def _flags(enabled: bool) -> int:
            return MF_STRING if enabled else (MF_STRING | MF_GRAYED | MF_DISABLED)

        _user32.AppendMenuW(hmenu, _flags(state.can_undo), CMD_UNDO, t("menu.edit.undo"))
        _user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
        _user32.AppendMenuW(hmenu, _flags(state.can_cut), CMD_CUT, t("menu.edit.cut"))
        _user32.AppendMenuW(hmenu, _flags(state.can_copy), CMD_COPY, t("menu.edit.copy"))
        _user32.AppendMenuW(hmenu, _flags(state.can_paste), CMD_PASTE, t("menu.edit.paste"))
        _user32.AppendMenuW(hmenu, _flags(state.can_delete), CMD_DELETE, t("menu.edit.delete"))
        _user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
        _user32.AppendMenuW(hmenu, _flags(state.can_select_all), CMD_SELECT_ALL, t("menu.edit.select_all"))

        pt = _POINT()
        if not _user32.GetCursorPos(byref(pt)):
            return False

        hwnd = _get_top_level_hwnd(widget)
        if not hwnd:
            return False

        # Win32 标准防坑：弹出前激活前景窗口，返回后投递 WM_NULL 确保点击外部立即收起
        _user32.SetForegroundWindow(hwnd)
        flags = TPM_LEFTALIGN | TPM_TOPALIGN | TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY
        selected_cmd = int(_user32.TrackPopupMenuEx(hmenu, flags, pt.x, pt.y, hwnd, None))
        _user32.PostMessageW(hwnd, WM_NULL, 0, 0)
    finally:
        # 无论正常返回还是异常退出都必须销毁菜单句柄，防止 GDI 句柄泄漏
        _user32.DestroyMenu(hmenu)

    if selected_cmd > 0:
        execute_edit_menu_command(widget, selected_cmd)
    return True


class NativeEditContextMenuFilter(QObject):
    """安装在 QApplication 上的全局事件过滤器，统一为所有文本输入框提供 Windows 原生右键菜单。"""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ContextMenu:
            target = _resolve_target_edit(watched)
            if target is not None and target.isEnabled():
                if show_native_edit_context_menu(target):
                    event.accept()
                    return True
        return super().eventFilter(watched, event)


def install_native_edit_context_menu(app: QApplication) -> Optional[NativeEditContextMenuFilter]:
    """在 QApplication 上安装全局 Windows 原生编辑右键菜单事件过滤器（重复调用安全幂等）。"""
    if sys.platform != "win32":
        return None
    existing = getattr(app, "_aipet_native_edit_menu_filter", None)
    if isinstance(existing, NativeEditContextMenuFilter):
        return existing
    flt = NativeEditContextMenuFilter(app)
    app.installEventFilter(flt)
    setattr(app, "_aipet_native_edit_menu_filter", flt)
    return flt
