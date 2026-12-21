"""前台桌宠浮窗、独立圆角聊天气泡与轻量悬浮对话输入框（AIpet）。"""

from __future__ import annotations

import math
import shutil
import time
from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QImageReader,
    QLinearGradient,
    QMovie,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from config import (
    APP_NAME,
    ASSETS_DIR,
    BUILTIN_SKINS_DIR,
    BUNDLE_BUILTIN_SKINS_DIR,
    PET_SCALE_MAX,
    PET_SCALE_MIN,
    SKINS_DIR,
)
from i18n import t
from screen_watcher import enforce_window_topmost, set_window_exclude_from_capture

PET_STATES = ("idle", "think", "talk", "happy", "tease", "shock", "drag")
SUPPORTED_SKIN_EXTS = (".png", ".gif", ".webp")
BUILTIN_SKIN_PREFIX = "builtin:"

BASE_WIN_W = 220
BASE_WIN_H = 290
BASE_SPRITE_W = 188
BASE_SPRITE_H = 232
# GIF 缩放到 200% 以上（>360x360）时禁用全帧缓存，避免 400% 大尺寸动图占用过多内存
_GIF_CACHE_ALL_MAX_PIXELS = 360 * 360


def list_builtin_skin_files() -> List[Path]:
    """列出随发行版内置的默认立绘文件（优先程序同级 assets/builtin_skins，回退 _internal）。"""
    found: List[Path] = []
    seen = set()
    for folder in (BUILTIN_SKINS_DIR, BUNDLE_BUILTIN_SKINS_DIR):
        if not folder.is_dir():
            continue
        for p in sorted(folder.iterdir(), key=lambda item: item.name.lower()):
            if p.is_file() and p.suffix.lower() in SUPPORTED_SKIN_EXTS:
                key = p.name.lower()
                if key not in seen:
                    seen.add(key)
                    found.append(p)
    return found


def resolve_skin_path(skin_key: str, skins_dir: Path = SKINS_DIR) -> Optional[Path]:
    """将 skin_key 解析为实际图片路径（支持 builtin:<filename> 内置默认立绘与用户立绘库）。"""
    clean = (skin_key or "").strip()
    if not clean:
        return None
    if clean.startswith(BUILTIN_SKIN_PREFIX):
        fname = clean[len(BUILTIN_SKIN_PREFIX) :].strip()
        if not fname:
            return None
        for folder in (BUILTIN_SKINS_DIR, BUNDLE_BUILTIN_SKINS_DIR):
            cand = folder / fname
            if cand.is_file():
                return cand
        return None
    cand = Path(skins_dir) / clean
    return cand if cand.is_file() else None


def ensure_skins_seeded(assets_dir: Path = ASSETS_DIR, skins_dir: Path = SKINS_DIR) -> None:
    """若立绘目录为空且存在默认 assets/idle.*，自动复制一份为默认立绘供可视化切换。"""
    skins_dir.mkdir(parents=True, exist_ok=True)
    existing = [p for p in skins_dir.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_SKIN_EXTS]
    if existing:
        return
    for ext in (".gif", ".png", ".webp"):
        default_src = assets_dir / f"idle{ext}"
        if default_src.is_file():
            dst = skins_dir / f"默认立绘{ext}"
            if not dst.exists():
                shutil.copy2(default_src, dst)
            break


def render_builtin_mascot_pixmap(size: int = 128) -> QPixmap:
    """渲染一张静态内置 Q 版占位小人缩略图，供「外观立绘」页预览。"""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    sf = float(size) / 210.0
    _paint_q_mascot(
        painter=painter,
        cx=size / 2.0,
        cy=size * 0.62,
        sf=sf,
        t=0.0,
        st_t=0.0,
        state="idle",
        drag_vx=0.0,
    )
    painter.end()
    return pm


def _draw_mascot_eye(painter: QPainter, x: float, y: float, big: bool = False) -> None:
    r = 9.0 if big else 7.6
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(55, 48, 163))
    painter.drawEllipse(QPointF(x, y), r, r * 1.12)
    painter.setBrush(QColor(129, 140, 248))
    painter.drawEllipse(QPointF(x, y + r * 0.25), r * 0.56, r * 0.42)
    painter.setBrush(QColor(255, 255, 255))
    painter.drawEllipse(QPointF(x - r * 0.34, y - r * 0.36), r * 0.30, r * 0.30)
    painter.drawEllipse(QPointF(x + r * 0.30, y + r * 0.28), r * 0.14, r * 0.14)
    painter.restore()


