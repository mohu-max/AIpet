"""轻量级现代 PySide6 自定义控件库：ToggleSwitch / ToastManager / SectionCard / CollapsibleCard / FlowLayout / SkinCard / KpiCard / WheelGuard。"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Property,
    Signal,
)
from PySide6.QtGui import QBrush, QColor, QMouseEvent, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLayoutItem,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from i18n import t
from ui_theme import THEME_LIGHT, get_palette


# ==================== 1. 防滚轮误触过滤器 ====================


class WheelGuard(QObject):
    """阻止未获得焦点的下拉框/滑块/数字框在页面滚动时被鼠标滚轮误改数值。"""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Wheel:
            if isinstance(watched, QWidget) and not watched.hasFocus():
                event.ignore()
                return True
        return super().eventFilter(watched, event)


_SHARED_WHEEL_GUARD: Optional[WheelGuard] = None


def install_wheel_guard(widget: QWidget) -> None:
    global _SHARED_WHEEL_GUARD
    if _SHARED_WHEEL_GUARD is None:
        _SHARED_WHEEL_GUARD = WheelGuard()
    widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    widget.installEventFilter(_SHARED_WHEEL_GUARD)


# ==================== 2. 现代平滑拨动开关 ToggleSwitch ====================


class ToggleSwitch(QAbstractButton):
    """自绘圆角胶囊拨动开关，带平滑过渡动画与双主题配色。"""

    def __init__(self, parent: Optional[QWidget] = None, checked: bool = False) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(42, 24)

        self._thumb_pos: float = 1.0 if checked else 0.0
        self._color_on = QColor("#4F46E5")
        self._color_off = QColor("#CBD5E1")
        self._color_thumb = QColor("#FFFFFF")

        self._anim = QPropertyAnimation(self, b"thumb_pos", self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self.toggled.connect(self._animate_to)

    def apply_theme(self, theme: str) -> None:
        p = get_palette(theme)
        self._color_on = QColor(p["accent"])
        self._color_off = QColor(p["toggle_off"])
        self._color_thumb = QColor(p["toggle_thumb"])
        self.update()

    def set_checked_instant(self, checked: bool) -> None:
        """程序初始化/加载配置时静默同步状态，不触发点击动画和信号。"""
        checked = bool(checked)
        self.blockSignals(True)
        self.setChecked(checked)
        self._anim.stop()
        self._thumb_pos = 1.0 if checked else 0.0
        self.blockSignals(False)
        self.update()

    def _animate_to(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._thumb_pos)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def _get_thumb_pos(self) -> float:
        return self._thumb_pos

    def _set_thumb_pos(self, val: float) -> None:
        self._thumb_pos = float(val)
        self.update()

    thumb_pos = Property(float, _get_thumb_pos, _set_thumb_pos)

    def sizeHint(self) -> QSize:
        return QSize(42, 24)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w = float(self.width())
        h = float(self.height())
        r = h / 2.0

        t = max(0.0, min(1.0, self._thumb_pos))
        bg = QColor(
            int(self._color_off.red() + (self._color_on.red() - self._color_off.red()) * t),
            int(self._color_off.green() + (self._color_on.green() - self._color_off.green()) * t),
            int(self._color_off.blue() + (self._color_on.blue() - self._color_off.blue()) * t),
        )
        if not self.isEnabled():
            bg.setAlpha(130)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bg)
        painter.drawRoundedRect(QRectF(0.0, 0.0, w, h), r, r)

        margin = 3.0
        d = h - margin * 2.0
        x = margin + (w - d - margin * 2.0) * t
        painter.setBrush(self._color_thumb)
        painter.drawEllipse(QRectF(x, margin, d, d))


# ==================== 3. 顶部悬浮轻提示 ToastManager ====================


class _ToastPill(QFrame):
    """单个悬浮圆角胶囊提示。"""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 9, 16, 9)
        lay.setSpacing(8)

        self.lbl_icon = QLabel("✓", self)
        self.lbl_icon.setStyleSheet("font-size: 13px; font-weight: 800; background: transparent; border: none;")
        lay.addWidget(self.lbl_icon)

        self.lbl_text = QLabel("", self)
        self.lbl_text.setStyleSheet("font-size: 13px; font-weight: 600; background: transparent; border: none;")
        lay.addWidget(self.lbl_text)

        self._opacity = QGraphicsOpacityEffect(self)
        self._opacity.setOpacity(0.0)
        self.setGraphicsEffect(self._opacity)

        self._anim = QPropertyAnimation(self._opacity, b"opacity", self)
        self._anim.finished.connect(self._on_anim_finished)
        self._fading_out = False

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._start_fade_out)
        self.hide()

    def show_toast(self, text: str, level: str = "info", duration_ms: int = 2200) -> None:
        spec = {
            "success": ("✓", "rgba(22, 163, 74, 238)", "#FFFFFF", "rgba(21, 128, 61, 255)"),
            "info": ("ℹ", "rgba(30, 34, 48, 236)", "#F8FAFC", "rgba(99, 102, 241, 190)"),
            "warning": ("!", "rgba(217, 119, 6, 238)", "#FFFFFF", "rgba(180, 83, 9, 255)"),
            "error": ("✕", "rgba(220, 38, 38, 240)", "#FFFFFF", "rgba(185, 28, 28, 255)"),
        }
        icon, bg, fg, bd = spec.get(level, spec["info"])
        self.setStyleSheet(
            f"QFrame {{ background-color: {bg}; border: 1px solid {bd}; border-radius: 18px; }}"
            f"QLabel {{ color: {fg}; background: transparent; border: none; }}"
        )
        parent = self.parentWidget()
        if parent is not None and parent.width() > 160:
            self.setMaximumWidth(max(240, parent.width() - 64))
        self.lbl_icon.setText(icon)
        self.lbl_text.setText(text)
        self.adjustSize()
        self.reposition()

        self._timer.stop()
        self._anim.stop()
        self._fading_out = False
        self.show()
        self.raise_()

        self._anim.setDuration(160)
        self._anim.setStartValue(self._opacity.opacity())
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.start()
        self._timer.start(max(600, int(duration_ms)))

    def reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        pw = parent.width()
        x = max(16, (pw - self.width()) // 2)
        y = 18
        self.move(x, y)

    def _start_fade_out(self) -> None:
        self._fading_out = True
        self._anim.stop()
        self._anim.setDuration(260)
        self._anim.setStartValue(self._opacity.opacity())
        self._anim.setEndValue(0.0)
        self._anim.setEasingCurve(QEasingCurve.Type.InCubic)
        self._anim.start()

    def _on_anim_finished(self) -> None:
        if self._fading_out:
            self._fading_out = False
            self.hide()


class ToastManager(QObject):
    """管理控制台顶部居中浮层轻提示（不抢焦点、不阻塞操作、随窗口缩放居中）。"""

    def __init__(self, host: QWidget) -> None:
        super().__init__(host)
        self._host = host
        self._pill = _ToastPill(host)
        host.installEventFilter(self)

    def show(self, message: str, level: str = "info", duration_ms: int = 2200) -> None:
        if not message:
            return
        self._pill.show_toast(message, level=level, duration_ms=duration_ms)

    def success(self, message: str, duration_ms: int = 2000) -> None:
        self.show(message, level="success", duration_ms=duration_ms)

    def info(self, message: str, duration_ms: int = 2200) -> None:
        self.show(message, level="info", duration_ms=duration_ms)

    def warning(self, message: str, duration_ms: int = 2600) -> None:
        self.show(message, level="warning", duration_ms=duration_ms)

    def error(self, message: str, duration_ms: int = 3200) -> None:
        self.show(message, level="error", duration_ms=duration_ms)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self._host and event.type() == QEvent.Type.Resize:
            if self._pill.isVisible():
                self._pill.reposition()
        return super().eventFilter(watched, event)


# ==================== 4. 现代卡片容器 SectionCard & CollapsibleCard ====================


class SectionCard(QFrame):
    """替代原生 QGroupBox 的现代圆角卡片容器，带清晰标题与副标题槽位。"""

    def __init__(
        self,
        title: str = "",
        subtitle: str = "",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SectionCard")
        self._has_header_widgets = False

        self._root = QVBoxLayout(self)
        self._root.setContentsMargins(18, 16, 18, 16)
        self._root.setSpacing(12)

        # 始终将 header 容器纳入根布局，避免先以空标题构造、后调用 set_title() 时标签脱离布局堆叠在 (0, 0)
        self._header_widget = QWidget(self)
        self._header_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.header_row = QHBoxLayout(self._header_widget)
        self.header_row.setContentsMargins(0, 0, 0, 0)
        self.header_row.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(2)

        self.lbl_title = QLabel(title, self._header_widget)
        self.lbl_title.setObjectName("CardTitle")
        self.lbl_title.setWordWrap(True)
        self.lbl_title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        title_col.addWidget(self.lbl_title)
        if not title:
            self.lbl_title.hide()

        self.lbl_subtitle = QLabel(subtitle, self._header_widget)
        self.lbl_subtitle.setObjectName("CardSubtitle")
        self.lbl_subtitle.setWordWrap(True)
        self.lbl_subtitle.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        title_col.addWidget(self.lbl_subtitle)
        if not subtitle:
            self.lbl_subtitle.hide()

        self.header_row.addLayout(title_col, 1)
        self._root.addWidget(self._header_widget)

        self.body_layout = QVBoxLayout()
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(10)
        self._root.addLayout(self.body_layout)

        self._sync_header_visibility()

    def _sync_header_visibility(self) -> None:
        has_content = bool(
            self.lbl_title.text()
            or self.lbl_subtitle.text()
            or self._has_header_widgets
        )
        self._header_widget.setVisible(has_content)

    def add_header_widget(self, widget: QWidget) -> None:
        self._has_header_widgets = True
        self.header_row.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)
        self._sync_header_visibility()

    def set_title(self, title: str) -> None:
        self.lbl_title.setText(title)
        self.lbl_title.setVisible(bool(title))
        self._sync_header_visibility()

    def set_subtitle(self, subtitle: str) -> None:
        self.lbl_subtitle.setText(subtitle)
        self.lbl_subtitle.setVisible(bool(subtitle))
        self._sync_header_visibility()


class AutoHeightStackedWidget(QWidget):
    """基于 QVBoxLayout + setVisible 的自适应高度切页容器。

    原生 QStackedWidget 的 QStackedLayout::totalHeightForWidth() 会遍历所有隐藏页取最大值，
    导致短页面（如 Windows 系统语音）及折叠卡片被高页面拉长。本容器只显示当前页，
    隐藏页完全不参与 sizeHint / minimumSizeHint / heightForWidth 计算。
    """

    currentChanged = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._widgets: List[QWidget] = []
        self._current_index: int = -1
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)

    def addWidget(self, widget: QWidget) -> int:  # noqa: N802
        idx = len(self._widgets)
        self._widgets.append(widget)
        widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._layout.addWidget(widget)
        if self._current_index == -1:
            self._current_index = 0
            widget.setVisible(True)
        else:
            widget.setVisible(False)
        self.sync_height()
        return idx

    def count(self) -> int:
        return len(self._widgets)

    def currentIndex(self) -> int:  # noqa: N802
        return self._current_index

    def currentWidget(self) -> Optional[QWidget]:  # noqa: N802
        if 0 <= self._current_index < len(self._widgets):
            return self._widgets[self._current_index]
        return None

    def widget(self, index: int) -> Optional[QWidget]:
        if 0 <= index < len(self._widgets):
            return self._widgets[index]
        return None

    def sync_height(self) -> None:
        cur_w = self.currentWidget()
        if cur_w is not None and cur_w.layout() is not None:
            cur_w.layout().invalidate()
            cur_w.layout().activate()
        self._layout.invalidate()
        self._layout.activate()
        self.updateGeometry()
        ancestor = self.parentWidget()
        depth = 0
        while ancestor is not None and depth < 6:
            if ancestor.layout() is not None:
                ancestor.layout().invalidate()
                ancestor.layout().activate()
            ancestor.updateGeometry()
            ancestor = ancestor.parentWidget()
            depth += 1

    def setCurrentIndex(self, index: int) -> None:  # noqa: N802
        if index < 0 or index >= len(self._widgets):
            return
        changed = index != self._current_index
        self._current_index = index
        for i, w in enumerate(self._widgets):
            is_cur = i == index
            w.setSizePolicy(
                QSizePolicy.Policy.Expanding,
                QSizePolicy.Policy.Maximum if is_cur else QSizePolicy.Policy.Ignored,
            )
            w.setVisible(is_cur)
        self.sync_height()
        if changed:
            self.currentChanged.emit(index)

    def setCurrentWidget(self, widget: QWidget) -> None:  # noqa: N802
        if widget in self._widgets:
            self.setCurrentIndex(self._widgets.index(widget))


class CollapsibleCard(QFrame):
    """与 SectionCard 风格完全统一的折叠式卡片容器，支持折叠态实时参数摘要。"""

    toggled = Signal(bool)

    def __init__(
        self,
        title: str,
        summary: str = "",
        expanded: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("CollapsibleCard")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self._title = title
        self._expanded = bool(expanded)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 10, 18, 10)
        root.setSpacing(8)

        # 锁定顶部标题栏紧凑高度，防止折叠态卡片或摘要徽标被外部布局垂直拉高
        self._header_widget = QWidget(self)
        self._header_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._header_widget.setFixedHeight(32)

        header = QHBoxLayout(self._header_widget)
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(10)

        self.toggle_btn = QPushButton(self._header_widget)
        self.toggle_btn.setObjectName("CollapseHeaderBtn")
        self.toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_btn.setCheckable(True)
        self.toggle_btn.setChecked(self._expanded)
        self.toggle_btn.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.toggle_btn.setFixedHeight(28)
        self.toggle_btn.toggled.connect(self._on_toggled)
        header.addWidget(self.toggle_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        header.addStretch(1)

        self.lbl_summary = QLabel(summary, self._header_widget)
        self.lbl_summary.setObjectName("CollapseSummary")
        self.lbl_summary.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.lbl_summary.setFixedHeight(24)
        self.lbl_summary.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addWidget(self.lbl_summary, 0, Qt.AlignmentFlag.AlignVCenter)
        if not summary:
            self.lbl_summary.hide()
        self.header_layout = header
        root.addWidget(self._header_widget)

        self.content_widget = QWidget(self)
        self.content_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.body_layout = QVBoxLayout(self.content_widget)
        self.body_layout.setContentsMargins(0, 4, 0, 2)
        self.body_layout.setSpacing(10)
        root.addWidget(self.content_widget)
        if not self._expanded:
            self.content_widget.hide()

        self._refresh_header_text()

    def _refresh_header_text(self) -> None:
        arrow = "▼" if self._expanded else "▶"
        self.toggle_btn.setText(f"{arrow}  {self._title}")

    def _notify_geometry_changed(self) -> None:
        self.updateGeometry()
        ancestor = self.parentWidget()
        depth = 0
        while ancestor is not None and depth < 6:
            if isinstance(ancestor, AutoHeightStackedWidget):
                ancestor.sync_height()
                break
            if ancestor.layout() is not None:
                ancestor.layout().invalidate()
                ancestor.layout().activate()
            ancestor.updateGeometry()
            ancestor = ancestor.parentWidget()
            depth += 1

    def _on_toggled(self, checked: bool) -> None:
        self._expanded = bool(checked)
        self.content_widget.setVisible(self._expanded)
        self._refresh_header_text()
        self._notify_geometry_changed()
        self.toggled.emit(self._expanded)

    def set_title(self, title: str) -> None:
        self._title = title
        self._refresh_header_text()

    def set_summary(self, text: str) -> None:
        self.lbl_summary.setText(text)
        self.lbl_summary.setVisible(bool(text))

    def add_header_widget(self, widget: QWidget) -> None:
        self.header_layout.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)

    def set_expanded(self, expanded: bool) -> None:
        self.toggle_btn.setChecked(bool(expanded))

    def is_expanded(self) -> bool:
        return self._expanded


# ==================== 5. 响应式流式布局 FlowLayout ====================


class FlowLayout(QLayout):
    """标准自适应流式布局，用于外观立绘卡片墙随窗口宽窄自动换列排布。"""

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        margin: int = 0,
        h_spacing: int = 12,
        v_spacing: int = 12,
    ) -> None:
        super().__init__(parent)
        self._items: List[QLayoutItem] = []
        self._h_spacing = h_spacing
        self._v_spacing = v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def __del__(self) -> None:
        while self._items:
            item = self.takeAt(0)
            if item is not None:
                del item

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> Optional[QLayoutItem]:
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> Optional[QLayoutItem]:
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def clear(self) -> None:
        while self._items:
            item = self.takeAt(0)
            if item is not None:
                w = item.widget()
                if w is not None:
                    w.setParent(None)
                    w.deleteLater()

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x = eff.x()
        y = eff.y()
        line_height = 0

        for item in self._items:
            hint = item.sizeHint()
            next_x = x + hint.width() + self._h_spacing
            if next_x - self._h_spacing > eff.right() + 1 and line_height > 0:
                x = eff.x()
                y = y + line_height + self._v_spacing
                next_x = x + hint.width() + self._h_spacing
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x
            line_height = max(line_height, hint.height())

        return y + line_height - rect.y() + m.bottom()


class FlowContainer(QWidget):
    """承载 FlowLayout 的自适应容器，确保在 QScrollArea 中随宽度自动折行并准确上报高度。"""

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        h_spacing: int = 14,
        v_spacing: int = 14,
    ) -> None:
        super().__init__(parent)
        self.flow = FlowLayout(self, margin=2, h_spacing=h_spacing, v_spacing=v_spacing)
        sp = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        sp.setHeightForWidth(True)
        self.setSizePolicy(sp)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self.flow.heightForWidth(max(1, width))

    def sizeHint(self) -> QSize:
        w = max(self.width(), 480)
        return QSize(w, self.heightForWidth(w))

    def sync_height(self) -> None:
        w = max(self.width(), 320)
        h = self.flow.heightForWidth(w)
        if h > 0 and self.minimumHeight() != h:
            self.setMinimumHeight(h)
        self.updateGeometry()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.sync_height()


# ==================== 6. 现代立绘卡片 SkinCard ====================


class _CheckerPreview(QWidget):
    """透明底棋盘格缩略图预览区，让 PNG/GIF 透明立绘在浅色和深色主题下都清晰通透。"""

    def __init__(self, pixmap: QPixmap, theme: str = THEME_LIGHT, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._pixmap = pixmap
        self._theme = theme
        self.setFixedSize(124, 124)

    def set_theme(self, theme: str) -> None:
        self._theme = theme
        self.update()

    def paintEvent(self, event) -> None:
        p = get_palette(self._theme)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        rect = QRectF(0, 0, self.width(), self.height())
        clip = QPainterPath()
        clip.addRoundedRect(rect, 8.0, 8.0)
        painter.setClipPath(clip)

        # 柔和棋盘格背景
        c1 = QColor(p["skin_checker_a"])
        c2 = QColor(p["skin_checker_b"])
        step = 12
        for y in range(0, self.height(), step):
            for x in range(0, self.width(), step):
                painter.fillRect(x, y, step, step, c1 if ((x // step + y // step) % 2 == 0) else c2)

        if not self._pixmap.isNull():
            scaled = self._pixmap.scaled(
                QSize(self.width() - 10, self.height() - 10),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            px = (self.width() - scaled.width()) // 2
            py = (self.height() - scaled.height()) // 2
            painter.drawPixmap(px, py, scaled)
        else:
            painter.setPen(QColor(p["text_muted"]))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, t("skins.no_preview"))


class SkinCard(QFrame):
    """外观立绘网格卡片：缩略图 + 文件名 + 使用中徽标 + 可选删除小按钮。"""

    selected_clicked = Signal(str)
    delete_clicked = Signal(str)

    def __init__(
        self,
        skin_key: str,
        display_name: str,
        pixmap: QPixmap,
        active: bool = False,
        deletable: bool = True,
        tooltip: str = "",
        theme: str = THEME_LIGHT,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.skin_key = skin_key
        self._active = active
        self.setObjectName("SkinCard")
        self.setProperty("active", "true" if active else "false")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(146, 178)
        if tooltip:
            self.setToolTip(tooltip)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 9)
        root.setSpacing(7)

        self.preview = _CheckerPreview(pixmap, theme=theme, parent=self)
        root.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignHCenter)

        self.lbl_name = QLabel(display_name, self)
        self.lbl_name.setObjectName("SkinNameLabel")
        self.lbl_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_name.setMaximumWidth(126)
        elided = self.lbl_name.fontMetrics().elidedText(display_name, Qt.TextElideMode.ElideMiddle, 124)
        self.lbl_name.setText(elided)
        self.lbl_name.setToolTip(display_name)
        root.addWidget(self.lbl_name)

        # 左上角「使用中」徽标（绝对悬浮定位在缩略图角上）
        self.badge_active = QLabel(t("skins.badge_active"), self)
        self.badge_active.setObjectName("SkinActiveBadge")
        self.badge_active.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge_active.setFixedSize(48, 20)
        self.badge_active.move(14, 14)
        if not active:
            self.badge_active.hide()
        self.badge_active.raise_()

        # 右上角删除小按钮（仅自定义立绘显示）
        self.btn_del: Optional[QPushButton] = None
        if deletable:
            self.btn_del = QPushButton("×", self)
            self.btn_del.setObjectName("SkinDeleteBtn")
            self.btn_del.setFixedSize(20, 20)
            self.btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_del.setToolTip(t("skins.delete_tip", name=display_name))
            self.btn_del.move(self.width() - 28, 12)
            self.btn_del.clicked.connect(lambda: self.delete_clicked.emit(self.skin_key))
            self.btn_del.raise_()

    def set_theme(self, theme: str) -> None:
        self.preview.set_theme(theme)

    def set_active(self, active: bool) -> None:
        self._active = bool(active)
        self.setProperty("active", "true" if self._active else "false")
        self.badge_active.setVisible(self._active)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.selected_clicked.emit(self.skin_key)
            event.accept()
            return
        super().mousePressEvent(event)


# ==================== 7. 监控日志 KPI 卡片 KpiCard ====================


class KpiCard(QFrame):
    """高颜值 Token 统计 KPI 卡片：醒目总 Tokens + 清晰指标明细行。"""

    def __init__(self, title: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("KpiCard")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(6)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        self.lbl_title = QLabel(title, self)
        self.lbl_title.setObjectName("KpiTitle")
        self.lbl_title.setMinimumHeight(28)
        top.addWidget(self.lbl_title)
        top.addStretch(1)
        self.header_right = top
        root.addLayout(top)

        val_row = QHBoxLayout()
        val_row.setContentsMargins(0, 0, 0, 0)
        val_row.setSpacing(6)
        self.lbl_total = QLabel("0", self)
        self.lbl_total.setObjectName("KpiValue")
        self.lbl_total.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        val_row.addWidget(self.lbl_total)

        lbl_unit = QLabel("Tokens", self)
        lbl_unit.setObjectName("KpiUnit")
        val_row.addWidget(lbl_unit, 0, Qt.AlignmentFlag.AlignBottom)
        val_row.addStretch(1)
        root.addLayout(val_row)

        self._last_bucket: Dict[str, Any] = {}
        self.lbl_meta = QLabel("", self)
        self.lbl_meta.setObjectName("KpiMeta")
        self.lbl_meta.setWordWrap(True)
        self.lbl_meta.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        root.addWidget(self.lbl_meta)
        self.update_bucket({})

    def set_title(self, title: str) -> None:
        self.lbl_title.setText(title)

    def retranslate_ui(self) -> None:
        self.update_bucket(self._last_bucket)

    def update_bucket(self, bucket: Dict[str, Any]) -> None:
        self._last_bucket = dict(bucket) if isinstance(bucket, dict) else {}
        req = int(self._last_bucket.get("requests", 0) or 0)
        prompt = int(self._last_bucket.get("prompt_tokens", 0) or 0)
        cached = int(self._last_bucket.get("cached_tokens", 0) or 0)
        comp = int(self._last_bucket.get("completion_tokens", 0) or 0)
        reason = int(self._last_bucket.get("reasoning_tokens", 0) or 0)
        total = int(self._last_bucket.get("total_tokens", 0) or 0)

        self.lbl_total.setText(f"{total:,}")
        self.lbl_meta.setText(
            t(
                "logs.kpi_meta",
                req=req,
                prompt=prompt,
                cached=cached,
                comp=comp,
                reason=reason,
            )
        )
