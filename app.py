# -*- coding: utf-8 -*-
"""Istratius Audiobooks — студия озвучки книг (PySide6 / Qt).

Интерфейс: тёмная космическая тема, кастомные виджеты, анимация звёзд.
Функции: PDF/EPUB/FB2/DOCX/TXT -> главы -> Qwen3-TTS -> MP3 (+ музыка).
"""
import os
import sys
import json
import math
import time
import random
import threading
import traceback

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from PySide6.QtCore import (
    Qt, QSize, QPointF, QRectF, QTimer, QPropertyAnimation, Property, QEasingCurve,
    Signal, QObject, QUrl,
)
from PySide6.QtGui import (
    QPainter, QColor, QPen, QBrush, QLinearGradient, QRadialGradient, QFont,
    QFontDatabase, QFontMetrics, QPixmap, QPainterPath, QIcon,
    QDesktopServices,
)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFrame, QLabel, QPushButton, QAbstractButton,
    QSlider, QComboBox, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout,
    QHBoxLayout, QFileDialog, QPlainTextEdit, QSizeGrip, QGraphicsDropShadowEffect,
    QButtonGroup, QDialog, QStackedWidget, QSizePolicy,
)

from core.text_extract import extract_book, SUPPORTED_EXTS
from core.tts_engine import TTSEngine, list_voices
from core import pipeline

try:
    import winsound
except Exception:
    winsound = None

APP_TITLE = "Istratius · Аудиокниги"
VOICES_DIR = os.path.join(ROOT, "voices")
MODEL_DIR = os.path.join(ROOT, "models", "Qwen3-TTS-12Hz-1.7B-Base")
_LOCAL_APPDATA = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
APP_DATA_DIR = os.path.join(_LOCAL_APPDATA, "IstratiusAudiobooks")
CONFIG_PATH = os.path.join(APP_DATA_DIR, "config.json")
CACHE_DIR = os.path.join(APP_DATA_DIR, "cache")
DEFAULT_OUT = os.path.join(os.path.expanduser("~"), "Music", "Istratius Audiobooks")
ASSETS = os.path.join(ROOT, "assets")

# --- палитра ---
C_TEXT = "#EEF2FF"
C_MUTED = "#8C9BC4"
C_DIM = "#5F6F99"
C_GOLD = "#E9C57F"
C_GOLD_HI = "#F7E1B0"
C_GOLD_LO = "#C99A52"
C_CYAN = "#6FD6FF"

DEFAULT_CONFIG = {
    "voice": "",
    "output_dir": DEFAULT_OUT,
    "bitrate": "192 kbps",
    "music_mode": "none",
    "music_file": "",
    "music_volume": 35,
    "music_loop": True,
    "music_duck": True,
    "combined": True,
    "tempo": 1.0,
}


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    old_path = os.path.join(ROOT, "config.json")
    path = CONFIG_PATH if os.path.exists(CONFIG_PATH) else old_path
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            cfg.update({k: v for k, v in data.items() if k in DEFAULT_CONFIG})
        if path == old_path and not os.path.exists(CONFIG_PATH):
            save_config(cfg)          # перенос настроек из папки программы в %LOCALAPPDATA%
    except Exception:
        pass
    return cfg