def _paint_q_mascot(
    painter: QPainter,
    cx: float,
    cy: float,
    sf: float,
    t: float,
    st_t: float,
    state: str,
    drag_vx: float,
) -> None:
    """绘制清爽可爱的原创靛蓝风格 Q 版占位小人（无外部素材时自动展示）。"""
    float_y = math.sin(t * 2.5) * 5.5
    sway = 0.0
    if state == "talk":
        float_y = -abs(math.sin(t * 7.5)) * 7.5
        sway = math.sin(t * 5.0) * 3.8
    elif state == "happy":
        float_y = -abs(math.sin(t * 8.5)) * 11.0
        sway = math.sin(t * 6.0) * 5.0
    elif state == "tease":
        sway = math.sin(t * 4.5) * 6.5
    elif state == "shock":
        float_y = -7.5 * math.exp(-st_t * 3.0)
        sway = math.sin(st_t * 45.0) * 5.0 * math.exp(-st_t * 3.0)
    elif state == "drag":
        sway = max(-14.0, min(14.0, drag_vx * 0.9))

    painter.save()
    painter.translate(cx, cy + float_y * sf)
    painter.scale(sf, sf)
    painter.rotate(sway)

    outline = QPen(QColor(49, 46, 129), 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)

    # 头顶小天线与星光小球
    bob = math.sin(t * 4.2) * 3.0
    painter.setPen(QPen(QColor(79, 70, 229), 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.drawLine(QPointF(0, -68), QPointF(bob * 0.8, -88))
    painter.setPen(QPen(QColor(255, 255, 255, 230), 1.6))
    painter.setBrush(QColor(99, 102, 241))
    painter.drawEllipse(QPointF(bob * 0.8, -93), 8.5, 8.5)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(224, 231, 255, 220))
    painter.drawEllipse(QPointF(bob * 0.8 - 2.6, -95.5), 2.6, 2.6)

    # 两侧小猫耳/耳机罩装饰
    painter.setPen(outline)
    painter.setBrush(QColor(79, 70, 229))
    painter.drawRoundedRect(QRectF(-56, -42, 16, 30), 8, 8)
    painter.drawRoundedRect(QRectF(40, -42, 16, 30), 8, 8)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(165, 180, 252))
    painter.drawRoundedRect(QRectF(-52, -35, 7, 16), 3.5, 3.5)
    painter.drawRoundedRect(QRectF(45, -35, 7, 16), 3.5, 3.5)

    # 软萌小手臂
    arm_wave = math.sin(t * (7.2 if state in ("talk", "happy") else 2.5)) * 5.0
    painter.setPen(outline)
    painter.setBrush(QColor(248, 250, 255))
    painter.drawEllipse(QRectF(-58, 4 + arm_wave * 0.45, 20, 14))
    painter.drawEllipse(QRectF(38, 4 - arm_wave * 0.45, 20, 14))

    # 圆润 Q 版小人身体（云朵胶囊轮廓）
    body_path = QPainterPath()
    body_path.addRoundedRect(QRectF(-46, -68, 92, 118), 44, 44)
    body_grad = QLinearGradient(0, -68, 0, 50)
    body_grad.setColorAt(0.0, QColor(255, 255, 255))
    body_grad.setColorAt(0.75, QColor(244, 246, 255))
    body_grad.setColorAt(1.0, QColor(224, 231, 255))
    painter.setBrush(QBrush(body_grad))
    painter.setPen(outline)
    painter.drawPath(body_path)

    # 靛蓝小围巾 + 金色小纽扣
    painter.setPen(QPen(QColor(49, 46, 129), 2.0))
    painter.setBrush(QColor(79, 70, 229))
    painter.drawRoundedRect(QRectF(-34, 8, 68, 13), 6.5, 6.5)
    painter.setBrush(QColor(99, 102, 241))
    painter.drawRoundedRect(QRectF(10, 16, 14, 20), 6, 6)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(253, 224, 71))
    painter.drawEllipse(QPointF(0, 14.5), 4.2, 4.2)

    # 腮红
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(244, 114, 182, 115))
    painter.drawEllipse(QRectF(-35, -14, 15, 8.5))
    painter.drawEllipse(QRectF(20, -14, 15, 8.5))

    # 表情眼睛
    blink_cycle = t % 3.6
    is_blinking = 3.42 < blink_cycle < 3.58
    painter.setPen(QPen(QColor(49, 46, 129), 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))

    if state == "happy":
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawArc(QRectF(-27, -34, 18, 14), 15 * 16, 150 * 16)
        painter.drawArc(QRectF(9, -34, 18, 14), 15 * 16, 150 * 16)
    elif state == "tease":
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawArc(QRectF(-27, -33, 18, 12), 15 * 16, 150 * 16)
        _draw_mascot_eye(painter, 18, -28, big=False)
    elif state == "shock":
        _draw_mascot_eye(painter, -18, -28, big=True)
        _draw_mascot_eye(painter, 18, -28, big=True)
    elif is_blinking:
        painter.drawLine(QPointF(-26, -26), QPointF(-10, -26))
        painter.drawLine(QPointF(10, -26), QPointF(26, -26))
    else:
        _draw_mascot_eye(painter, -18, -28, big=False)
        _draw_mascot_eye(painter, 18, -28, big=False)

    # 嘴巴
    painter.setPen(QPen(QColor(49, 46, 129), 2.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    if state == "talk":
        mouth_open = 4.0 + abs(math.sin(t * 14.0)) * 8.5
        painter.setBrush(QColor(244, 114, 182))
        painter.drawEllipse(QRectF(-6.5, -11, 13, mouth_open))
    elif state == "shock":
        painter.setBrush(QColor(244, 114, 182))
        painter.drawEllipse(QRectF(-6, -11, 12, 12))
    elif state in ("happy", "tease"):
        painter.setBrush(QColor(244, 114, 182))
        painter.drawChord(QRectF(-8.5, -14, 17, 13), 190 * 16, 160 * 16)
    else:
        painter.setBrush(Qt.BrushStyle.NoBrush)
        m_path = QPainterPath()
        m_path.moveTo(-7.5, -9)
        m_path.quadTo(-3.5, -3.5, 0, -8)
        m_path.quadTo(3.5, -3.5, 7.5, -9)
        painter.drawPath(m_path)

    # 小脚丫
    painter.setPen(outline)
    painter.setBrush(QColor(79, 70, 229))
    painter.drawEllipse(QRectF(-24, 42, 16, 11))
    painter.drawEllipse(QRectF(8, 42, 16, 11))

    painter.restore()


def list_skin_files(skins_dir: Path = SKINS_DIR) -> List[Path]:
    """列出立绘目录内所有支持的图片/动图文件。"""
    skins_dir.mkdir(parents=True, exist_ok=True)
    files = [
        p for p in skins_dir.iterdir()
        if p.is_file() and p.suffix.lower() in SUPPORTED_SKIN_EXTS
    ]
    files.sort(key=lambda p: p.name.lower())
    return files


def _fit_size(src: QSize, max_w: int, max_h: int) -> QSize:
    if src.width() <= 0 or src.height() <= 0:
        return QSize(max(16, max_w), max(16, max_h))
    return src.scaled(QSize(max(16, max_w), max(16, max_h)), Qt.AspectRatioMode.KeepAspectRatio)


class SpeechBubbleWindow(QWidget):
    """独立无边框透明置顶聊天气泡：自动贴合桌宠头顶、防超出屏幕边缘、支持淡入淡出。"""

    def __init__(self, exclude_from_capture: bool = True) -> None:
        super().__init__(None)
        self._exclude_from_capture = exclude_from_capture
        self._applied_exclude: Optional[bool] = None
        self._text = ""
        self._tail_on_bottom = True
        self._tail_x = 120.0
        self._padding_x = 16
        self._padding_y = 12
        self._tail_h = 10
        self._shadow_margin = 10
        self._max_text_width = 250

        self._font = QFont("Microsoft YaHei UI", 10)
        self._font.setWeight(QFont.Weight.Medium)

        self.setWindowTitle(f"{APP_NAME} Bubble")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._hide_delay_timer = QTimer(self)
        self._hide_delay_timer.setSingleShot(True)
        self._hide_delay_timer.timeout.connect(self._start_fade_out)

        self._opacity_anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._opacity_anim.finished.connect(self._on_anim_finished)
        self._fading_out = False

    def showEvent(self, event) -> None:
        super().showEvent(event)
        QTimer.singleShot(0, self._apply_display_affinity)

    def _apply_display_affinity(self) -> None:
        if not self.isVisible():
            return
        if self._applied_exclude != self._exclude_from_capture:
            set_window_exclude_from_capture(int(self.winId()), self._exclude_from_capture)
            self._applied_exclude = self._exclude_from_capture
            self.update()

    def set_exclude_from_capture(self, exclude: bool) -> None:
        exclude = bool(exclude)
        if self._exclude_from_capture == exclude and self._applied_exclude == exclude:
            return
        self._exclude_from_capture = exclude
        if self.isVisible():
            set_window_exclude_from_capture(int(self.winId()), self._exclude_from_capture)
            self._applied_exclude = self._exclude_from_capture
            self.update()

    def show_message(self, text: str, pet_rect: QRect, head_overlap: int = 16) -> None:
        """立即显示气泡并定位到桌宠头顶（取消任何进行中的淡出）。"""
        self._text = (text or "").strip()
        if not self._text:
            return

        self._hide_delay_timer.stop()
        self._opacity_anim.stop()
        self._fading_out = False

        self._resize_to_text()
        self.reposition(pet_rect, head_overlap=head_overlap)

        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()

        self._opacity_anim.setDuration(180)
        self._opacity_anim.setStartValue(0.0)
        self._opacity_anim.setEndValue(1.0)
        self._opacity_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._opacity_anim.start()
        self.update()

    def schedule_fade_out(self, delay_ms: int = 2000) -> None:
        if not self.isVisible():
            return
        self._hide_delay_timer.start(max(0, int(delay_ms)))

    def hide_immediately(self) -> None:
        self._hide_delay_timer.stop()
        self._opacity_anim.stop()
        self._fading_out = False
        self.hide()

    def _start_fade_out(self) -> None:
        if not self.isVisible():
            return
        self._fading_out = True
        self._opacity_anim.stop()
        self._opacity_anim.setDuration(420)
        self._opacity_anim.setStartValue(self.windowOpacity())
        self._opacity_anim.setEndValue(0.0)
        self._opacity_anim.setEasingCurve(QEasingCurve.Type.InCubic)
        self._opacity_anim.start()

    def _on_anim_finished(self) -> None:
        if self._fading_out:
            self._fading_out = False
            self.hide()

    def _resize_to_text(self) -> None:
        fm = QFontMetrics(self._font)
        flags = int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft)
        text_rect = fm.boundingRect(QRect(0, 0, self._max_text_width, 600), flags, self._text)
        bubble_w = max(90, text_rect.width() + self._padding_x * 2)
        bubble_h = max(38, text_rect.height() + self._padding_y * 2)

        total_w = bubble_w + self._shadow_margin * 2
        total_h = bubble_h + self._tail_h + self._shadow_margin * 2
        self.resize(total_w, total_h)

    def reposition(self, pet_rect: QRect, head_overlap: int = 16) -> None:
        """根据桌宠当前位置与缩放尺寸自动对齐气泡，防止超出屏幕外。"""
        if not self._text:
            return

        pet_center = pet_rect.center()
        screen = QGuiApplication.screenAt(pet_center) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)

        w = self.width()
        h = self.height()
        margin = 10

        x = pet_center.x() - w // 2
        x = max(avail.left() + margin, min(x, avail.right() - w - margin))

        above_y = pet_rect.top() - h + max(4, int(head_overlap))
        if above_y >= avail.top() + margin:
            y = above_y
            self._tail_on_bottom = True
        else:
            below_y = pet_rect.bottom() - 8
            if below_y + h <= avail.bottom() - margin:
                y = below_y
                self._tail_on_bottom = False
            else:
                # 400% 等超大立绘同时占满上下空间时，优先贴合屏幕顶部安全区完整展示气泡
                y = avail.top() + margin
                self._tail_on_bottom = True

        x = max(avail.left() + margin, min(x, avail.right() - w - margin))
        y = max(avail.top() + margin, min(y, avail.bottom() - h - margin))

        rel_center = float(pet_center.x() - x)
        min_tail = self._shadow_margin + 24.0
        max_tail = max(min_tail, w - self._shadow_margin - 24.0)
        self._tail_x = max(min_tail, min(rel_center, max_tail))

        self.move(int(x), int(y))
        self.update()

    def paintEvent(self, event) -> None:
        if not self._text:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        m = float(self._shadow_margin)
        th = float(self._tail_h)
        w = float(self.width())
        h = float(self.height())
        radius = 14.0

        if self._tail_on_bottom:
            rect = QRectF(m, m, w - 2 * m, h - 2 * m - th)
            tail_y_base = rect.bottom()
            tail_tip = QPointF(self._tail_x, rect.bottom() + th)
            tail_l = QPointF(self._tail_x - 8.0, tail_y_base - 1.0)
            tail_r = QPointF(self._tail_x + 8.0, tail_y_base - 1.0)
        else:
            rect = QRectF(m, m + th, w - 2 * m, h - 2 * m - th)
            tail_y_base = rect.top()
            tail_tip = QPointF(self._tail_x, rect.top() - th)
            tail_l = QPointF(self._tail_x - 8.0, tail_y_base + 1.0)
            tail_r = QPointF(self._tail_x + 8.0, tail_y_base + 1.0)

        for idx, alpha in ((3, 12), (2, 20), (1, 28)):
            shadow_rect = rect.adjusted(-idx * 0.6, idx * 1.0, idx * 0.6, idx * 1.4)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(30, 27, 75, alpha))
            painter.drawRoundedRect(shadow_rect, radius + 1, radius + 1)

        body_path = QPainterPath()
        body_path.addRoundedRect(rect, radius, radius)

        tail_poly = QPolygonF([tail_l, tail_tip, tail_r])
        tail_path = QPainterPath()
        tail_path.addPolygon(tail_poly)
        bubble_path = body_path.united(tail_path)

        bg_grad = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        bg_grad.setColorAt(0.0, QColor(255, 255, 255, 250))
        bg_grad.setColorAt(1.0, QColor(244, 246, 255, 250))
        painter.setBrush(QBrush(bg_grad))
        painter.setPen(
            QPen(
                QColor(79, 70, 229, 220),
                1.8,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        painter.drawPath(bubble_path)

        painter.setFont(self._font)
        painter.setPen(QColor(30, 27, 75))
        text_box = rect.adjusted(
            self._padding_x,
            self._padding_y - 1,
            -self._padding_x,
            -self._padding_y + 1,
        )
        painter.drawText(
            text_box,
            int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            self._text,
        )


class ChatInputPopup(QWidget):
    """轻量级悬浮对话输入框：紧邻桌宠弹出、拖拽跟随、防出屏、Enter 发送、Esc 关闭。"""

    message_submitted = Signal(str, bool)  # (user_text, attach_screenshot)
    visibility_changed = Signal(bool)      # True=已打开，False=已关闭

    def __init__(self, exclude_from_capture: bool = True) -> None:
        super().__init__(None)
        self._exclude_from_capture = exclude_from_capture
        self._applied_exclude: Optional[bool] = None
        self._shadow_margin = 10
        self._submitting = False

        self.setWindowTitle(t("chat.window_title", app_name=APP_NAME))
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedWidth(332)

        root = QVBoxLayout(self)
        root.setContentsMargins(
            self._shadow_margin + 14,
            self._shadow_margin + 10,
            self._shadow_margin + 14,
            self._shadow_margin + 12,
        )
        root.setSpacing(8)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        self.lbl_title = QLabel(t("chat.title"))
        self.lbl_title.setStyleSheet(
            'font-family: "Microsoft YaHei UI"; font-size: 13px; font-weight: 700; color: #1E1B4B;'
        )
        top_row.addWidget(self.lbl_title)
        top_row.addStretch(1)

        btn_close = QPushButton("×")
        btn_close.setFixedSize(22, 22)
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.setStyleSheet(
            """
            QPushButton {
                background: transparent;
                border: none;
                border-radius: 11px;
                color: #6B7280;
                font-size: 16px;
                font-weight: 700;
            }
            QPushButton:hover {
                background: #EEF2FF;
                color: #4F46E5;
            }
            """
        )
        btn_close.clicked.connect(self.hide)
        top_row.addWidget(btn_close)
        root.addLayout(top_row)

        self.input_edit = QLineEdit()
        self.input_edit.setPlaceholderText(t("chat.placeholder"))
        self.input_edit.setStyleSheet(
            """
            QLineEdit {
                background-color: #FFFFFF;
                border: 1.5px solid #D1D5DB;
                border-radius: 7px;
                padding: 7px 10px;
                color: #111827;
                font-family: "Microsoft YaHei UI";
                font-size: 13px;
                selection-background-color: #C7D2FE;
            }
            QLineEdit:focus {
                border: 1.5px solid #4F46E5;
            }
            """
        )
        self.input_edit.returnPressed.connect(self._on_submit)
        root.addWidget(self.input_edit)

        bottom_row = QHBoxLayout()
        bottom_row.setContentsMargins(0, 0, 0, 0)
        self.chk_screenshot = QCheckBox(t("chat.attach_screenshot"))
        self.chk_screenshot.setChecked(True)
        self.chk_screenshot.setStyleSheet(
            """
            QCheckBox {
                color: #4B5563;
                font-family: "Microsoft YaHei UI";
                font-size: 12px;
                spacing: 6px;
            }
            """
        )
        bottom_row.addWidget(self.chk_screenshot)
        bottom_row.addStretch(1)

        self.btn_send = QPushButton(t("chat.send"))
        self.btn_send.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_send.setStyleSheet(
            """
            QPushButton {
                background-color: #4F46E5;
                border: 1px solid #4338CA;
                border-radius: 6px;
                padding: 5px 14px;
                color: #FFFFFF;
                font-family: "Microsoft YaHei UI";
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #6366F1;
            }
            QPushButton:pressed {
                background-color: #3730A3;
            }
            """
        )
        self.btn_send.clicked.connect(self._on_submit)
        bottom_row.addWidget(self.btn_send)
        root.addLayout(bottom_row)

        self.adjustSize()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(t("chat.window_title", app_name=APP_NAME))
        self.lbl_title.setText(t("chat.title"))
        self.input_edit.setPlaceholderText(t("chat.placeholder"))
        self.chk_screenshot.setText(t("chat.attach_screenshot"))
        self.btn_send.setText(t("chat.send"))
        self.adjustSize()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        QTimer.singleShot(0, self._apply_display_affinity)
        self.visibility_changed.emit(True)

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        if not self._submitting:
            self.visibility_changed.emit(False)

    def _apply_display_affinity(self) -> None:
        if not self.isVisible():
            return
        if self._applied_exclude != self._exclude_from_capture:
            set_window_exclude_from_capture(int(self.winId()), self._exclude_from_capture)
            self._applied_exclude = self._exclude_from_capture
            self.update()

    def set_exclude_from_capture(self, exclude: bool) -> None:
        exclude = bool(exclude)
        if self._exclude_from_capture == exclude and self._applied_exclude == exclude:
            return
        self._exclude_from_capture = exclude
        if self.isVisible():
            set_window_exclude_from_capture(int(self.winId()), self._exclude_from_capture)
            self._applied_exclude = self._exclude_from_capture
            self.update()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            event.accept()
            return
        super().keyPressEvent(event)

    def reposition(self, pet_rect: QRect) -> None:
        """实时贴合桌宠位置并自动避开屏幕边缘（拖拽桌宠或缩放时同步跟随）。"""
        pet_center = pet_rect.center()
        screen = QGuiApplication.screenAt(pet_center) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)

        w = self.width()
        h = self.height()
        margin = 12

        left_x = pet_rect.left() - w + 4
        right_x = pet_rect.right() - 4
        if left_x >= avail.left() + margin:
            x = left_x
            y = pet_center.y() - h // 2
        elif right_x + w <= avail.right() - margin:
            x = right_x
            y = pet_center.y() - h // 2
        else:
            x = pet_center.x() - w // 2
            y = pet_rect.top() - h + 8

        x = max(avail.left() + margin, min(x, avail.right() - w - margin))
        y = max(avail.top() + margin, min(y, avail.bottom() - h - margin))
        self.move(int(x), int(y))

    def show_near(self, pet_rect: QRect) -> None:
        self.adjustSize()
        self.reposition(pet_rect)
        self.show()
        self.raise_()
        self.activateWindow()
        self.input_edit.setFocus()
        self.input_edit.selectAll()

    def _on_submit(self) -> None:
        text = self.input_edit.text().strip()
        if not text:
            self.input_edit.setFocus()
            return
        attach = bool(self.chk_screenshot.isChecked())
        # 先隐藏小窗，再同步发 message_submitted 锁住对话流水线，最后释放 chat_popup 挂起态，
        # 彻底杜绝发送瞬间自动看屏定时器抢跑截屏。
        self._submitting = True
        try:
            self.input_edit.clear()
            self.hide()
            self.message_submitted.emit(text, attach)
        finally:
            self._submitting = False
            self.visibility_changed.emit(False)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        m = float(self._shadow_margin)
        rect = QRectF(m, m, self.width() - 2 * m, self.height() - 2 * m)
        radius = 12.0

        for idx, alpha in ((3, 12), (2, 20), (1, 28)):
            shadow = rect.adjusted(-idx * 0.6, idx * 1.0, idx * 0.6, idx * 1.5)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(30, 27, 75, alpha))
            painter.drawRoundedRect(shadow, radius + 1, radius + 1)

        bg = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        bg.setColorAt(0.0, QColor(255, 255, 255, 252))
        bg.setColorAt(1.0, QColor(246, 248, 255, 252))
        painter.setBrush(QBrush(bg))
        painter.setPen(QPen(QColor(79, 70, 229, 215), 1.6))
        painter.drawRoundedRect(rect, radius, radius)


