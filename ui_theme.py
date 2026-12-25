"""现代双主题配色体系与 QSS 生成器（Cherry Studio / Fluent 清爽靛蓝风格，支持 Win11 深色标题栏同步）。"""

from __future__ import annotations

import ctypes
import sys
import tempfile
from pathlib import Path
from typing import Dict

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF

THEME_LIGHT = "light"
THEME_DARK = "dark"
_ICON_DIR = Path(tempfile.gettempdir()) / "aipet_ui_icons_v1"

LIGHT_PALETTE: Dict[str, str] = {
    "bg_window": "#F5F6F8",
    "bg_sidebar": "#FFFFFF",
    "bg_card": "#FFFFFF",
    "bg_sub": "#F8F9FB",
    "bg_input": "#FFFFFF",
    "bg_input_hover": "#F9FAFB",
    "bg_hover": "#F3F4F6",
    "bg_pressed": "#E5E7EB",
    "border": "#E5E7EB",
    "border_strong": "#D1D5DB",
    "border_subtle": "#EFF1F5",
    "text_primary": "#111827",
    "text_secondary": "#4B5563",
    "text_muted": "#6B7280",
    "text_subtle": "#9CA3AF",
    "accent": "#4F46E5",
    "accent_hover": "#4338CA",
    "accent_pressed": "#3730A3",
    "accent_soft": "#EEF2FF",
    "accent_soft_hover": "#E0E7FF",
    "accent_border": "#C7D2FE",
    "accent_text": "#4338CA",
    "danger": "#DC2626",
    "danger_hover": "#B91C1C",
    "danger_soft": "#FEF2F2",
    "danger_border": "#FECACA",
    "success": "#16A34A",
    "success_soft": "#F0FDF4",
    "success_border": "#BBF7D0",
    "success_text": "#15803D",
    "warn": "#D97706",
    "warn_soft": "#FFFBEB",
    "warn_border": "#FDE68A",
    "warn_text": "#B45309",
    "toggle_off": "#CBD5E1",
    "toggle_thumb": "#FFFFFF",
    "slider_track": "#E2E8F0",
    "scroll_thumb": "#CBD5E1",
    "scroll_thumb_hover": "#94A3B8",
    "mono_bg": "#15171F",
    "mono_border": "#262936",
    "mono_text": "#E5E7EB",
    "skin_checker_a": "#F8FAFC",
    "skin_checker_b": "#EFF2F7",
}

DARK_PALETTE: Dict[str, str] = {
    "bg_window": "#18181B",
    "bg_sidebar": "#141418",
    "bg_card": "#222228",
    "bg_sub": "#1C1C22",
    "bg_input": "#1A1A20",
    "bg_input_hover": "#202028",
    "bg_hover": "#2A2A33",
    "bg_pressed": "#32323D",
    "border": "#2F2F39",
    "border_strong": "#3F3F4D",
    "border_subtle": "#272730",
    "text_primary": "#F4F4F5",
    "text_secondary": "#D4D4D8",
    "text_muted": "#A1A1AA",
    "text_subtle": "#71717A",
    "accent": "#6366F1",
    "accent_hover": "#818CF8",
    "accent_pressed": "#4F46E5",
    "accent_soft": "#242442",
    "accent_soft_hover": "#2D2D52",
    "accent_border": "#4338CA",
    "accent_text": "#A5B4FC",
    "danger": "#F87171",
    "danger_hover": "#EF4444",
    "danger_soft": "#311B1F",
    "danger_border": "#7F1D1D",
    "success": "#4ADE80",
    "success_soft": "#14291E",
    "success_border": "#166534",
    "success_text": "#86EFAC",
    "warn": "#FBBF24",
    "warn_soft": "#2C2415",
    "warn_border": "#854D0E",
    "warn_text": "#FDE68A",
    "toggle_off": "#3F3F4D",
    "toggle_thumb": "#F4F4F5",
    "slider_track": "#333340",
    "scroll_thumb": "#3F3F4E",
    "scroll_thumb_hover": "#5A5A6E",
    "mono_bg": "#111116",
    "mono_border": "#272732",
    "mono_text": "#E4E4E7",
    "skin_checker_a": "#1B1B22",
    "skin_checker_b": "#23232C",
}


def normalize_theme_name(theme: str) -> str:
    return THEME_DARK if str(theme or "").strip().lower() == THEME_DARK else THEME_LIGHT