def save_config(cfg):
    try:
        os.makedirs(APP_DATA_DIR, exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def fmt_est(chars):
    sec = chars / 14.0
    if sec < 60:
        return f"~{max(5, int(round(sec / 5.0)) * 5)} с"
    m = sec / 60.0
    if m < 60:
        return f"~{int(round(m))} мин"
    return f"~{int(m // 60)} ч {int(round(m % 60))} мин"


def plural_ru(n, one, few, many):
    n = abs(int(n)) % 100
    if 11 <= n <= 19:
        return many
    n %= 10
    if n == 1:
        return one
    if 2 <= n <= 4:
        return few
    return many


def short_name(name, limit=34):
    if len(name) <= limit:
        return name
    return name[: limit // 2 - 1] + "…" + name[-(limit // 2 - 1):]


# ---------------------------------------------------------------------------
# Шрифты и рисование
# ---------------------------------------------------------------------------

_FONTS = {"brand": "Comfortaa", "body": "Segoe UI", "mono": "Consolas"}


def load_fonts():
    for fn in ("Comfortaa-Regular.ttf", "Comfortaa-Bold.ttf"):
        p = os.path.join(ASSETS, "fonts", fn)
        if os.path.isfile(p):
            try:
                QFontDatabase.addApplicationFont(p)
            except Exception:
                pass


def font(px, bold=False, family=None):
    f = QFont(family or _FONTS["body"])
    f.setPixelSize(int(px))
    f.setWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
    return f


def brand_font(px, bold=True):
    return font(px, bold=bold, family=_FONTS["brand"])


def draw_icon(p, kind, cx, cy, s, color):
    """Рисует векторную иконку в точке (cx, cy) размером s."""
    col = QColor(color) if isinstance(color, str) else color
    pen = QPen(col, max(1.5, s * 0.11))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    if kind == "play":
        path = QPainterPath()
        path.moveTo(cx - s * 0.26, cy - s * 0.38)
        path.lineTo(cx - s * 0.26, cy + s * 0.38)
        path.lineTo(cx + s * 0.40, cy)
        path.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawPath(path)
    elif kind == "pause":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        w = s * 0.20
        p.drawRoundedRect(QRectF(cx - s * 0.30, cy - s * 0.36, w, s * 0.72), 2, 2)
        p.drawRoundedRect(QRectF(cx + s * 0.10, cy - s * 0.36, w, s * 0.72), 2, 2)
    elif kind == "stop":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(QRectF(cx - s * 0.28, cy - s * 0.28, s * 0.56, s * 0.56), 3, 3)
    elif kind == "listen":
        path = QPainterPath()
        path.moveTo(cx - s * 0.40, cy - s * 0.16)
        path.lineTo(cx - s * 0.22, cy - s * 0.16)
        path.lineTo(cx + s * 0.02, cy - s * 0.36)
        path.lineTo(cx + s * 0.02, cy + s * 0.36)
        path.lineTo(cx - s * 0.22, cy + s * 0.16)
        path.lineTo(cx - s * 0.40, cy + s * 0.16)
        path.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawPath(path)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(pen)
        for r in (s * 0.28, s * 0.46):
            p.drawArc(QRectF(cx - r + s * 0.10, cy - r, r * 2, r * 2), -50 * 16, 100 * 16)
    elif kind == "folder":
        path = QPainterPath()
        path.moveTo(cx - s * 0.42, cy - s * 0.28)
        path.lineTo(cx - s * 0.06, cy - s * 0.28)
        path.lineTo(cx + s * 0.04, cy - s * 0.16)
        path.lineTo(cx + s * 0.42, cy - s * 0.16)
        path.lineTo(cx + s * 0.42, cy + s * 0.30)
        path.lineTo(cx - s * 0.42, cy + s * 0.30)
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "book":
        p.drawRoundedRect(QRectF(cx - s * 0.32, cy - s * 0.40, s * 0.64, s * 0.80), 2, 2)
        p.drawLine(QPointF(cx - s * 0.10, cy - s * 0.40), QPointF(cx - s * 0.10, cy + s * 0.40))
        p.drawLine(QPointF(cx + s * 0.02, cy - s * 0.16), QPointF(cx + s * 0.20, cy - s * 0.16))
        p.drawLine(QPointF(cx + s * 0.02, cy + s * 0.02), QPointF(cx + s * 0.20, cy + s * 0.02))
    elif kind == "note":
        p.drawEllipse(QRectF(cx - s * 0.36, cy + s * 0.10, s * 0.24, s * 0.20))
        p.drawEllipse(QRectF(cx + s * 0.06, cy - s * 0.02, s * 0.24, s * 0.20))
        p.drawLine(QPointF(cx - s * 0.13, cy + s * 0.16), QPointF(cx - s * 0.13, cy - s * 0.34))
        p.drawLine(QPointF(cx - s * 0.13, cy - s * 0.34), QPointF(cx + s * 0.29, cy - s * 0.42))
        p.drawLine(QPointF(cx + s * 0.29, cy - s * 0.42), QPointF(cx + s * 0.29, cy + s * 0.06))
    elif kind == "cosmos":
        p.drawEllipse(QRectF(cx - s * 0.22, cy - s * 0.22, s * 0.44, s * 0.44))
        p.save()
        p.translate(cx, cy)
        p.rotate(-24)
        p.drawEllipse(QRectF(-s * 0.46, -s * 0.13, s * 0.92, s * 0.26))
        p.restore()
    elif kind == "silence":
        path = QPainterPath()
        path.moveTo(cx - s * 0.42, cy - s * 0.14)
        path.lineTo(cx - s * 0.26, cy - s * 0.14)
        path.lineTo(cx - s * 0.04, cy - s * 0.34)
        path.lineTo(cx - s * 0.04, cy + s * 0.34)
        path.lineTo(cx - s * 0.26, cy + s * 0.14)
        path.lineTo(cx - s * 0.42, cy + s * 0.14)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(cx + s * 0.12, cy - s * 0.16), QPointF(cx + s * 0.38, cy + s * 0.16))
        p.drawLine(QPointF(cx + s * 0.38, cy - s * 0.16), QPointF(cx + s * 0.12, cy + s * 0.16))
    elif kind == "check":
        path = QPainterPath()
        path.moveTo(cx - s * 0.34, cy + s * 0.02)
        path.lineTo(cx - s * 0.08, cy + s * 0.28)
        path.lineTo(cx + s * 0.38, cy - s * 0.26)
        p.drawPath(path)
    elif kind == "close":
        p.drawLine(QPointF(cx - s * 0.28, cy - s * 0.28), QPointF(cx + s * 0.28, cy + s * 0.28))
        p.drawLine(QPointF(cx + s * 0.28, cy - s * 0.28), QPointF(cx - s * 0.28, cy + s * 0.28))
    elif kind == "min":
        p.drawLine(QPointF(cx - s * 0.28, cy), QPointF(cx + s * 0.28, cy))
    elif kind == "arrow_down":
        p.drawLine(QPointF(cx, cy - s * 0.30), QPointF(cx, cy + s * 0.22))
        p.drawLine(QPointF(cx - s * 0.24, cy), QPointF(cx, cy + s * 0.24))
        p.drawLine(QPointF(cx + s * 0.24, cy), QPointF(cx, cy + s * 0.24))
        p.drawLine(QPointF(cx - s * 0.34, cy + s * 0.38), QPointF(cx + s * 0.34, cy + s * 0.38))


def icon_pixmap(kind, size=16, color="#DCE6FA"):
    dpr = 2
    pm = QPixmap(size * dpr, size * dpr)
    pm.fill(Qt.GlobalColor.transparent)
    pm.setDevicePixelRatio(dpr)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    draw_icon(p, kind, size / 2.0, size / 2.0, size * 0.95, color)
    p.end()
    return pm


def make_button(text, kind="secondary", icon=None, icon_color="#DCE6FA"):
    b = QPushButton(text)
    b.setProperty("kind", kind)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon:
        b.setIcon(QIcon(icon_pixmap(icon, 16, icon_color)))
        b.setIconSize(QSize(16, 16))
    return b


# ---------------------------------------------------------------------------
# Кастомные виджеты
# ---------------------------------------------------------------------------

class Switch(QAbstractButton):
    """Тумблер с анимацией."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(40, 22)
        self._off = 0.0
        self._anim = QPropertyAnimation(self, b"offset", self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._animate)

    def _get_offset(self):
        return self._off

    def _set_offset(self, v):
        self._off = float(v)
        self.update()

    offset = Property(float, _get_offset, _set_offset)

    def _animate(self, checked):
        self._anim.stop()
        self._anim.setStartValue(self._off)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def set_silent(self, value):
        self.setChecked(bool(value))
        self._off = 1.0 if value else 0.0
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        enabled = self.isEnabled()
        checked = self.isChecked()
        if not enabled:
            track = QColor(26, 35, 68)
        elif checked:
            track = QColor(C_GOLD)
        else:
            track = QColor(42, 58, 104)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(QRectF(0, 1, 40, 20), 10, 10)
        x = 2 + self._off * 18
        if not enabled:
            knob = QColor(74, 88, 124)
        elif checked:
            knob = QColor(18, 16, 38)
        else:
            knob = QColor(160, 176, 212)
        p.setBrush(knob)
        p.drawEllipse(QRectF(x, 3, 16, 16))
        p.end()


class CheckSquare(QAbstractButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(20, 20)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(1.5, 1.5, 17, 17)
        if self.isChecked():
            g = QLinearGradient(rect.topLeft(), rect.bottomRight())
            g.setColorAt(0, QColor(C_GOLD_HI))
            g.setColorAt(1, QColor(C_GOLD_LO))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(g))
            p.drawRoundedRect(rect, 5, 5)
            draw_icon(p, "check", 10, 10, 11, "#151329")
        else:
            p.setPen(QPen(QColor("#4C6198"), 1.5))
            p.setBrush(QColor(255, 255, 255, 14))
            p.drawRoundedRect(rect, 5, 5)
        p.end()


class CosmosBackground(QWidget):
    """Фон окна: космический градиент, туманности и мерцающие звёзды."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("backdrop")
        self._t = 0.0
        rng = random.Random(23)
        self._stars = []
        for _ in range(210):
            self._stars.append((
                rng.random(), rng.random(),
                rng.choice([0.55, 0.7, 0.85, 1.0, 1.25, 1.6]),
                rng.random() * 6.283, rng.uniform(0.5, 1.7),
                rng.choice([(226, 238, 255), (190, 220, 255), (255, 236, 205)]),
            ))
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(90)

    def _tick(self):
        self._t += 1
        if self.isVisible():
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        radius = 16.0
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, w, h), radius, radius)
        p.setClipPath(clip)

        g = QLinearGradient(0, 0, w * 0.35, h)
        g.setColorAt(0.0, QColor("#060A1B"))
        g.setColorAt(0.45, QColor("#0A102B"))
        g.setColorAt(1.0, QColor("#05060F"))
        p.fillRect(QRectF(0, 0, w, h), QBrush(g))

        rg = QRadialGradient(QPointF(w * 0.86, h * 0.02), w * 0.62)
        rg.setColorAt(0.0, QColor(96, 72, 210, 88))
        rg.setColorAt(0.45, QColor(58, 44, 138, 34))
        rg.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(0, 0, w, h), QBrush(rg))
        rg = QRadialGradient(QPointF(w * 0.04, h * 0.98), w * 0.55)
        rg.setColorAt(0.0, QColor(22, 118, 148, 62))
        rg.setColorAt(0.5, QColor(16, 64, 96, 24))
        rg.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(0, 0, w, h), QBrush(rg))
        rg = QRadialGradient(QPointF(w * 0.55, h * 0.55), w * 0.45)
        rg.setColorAt(0.0, QColor(40, 48, 120, 22))
        rg.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(0, 0, w, h), QBrush(rg))

        p.setPen(Qt.PenStyle.NoPen)
        for (x, y, r, ph, sp, col) in self._stars:
            a = 0.30 + 0.55 * (0.5 + 0.5 * math.sin(self._t * 0.085 * sp + ph))
            p.setBrush(QColor(col[0], col[1], col[2], int(255 * a)))
            p.drawEllipse(QPointF(x * w, y * h), r, r)

        p.setClipping(False)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 26), 1.0))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), radius, radius)
        p.end()


class WinButton(QAbstractButton):
    def __init__(self, kind, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.setFixedSize(36, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hover = False

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._hover:
            bg = QColor(232, 90, 100, 210) if self.kind == "close" else QColor(255, 255, 255, 24)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bg)
            p.drawRoundedRect(QRectF(2, 2, 32, 24), 7, 7)
        col = "#FFFFFF" if (self.kind == "close" and self._hover) else "#B8C4E4"
        draw_icon(p, self.kind, 18, 14, 11, col)
        p.end()


class TitleBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(44)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, 0, 10, 0)
        lay.setSpacing(10)

        logo = QLabel()
        pm = QPixmap(os.path.join(ROOT, "logo.png"))
        if not pm.isNull():
            logo.setPixmap(pm.scaled(26, 26, Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation))
        lay.addWidget(logo)
        brand = QLabel("Istratius")
        brand.setFont(brand_font(15, True))
        brand.setStyleSheet(f"color: {C_GOLD_HI}; background: transparent;")
        lay.addWidget(brand)
        sub = QLabel("Audiobooks Studio")
        sub.setFont(font(11))
        sub.setStyleSheet(f"color: {C_DIM}; background: transparent;")
        lay.addWidget(sub)
        lay.addStretch(1)
        info = QLabel("Qwen3-TTS · офлайн")
        info.setFont(font(11))
        info.setStyleSheet(f"color: {C_DIM}; background: transparent;")
        lay.addWidget(info)
        lay.addSpacing(8)
        self.btn_min = WinButton("min")
        self.btn_min.setToolTip("Свернуть")
        self.btn_close = WinButton("close")
        self.btn_close.setToolTip("Закрыть")
        lay.addWidget(self.btn_min)
        lay.addWidget(self.btn_close)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            wh = self.window().windowHandle()
            if wh is not None:
                wh.startSystemMove()
        super().mousePressEvent(event)