class PetWindow(QWidget):
    """
    AIpet 前台桌宠浮窗：
    - 无边框、背景全透明、始终置顶、支持左键自由拖拽、双击立刻看屏吐槽；
    - 支持立绘库单图/GIF/WEBP 实时切换 + assets/{state}.* 多状态自动加载 + 内置 Q 版小人兜底；
    - 支持 30% ~ 400% 实时平滑缩放，脚底锚点防跳动，动效与气泡边距全自适应。
    """

    chat_message_submitted = Signal(str, bool)
    trigger_now_requested = Signal()
    toggle_pause_requested = Signal()
    clear_memory_requested = Signal()
    open_panel_requested = Signal()
    reload_assets_requested = Signal()
    hide_pet_requested = Signal()
    quit_requested = Signal()
    position_changed = Signal(int, int)
    context_menu_visibility_changed = Signal(bool)
    chat_popup_visibility_changed = Signal(bool)

    def __init__(
        self,
        assets_dir: Path = ASSETS_DIR,
        skins_dir: Path = SKINS_DIR,
        exclude_from_capture: bool = True,
        active_skin: str = "",
        scale_percent: int = 100,
    ) -> None:
        super().__init__(None)
        self._assets_dir = Path(assets_dir)
        self._skins_dir = Path(skins_dir)
        self._exclude_from_capture = exclude_from_capture
        self._applied_exclude: Optional[bool] = None
        self._active_skin = (active_skin or "").strip()
        self._scale_percent = max(PET_SCALE_MIN, min(PET_SCALE_MAX, int(scale_percent)))
        self._state = "idle"
        self._state_before_drag = "idle"
        self._is_paused = False
        self._state_enter_time = time.perf_counter()

        # 拖拽状态
        self._press_global_pos: Optional[QPoint] = None
        self._window_origin: Optional[QPoint] = None
        self._dragging = False
        self._drag_vx = 0.0
        self._last_drag_x = 0

        # 多状态素材缓存（保留原图，缩放时从原图平滑重采样不发糊）
        self._movies: Dict[str, QMovie] = {}
        self._movie_orig_sizes: Dict[str, QSize] = {}
        self._raw_pixmaps: Dict[str, QPixmap] = {}
        self._scaled_pixmaps: Dict[str, QPixmap] = {}

        # 立绘库选中皮肤缓存
        self._skin_movie: Optional[QMovie] = None
        self._skin_movie_orig_size: QSize = QSize(BASE_SPRITE_W, BASE_SPRITE_H)
        self._skin_raw_pixmap: Optional[QPixmap] = None
        self._skin_scaled_pixmap: Optional[QPixmap] = None

        self._active_movie: Optional[QMovie] = None

        # 程序化动画参数
        self._t0 = time.perf_counter()

        # 独立气泡窗口 & 悬浮对话输入框
        self.bubble = SpeechBubbleWindow(exclude_from_capture=exclude_from_capture)
        self.chat_popup = ChatInputPopup(exclude_from_capture=exclude_from_capture)
        self.chat_popup.message_submitted.connect(self.chat_message_submitted.emit)
        self.chat_popup.visibility_changed.connect(self.chat_popup_visibility_changed.emit)

        self.setWindowTitle(APP_NAME)
        self._apply_window_size(preserve_anchor=False)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

        self._scale_rebuild_timer = QTimer(self)
        self._scale_rebuild_timer.setSingleShot(True)
        self._scale_rebuild_timer.setInterval(45)
        self._scale_rebuild_timer.timeout.connect(self._on_scale_rebuild_timeout)

        ensure_skins_seeded(self._assets_dir, self._skins_dir)
        self.reload_assets()

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(33)
        self._anim_timer.timeout.connect(self._on_anim_tick)
        self._anim_timer.start()

    @property
    def scale_factor(self) -> float:
        return self._scale_percent / 100.0

    def _sprite_box(self) -> QSize:
        sf = self.scale_factor
        return QSize(max(40, int(round(BASE_SPRITE_W * sf))), max(50, int(round(BASE_SPRITE_H * sf))))

    def _head_overlap_px(self) -> int:
        return max(6, min(int(round(24 * self.scale_factor)), int(round(self.height() * 0.14))))

    def _apply_window_size(self, preserve_anchor: bool = True) -> None:
        sf = self.scale_factor
        new_w = max(72, int(round(BASE_WIN_W * sf)))
        new_h = max(96, int(round(BASE_WIN_H * sf)))

        if preserve_anchor and self.width() > 0 and self.height() > 0:
            old_cx = self.x() + self.width() // 2
            old_bottom = self.y() + self.height()
            self.setFixedSize(new_w, new_h)
            target = QPoint(old_cx - new_w // 2, old_bottom - new_h)
            target = self._clamp_to_virtual_desktop(target)
            self.move(target)
        else:
            self.setFixedSize(new_w, new_h)

    @staticmethod
    def _configure_movie_scale(movie: QMovie, orig_size: QSize, box: QSize) -> None:
        """按目标立绘框更新 GIF 缩放尺寸，并在超大缩放（>200%）下自动关闭全帧缓存以控制内存占用。"""
        scaled = _fit_size(orig_size, box.width(), box.height())
        want_mode = (
            QMovie.CacheMode.CacheNone
            if (scaled.width() * scaled.height() > _GIF_CACHE_ALL_MAX_PIXELS)
            else QMovie.CacheMode.CacheAll
        )
        if movie.cacheMode() != want_mode:
            movie.setCacheMode(want_mode)
        movie.setScaledSize(scaled)

    def _rebuild_scaled_media(self) -> None:
        """按当前缩放比例，从原图高质量重建所有缩放后的静态立绘与 GIF 尺寸。"""
        box = self._sprite_box()
        self._scaled_pixmaps.clear()
        for st, raw in self._raw_pixmaps.items():
            self._scaled_pixmaps[st] = raw.scaled(
                box,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )

        for st, movie in self._movies.items():
            orig = self._movie_orig_sizes.get(st, QSize(BASE_SPRITE_W, BASE_SPRITE_H))
            self._configure_movie_scale(movie, orig, box)

        if self._skin_raw_pixmap is not None and not self._skin_raw_pixmap.isNull():
            self._skin_scaled_pixmap = self._skin_raw_pixmap.scaled(
                box,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        else:
            self._skin_scaled_pixmap = None

        if self._skin_movie is not None:
            self._configure_movie_scale(self._skin_movie, self._skin_movie_orig_size, box)

    def _on_scale_rebuild_timeout(self) -> None:
        self._rebuild_scaled_media()
        self.update()

    def set_scale_percent(self, percent: int) -> None:
        clamped = max(PET_SCALE_MIN, min(PET_SCALE_MAX, int(percent)))
        if clamped == self._scale_percent:
            return
        self._scale_percent = clamped
        self._apply_window_size(preserve_anchor=self.isVisible())
        self._sync_attached_windows()
        if self.isVisible():
            # 拖动滑块时防抖重采样，避免 400% 大尺寸连续高频重采样造成卡顿或 GIF 内存尖峰
            self._scale_rebuild_timer.start()
        else:
            self._scale_rebuild_timer.stop()
            self._rebuild_scaled_media()
        self.update()

    def set_active_skin(self, skin_name: str) -> str:
        self._active_skin = (skin_name or "").strip()
        return self.reload_assets()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        QTimer.singleShot(0, self._apply_display_affinity)

    def _apply_display_affinity(self) -> None:
        if not self.isVisible():
            return
        if self._applied_exclude != self._exclude_from_capture:
            set_window_exclude_from_capture(int(self.winId()), self._exclude_from_capture)
            self._applied_exclude = self._exclude_from_capture
            self.update()

    def set_exclude_from_capture(self, exclude: bool) -> None:
        exclude = bool(exclude)
        changed = (self._exclude_from_capture != exclude) or (self._applied_exclude != exclude)
        self._exclude_from_capture = exclude
        if changed and self.isVisible():
            set_window_exclude_from_capture(int(self.winId()), self._exclude_from_capture)
            self._applied_exclude = self._exclude_from_capture
            self.update()
        self.bubble.set_exclude_from_capture(self._exclude_from_capture)
        self.chat_popup.set_exclude_from_capture(self._exclude_from_capture)

    def bring_to_front(self, reset_position: bool = False) -> None:
        self.show_pet(reset_position=reset_position)

    def hide_pet(self) -> None:
        """隐藏桌宠、气泡与悬浮对话窗，并暂停 30fps 动画与 GIF 帧循环以节省资源。"""
        self.hide_chat_popup()
        self.hide_bubble()
        if self._anim_timer.isActive():
            self._anim_timer.stop()
        if self._active_movie is not None:
            self._active_movie.stop()
        self.hide()

    def show_pet(self, reset_position: bool = False) -> None:
        """恢复显示桌宠（默认保持原坐标；reset_position=True 时复位到主屏右下角）。"""
        if reset_position:
            self.place_initial_position(-1, -1)
            self.position_changed.emit(self.x(), self.y())
        if not self._anim_timer.isActive():
            self._anim_timer.start()
        if self._active_movie is not None:
            self._active_movie.start()
        self.show()
        self.raise_()
        enforce_window_topmost(int(self.winId()))
        self.update()
        self._sync_attached_windows()

    def _sync_attached_windows(self) -> None:
        rect = self.frameGeometry()
        if self.bubble.isVisible():
            self.bubble.reposition(rect, head_overlap=self._head_overlap_px())
        if self.chat_popup.isVisible():
            self.chat_popup.reposition(rect)

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        self._sync_attached_windows()

    def open_chat_popup(self) -> None:
        self.bring_to_front(reset_position=False)
        self.chat_popup.show_near(self.frameGeometry())

    def hide_chat_popup(self) -> None:
        self.chat_popup.hide()

    def place_initial_position(self, pos_x: int, pos_y: int) -> None:
        screens = QGuiApplication.screens()
        primary = QGuiApplication.primaryScreen()
        avail = primary.availableGeometry() if primary else QRect(0, 0, 1920, 1080)

        valid_saved = False
        if pos_x >= 0 and pos_y >= 0:
            test_pt = QPoint(pos_x + self.width() // 2, pos_y + self.height() // 2)
            for sc in screens:
                if sc.availableGeometry().contains(test_pt):
                    valid_saved = True
                    break

        if valid_saved:
            self.move(pos_x, pos_y)
        else:
            default_x = max(avail.left() + 8, avail.right() - self.width() - 36)
            default_y = avail.bottom() - self.height() - 24
            if default_y > avail.bottom() - 80:
                default_y = avail.bottom() - 80
            self.move(default_x, default_y)

    def _clear_media(self) -> None:
        for movie in self._movies.values():
            movie.stop()
            movie.setFileName("")
            movie.deleteLater()
        self._movies.clear()
        self._movie_orig_sizes.clear()
        self._raw_pixmaps.clear()
        self._scaled_pixmaps.clear()

        if self._skin_movie is not None:
            self._skin_movie.stop()
            self._skin_movie.setFileName("")
            self._skin_movie.deleteLater()
            self._skin_movie = None
        self._skin_raw_pixmap = None
        self._skin_scaled_pixmap = None
        self._active_movie = None

    def reload_assets(self) -> str:
        """加载当前选中的立绘（assets/skins/）以及多状态素材（assets/），返回摘要。"""
        self._clear_media()
        self._assets_dir.mkdir(parents=True, exist_ok=True)
        self._skins_dir.mkdir(parents=True, exist_ok=True)

        loaded_desc: List[str] = []

        # 1. 若用户选中了内置默认立绘或立绘库中的指定皮肤，优先加载该皮肤
        if self._active_skin:
            skin_path = resolve_skin_path(self._active_skin, self._skins_dir)
            if skin_path is not None and skin_path.is_file():
                ext = skin_path.suffix.lower()
                if ext == ".gif":
                    orig_size = QImageReader(str(skin_path)).size()
                    movie = QMovie(str(skin_path))
                    if movie.isValid():
                        movie.setCacheMode(QMovie.CacheMode.CacheAll)
                        movie.frameChanged.connect(self.update)
                        self._skin_movie = movie
                        self._skin_movie_orig_size = (
                            orig_size if orig_size.isValid() else QSize(BASE_SPRITE_W, BASE_SPRITE_H)
                        )
                        loaded_desc.append(f"立绘:{skin_path.name}")
                elif ext in (".png", ".webp"):
                    pm = QPixmap(str(skin_path))
                    if not pm.isNull():
                        self._skin_raw_pixmap = pm
                        loaded_desc.append(f"立绘:{skin_path.name}")

        # 2. 同时扫描 assets/ 多状态素材作为默认/回退
        for st in PET_STATES:
            gif_path = self._assets_dir / f"{st}.gif"
            if gif_path.is_file():
                orig_size = QImageReader(str(gif_path)).size()
                movie = QMovie(str(gif_path))
                if movie.isValid():
                    movie.setCacheMode(QMovie.CacheMode.CacheAll)
                    movie.frameChanged.connect(self.update)
                    self._movies[st] = movie
                    self._movie_orig_sizes[st] = (
                        orig_size if orig_size.isValid() else QSize(BASE_SPRITE_W, BASE_SPRITE_H)
                    )
                    if not self._active_skin:
                        loaded_desc.append(f"{st}.gif")
                    continue

            for ext in (".png", ".webp"):
                img_path = self._assets_dir / f"{st}{ext}"
                if img_path.is_file():
                    pm = QPixmap(str(img_path))
                    if not pm.isNull():
                        self._raw_pixmaps[st] = pm
                        if not self._active_skin:
                            loaded_desc.append(f"{st}{ext}")
                        break

        self._scale_rebuild_timer.stop()
        self._rebuild_scaled_media()
        self._sync_active_movie()
        self.update()
        if loaded_desc:
            return f"已加载素材：{', '.join(loaded_desc)}（缩放 {self._scale_percent}%）"
        return f"未找到自定义立绘，已启用内置 Q 版占位小人（缩放 {self._scale_percent}%）"

    def set_state(self, state: str) -> None:
        if state not in PET_STATES:
            state = "idle"
        if self._dragging and state != "drag":
            self._state_before_drag = state
            return
        if self._state != state:
            self._state = state
            self._state_enter_time = time.perf_counter()
            self._sync_active_movie()
            self.update()

    def get_state(self) -> str:
        return self._state

    def set_paused_flag(self, paused: bool) -> None:
        self._is_paused = bool(paused)

    def retranslate_ui(self) -> None:
        self.chat_popup.retranslate_ui()

    def show_bubble(self, text: str) -> None:
        # 桌宠处于隐藏状态时绝不凭空弹气泡
        if not self.isVisible():
            return
        self.bubble.show_message(text, self.frameGeometry(), head_overlap=self._head_overlap_px())

    def schedule_bubble_hide(self, delay_ms: int = 2000) -> None:
        self.bubble.schedule_fade_out(delay_ms=delay_ms)

    def hide_bubble(self) -> None:
        self.bubble.hide_immediately()

    def _sync_active_movie(self) -> None:
        target_movie: Optional[QMovie] = None
        if self._skin_movie is not None:
            target_movie = self._skin_movie
        elif self._skin_scaled_pixmap is None:
            target_movie = self._movies.get(self._state)
            if target_movie is None and self._state not in self._scaled_pixmaps:
                target_movie = self._movies.get("idle")

        if self._active_movie is target_movie:
            return
        if self._active_movie is not None:
            self._active_movie.stop()
        self._active_movie = target_movie
        if self._active_movie is not None:
            self._active_movie.start()

    def _on_anim_tick(self) -> None:
        self._drag_vx *= 0.80
        self.update()

    # ---------------------- 鼠标交互 ----------------------

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_global_pos = event.globalPosition().toPoint()
            self._window_origin = self.pos()
            self._last_drag_x = self._press_global_pos.x()
            self._dragging = False
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (
            event.buttons() & Qt.MouseButton.LeftButton
            and self._press_global_pos is not None
            and self._window_origin is not None
        ):
            cur = event.globalPosition().toPoint()
            delta = cur - self._press_global_pos
            if not self._dragging and delta.manhattanLength() > 4:
                self._dragging = True
                self._state_before_drag = self._state
                self._state = "drag"
                self._state_enter_time = time.perf_counter()
                self._sync_active_movie()

            if self._dragging:
                dx = cur.x() - self._last_drag_x
                self._drag_vx = max(-18.0, min(18.0, self._drag_vx * 0.6 + dx * 0.4))
                self._last_drag_x = cur.x()
                target = self._clamp_to_virtual_desktop(self._window_origin + delta)
                self.move(target)
                self._sync_attached_windows()
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def _clamp_to_virtual_desktop(self, pos: QPoint) -> QPoint:
        screens = QGuiApplication.screens()
        if not screens:
            return pos
        v_rect = screens[0].availableGeometry()
        for sc in screens[1:]:
            v_rect = v_rect.united(sc.availableGeometry())
        keep = max(40, min(70, self.width() // 2))
        min_x = v_rect.left() - self.width() + keep
        max_x = v_rect.right() - keep
        min_y = v_rect.top() - self.height() + keep
        max_y = v_rect.bottom() - keep
        return QPoint(
            max(min_x, min(pos.x(), max_x)),
            max(min_y, min(pos.y(), max_y)),
        )

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            was_dragging = self._dragging
            self._dragging = False
            self._press_global_pos = None
            self._window_origin = None
            if was_dragging:
                self._state = self._state_before_drag
                self._sync_active_movie()
                self.position_changed.emit(self.x(), self.y())
                self._sync_attached_windows()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        # 双击桌宠小人：立刻看屏吐槽一次
        if event.button() == Qt.MouseButton.LeftButton:
            self.trigger_now_requested.emit()
            event.accept()

    def contextMenuEvent(self, event) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(
            """
            QMenu {
                background-color: #FFFFFF;
                border: 1px solid #E5E7EB;
                border-radius: 8px;
                padding: 6px 4px;
                color: #1F2937;
                font-family: "Microsoft YaHei UI";
                font-size: 13px;
            }
            QMenu::item {
                padding: 7px 18px;
                border-radius: 5px;
            }
            QMenu::item:selected {
                background-color: #EEF2FF;
                color: #4338CA;
            }
            QMenu::separator {
                height: 1px;
                background: #EEF0F5;
                margin: 4px 10px;
            }
            """
        )

        act_chat = QAction(t("pet.menu_chat"), self)
        act_chat.triggered.connect(self.open_chat_popup)
        menu.addAction(act_chat)

        menu.addSeparator()

        act_now = QAction(t("pet.menu_roast"), self)
        act_now.triggered.connect(self.trigger_now_requested.emit)
        menu.addAction(act_now)

        pause_label = t("pet.menu_resume") if self._is_paused else t("pet.menu_pause")
        act_pause = QAction(pause_label, self)
        act_pause.triggered.connect(self.toggle_pause_requested.emit)
        menu.addAction(act_pause)

        act_clear_mem = QAction(t("pet.menu_clear_mem"), self)
        act_clear_mem.triggered.connect(self.clear_memory_requested.emit)
        menu.addAction(act_clear_mem)

        menu.addSeparator()

        act_panel = QAction(t("pet.menu_panel"), self)
        act_panel.triggered.connect(self.open_panel_requested.emit)
        menu.addAction(act_panel)

        act_reload = QAction(t("pet.menu_reload"), self)
        act_reload.triggered.connect(self.reload_assets_requested.emit)
        menu.addAction(act_reload)

        act_hide = QAction(t("pet.menu_hide"), self)
        act_hide.triggered.connect(self.hide_pet_requested.emit)
        menu.addAction(act_hide)

        menu.addSeparator()

        act_quit = QAction(t("pet.menu_quit", app_name=APP_NAME), self)
        act_quit.triggered.connect(self.quit_requested.emit)
        menu.addAction(act_quit)

        self.context_menu_visibility_changed.emit(True)
        try:
            menu.exec(event.globalPos())
        finally:
            self.context_menu_visibility_changed.emit(False)

    # ---------------------- 绘制与程序化动画 ----------------------

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        now = time.perf_counter()
        t = now - self._t0
        st_t = now - self._state_enter_time

        # 优先 0：用户在立绘库中选中的皮肤（GIF 或 PNG/WEBP）
        if self._skin_movie is not None:
            frame = self._skin_movie.currentPixmap()
            if not frame.isNull():
                self._draw_sprite(painter, frame, t, st_t, animated_gif=True)
                self._draw_state_effects(painter, t, st_t)
                return
        if self._skin_scaled_pixmap is not None and not self._skin_scaled_pixmap.isNull():
            self._draw_sprite(painter, self._skin_scaled_pixmap, t, st_t, animated_gif=False)
            self._draw_state_effects(painter, t, st_t)
            return

        # 优先 1：多状态目录 assets/{state}.gif
        movie = self._movies.get(self._state)
        pixmap = self._scaled_pixmaps.get(self._state)
        if movie is not None:
            frame = movie.currentPixmap()
            if not frame.isNull():
                self._draw_sprite(painter, frame, t, st_t, animated_gif=True)
                self._draw_state_effects(painter, t, st_t)
                return

        # 优先 2：多状态目录 assets/{state}.png
        if pixmap is not None:
            self._draw_sprite(painter, pixmap, t, st_t, animated_gif=False)
            self._draw_state_effects(painter, t, st_t)
            return

        # 优先 3：回退 assets/idle.gif 或 assets/idle.png
        if "idle" in self._movies:
            frame = self._movies["idle"].currentPixmap()
            if not frame.isNull():
                self._draw_sprite(painter, frame, t, st_t, animated_gif=True)
                self._draw_state_effects(painter, t, st_t)
                return
        if "idle" in self._scaled_pixmaps:
            self._draw_sprite(painter, self._scaled_pixmaps["idle"], t, st_t, animated_gif=False)
            self._draw_state_effects(painter, t, st_t)
            return

        # 终极兜底：QPainter 程序化绘制原创清爽靛蓝 Q 版占位小人（全比例自适应缩放）
        self._draw_fallback_mascot(painter, t, st_t)
        self._draw_state_effects(painter, t, st_t)

    def _draw_sprite(
        self,
        painter: QPainter,
        pm: QPixmap,
        t: float,
        st_t: float,
        animated_gif: bool,
    ) -> None:
        w = float(self.width())
        h = float(self.height())
        sf = self.scale_factor

        offset_x = 0.0
        offset_y = 0.0
        scale_x = 1.0
        scale_y = 1.0
        angle = 0.0

        if not animated_gif:
            if self._state == "idle":
                wave = math.sin(t * 2.2)
                offset_y = wave * 4.2 * sf
                scale_y = 1.0 + 0.012 * math.sin(t * 2.2 - 0.5)
                scale_x = 1.0 - 0.006 * math.sin(t * 2.2 - 0.5)
            elif self._state == "think":
                offset_y = math.sin(t * 2.6) * 3.0 * sf
                angle = math.sin(t * 1.6) * 2.0
            elif self._state == "talk":
                hop = abs(math.sin(t * 7.2))
                offset_y = -hop * 7.0 * sf
                scale_y = 1.0 + 0.032 * hop
                scale_x = 1.0 - 0.020 * hop
                angle = math.sin(t * 4.5) * 2.4
            elif self._state == "happy":
                hop = abs(math.sin(t * 8.5))
                offset_y = -hop * 11.0 * sf
                scale_y = 1.0 + 0.045 * hop
                scale_x = 1.0 - 0.025 * hop
                angle = math.sin(t * 5.2) * 3.8
            elif self._state == "tease":
                offset_y = math.sin(t * 4.5) * 4.5 * sf
                angle = math.sin(t * 4.2) * 5.2
                scale_y = 1.0 + 0.02 * abs(math.sin(t * 4.2))
            elif self._state == "shock":
                damp = math.exp(-st_t * 3.0)
                offset_x = math.sin(st_t * 48.0) * 5.5 * damp * sf
                offset_y = (-6.0 * damp + math.sin(t * 5.0) * 2.0) * sf
                scale_x = 1.0 + 0.035 * damp
                scale_y = 1.0 + 0.035 * damp
            elif self._state == "drag":
                offset_y = (-6.0 + math.sin(t * 6.0) * 2.0) * sf
                angle = max(-14.0, min(14.0, self._drag_vx * 0.9))
                scale_x = 1.03
                scale_y = 1.03

        # 底部柔和椭圆阴影
        shadow_scale = max(0.75, 1.0 + (offset_y / max(sf, 0.2)) * 0.012)
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(35, 16, 20, 38))
        sw = 92.0 * sf * shadow_scale
        sh = 14.0 * sf * shadow_scale
        painter.drawEllipse(QRectF((w - sw) / 2.0, h - 22.0 * sf, sw, sh))
        painter.restore()

        box = self._sprite_box()
        target_size = _fit_size(pm.size(), box.width(), box.height())

        anchor_x = w / 2.0 + offset_x
        anchor_y = h - 18.0 * sf + offset_y

        painter.save()
        painter.translate(anchor_x, anchor_y)
        painter.rotate(angle)
        painter.scale(scale_x, scale_y)
        if abs(pm.width() - target_size.width()) <= 2 and abs(pm.height() - target_size.height()) <= 2:
            painter.drawPixmap(
                int(-pm.width() / 2.0),
                int(-pm.height()),
                pm,
            )
        else:
            # 拖动缩放滑块防抖过渡帧或 GIF 帧切换瞬间，用 SmoothPixmapTransform 无缝等比贴合立绘框
            dst = QRectF(
                -target_size.width() / 2.0,
                -float(target_size.height()),
                float(target_size.width()),
                float(target_size.height()),
            )
            painter.drawPixmap(dst, pm, QRectF(pm.rect()))
        painter.restore()

    def _draw_state_effects(self, painter: QPainter, t: float, st_t: float) -> None:
        """在头顶/周围叠加状态动效（按缩放比例自适应尺寸与间距，防止放大裁切）。"""
        sf = self.scale_factor
        w = float(self.width())
        cx = w / 2.0

        if self._state == "think":
            base_y = 28.0 * sf
            for i in range(3):
                phase = t * 5.2 - i * 0.85
                dy = -abs(math.sin(phase)) * 8.0 * sf
                dx = (i - 1) * 18.0 * sf
                r = max(2.2, (4.6 + 1.1 * abs(math.sin(phase))) * sf)
                painter.save()
                painter.setPen(QPen(QColor(255, 255, 255, 235), max(1.0, 1.5 * sf)))
                painter.setBrush(QColor(79, 70, 229, 235) if i != 1 else QColor(129, 140, 248, 240))
                painter.drawEllipse(QPointF(cx + dx, base_y + dy), r, r)
                painter.restore()

        elif self._state == "happy":
            star_specs = [
                (-54.0, 0.0, 8.5, QColor(251, 191, 36)),
                (52.0, 0.45, 7.5, QColor(99, 102, 241)),
                (-28.0, 0.9, 6.2, QColor(253, 224, 71)),
                (34.0, 1.35, 6.8, QColor(165, 180, 252)),
            ]
            for dx, phase, size, color in star_specs:
                cycle = (t * 0.95 + phase) % 1.0
                sy = (84.0 - cycle * 64.0) * sf
                sx = cx + (dx + math.sin(t * 4.0 + phase * 5.0) * 5.0) * sf
                alpha = int(255 * math.sin(cycle * math.pi))
                c = QColor(color)
                c.setAlpha(max(0, min(255, alpha)))
                self._draw_four_point_star(painter, QPointF(sx, sy), max(2.5, size * sf), c)

        elif self._state == "tease":
            painter.save()
            font = QFont("Microsoft YaHei UI", max(8, int(round(15 * sf))), QFont.Weight.Bold)
            painter.setFont(font)
            for idx, (dx, sym, col) in enumerate(
                [
                    (52.0, "♪", QColor(99, 102, 241)),
                    (-54.0, "✧", QColor(245, 158, 11)),
                ]
            ):
                cycle = (t * 0.85 + idx * 0.5) % 1.0
                y = (72.0 - cycle * 42.0) * sf
                x = cx + (dx + math.sin(t * 5.0 + idx) * 4.0) * sf
                alpha = int(255 * math.sin(cycle * math.pi))
                c = QColor(col)
                c.setAlpha(max(0, min(255, alpha)))
                painter.setPen(c)
                painter.drawText(QPointF(x - 8 * sf, y), sym)
            painter.restore()

        elif self._state == "shock":
            pop = min(1.0, st_t * 6.0)
            scale = (0.6 + 0.4 * pop + 0.08 * math.sin(t * 14.0)) * sf
            painter.save()
            painter.translate(cx + 46.0 * sf, 34.0 * sf)
            painter.scale(scale, scale)
            painter.setPen(QPen(QColor(255, 255, 255, 240), 2.2))
            painter.setBrush(QColor(79, 70, 229, 240))
            painter.drawRoundedRect(QRectF(-16, -16, 32, 32), 10, 10)
            painter.setPen(QColor(255, 255, 255))
            f = QFont("Microsoft YaHei UI", 13, QFont.Weight.ExtraBold)
            painter.setFont(f)
            painter.drawText(QRectF(-16, -16, 32, 32), Qt.AlignmentFlag.AlignCenter, "!?")
            painter.restore()

        elif self._state == "talk":
            painter.save()
            base_x = cx + 62.0 * sf
            base_y = 92.0 * sf
            for i in range(2):
                wave = (t * 3.5 + i * 0.4) % 1.0
                r = (6.0 + wave * 14.0) * sf
                alpha = int(190 * (1.0 - wave))
                pen = QPen(
                    QColor(99, 102, 241, alpha),
                    max(1.2, 2.0 * sf),
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                )
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawArc(QRectF(base_x - r, base_y - r, r * 2, r * 2), -35 * 16, 70 * 16)
            painter.restore()

    def _draw_four_point_star(self, painter: QPainter, center: QPointF, radius: float, color: QColor) -> None:
        painter.save()
        painter.setPen(QPen(QColor(255, 255, 255, int(color.alpha() * 0.8)), 1.0))
        painter.setBrush(color)
        path = QPainterPath()
        inner = radius * 0.36
        for i in range(8):
            ang = i * math.pi / 4.0
            r = radius if i % 2 == 0 else inner
            pt = QPointF(center.x() + math.cos(ang) * r, center.y() + math.sin(ang) * r)
            if i == 0:
                path.moveTo(pt)
            else:
                path.lineTo(pt)
        path.closeSubpath()
        painter.drawPath(path)
        painter.restore()

    def _draw_fallback_mascot(self, painter: QPainter, t: float, st_t: float) -> None:
        """兜底 QPainter 形象：清爽可爱的原创靛蓝 Q 版占位小人（自适应缩放）。"""
        sf = self.scale_factor
        w = float(self.width())
        h = float(self.height())
        cx = w / 2.0
        cy = h * 0.62

        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(30, 27, 75, 36))
        painter.drawEllipse(QRectF(cx - 42 * sf, h - 28 * sf, 84 * sf, 14 * sf))
        painter.restore()

        _paint_q_mascot(
            painter=painter,
            cx=cx,
            cy=cy,
            sf=sf,
            t=t,
            st_t=st_t,
            state=self._state,
            drag_vx=self._drag_vx,
        )