def get_palette(theme: str) -> Dict[str, str]:
    return DARK_PALETTE if normalize_theme_name(theme) == THEME_DARK else LIGHT_PALETTE


def apply_win11_titlebar_theme(hwnd: int, dark: bool) -> None:
    """在 Windows 10/11 上同步系统标题栏深浅色，避免深色主题出现纯白标题栏割裂感。"""
    if sys.platform != "win32" or not hwnd:
        return
    try:
        dwmapi = ctypes.windll.dwmapi
        value = ctypes.c_int(1 if dark else 0)
        # Windows 11 / Win10 20H1+ 使用属性 20，旧版 Win10 回退属性 19
        res = dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(int(hwnd)),
            ctypes.c_uint(20),
            ctypes.byref(value),
            ctypes.sizeof(value),
        )
        if res != 0:
            dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(int(hwnd)),
                ctypes.c_uint(19),
                ctypes.byref(value),
                ctypes.sizeof(value),
            )
    except Exception:
        pass


def _ensure_arrow_icon(theme: str, direction: str, color_hex: str) -> str:
    """用 QImage 自绘高清晰防锯齿下拉/微调箭头 PNG，解决深浅主题下原生箭头发暗或消失问题。"""
    try:
        _ICON_DIR.mkdir(parents=True, exist_ok=True)
        safe_color = color_hex.lstrip("#").lower()
        out_path = _ICON_DIR / f"arrow_{theme}_{direction}_{safe_color}.png"
        if not out_path.exists():
            img = QImage(20, 20, QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(Qt.GlobalColor.transparent)
            painter = QPainter(img)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            pen = QPen(QColor(color_hex), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            if direction == "up":
                poly = QPolygonF([QPointF(5.0, 12.5), QPointF(10.0, 7.5), QPointF(15.0, 12.5)])
            else:
                poly = QPolygonF([QPointF(5.0, 7.5), QPointF(10.0, 12.5), QPointF(15.0, 7.5)])
            painter.drawPolyline(poly)
            painter.end()
            img.save(str(out_path), "PNG")
        return out_path.as_posix()
    except Exception:
        return ""


def build_stylesheet(theme: str) -> str:
    """根据主题名构建完整现代 Fluent / Cherry Studio 风格 QSS。"""
    norm = normalize_theme_name(theme)
    p = get_palette(norm)
    down_arrow = _ensure_arrow_icon(norm, "down", p["text_muted"])
    up_arrow = _ensure_arrow_icon(norm, "up", p["text_muted"])
    down_arrow_rule = f'image: url("{down_arrow}");' if down_arrow else ""
    up_arrow_rule = f'image: url("{up_arrow}");' if up_arrow else ""
    return f"""
QMainWindow, QWidget#CentralRoot {{
    background-color: {p['bg_window']};
    color: {p['text_primary']};
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
}}

QScrollArea, QScrollArea > QWidget > QWidget {{
    background-color: transparent;
    border: none;
}}

/* ==================== 左侧导航栏 ==================== */
QFrame#Sidebar {{
    background-color: {p['bg_sidebar']};
    border-right: 1px solid {p['border']};
}}

QLabel#BrandTitle {{
    font-size: 18px;
    font-weight: 800;
    color: {p['text_primary']};
    letter-spacing: 0.3px;
}}

QLabel#BrandSub {{
    font-size: 11px;
    color: {p['text_muted']};
}}

QFrame#StatusPill {{
    background-color: {p['bg_sub']};
    border: 1px solid {p['border']};
    border-radius: 9px;
}}

QLabel#StatusText {{
    font-size: 12px;
    font-weight: 600;
    color: {p['text_secondary']};
}}

QPushButton[navItem="true"] {{
    text-align: left;
    background-color: transparent;
    border: none;
    border-left: 3px solid transparent;
    border-radius: 8px;
    padding: 7px 12px;
    color: {p['text_secondary']};
    font-size: 13px;
    font-weight: 600;
}}

QPushButton[navItem="true"]:hover {{
    background-color: {p['bg_hover']};
    color: {p['text_primary']};
}}

QPushButton[navItem="true"][active="true"] {{
    background-color: {p['accent_soft']};
    border-left: 3px solid {p['accent']};
    color: {p['accent_text']};
    font-weight: 700;
}}

QFrame#SidebarQuickBox {{
    background-color: {p['bg_sub']};
    border: 1px solid {p['border']};
    border-radius: 10px;
}}

QLabel#QuickLabel {{
    font-size: 12px;
    font-weight: 600;
    color: {p['text_secondary']};
}}

/* ==================== 页面头部与现代卡片 ==================== */
QLabel#PageTitle {{
    font-size: 19px;
    font-weight: 700;
    color: {p['text_primary']};
}}

QLabel#PageSubtitle {{
    font-size: 12px;
    color: {p['text_muted']};
}}

QFrame#SectionCard, QFrame#CollapsibleCard {{
    background-color: {p['bg_card']};
    border: 1px solid {p['border']};
    border-radius: 12px;
}}

QLabel#CardTitle {{
    font-size: 14px;
    font-weight: 700;
    color: {p['text_primary']};
}}

QLabel#CardSubtitle {{
    font-size: 12px;
    color: {p['text_muted']};
}}

QPushButton#CollapseHeaderBtn {{
    text-align: left;
    background-color: transparent;
    border: none;
    border-radius: 10px;
    padding: 4px 2px;
    color: {p['text_primary']};
    font-size: 14px;
    font-weight: 700;
}}

QPushButton#CollapseHeaderBtn:hover {{
    color: {p['accent_text']};
}}

QLabel#CollapseSummary {{
    background-color: {p['bg_sub']};
    border: 1px solid {p['border']};
    border-radius: 6px;
    padding: 1px 9px;
    color: {p['text_muted']};
    font-size: 11px;
    font-weight: 600;
}}

QFrame#SubPanel {{
    background-color: {p['bg_sub']};
    border: 1px solid {p['border_subtle']};
    border-radius: 9px;
}}

/* ==================== 表单控件（等高对齐） ==================== */
QLabel#FieldLabel {{
    color: {p['text_secondary']};
    font-size: 13px;
    font-weight: 600;
}}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background-color: {p['bg_input']};
    border: 1px solid {p['border_strong']};
    border-radius: 8px;
    padding: 5px 10px;
    min-height: 22px;
    color: {p['text_primary']};
    selection-background-color: {p['accent_soft_hover']};
    selection-color: {p['text_primary']};
}}

QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {{
    background-color: {p['bg_input_hover']};
    border-color: {p['accent_border']};
}}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border: 1.5px solid {p['accent']};
    background-color: {p['bg_input']};
}}

QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
    background-color: {p['bg_sub']};
    color: {p['text_subtle']};
    border-color: {p['border']};
}}

QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 26px;
    border: none;
    border-left: 1px solid {p['border_subtle']};
    border-top-right-radius: 7px;
    border-bottom-right-radius: 7px;
    background-color: transparent;
}}

QComboBox::drop-down:hover {{
    background-color: {p['bg_hover']};
}}

QComboBox::down-arrow {{
    {down_arrow_rule}
    width: 11px;
    height: 11px;
}}

QComboBox QLineEdit, QSpinBox QLineEdit, QDoubleSpinBox QLineEdit {{
    border: none;
    background: transparent;
    padding: 0px;
    margin: 0px;
    min-height: 0px;
    color: {p['text_primary']};
}}

QSpinBox::up-button, QDoubleSpinBox::up-button {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 20px;
    border: none;
    border-left: 1px solid {p['border_subtle']};
    border-bottom: 1px solid {p['border_subtle']};
    border-top-right-radius: 7px;
    background-color: transparent;
}}

QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 20px;
    border: none;
    border-left: 1px solid {p['border_subtle']};
    border-bottom-right-radius: 7px;
    background-color: transparent;
}}

QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{
    background-color: {p['bg_hover']};
}}

QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    {up_arrow_rule}
    width: 9px;
    height: 9px;
}}

QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    {down_arrow_rule}
    width: 9px;
    height: 9px;
}}

QComboBox QAbstractItemView {{
    background-color: {p['bg_card']};
    border: 1px solid {p['border_strong']};
    border-radius: 8px;
    padding: 4px;
    color: {p['text_primary']};
    selection-background-color: {p['accent_soft']};
    selection-color: {p['accent_text']};
    outline: none;
}}

QPlainTextEdit {{
    background-color: {p['bg_input']};
    border: 1px solid {p['border_strong']};
    border-radius: 9px;
    padding: 10px 12px;
    color: {p['text_primary']};
    selection-background-color: {p['accent_soft_hover']};
}}

QPlainTextEdit:focus {{
    border: 1.5px solid {p['accent']};
}}

QPlainTextEdit#MonoBox {{
    font-family: "Cascadia Code", "Consolas", "Microsoft YaHei UI", monospace;
    font-size: 12px;
    background-color: {p['mono_bg']};
    color: {p['mono_text']};
    border: 1px solid {p['mono_border']};
    border-radius: 9px;
    padding: 8px 10px;
}}

/* ==================== 按钮层级体系 ==================== */
QPushButton {{
    background-color: {p['bg_card']};
    border: 1px solid {p['border_strong']};
    border-radius: 8px;
    padding: 6px 14px;
    min-height: 20px;
    color: {p['text_primary']};
    font-weight: 600;
}}

QPushButton:hover {{
    background-color: {p['bg_hover']};
    border-color: {p['accent_border']};
    color: {p['accent_text']};
}}

QPushButton:pressed {{
    background-color: {p['bg_pressed']};
}}

QPushButton:disabled {{
    background-color: {p['bg_sub']};
    color: {p['text_subtle']};
    border-color: {p['border']};
}}

QPushButton[variant="primary"] {{
    background-color: {p['accent']};
    border: 1px solid {p['accent']};
    color: #FFFFFF;
}}

QPushButton[variant="primary"]:hover {{
    background-color: {p['accent_hover']};
    border-color: {p['accent_hover']};
    color: #FFFFFF;
}}

QPushButton[variant="primary"]:pressed {{
    background-color: {p['accent_pressed']};
    border-color: {p['accent_pressed']};
    color: #FFFFFF;
}}

QPushButton[variant="primary"]:disabled {{
    background-color: {p['border_strong']};
    border-color: {p['border_strong']};
    color: {p['text_muted']};
}}

QPushButton[variant="secondary"] {{
    background-color: {p['bg_sub']};
    border: 1px solid {p['border_strong']};
    color: {p['text_primary']};
}}

QPushButton[variant="secondary"]:hover {{
    background-color: {p['accent_soft']};
    border-color: {p['accent_border']};
    color: {p['accent_text']};
}}

QPushButton[variant="danger"] {{
    background-color: {p['bg_card']};
    border: 1px solid {p['danger_border']};
    color: {p['danger']};
}}

QPushButton[variant="danger"]:hover {{
    background-color: {p['danger_soft']};
    border-color: {p['danger']};
    color: {p['danger_hover']};
}}

QPushButton[variant="ghost"] {{
    background-color: transparent;
    border: 1px solid transparent;
    color: {p['text_secondary']};
    padding: 5px 10px;
}}

QPushButton[variant="ghost"]:hover {{
    background-color: {p['bg_hover']};
    color: {p['text_primary']};
}}

QPushButton[compactFooter="true"] {{
    padding: 4px 6px;
    min-height: 22px;
    font-size: 12px;
}}

/* 分段选择器按钮 */
QFrame#SegmentGroup {{
    background-color: {p['bg_sub']};
    border: 1px solid {p['border']};
    border-radius: 9px;
}}

QPushButton[segment="true"] {{
    background-color: transparent;
    border: none;
    border-radius: 7px;
    padding: 6px 14px;
    color: {p['text_secondary']};
    font-weight: 600;
}}

QPushButton[segment="true"]:hover {{
    color: {p['text_primary']};
    background-color: {p['bg_hover']};
}}

QPushButton[segment="true"][selected="true"] {{
    background-color: {p['accent']};
    color: #FFFFFF;
    font-weight: 700;
}}

/* ==================== 滑块与纤细滚动条 ==================== */
QSlider::groove:horizontal {{
    height: 5px;
    background: {p['slider_track']};
    border-radius: 2px;
}}

QSlider::sub-page:horizontal {{
    background: {p['accent']};
    border-radius: 2px;
}}

QSlider::handle:horizontal {{
    background: #FFFFFF;
    border: 2px solid {p['accent']};
    width: 14px;
    height: 14px;
    margin: -6px 0;
    border-radius: 7px;
}}

QSlider::handle:horizontal:hover {{
    border-color: {p['accent_hover']};
    width: 16px;
    height: 16px;
    margin: -7px 0;
    border-radius: 8px;
}}

QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 4px 1px 4px 1px;
}}

QScrollBar::handle:vertical {{
    background: {p['scroll_thumb']};
    border-radius: 4px;
    min-height: 28px;
}}

QScrollBar::handle:vertical:hover {{
    background: {p['scroll_thumb_hover']};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
    height: 0px;
}}

QScrollBar:horizontal {{
    background: transparent;
    height: 8px;
    margin: 1px 4px 1px 4px;
}}

QScrollBar::handle:horizontal {{
    background: {p['scroll_thumb']};
    border-radius: 4px;
    min-width: 28px;
}}

QScrollBar::handle:horizontal:hover {{
    background: {p['scroll_thumb_hover']};
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: transparent;
    width: 0px;
}}

/* ==================== 人设列表 ==================== */
QListWidget#PersonaList {{
    background-color: transparent;
    border: none;
    outline: none;
}}

QListWidget#PersonaList::item {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 9px 11px;
    margin: 2px 0px;
    color: {p['text_secondary']};
    font-weight: 600;
}}

QListWidget#PersonaList::item:hover {{
    background-color: {p['bg_hover']};
    color: {p['text_primary']};
}}

QListWidget#PersonaList::item:selected {{
    background-color: {p['accent_soft']};
    border: 1px solid {p['accent_border']};
    color: {p['accent_text']};
    font-weight: 700;
}}

/* ==================== 立绘卡片 ==================== */
QFrame#SkinCard {{
    background-color: {p['bg_card']};
    border: 1.5px solid {p['border']};
    border-radius: 12px;
}}

QFrame#SkinCard:hover {{
    border-color: {p['accent_border']};
    background-color: {p['bg_sub']};
}}

QFrame#SkinCard[active="true"] {{
    border: 2px solid {p['accent']};
    background-color: {p['accent_soft']};
}}

QLabel#SkinNameLabel {{
    font-size: 12px;
    font-weight: 600;
    color: {p['text_primary']};
}}

QLabel#SkinActiveBadge {{
    background-color: {p['accent']};
    color: #FFFFFF;
    font-size: 10px;
    font-weight: 700;
    border-radius: 5px;
    padding: 2px 6px;
}}

QPushButton#SkinDeleteBtn {{
    background-color: {p['bg_card']};
    border: 1px solid {p['border']};
    border-radius: 10px;
    color: {p['text_muted']};
    font-size: 12px;
    font-weight: 700;
    padding: 0px;
    min-height: 0px;
}}

QPushButton#SkinDeleteBtn:hover {{
    background-color: {p['danger']};
    border-color: {p['danger']};
    color: #FFFFFF;
}}

/* ==================== KPI 统计卡片与语义标签 ==================== */
QFrame#KpiCard {{
    background-color: {p['bg_card']};
    border: 1px solid {p['border']};
    border-radius: 12px;
}}

QLabel#KpiTitle {{
    font-size: 12px;
    font-weight: 700;
    color: {p['text_muted']};
}}

QLabel#KpiValue {{
    font-size: 26px;
    font-weight: 800;
    color: {p['accent_text']};
}}

QLabel#KpiUnit {{
    font-size: 12px;
    font-weight: 600;
    color: {p['text_muted']};
}}

QLabel#KpiMeta {{
    font-size: 12px;
    color: {p['text_secondary']};
}}

QLabel#HintLabel {{
    color: {p['text_muted']};
    font-size: 12px;
}}

QLabel#AccentValueLabel {{
    font-size: 13px;
    font-weight: 700;
    color: {p['accent_text']};
}}

QLabel#UrlPreviewLabel {{
    color: {p['text_muted']};
    font-size: 11px;
    font-family: "Cascadia Code", "Consolas", "Microsoft YaHei UI", monospace;
    padding-left: 2px;
}}

QLabel#WarnHintLabel {{
    color: {p['warn_text']};
    background-color: {p['warn_soft']};
    border: 1px solid {p['warn_border']};
    border-radius: 8px;
    padding: 7px 11px;
    font-size: 12px;
}}

QLabel#OkHintLabel {{
    color: {p['success_text']};
    background-color: {p['success_soft']};
    border: 1px solid {p['success_border']};
    border-radius: 8px;
    padding: 7px 11px;
    font-size: 12px;
}}

QLabel#DirtyBadge {{
    color: {p['warn_text']};
    background-color: {p['warn_soft']};
    border: 1px solid {p['warn_border']};
    border-radius: 6px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
}}

QLabel#SavedBadge {{
    color: {p['success_text']};
    background-color: {p['success_soft']};
    border: 1px solid {p['success_border']};
    border-radius: 6px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
}}

/* ==================== 版本更新推送通知栏 ==================== */
QFrame#UpdateBanner {{
    background-color: {p['bg_card']};
    border: 1px solid {p['border']};
    border-radius: 12px;
}}

QFrame#UpdateBanner[hasUpdate="true"] {{
    background-color: {p['accent_soft']};
    border: 1.5px solid {p['accent_border']};
}}

QLabel#UpdateVersionBadge {{
    color: {p['accent_text']};
    background-color: {p['accent_soft']};
    border: 1px solid {p['accent_border']};
    border-radius: 6px;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 700;
}}

QLabel#UpdateTitleLabel {{
    color: {p['text_primary']};
    font-size: 12px;
    font-weight: 700;
}}

QLabel#UpdateNotesLabel {{
    color: {p['text_muted']};
    font-size: 11px;
}}

/* 对话框、提示框与悬浮 Tooltip 保持双主题一致 */
QToolTip {{
    background-color: {p['bg_card']};
    color: {p['text_primary']};
    border: 1px solid {p['border_strong']};
    border-radius: 6px;
    padding: 5px 8px;
    font-size: 12px;
}}

QDialog, QMessageBox, QInputDialog {{
    background-color: {p['bg_card']};
    color: {p['text_primary']};
}}

QDialog#VoiceManagerDialog {{
    background-color: {p['bg_window']};
    color: {p['text_primary']};
}}

QDialog QLabel, QMessageBox QLabel, QInputDialog QLabel {{
    color: {p['text_primary']};
}}

QDialog QLabel#PageSubtitle,
QDialog QLabel#CardSubtitle,
QDialog QLabel#HintLabel {{
    color: {p['text_muted']};
}}

QDialog QLabel#FieldLabel {{
    color: {p['text_secondary']};
}}

QDialog QLabel#WarnHintLabel {{
    color: {p['warn_text']};
}}

QDialog QLabel#OkHintLabel {{
    color: {p['success_text']};
}}

QFrame#VoiceInfoBanner {{
    background-color: {p['accent_soft']};
    border: 1px solid {p['accent_border']};
    border-radius: 10px;
}}

QLabel#VoiceInfoLabel {{
    color: {p['accent_text']};
    font-size: 12px;
    font-family: "Cascadia Code", "Consolas", "Microsoft YaHei UI", monospace;
}}

QTableWidget#VoiceTable {{
    background-color: {p['bg_input']};
    alternate-background-color: {p['bg_sub']};
    color: {p['text_primary']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    gridline-color: {p['border_subtle']};
    selection-background-color: {p['accent_soft']};
    selection-color: {p['text_primary']};
    outline: none;
}}

QTableWidget#VoiceTable::item {{
    padding: 4px 8px;
    border-bottom: 1px solid {p['border_subtle']};
}}

QTableWidget#VoiceTable QHeaderView::section {{
    background-color: {p['bg_sub']};
    color: {p['text_secondary']};
    font-size: 12px;
    font-weight: 600;
    padding: 7px 10px;
    border: none;
    border-bottom: 1px solid {p['border']};
    border-right: 1px solid {p['border_subtle']};
}}

QTableWidget#VoiceTable QHeaderView::section:last {{
    border-right: none;
}}

QPushButton[compact="true"] {{
    padding: 4px 10px;
    min-height: 24px;
    font-size: 12px;
    border-radius: 6px;
}}

QTabWidget#VoiceTabWidget::pane {{
    background-color: {p['bg_card']};
    border: 1px solid {p['border']};
    border-radius: 10px;
    top: -1px;
    padding: 8px;
}}

QTabWidget#VoiceTabWidget QTabBar::tab {{
    background-color: {p['bg_sub']};
    color: {p['text_secondary']};
    border: 1px solid {p['border']};
    border-bottom: none;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    padding: 7px 16px;
    margin-right: 4px;
    font-size: 13px;
    font-weight: 500;
}}

QTabWidget#VoiceTabWidget QTabBar::tab:hover {{
    background-color: {p['bg_hover']};
    color: {p['text_primary']};
}}

QTabWidget#VoiceTabWidget QTabBar::tab:selected {{
    background-color: {p['bg_card']};
    color: {p['accent_text']};
    border-color: {p['border']};
    font-weight: 600;
}}
"""