class TinyGrip(QSizeGrip):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(18, 18)
        self.setStyleSheet("background: transparent;")

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(QPen(QColor(255, 255, 255, 46), 1.4, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap))
        for off in (4, 8, 12):
            p.drawLine(QPointF(16 - off, 15), QPointF(15, 16 - off))
        p.end()


class ProgressBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(8)
        self._value = 0.0
        self._anim = QPropertyAnimation(self, b"value", self)
        self._anim.setDuration(320)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _get_value(self):
        return self._value

    def _set_value(self, v):
        self._value = max(0.0, min(100.0, float(v)))
        self.update()

    value = Property(float, _get_value, _set_value)

    def animate_to(self, v):
        self._anim.stop()
        self._anim.setStartValue(self._value)
        self._anim.setEndValue(float(v))
        self._anim.start()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 16))
        p.drawRoundedRect(QRectF(0, 0, w, h), 4, 4)
        if self._value > 0.2:
            fw = max(8.0, w * self._value / 100.0)
            g = QLinearGradient(0, 0, fw, 0)
            g.setColorAt(0.0, QColor(C_CYAN))
            g.setColorAt(1.0, QColor(C_GOLD))
            p.setBrush(QBrush(g))
            p.drawRoundedRect(QRectF(0, 0, fw, h), 4, 4)
        p.end()


class HeroCard(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.setFixedHeight(112)
        self._logo = QPixmap(os.path.join(ROOT, "logo.png"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(26, 16, 210, 16)
        lay.setSpacing(4)
        eyebrow = QLabel("С Т У Д И Я   О З В У Ч К И")
        eyebrow.setFont(font(10, True))
        eyebrow.setStyleSheet(f"color: {C_CYAN}; background: transparent;")
        title = QLabel("Создание аудиокниги")
        title.setFont(brand_font(25, True))
        title.setStyleSheet(f"color: {C_TEXT}; background: transparent;")
        sub = QLabel("Живой голос Qwen3-TTS, космический эмбиент и готовые MP3 по главам")
        sub.setFont(font(12))
        sub.setStyleSheet(f"color: {C_MUTED}; background: transparent;")
        lay.addWidget(eyebrow)
        lay.addWidget(title)
        lay.addWidget(sub)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(1, 1, w - 2, h - 2), 15, 15)
        p.setClipPath(clip)
        cx, cy = w - 108.0, h / 2.0
        rg = QRadialGradient(QPointF(cx, cy), 150)
        rg.setColorAt(0.0, QColor(233, 197, 127, 70))
        rg.setColorAt(0.45, QColor(233, 197, 127, 18))
        rg.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(0, 0, w, h), QBrush(rg))
        p.save()
        p.translate(cx, cy)
        p.rotate(-22)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(233, 197, 127, 220), 2.0))
        p.drawEllipse(QRectF(-86, -25, 172, 50))
        p.setPen(QPen(QColor(111, 214, 255, 95), 1.2))
        p.drawEllipse(QRectF(-112, -33, 224, 66))
        p.restore()
        # спутник на орбите
        ang = math.radians(-22)
        sx = cx + 86 * math.cos(ang)
        sy = cy + 86 * math.sin(ang)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFF6E0"))
        p.drawEllipse(QPointF(sx, sy), 4, 4)
        if not self._logo.isNull():
            lp = self._logo.scaled(84, 84, Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap(int(cx - lp.width() / 2), int(cy - lp.height() / 2), lp)
        rng = random.Random(5)
        p.setPen(Qt.PenStyle.NoPen)
        for _ in range(26):
            x = w - 210 + rng.random() * 190
            y = rng.random() * h
            r = rng.choice([0.7, 0.9, 1.1, 1.4])
            p.setBrush(QColor(230, 240, 255, rng.randint(60, 180)))
            p.drawEllipse(QPointF(x, y), r, r)
        p.end()


class BookCard(QFrame):
    def __init__(self, click_callback=None, parent=None):
        super().__init__(parent)
        self.clicked = click_callback
        self._cover = None
        self._hover = False
        self._has_book = False
        self.setFixedHeight(116)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(76, 16, 16, 14)
        lay.setSpacing(3)
        self.lbl_title = QLabel("Перетащите книгу")
        self.lbl_title.setFont(font(14, True))
        self.lbl_title.setStyleSheet(f"color: {C_TEXT}; background: transparent;")
        self.lbl_meta = QLabel("PDF · EPUB · FB2 · DOCX · TXT")
        self.lbl_meta.setFont(font(11))
        self.lbl_meta.setStyleSheet(f"color: {C_MUTED}; background: transparent;")
        self.lbl_hint = QLabel("или нажмите, чтобы выбрать файл")
        self.lbl_hint.setFont(font(11))
        self.lbl_hint.setStyleSheet(f"color: {C_CYAN}; background: transparent;")
        lay.addStretch(1)
        lay.addWidget(self.lbl_title)
        lay.addWidget(self.lbl_meta)
        lay.addWidget(self.lbl_hint)
        lay.addStretch(1)

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.clicked:
            self.clicked()
        super().mouseReleaseEvent(event)

    def set_empty(self):
        self._cover = None
        self._has_book = False
        self.lbl_title.setText("Перетащите книгу")
        self.lbl_meta.setText("PDF · EPUB · FB2 · DOCX · TXT")
        self.lbl_hint.setText("или нажмите, чтобы выбрать файл")
        self.update()

    def set_loading(self, name):
        self._cover = None
        self._has_book = False
        fm = QFontMetrics(font(14, True))
        self.lbl_title.setText(fm.elidedText(name, Qt.TextElideMode.ElideRight, 252))
        self.lbl_meta.setText("Читаю книгу…")
        self.lbl_hint.setText("")
        self.update()

    def set_book(self, title, meta, cover_path=None):
        self._has_book = True
        self._cover = None
        if cover_path and os.path.isfile(cover_path):
            pm = QPixmap(cover_path)
            if not pm.isNull():
                self._cover = pm
        fm = QFontMetrics(font(14, True))
        self.lbl_title.setText(fm.elidedText(title, Qt.TextElideMode.ElideRight, 252))
        self.lbl_meta.setText(meta)
        self.lbl_hint.setText("Выбрать другую книгу ›")
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        path = QPainterPath()
        path.addRoundedRect(r, 15, 15)
        g = QLinearGradient(0, 0, self.width(), self.height())
        g.setColorAt(0, QColor(15, 23, 52, 205))
        g.setColorAt(1, QColor(10, 16, 38, 205))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawPath(path)
        if self._hover:
            pen = QPen(QColor(111, 214, 255, 170), 1.4)
        elif self._has_book:
            pen = QPen(QColor(255, 255, 255, 30), 1.0)
        else:
            pen = QPen(QColor(111, 214, 255, 105), 1.3, Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)

        box = QRectF(16, (self.height() - 56) / 2.0, 46, 56)
        if self._cover is not None:
            p.save()
            cp = QPainterPath()
            cp.addRoundedRect(box, 7, 7)
            p.setClipPath(cp)
            sc = self._cover.scaled(int(box.width()), int(box.height()),
                                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                    Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap(int(box.x() - (sc.width() - box.width()) / 2),
                         int(box.y() - (sc.height() - box.height()) / 2), sc)
            p.restore()
            p.setPen(QPen(QColor(255, 255, 255, 40), 1.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(box, 7, 7)
        else:
            p.setPen(QPen(QColor(255, 255, 255, 22), 1.0))
            p.setBrush(QColor(255, 255, 255, 10))
            p.drawRoundedRect(box, 11, 11)
            draw_icon(p, "book" if self._has_book else "arrow_down",
                      16 + 23, self.height() / 2.0, 22,
                      C_GOLD if self._has_book else C_CYAN)
        if self._has_book:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(C_GOLD))
            p.drawEllipse(QPointF(58, 18), 3, 3)
        p.end()


class ChapterRow(QWidget):
    def __init__(self, index, title, est, selected, on_toggle, parent=None):
        super().__init__(parent)
        self.index = index
        self._hover = False
        self._on_toggle = on_toggle
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 0, 10, 0)
        lay.setSpacing(10)
        self.chk = CheckSquare()
        self.chk.setChecked(selected)
        lay.addWidget(self.chk)
        fm = QFontMetrics(font(12))
        elided = fm.elidedText(title, Qt.TextElideMode.ElideRight, 250)
        self.lbl = QLabel(elided)
        self.lbl.setFont(font(12))
        self.lbl.setStyleSheet(f"color: {C_TEXT if selected else C_MUTED}; background: transparent;")
        lay.addWidget(self.lbl, 1)
        est_lbl = QLabel(est)
        est_lbl.setFont(font(11))
        est_lbl.setStyleSheet(f"color: {C_DIM}; background: transparent;")
        lay.addWidget(est_lbl)

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.chk.toggle()
            sel = self.chk.isChecked()
            self.lbl.setStyleSheet(f"color: {C_TEXT if sel else C_MUTED}; background: transparent;")
            if self._on_toggle:
                self._on_toggle(self.index, sel)
        super().mousePressEvent(event)

    def paintEvent(self, event):
        if self._hover:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 10))
            p.drawRoundedRect(QRectF(1, 1, self.width() - 2, self.height() - 2), 8, 8)
            p.end()


class MusicTile(QAbstractButton):
    def __init__(self, key, title, subtitle, icon_kind, parent=None):
        super().__init__(parent)
        self.key = key
        self.title = title
        self.subtitle = subtitle
        self.icon_kind = icon_kind
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(72)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._hover = False

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        r = QRectF(1, 1, w - 2, h - 2)
        path = QPainterPath()
        path.addRoundedRect(r, 13, 13)
        checked = self.isChecked()
        g = QLinearGradient(0, 0, w, h)
        if checked:
            g.setColorAt(0, QColor(233, 197, 127, 34))
            g.setColorAt(1, QColor(233, 197, 127, 8))
        else:
            g.setColorAt(0, QColor(255, 255, 255, 8))
            g.setColorAt(1, QColor(255, 255, 255, 3))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawPath(path)
        if checked:
            pen = QPen(QColor(C_GOLD), 1.5)
        elif self._hover:
            pen = QPen(QColor(111, 214, 255, 150), 1.2)
        else:
            pen = QPen(QColor(255, 255, 255, 22), 1.0)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)

        draw_icon(p, self.icon_kind, 32, h / 2.0, 24, C_GOLD if checked else C_CYAN)
        p.setPen(QColor(C_GOLD_HI if checked else C_TEXT))
        p.setFont(font(12.5, True))
        p.drawText(QRectF(58, h / 2.0 - 17, w - 74, 18),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self.title)
        p.setPen(QColor(C_MUTED))
        p.setFont(font(10.5))
        p.drawText(QRectF(58, h / 2.0 + 1, w - 74, 16),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self.subtitle)
        if checked:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(C_GOLD))
            p.drawRoundedRect(QRectF(0, h / 2.0 - 14, 3, 28), 1.5, 1.5)
        p.end()


class MessageDialog(QDialog):
    def __init__(self, parent, title, text, kind="info", ask=False):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)
        self.ok = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame()
        frame.setObjectName("dlgcard")
        frame.setStyleSheet(
            "#dlgcard { background-color: #0E1737; border: 1px solid #2C3D70; border-radius: 18px; }"
        )
        outer.addWidget(frame)
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(26, 22, 26, 20)
        lay.setSpacing(10)
        t = QLabel(title)
        t.setFont(brand_font(15, True))
        t.setStyleSheet(f"color: {'#FF9B9B' if kind == 'error' else C_GOLD_HI}; background: transparent;")
        lay.addWidget(t)
        body = QLabel(text)
        body.setWordWrap(True)
        body.setFont(font(12))
        body.setStyleSheet("color: #D6DFF6; background: transparent;")
        body.setMinimumWidth(380)
        lay.addWidget(body)
        lay.addSpacing(6)
        row = QHBoxLayout()
        row.addStretch(1)
        if ask:
            b_no = make_button("Отмена", "secondary")
            b_no.clicked.connect(self.reject)
            row.addWidget(b_no)
        b_ok = make_button("Да" if ask else "Понятно", "primary")
        b_ok.clicked.connect(self._accept)
        row.addWidget(b_ok)
        lay.addLayout(row)

    def _accept(self):
        self.ok = True
        self.accept()

    def show_centered(self, parent):
        self.adjustSize()
        if parent is not None:
            g = parent.frameGeometry()
            self.move(g.center().x() - self.width() // 2, g.center().y() - self.height() // 2)
        self.exec()


# ---------------------------------------------------------------------------
# Мост из рабочего потока в GUI
# ---------------------------------------------------------------------------

class WorkerBridge(QObject):
    log = Signal(str)
    progress = Signal(dict)
    book_loaded = Signal(object, str)
    book_error = Signal(str)
    done = Signal(dict)
    cancelled = Signal()
    error = Signal(str)


# ---------------------------------------------------------------------------
# Приложение
# ---------------------------------------------------------------------------

QSS = r"""
* { outline: none; }
QWidget { color: #EEF2FF; font-family: "Segoe UI"; font-size: 13px; }
QToolTip { background-color: #101A3A; color: #EEF2FF; border: 1px solid #2C3D70; padding: 6px 8px; border-radius: 6px; font-size: 12px; }
QFrame#card { background-color: rgba(11, 18, 42, 0.74); border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 16px; }
QFrame#card QLabel { background: transparent; }
QLabel { background: transparent; color: #EEF2FF; }
QLabel[role="section"] { color: #8C9BC4; font-size: 10px; font-weight: 700; }
QLabel[role="muted"] { color: #8C9BC4; font-size: 11px; }
QLabel[role="dim"] { color: #5F6F99; font-size: 10px; }
QLabel[role="value"] { color: #E9C57F; font-size: 12px; font-weight: 700; }
QLineEdit { background-color: rgba(5, 9, 22, 0.72); border: 1px solid rgba(255, 255, 255, 0.10); border-radius: 10px; padding: 8px 12px; color: #EEF2FF; selection-background-color: #2A4A8A; font-size: 12px; }
QLineEdit:hover { border-color: rgba(111, 214, 255, 0.35); }
QLineEdit:focus { border-color: #6FD6FF; }
QLineEdit:disabled { color: #5F6F99; }
QComboBox { background-color: rgba(5, 9, 22, 0.72); border: 1px solid rgba(255, 255, 255, 0.10); border-radius: 10px; padding: 8px 12px; color: #EEF2FF; font-size: 12px; min-height: 18px; }
QComboBox:hover { border-color: rgba(111, 214, 255, 0.45); }
QComboBox:focus { border-color: #6FD6FF; }
QComboBox::drop-down { border: none; width: 34px; }
QComboBox::down-arrow { image: url("%ROOT%/assets/chevron_down.png"); width: 14px; height: 14px; }
QComboBox QAbstractItemView { background-color: #0C1430; border: 1px solid #2C3D70; border-radius: 10px; padding: 6px; color: #EEF2FF; selection-background-color: rgba(233, 197, 127, 0.16); selection-color: #F7E1B0; outline: none; font-size: 12px; }
QComboBox QAbstractItemView::item { padding: 8px 10px; border-radius: 6px; min-height: 22px; }
QPushButton { font-size: 12px; }
QPushButton[kind="secondary"] { background-color: rgba(255, 255, 255, 9); border: 1px solid rgba(255, 255, 255, 26); border-radius: 10px; padding: 8px 14px; color: #DCE6FA; font-weight: 600; }
QPushButton[kind="secondary"]:hover { background-color: rgba(111, 214, 255, 22); border-color: rgba(111, 214, 255, 120); color: #FFFFFF; }
QPushButton[kind="secondary"]:pressed { background-color: rgba(111, 214, 255, 40); }
QPushButton[kind="secondary"]:disabled { color: #4E5C80; border-color: rgba(255, 255, 255, 12); background-color: rgba(255, 255, 255, 4); }
QPushButton[kind="ghost"] { background-color: transparent; border: 1px solid transparent; border-radius: 10px; padding: 7px 10px; color: #8C9BC4; font-weight: 600; }
QPushButton[kind="ghost"]:hover { color: #EEF2FF; background-color: rgba(255, 255, 255, 12); }
QPushButton[kind="ghost"]:disabled { color: #46537A; }
QPushButton[kind="link"] { background-color: transparent; border: none; color: #6FD6FF; padding: 2px 4px; font-weight: 600; font-size: 11px; }
QPushButton[kind="link"]:hover { color: #B5EBFF; }
QPushButton[kind="primary"] { background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #F6DCA4, stop:0.5 #E9C57F, stop:1 #D2A258); color: #171329; border: 1px solid #F8E5BC; border-radius: 14px; padding: 12px 24px; font-size: 13px; font-weight: 700; }
QPushButton[kind="primary"]:hover { background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #FCEBC2, stop:0.5 #F0D090, stop:1 #DCB06A); }
QPushButton[kind="primary"]:pressed { background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #DFC086, stop:0.5 #CFA664, stop:1 #B98D48); }
QPushButton[kind="primary"]:disabled { background-color: rgba(255, 255, 255, 12); color: #55628A; border-color: rgba(255, 255, 255, 14); }
QPushButton[kind="seg"] { background-color: transparent; border: 1px solid rgba(255, 255, 255, 26); border-radius: 9px; padding: 6px 0px; color: #B9C6E4; font-weight: 600; font-size: 11px; min-width: 52px; }
QPushButton[kind="seg"]:hover { border-color: rgba(111, 214, 255, 128); color: #FFFFFF; }
QPushButton[kind="seg"]:checked { background-color: rgba(233, 197, 127, 38); border: 1px solid #E9C57F; color: #F7E1B0; }
QSlider::groove:horizontal { height: 4px; background-color: rgba(255, 255, 255, 24); border-radius: 2px; }
QSlider::sub-page:horizontal { background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6FD6FF, stop:1 #E9C57F); border-radius: 2px; }
QSlider::add-page:horizontal { background-color: rgba(255, 255, 255, 24); border-radius: 2px; }
QSlider::handle:horizontal { width: 14px; height: 14px; margin: -6px 0; border-radius: 8px; background-color: #F7E1B0; border: 2px solid #0B1024; }
QSlider::handle:horizontal:hover { background-color: #FFFFFF; }
QSlider::handle:horizontal:disabled { background-color: #3A4668; }
QSlider::sub-page:horizontal:disabled { background-color: #2A3558; }
QPlainTextEdit#log { background-color: rgba(5, 8, 20, 0.74); border: 1px solid rgba(255, 255, 255, 16); border-radius: 12px; color: #8FA0C6; font-family: "Consolas"; font-size: 11px; padding: 6px 8px; selection-background-color: #2A4A8A; }
QListWidget { background-color: transparent; border: none; outline: none; }
QListWidget::item { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
QScrollBar::handle:vertical { background-color: rgba(255, 255, 255, 34); border-radius: 4px; min-height: 28px; }
QScrollBar::handle:vertical:hover { background-color: rgba(255, 255, 255, 66); }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
"""


class AudiobookApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.cfg = load_config()
        self.voices = list_voices(VOICES_DIR)
        self.engine = TTSEngine(MODEL_DIR)
        self.book = None
        self.book_path = None
        self.chapter_rows = []
        self.loading_book = False
        self.working = False
        self.cancel_event = None
        self.pause_event = None
        self.result_dir = None
        self.play_started_at = 0.0
        self.preview_playing = False
        self._log_has_text = False
        self._preview_timer = None

        self.bridge = WorkerBridge()
        self.bridge.log.connect(self._ui_log)
        self.bridge.progress.connect(self._ui_progress)
        self.bridge.book_loaded.connect(self._ui_book_loaded)
        self.bridge.book_error.connect(self._ui_book_error)
        self.bridge.done.connect(self._ui_done)
        self.bridge.cancelled.connect(self._ui_cancelled)
        self.bridge.error.connect(self._ui_error)

        self._build_ui()
        self._apply_style()
        self._init_voices()
        self._update_music_state()
        self._ui_log("Istratius Audiobooks — готово к работе")

    # ------------------------------------------------------------- UI build --

    def _apply_style(self):
        qss = QSS.replace("%ROOT%", ROOT.replace("\\", "/"))
        self.setStyleSheet(qss)

    def _build_ui(self):
        self.setWindowTitle(APP_TITLE)
        self.setWindowIcon(QIcon(os.path.join(ROOT, "icon.ico")))
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.resize(1200, 900)
        self.setMinimumSize(1080, 840)

        root = CosmosBackground()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.title_bar = TitleBar(root)
        self.title_bar.btn_min.clicked.connect(self.showMinimized)
        self.title_bar.btn_close.clicked.connect(self.close)
        outer.addWidget(self.title_bar)

        content = QWidget()
        content.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        outer.addWidget(content, 1)
        cl = QHBoxLayout(content)
        cl.setContentsMargins(20, 8, 20, 14)
        cl.setSpacing(16)

        # ---------------- Левая колонка: библиотека ----------------
        side = QWidget()
        side.setFixedWidth(356)
        side.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(8)

        lbl_lib = QLabel("Б И Б Л И О Т Е К А")
        lbl_lib.setProperty("role", "section")
        sl.addWidget(lbl_lib)
        self.book_card = BookCard(click_callback=self._choose_book)
        sl.addWidget(self.book_card)

        ch_head = QHBoxLayout()
        ch_head.setContentsMargins(2, 8, 2, 0)
        lbl_ch = QLabel("Г Л А В Ы")
        lbl_ch.setProperty("role", "section")
        ch_head.addWidget(lbl_ch)
        ch_head.addStretch(1)
        self.btn_all = QPushButton("Все")
        self.btn_all.setProperty("kind", "link")
        self.btn_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_all.clicked.connect(lambda: self._select_all(True))
        self.btn_none = QPushButton("Снять")
        self.btn_none.setProperty("kind", "link")
        self.btn_none.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_none.clicked.connect(lambda: self._select_all(False))
        ch_head.addWidget(self.btn_all)
        ch_head.addWidget(self.btn_none)
        sl.addLayout(ch_head)

        self.ch_stack = QStackedWidget()
        self.ch_stack.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.ch_empty = QLabel("Здесь появятся главы книги.\nМожно включать и выключать\nлюбые из них.")
        self.ch_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.ch_empty.setFont(font(11.5))
        self.ch_empty.setStyleSheet("color: #5F6F99; background: transparent;")
        self.ch_list = QListWidget()
        self.ch_list.setSpacing(3)
        self.ch_list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.ch_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.ch_stack.addWidget(self.ch_empty)
        self.ch_stack.addWidget(self.ch_list)
        sl.addWidget(self.ch_stack, 1)

        self.book_info_label = QLabel("")
        self.book_info_label.setProperty("role", "dim")
        self.book_info_label.setWordWrap(True)
        sl.addWidget(self.book_info_label)
        cl.addWidget(side)

        # ---------------- Правая колонка ----------------
        main = QWidget()
        main.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        ml = QVBoxLayout(main)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(12)

        self.hero = HeroCard()
        ml.addWidget(self.hero)

        # --- Голос + формат ---
        row1 = QHBoxLayout()
        row1.setSpacing(12)

        vcard = QFrame()
        vcard.setObjectName("card")
        vl = QVBoxLayout(vcard)
        vl.setContentsMargins(18, 14, 18, 14)
        vl.setSpacing(8)
        lv = QLabel("Г О Л О С")
        lv.setProperty("role", "section")
        vl.addWidget(lv)
        vrow = QHBoxLayout()
        vrow.setSpacing(8)
        self.voice_combo = QComboBox()
        self.voice_combo.setMinimumWidth(210)
        self.voice_combo.currentIndexChanged.connect(self._on_voice_changed)
        vrow.addWidget(self.voice_combo, 1)
        self.btn_preview = make_button("Послушать", "secondary", "listen", C_CYAN)
        self.btn_preview.clicked.connect(self._preview_voice)
        vrow.addWidget(self.btn_preview)
        vl.addLayout(vrow)
        trow = QHBoxLayout()
        trow.setSpacing(10)
        lt = QLabel("Темп речи")
        lt.setProperty("role", "muted")
        trow.addWidget(lt)
        self.tempo_slider = QSlider(Qt.Orientation.Horizontal)
        self.tempo_slider.setRange(80, 140)
        self.tempo_slider.setSingleStep(1)
        self.tempo_slider.valueChanged.connect(self._on_tempo_changed)
        trow.addWidget(self.tempo_slider, 1)
        self.tempo_value = QLabel("1.00×")
        self.tempo_value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tempo_value.setFixedWidth(58)
        self.tempo_value.setStyleSheet(
            "background-color: rgba(233, 197, 127, 20); border: 1px solid rgba(233, 197, 127, 70);"
            "border-radius: 8px; padding: 3px 0px; color: #F7E1B0; font-weight: 700; font-size: 12px;")
        trow.addWidget(self.tempo_value)
        vl.addLayout(trow)
        row1.addWidget(vcard, 3)

        fcard = QFrame()
        fcard.setObjectName("card")
        fl = QVBoxLayout(fcard)
        fl.setContentsMargins(18, 14, 18, 14)
        fl.setSpacing(8)
        lf = QLabel("Ф О Р М А Т")
        lf.setProperty("role", "section")
        fl.addWidget(lf)
        brow = QHBoxLayout()
        brow.setSpacing(6)
        self.bitrate_group = QButtonGroup(self)
        self.bitrate_group.setExclusive(True)
        self.bitrate_buttons = {}
        for val in (128, 160, 192, 256):
            b = QPushButton(str(val))
            b.setProperty("kind", "seg")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            self.bitrate_group.addButton(b, val)
            self.bitrate_buttons[val] = b
            brow.addWidget(b)
        fl.addLayout(brow)
        self.lbl_kbps = QLabel("Битрейт MP3, kbps")
        self.lbl_kbps.setProperty("role", "dim")
        fl.addWidget(self.lbl_kbps)
        crow = QHBoxLayout()
        lw = QLabel("Общий MP3 + метки глав")
        lw.setProperty("role", "muted")
        crow.addWidget(lw)
        crow.addStretch(1)
        self.sw_combined = Switch()
        crow.addWidget(self.sw_combined)
        fl.addLayout(crow)
        fl.addStretch(1)
        row1.addWidget(fcard, 2)
        ml.addLayout(row1)

        # --- Музыка ---
        mcard = QFrame()
        mcard.setObjectName("card")
        mcl = QVBoxLayout(mcard)
        mcl.setContentsMargins(18, 14, 18, 14)
        mcl.setSpacing(8)
        lm = QLabel("Ф О Н О В А Я   М У З Ы К А")
        lm.setProperty("role", "section")
        mcl.addWidget(lm)
        tiles = QHBoxLayout()
        tiles.setSpacing(10)
        self.music_group = QButtonGroup(self)
        self.music_group.setExclusive(True)
        self.music_tiles = {}
        for key, title, sub, ic in (
            ("none", "Тишина", "только голос", "silence"),
            ("generate", "Космос", "новый эмбиент под книгу", "cosmos"),
            ("file", "Свой трек", "mp3 · wav · flac · ogg", "note"),
        ):
            t = MusicTile(key, title, sub, ic)
            self.music_group.addButton(t)
            self.music_tiles[key] = t
            t.toggled.connect(self._on_music_mode)
            tiles.addWidget(t)
        mcl.addLayout(tiles)

        self.file_row = QWidget()
        self.file_row.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        fr = QHBoxLayout(self.file_row)
        fr.setContentsMargins(0, 0, 0, 0)
        fr.setSpacing(8)
        self.music_file_edit = QLineEdit()
        self.music_file_edit.setPlaceholderText("Путь к файлу музыки…")
        fr.addWidget(self.music_file_edit, 1)
        btn_pick_music = make_button("Выбрать", "secondary", "folder", C_CYAN)
        btn_pick_music.clicked.connect(self._choose_music_file)
        fr.addWidget(btn_pick_music)
        mcl.addWidget(self.file_row)

        mrow = QHBoxLayout()
        mrow.setSpacing(10)
        lvol = QLabel("Громкость фона")
        lvol.setProperty("role", "muted")
        mrow.addWidget(lvol)
        self.vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setFixedWidth(170)
        self.vol_slider.valueChanged.connect(self._on_vol_changed)
        mrow.addWidget(self.vol_slider)
        self.vol_value = QLabel("35%")
        self.vol_value.setProperty("role", "value")
        self.vol_value.setFixedWidth(42)
        mrow.addWidget(self.vol_value)
        mrow.addSpacing(12)
        lcyclic = QLabel("Зацикливать")
        lcyclic.setProperty("role", "muted")
        mrow.addWidget(lcyclic)
        self.sw_loop = Switch()
        mrow.addWidget(self.sw_loop)
        mrow.addSpacing(12)
        lduck = QLabel("Приглушать под голос")
        lduck.setProperty("role", "muted")
        mrow.addWidget(lduck)
        self.sw_duck = Switch()
        mrow.addWidget(self.sw_duck)
        mrow.addStretch(1)
        mcl.addLayout(mrow)
        ml.addWidget(mcard)

        # --- Куда сохранить ---
        ocard = QFrame()
        ocard.setObjectName("card")
        ol = QVBoxLayout(ocard)
        ol.setContentsMargins(18, 12, 18, 12)
        ol.setSpacing(6)
        lo = QLabel("К У Д А   С О Х Р А Н И Т Ь")
        lo.setProperty("role", "section")
        ol.addWidget(lo)
        orow = QHBoxLayout()
        orow.setSpacing(8)
        self.out_edit = QLineEdit(self.cfg.get("output_dir", DEFAULT_OUT))
        orow.addWidget(self.out_edit, 1)
        btn_out = make_button("Обзор", "secondary", "folder", C_CYAN)
        btn_out.clicked.connect(self._choose_output)
        orow.addWidget(btn_out)
        ol.addLayout(orow)
        ml.addWidget(ocard)

        # --- Действия ---
        arow = QHBoxLayout()
        arow.setSpacing(10)
        self.btn_run = make_button("Озвучить книгу", "primary", "play", "#171329")
        self.btn_run.setFont(brand_font(13, True))
        self.btn_run.setFixedHeight(50)
        self.btn_run.setMinimumWidth(220)
        self.btn_run.setIconSize(QSize(17, 17))
        self.btn_run.clicked.connect(self._start)
        shadow = QGraphicsDropShadowEffect(self.btn_run)
        shadow.setBlurRadius(34)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(233, 197, 127, 90))
        self.btn_run.setGraphicsEffect(shadow)
        arow.addWidget(self.btn_run)
        self.btn_pause = make_button("Пауза", "secondary", "pause", C_GOLD_HI)
        self.btn_pause.setFixedHeight(44)
        self.btn_pause.setEnabled(False)
        self.btn_pause.clicked.connect(self._toggle_pause)
        arow.addWidget(self.btn_pause)
        self.btn_stop = make_button("Стоп", "secondary", "stop", C_GOLD_HI)
        self.btn_stop.setFixedHeight(44)
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._stop)
        arow.addWidget(self.btn_stop)
        arow.addStretch(1)
        self.btn_open = make_button("Открыть папку", "ghost", "folder", C_MUTED)
        self.btn_open.setEnabled(False)
        self.btn_open.clicked.connect(self._open_result)
        arow.addWidget(self.btn_open)
        ml.addLayout(arow)

        # --- Прогресс и статус ---
        prow = QHBoxLayout()
        prow.setSpacing(12)
        self.progress = ProgressBar()
        prow.addWidget(self.progress, 1)
        self.percent_label = QLabel("0%")
        self.percent_label.setFont(brand_font(12, True))
        self.percent_label.setStyleSheet(f"color: {C_GOLD}; background: transparent;")
        self.percent_label.setFixedWidth(48)
        self.percent_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        prow.addWidget(self.percent_label)
        ml.addLayout(prow)
        self.status_label = QLabel("Перетащите книгу, чтобы начать")
        self.status_label.setProperty("role", "muted")
        ml.addWidget(self.status_label)

        self.log_text = QPlainTextEdit()
        self.log_text.setObjectName("log")
        self.log_text.setReadOnly(True)
        self.log_text.setFixedHeight(86)
        self.log_text.setFrameShape(QFrame.Shape.NoFrame)
        ml.addWidget(self.log_text)

        cl.addWidget(main, 1)

        self._grip = TinyGrip(root)
        self._grip.raise_()
        self.setAcceptDrops(True)
        root.setAcceptDrops(True)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_grip"):
            self._grip.move(self.width() - 20, self.height() - 20)
            self._grip.raise_()

    # ------------------------------------------------------- голоса/настройки --

    def _init_voices(self):
        self.voice_combo.blockSignals(True)
        self.voice_combo.clear()
        for v in self.voices:
            self.voice_combo.addItem(v["title"])
        cur_id = self.cfg.get("voice", "")
        if not cur_id or not any(v["id"] == cur_id for v in self.voices):
            cur_id = "voice_2" if any(v["id"] == "voice_2" for v in self.voices) else (
                self.voices[0]["id"] if self.voices else "")
            self.cfg["voice"] = cur_id
        idx = 0
        for i, v in enumerate(self.voices):
            if v["id"] == cur_id:
                idx = i
                break
        if self.voices:
            self.voice_combo.setCurrentIndex(idx)
        self.voice_combo.blockSignals(False)
        t = self.cfg.get("tempo", 1.0)
        v = self._current_voice()
        if v and v.get("tempo") and abs(float(t) - 1.0) < 1e-6:
            t = float(v["tempo"])
        self.tempo_slider.blockSignals(True)
        self.tempo_slider.setValue(int(round(float(t) * 100)))
        self.tempo_slider.blockSignals(False)
        self._on_tempo_changed(self.tempo_slider.value())
        try:
            br = int(str(self.cfg.get("bitrate", "192 kbps")).split()[0])
        except Exception:
            br = 192
        if br not in self.bitrate_buttons:
            br = 192
        self.bitrate_buttons[br].setChecked(True)
        self.sw_combined.set_silent(bool(self.cfg.get("combined", True)))
        self.sw_duck.set_silent(bool(self.cfg.get("music_duck", True)))
        self.sw_loop.set_silent(bool(self.cfg.get("music_loop", True)))
        self.vol_slider.blockSignals(True)
        self.vol_slider.setValue(int(self.cfg.get("music_volume", 35)))
        self.vol_slider.blockSignals(False)
        self._on_vol_changed(self.vol_slider.value())
        self.music_file_edit.setText(self.cfg.get("music_file", ""))
        mode = self.cfg.get("music_mode", "none")
        if mode not in self.music_tiles:
            mode = "none"
        self.music_tiles[mode].setChecked(True)

    def _current_voice(self):
        if not self.voices:
            return None
        idx = self.voice_combo.currentIndex()
        if idx < 0 or idx >= len(self.voices):
            idx = 0
        return self.voices[idx]

    def _on_voice_changed(self, idx):
        v = self._current_voice()
        if not v:
            return
        self.cfg["voice"] = v["id"]
        try:
            t = float(v.get("tempo") or 1.0)
        except Exception:
            t = 1.0
        self.tempo_slider.blockSignals(True)
        self.tempo_slider.setValue(int(round(t * 100)))
        self.tempo_slider.blockSignals(False)
        self._on_tempo_changed(self.tempo_slider.value())
        save_config(self._collect_cfg())

    def _on_tempo_changed(self, value):
        self.tempo_value.setText(f"{value / 100.0:.2f}×")

    def _on_vol_changed(self, value):
        self.vol_value.setText(f"{int(value)}%")

    def _on_music_mode(self):
        self._update_music_state()

    def _update_music_state(self):
        mode = self._music_mode()
        self.file_row.setVisible(mode == "file")
        self.vol_slider.setEnabled(mode != "none")
        self.sw_duck.setEnabled(mode != "none")
        self.sw_loop.setEnabled(mode == "file")

    def _music_mode(self):
        for k, t in self.music_tiles.items():
            if t.isChecked():
                return k
        return "none"

    def _collect_cfg(self):
        br = self.bitrate_group.checkedId()
        if br not in self.bitrate_buttons:
            br = 192
        voice = self._current_voice()
        return {
            "voice": voice["id"] if voice else self.cfg.get("voice", ""),
            "output_dir": self.out_edit.text().strip() or DEFAULT_OUT,
            "bitrate": f"{br} kbps",
            "music_mode": self._music_mode(),
            "music_file": self.music_file_edit.text().strip(),
            "music_volume": int(self.vol_slider.value()),
            "music_loop": bool(self.sw_loop.isChecked()),
            "music_duck": bool(self.sw_duck.isChecked()),
            "combined": bool(self.sw_combined.isChecked()),
            "tempo": round(self.tempo_slider.value() / 100.0, 2),
        }

    def _save_settings(self):
        self.cfg.update(self._collect_cfg())
        save_config(self.cfg)

    # ------------------------------------------------------------ диалоги ----

    def _info(self, title, text, kind="info"):
        MessageDialog(self, title, text, kind=kind).show_centered(self)

    def _ask(self, title, text):
        d = MessageDialog(self, title, text, kind="info", ask=True)
        d.show_centered(self)
        return d.ok

    def _choose_book(self):
        if self.working or self.loading_book:
            return
        patterns = " ".join("*" + e for e in SUPPORTED_EXTS)
        path, _ = QFileDialog.getOpenFileName(
            self, "Выберите книгу", "",
            f"Книги ({patterns});;Все файлы (*.*)")
        if path:
            self._load_book(path)

    def _choose_music_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Выберите музыку для фона", "",
            "Аудио (*.mp3 *.wav *.ogg *.flac *.m4a *.aac *.wma);;Все файлы (*.*)")
        if path:
            self.music_file_edit.setText(path)
            self.music_tiles["file"].setChecked(True)
            self._update_music_state()

    def _choose_output(self):
        d = QFileDialog.getExistingDirectory(self, "Куда сохранять аудиокниги",
                                             self.out_edit.text().strip() or ROOT)
        if d:
            self.out_edit.setText(d)

    # ---------------------------------------------------------- drag & drop --

    def _urls_have_book(self, mime):
        if not mime.hasUrls():
            return False
        for url in mime.urls():
            if url.isLocalFile() and url.toLocalFile().lower().endswith(SUPPORTED_EXTS):
                return True
        return False

    def dragEnterEvent(self, event):
        if self._urls_have_book(event.mimeData()) and not (self.working or self.loading_book):
            event.acceptProposedAction()
            self.book_card._hover = True
            self.book_card.update()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self.book_card._hover = False
        self.book_card.update()

    def dropEvent(self, event):
        self.book_card._hover = False
        self.book_card.update()
        if self.working or self.loading_book:
            return
        for url in event.mimeData().urls():
            if url.isLocalFile() and url.toLocalFile().lower().endswith(SUPPORTED_EXTS):
                self._load_book(url.toLocalFile())
                event.acceptProposedAction()
                return

    # ------------------------------------------------------------- книга -----

    def _load_book(self, path):
        path = os.path.abspath(path)
        if not os.path.isfile(path):
            return
        self.loading_book = True
        self.book_card.set_loading(os.path.basename(path))
        self.status_label.setText("Читаю книгу…")

        def job():
            try:
                book = extract_book(path, os.path.join(CACHE_DIR, "extracts"))
                self.bridge.book_loaded.emit(book, path)
            except Exception as e:
                self.bridge.book_error.emit(str(e))

        threading.Thread(target=job, daemon=True).start()

    def _ui_book_error(self, msg):
        self.loading_book = False
        self.book_card.set_empty()
        self.status_label.setText("Не удалось открыть книгу")
        self._info("Не удалось открыть книгу", msg, kind="error")

    def _ui_book_loaded(self, book, path):
        self.loading_book = False
        self.book = book
        self.book_path = path
        self.chapter_rows = []
        for ch in book.chapters:
            self.chapter_rows.append({
                "selected": True,
                "title": ch.title or "Без названия",
                "chars": len(ch.text or ""),
            })
        self._fill_chapters()
        total_chars = sum(r["chars"] for r in self.chapter_rows)
        auth = f" · {book.author}" if book.author else ""
        nch = len(book.chapters)
        meta = f"{book.author + ' · ' if book.author else ''}{nch} {plural_ru(nch, 'глава', 'главы', 'глав')} · {fmt_est(total_chars)}"
        self.book_card.set_book(book.title, meta, book.cover_path)
        self.book_info_label.setText(f"«{book.title}»{auth} · {total_chars} знаков · {fmt_est(total_chars)}")
        self.status_label.setText("Книга готова — проверьте главы, голос и музыку, затем «Озвучить книгу»")
        self._ui_log(f"Загружена книга: {book.title} ({len(book.chapters)} {plural_ru(len(book.chapters), 'глава', 'главы', 'глав')}, {book.fmt})")

    def _fill_chapters(self):
        self.ch_list.clear()
        if not self.chapter_rows:
            self.ch_stack.setCurrentIndex(0)
            return
        self.ch_stack.setCurrentIndex(1)
        for i, r in enumerate(self.chapter_rows):
            item = QListWidgetItem()
            item.setSizeHint(QSize(0, 40))
            row = ChapterRow(i, r["title"], fmt_est(r["chars"]), r["selected"], self._on_chapter_toggle)
            self.ch_list.addItem(item)
            self.ch_list.setItemWidget(item, row)

    def _on_chapter_toggle(self, idx, selected):
        if 0 <= idx < len(self.chapter_rows):
            self.chapter_rows[idx]["selected"] = bool(selected)

    def _select_all(self, value):
        if self.working or not self.chapter_rows:
            return
        for r in self.chapter_rows:
            r["selected"] = bool(value)
        self._fill_chapters()

    # ----------------------------------------------------------- голос -------

    def _preview_voice(self):
        v = self._current_voice()
        if not v:
            return
        path = v.get("demo") or v.get("ref_wav")
        if not path or not os.path.isfile(path):
            self._ui_log("Нет демо-файла для этого голоса")
            return
        if winsound is not None:
            try:
                if self.preview_playing:
                    winsound.PlaySound(None, winsound.SND_PURGE)
                    self._reset_preview()
                    return
                winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
                self.preview_playing = True
                self.btn_preview.setText("Остановить")
                self.btn_preview.setIcon(QIcon(icon_pixmap("stop", 16, C_GOLD_HI)))
                self._preview_timer = QTimer(self)
                self._preview_timer.setSingleShot(True)
                self._preview_timer.timeout.connect(self._reset_preview)
                self._preview_timer.start(16000)
            except Exception as e:
                self._ui_log(f"Не удалось проиграть: {e}")
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _reset_preview(self):
        self.preview_playing = False
        self.btn_preview.setText("Послушать")
        self.btn_preview.setIcon(QIcon(icon_pixmap("listen", 16, C_CYAN)))

    # ------------------------------------------------------------- запуск ----

    def _collect_music_cfg(self):
        mode = self._music_mode()
        if mode == "none":
            return {"mode": "none"}
        cfg = {
            "mode": mode,
            "volume": float(self.vol_slider.value()),
            "duck": bool(self.sw_duck.isChecked()),
            "loop": bool(self.sw_loop.isChecked()),
        }
        if mode == "file":
            path = self.music_file_edit.text().strip()
            if not path or not os.path.isfile(path):
                raise ValueError("Укажите существующий файл музыки (или выберите «Тишина»)")
            cfg["file"] = path
        elif mode == "generate":
            cfg["seed"] = "auto"
        return cfg

    def _start(self):
        if self.working or self.loading_book:
            return
        if not self.book or not self.chapter_rows:
            self._info("Книга не выбрана", "Сначала перетащите книгу в окно или нажмите на карточку слева.")
            return
        voice = self._current_voice()
        if not voice:
            self._info("Нет голосов", "В папке voices/ нет голосов.", kind="error")
            return
        selected = [i for i, r in enumerate(self.chapter_rows) if r["selected"]]
        if not selected:
            self._info("Главы не выбраны", "Отметьте хотя бы одну главу в списке слева.")
            return
        out_dir = self.out_edit.text().strip() or DEFAULT_OUT
        try:
            os.makedirs(out_dir, exist_ok=True)
        except Exception as e:
            self._info("Ошибка папки", f"Не удалось создать папку вывода:\n{e}", kind="error")
            return
        try:
            music_cfg = self._collect_music_cfg()
        except Exception as e:
            self._info("Музыка", str(e))
            return

        br = self.bitrate_group.checkedId()
        if br not in self.bitrate_buttons:
            br = 192
        bitrate = f"{br}k"
        make_combined = bool(self.sw_combined.isChecked())
        tempo = round(self.tempo_slider.value() / 100.0, 2)
        self._save_settings()

        work_dir = os.path.join(CACHE_DIR, pipeline.book_cache_key(self.book_path, voice["id"]))
        self.cancel_event = threading.Event()
        self.pause_event = threading.Event()
        self.working = True
        self.play_started_at = time.time()
        self.btn_run.setEnabled(False)
        self.btn_pause.setEnabled(True)
        self.btn_stop.setEnabled(True)
        self.btn_open.setEnabled(False)
        self.progress.animate_to(0)
        self.percent_label.setText("0%")
        self._ui_log("")
        self._ui_log(f"Старт: «{self.book.title}» · голос: {voice['title']} · глав: {len(selected)}")

        bridge = self.bridge

        def worker():
            try:
                info = pipeline.build_audiobook(
                    book_path=self.book_path,
                    output_dir=out_dir,
                    work_dir=work_dir,
                    voice=voice,
                    engine=self.engine,
                    music_cfg=music_cfg,
                    bitrate=bitrate,
                    make_combined=make_combined,
                    selected_chapters=selected,
                    log=lambda s: bridge.log.emit(s),
                    progress=lambda stage, **kw: bridge.progress.emit({"stage": stage, **kw}),
                    cancel_event=self.cancel_event,
                    pause_event=self.pause_event,
                    tempo=tempo,
                )
                bridge.done.emit(info)
            except pipeline.Cancelled:
                bridge.cancelled.emit()
            except Exception as e:
                bridge.error.emit(f"{e}\n\n{traceback.format_exc(limit=4)}")

        threading.Thread(target=worker, daemon=True).start()

    def _toggle_pause(self):
        if not self.working or self.pause_event is None:
            return
        if self.pause_event.is_set():
            self.pause_event.clear()
            self.btn_pause.setText("Пауза")
            self.btn_pause.setIcon(QIcon(icon_pixmap("pause", 16, C_GOLD_HI)))
            self.status_label.setText("Продолжаю…")
        else:
            self.pause_event.set()
            self.btn_pause.setText("Продолжить")
            self.btn_pause.setIcon(QIcon(icon_pixmap("play", 16, C_GOLD_HI)))
            self.status_label.setText("Пауза — текущая фраза дочитается")

    def _stop(self):
        if not self.working or self.cancel_event is None:
            return
        self.cancel_event.set()
        if self.pause_event is not None:
            self.pause_event.clear()
        self.btn_stop.setEnabled(False)
        self.btn_pause.setEnabled(False)
        self.status_label.setText("Останавливаю…")

    def _open_result(self):
        if self.result_dir and os.path.isdir(self.result_dir):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.result_dir))

    # ----------------------------------------------------------- события -----

    def _finish_work(self):
        self.working = False
        self.btn_run.setEnabled(True)
        self.btn_pause.setEnabled(False)
        self.btn_pause.setText("Пауза")
        self.btn_pause.setIcon(QIcon(icon_pixmap("pause", 16, C_GOLD_HI)))
        self.btn_stop.setEnabled(False)

    def _ui_log(self, text):
        if not text:
            return
        line = time.strftime("%H:%M:%S  ") + text
        if self._log_has_text:
            self.log_text.appendPlainText(line)
        else:
            self.log_text.setPlainText(line)
            self._log_has_text = True
        sb = self.log_text.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _ui_progress(self, d):
        stage = d.get("stage")
        pct = float(d.get("percent", 0.0) or 0.0)
        if stage == "extract":
            self.status_label.setText("Читаю книгу…")
        elif stage == "load_model":
            self.status_label.setText("Загружаю модель Qwen3-TTS…")
        elif stage in ("synth", "synth_cached"):
            title = d.get("chapter_title", "")
            st = (f"Озвучка · глава {d.get('chapter_pos', 0) + 1}/{d.get('chapters_total', '?')}: "
                  f"«{short_name(title, 42)}» · фраза {d.get('chunk', 0)}/{d.get('chunks_total', '?')}")
            if d.get("cached"):
                st += " · из кэша"
            self.status_label.setText(st)
        elif stage == "music":
            self.status_label.setText("Готовлю музыку…")
        elif stage == "mix":
            self.status_label.setText(
                f"Сборка · глава {d.get('chapter_pos', 0) + 1}/{d.get('chapters_total', '?')}: "
                f"«{short_name(d.get('chapter_title', ''), 42)}»")
        elif stage == "combine":
            self.status_label.setText("Склеиваю полную книгу…")
        if stage not in (None, "done"):
            self.progress.animate_to(max(0.0, min(100.0, pct)))
            self.percent_label.setText(f"{int(round(pct))}%")

    def _ui_done(self, info):
        self._finish_work()
        self.progress.animate_to(100)
        self.percent_label.setText("100%")
        self.result_dir = info.get("output_dir")
        self.btn_open.setEnabled(True)
        elapsed = time.time() - self.play_started_at
        n = len(info.get("chapters", []))
        self.status_label.setText(
            f"Готово: {n} {plural_ru(n, 'глава', 'главы', 'глав')} · {self.result_dir} · {elapsed / 60:.1f} мин")
        self._ui_log(f"ГОТОВО: {self.result_dir}")
        try:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.result_dir))
        except Exception:
            pass

    def _ui_cancelled(self):
        self._finish_work()
        self.status_label.setText("Остановлено — запустите снова, чтобы продолжить с этого места")
        self._ui_log("Остановлено пользователем (прогресс сохранён)")

    def _ui_error(self, payload):
        self._finish_work()
        self.status_label.setText("Ошибка")
        parts = payload.split("\n\n", 1)
        msg = parts[0]
        self._ui_log("ОШИБКА: " + msg)
        if len(parts) > 1:
            for line in parts[1].strip().splitlines()[-6:]:
                self._ui_log("    " + line)
        self._info("Ошибка", msg, kind="error")

    # ------------------------------------------------------------ закрытие ---

    def closeEvent(self, event):
        if self.working:
            if not self._ask("Идёт озвучка", "Остановить озвучку и выйти?"):
                event.ignore()
                return
            if self.cancel_event:
                self.cancel_event.set()
            if self.pause_event:
                self.pause_event.clear()
        try:
            if self.preview_playing and winsound is not None:
                winsound.PlaySound(None, winsound.SND_PURGE)
        except Exception:
            pass
        try:
            self._save_settings()
        except Exception:
            pass
        event.accept()
        QApplication.quit()


def main():
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("Istratius Audiobooks")
    load_fonts()
    win = AudiobookApp()
    scr = app.primaryScreen()
    if scr is not None:
        g = scr.availableGeometry()
        win.move(g.center().x() - win.width() // 2,
                 max(g.top(), g.center().y() - win.height() // 2 - 10))
    win.show()
    if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]):
        QTimer.singleShot(250, lambda: win._load_book(sys.argv[1]))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
