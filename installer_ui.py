# -*- coding: utf-8 -*-
"""Установщик Istratius Audiobooks (PySide6).

Один exe: интерфейс установщика + встроенный 7z-архив с программой
(архив дописан в конец exe, последние 32 байта — смещение и размер).
"""
import base64
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import winreg

from PySide6.QtCore import Qt, QRectF, QPointF, QSize, Signal, QObject, QTimer
from PySide6.QtGui import (
    QPainter, QColor, QPen, QBrush, QLinearGradient, QRadialGradient, QFont,
    QFontDatabase, QFontMetrics, QPixmap, QPainterPath, QIcon, QDesktopServices,
)
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (
    QApplication, QWidget, QLabel, QLineEdit, QPushButton, QAbstractButton,
    QVBoxLayout, QHBoxLayout, QFileDialog, QFrame, QGraphicsDropShadowEffect,
)

APP_NAME = "Istratius Audiobooks"
APP_VER = "1.0.0"
APP_TITLE = APP_NAME + " — установка"
MAGIC = b"ISTRATIUS_SETUP1"
FOOTER_FMT = "<16sQQ"
FOOTER_SIZE = struct.calcsize(FOOTER_FMT)
C_TEXT = "#EEF2FF"
C_MUTED = "#8C9BC4"
C_DIM = "#5F6F99"
C_GOLD = "#E9C57F"
C_GOLD_HI = "#F7E1B0"
C_CYAN = "#6FD6FF"
LAUNCHER_NAME = "Аудиокниги.exe"


def is_frozen():
    return getattr(sys, "frozen", False)


def resource_path(rel):
    if is_frozen():
        return os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(sys.executable)), rel)
    here = os.path.dirname(os.path.abspath(__file__))
    for base in (here, os.path.join(here, "build_portable"), os.path.join(here, "..")):
        p = os.path.join(base, rel)
        if os.path.exists(p):
            return p
    return os.path.join(here, rel)


def self_exe_path():
    return os.path.abspath(sys.executable if is_frozen() else sys.argv[0])


def find_payload_bin(exe_path):
    """Ищет файл данных установщика рядом с exe (вариант «exe + .bin»)."""
    d = os.path.dirname(os.path.abspath(exe_path))
    names = [
        "IstratiusAudiobooks-Setup-1.0.0.bin",
        "IstratiusAudiobooks-Setup.bin",
        "payload.7z",
    ]
    try:
        for n in os.listdir(d):
            low = n.lower()
            if low.endswith(".bin") and low.startswith("istratiusaudiobooks-setup") and n not in names:
                names.append(n)
    except OSError:
        pass
    for n in names:
        p = os.path.join(d, n)
        if os.path.isfile(p) and os.path.getsize(p) > 100_000_000:
            return p
    return None


def read_payload_info(exe_path):
    """Возвращает (путь_к_архиву, смещение, размер).

    Поддерживает два варианта: архив, дописанный в конец exe (footer), или
    отдельный файл IstratiusAudiobooks-Setup*.bin рядом с установщиком.
    """
    try:
        with open(exe_path, "rb") as f:
            f.seek(-FOOTER_SIZE, os.SEEK_END)
            magic, off, size = struct.unpack(FOOTER_FMT, f.read(FOOTER_SIZE))
        if magic == MAGIC and off > 0 and size > 0:
            return exe_path, int(off), int(size)
    except Exception:
        pass
    bin_path = find_payload_bin(exe_path)
    if not bin_path:
        raise RuntimeError(
            "Не найден файл данных установщика.\n"
            "Положите рядом с установщиком файл IstratiusAudiobooks-Setup-1.0.0.bin")
    return bin_path, 0, os.path.getsize(bin_path)


# ---------------------------------------------------------------------------
# Установка
# ---------------------------------------------------------------------------

def _write_uninstall_bat(install_dir):
    bat = r'''@echo off
setlocal
set "DIR=%~dp0"
if "%DIR:~-1%"=="\" set "DIR=%DIR:~0,-1%"
del /f /q "%USERPROFILE%\Desktop\Istratius Audiobooks.lnk" >nul 2>&1
del /f /q "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Istratius Audiobooks.lnk" >nul 2>&1
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\IstratiusAudiobooks" /f >nul 2>&1
reg delete "HKCU\Software\IstratiusAudiobooks" /f >nul 2>&1
start "" /b cmd /c "ping 127.0.0.1 -n 3 >nul & rmdir /s /q "%DIR%""
exit /b 0
'''
    path = os.path.join(install_dir, "uninstall.bat")
    with open(path, "w", encoding="ascii", newline="\r\n") as f:
        f.write(bat)
    return path


def _create_shortcuts(install_dir):
    ps = r'''
$ErrorActionPreference = 'Stop'
$ws = New-Object -ComObject WScript.Shell
$dir = $env:ISTRATIUS_DIR
$target = Join-Path $dir 'Аудиокниги.exe'
$icon = (Join-Path $dir 'icon.ico') + ',0'
$desk = [Environment]::GetFolderPath('Desktop')
$l1 = $ws.CreateShortcut((Join-Path $desk 'Istratius Audiobooks.lnk'))
$l1.TargetPath = $target
$l1.WorkingDirectory = $dir
$l1.IconLocation = $icon
$l1.Description = 'Istratius Audiobooks — студия озвучки книг'
$l1.Save()
$prog = [Environment]::GetFolderPath('Programs')
$l2 = $ws.CreateShortcut((Join-Path $prog 'Istratius Audiobooks.lnk'))
$l2.TargetPath = $target
$l2.WorkingDirectory = $dir
$l2.IconLocation = $icon
$l2.Description = 'Istratius Audiobooks — студия озвучки книг'
$l2.Save()
'''
    env = os.environ.copy()
    env["ISTRATIUS_DIR"] = install_dir
    enc = base64.b64encode(ps.encode("utf-16le")).decode("ascii")
    r = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
        env=env, capture_output=True, creationflags=0x08000000,
    )
    if r.returncode != 0:
        raise RuntimeError("Не удалось создать ярлыки: " + r.stderr.decode("utf-8", "replace")[:200])


def _write_registry(install_dir):
    key_path = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\IstratiusAudiobooks"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as k:
        winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
        winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, APP_VER)
        winreg.SetValueEx(k, "Publisher", 0, winreg.REG_SZ, "Istratius")
        winreg.SetValueEx(k, "InstallLocation", 0, winreg.REG_SZ, install_dir)
        winreg.SetValueEx(k, "DisplayIcon", 0, winreg.REG_SZ, os.path.join(install_dir, "icon.ico"))
        winreg.SetValueEx(k, "UninstallString", 0, winreg.REG_SZ,
                          'cmd.exe /c ""{}""'.format(os.path.join(install_dir, "uninstall.bat")))
        winreg.SetValueEx(k, "NoModify", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(k, "NoRepair", 0, winreg.REG_DWORD, 1)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\IstratiusAudiobooks") as k:
        winreg.SetValueEx(k, "InstallDir", 0, winreg.REG_SZ, install_dir)


def do_install(install_dir, payload_exe, shortcuts=True, progress=None, log=None, min_free_extra=11_500_000_000):
    """Копирует встроенный архив и распаковывает его в install_dir."""
    log = log or (lambda s: None)
    progress = progress or (lambda p, s: None)
    install_dir = os.path.abspath(install_dir)
    src_path, off, size = read_payload_info(payload_exe)
    drive = os.path.splitdrive(install_dir)[0] + os.sep
    if not os.path.isdir(drive):
        raise RuntimeError(f"Диск {drive} не найден")
    free = shutil.disk_usage(drive).free
    need = min_free_extra
    if free < need:
        raise RuntimeError(
            f"Недостаточно места на диске {drive}: нужно ~{need / 1e9:.1f} ГБ, "
            f"свободно {free / 1e9:.1f} ГБ")
    os.makedirs(install_dir, exist_ok=True)

    # Если архив лежит отдельным .bin рядом с установщиком — распаковываем
    # прямо из него. Если дописан в exe — сначала копируем во временный файл.
    tmp = None
    if off == 0:
        archive_path = src_path
        progress(0.02, "Подготовка архива…")
    else:
        tmp = os.path.join(install_dir, "_payload.tmp")
        log("Копирую архив…")
        done = 0
        chunk = 8 * 1024 * 1024
        with open(src_path, "rb") as src, open(tmp, "wb") as dst:
            src.seek(off)
            while done < size:
                b = src.read(min(chunk, size - done))
                if not b:
                    raise RuntimeError("Неожиданный конец файла установщика")
                dst.write(b)
                done += len(b)
                progress(0.02 + 0.10 * done / size, f"Подготовка архива… {int(100 * done / size)}%")
        archive_path = tmp

    seven = resource_path("7za.exe")
    if not os.path.isfile(seven):
        raise RuntimeError("В установщике не найден 7za.exe")
    log("Распаковываю файлы программы (2–6 минут)…")
    proc = subprocess.Popen(
        [seven, "x", archive_path, "-o" + install_dir, "-y", "-bsp1"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0,
        creationflags=0x08000000,
    )
    buf = b""
    last_pct = -1
    while True:
        chunk_b = proc.stdout.read(4096)
        if not chunk_b:
            break
        buf += chunk_b
        if len(buf) > 8192:
            buf = buf[-8192:]
        for m in re.finditer(rb"(\d+)%", buf):
            pct = min(100, int(m.group(1)))
            if pct != last_pct:
                last_pct = pct
                progress(0.12 + 0.86 * pct / 100.0, f"Распаковка файлов… {pct}%")
    rc = proc.wait()
    if tmp:
        try:
            os.remove(tmp)
        except OSError:
            pass
    if rc != 0:
        raise RuntimeError(f"Ошибка распаковки архива (код {rc})")
    progress(0.98, "Настраиваю программу…")

    # актуальный README из установщика
    src_readme = resource_path("README.md")
    if os.path.isfile(src_readme):
        try:
            shutil.copy2(src_readme, os.path.join(install_dir, "README.md"))
        except Exception:
            pass

    _write_uninstall_bat(install_dir)
    if shortcuts:
        log("Создаю ярлыки…")
        _create_shortcuts(install_dir)
    _write_registry(install_dir)
    progress(1.0, "Готово")
    return os.path.join(install_dir, LAUNCHER_NAME)


# ---------------------------------------------------------------------------
# Виджеты установщика
# ---------------------------------------------------------------------------

def load_fonts():
    for fn in ("Comfortaa-Regular.ttf", "Comfortaa-Bold.ttf"):
        p = resource_path(os.path.join("assets", "fonts", fn))
        if os.path.isfile(p):
            try:
                QFontDatabase.addApplicationFont(p)
            except Exception:
                pass


def font(px, bold=False, family="Segoe UI"):
    f = QFont(family)
    f.setPixelSize(int(px))
    f.setWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
    return f


def brand_font(px, bold=True):
    return font(px, bold=bold, family="Comfortaa")


class Switch(QAbstractButton):
    def __init__(self, checked=False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(40, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        checked = self.isChecked()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(C_GOLD) if checked else QColor(42, 58, 104))
        p.drawRoundedRect(QRectF(0, 1, 40, 20), 10, 10)
        x = 20 if checked else 2
        p.setBrush(QColor(18, 16, 38) if checked else QColor(160, 176, 212))
        p.drawEllipse(QRectF(x, 3, 16, 16))
        p.end()


class ProgressBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(8)
        self._v = 0.0

    def set_value(self, v):
        self._v = max(0.0, min(1.0, float(v)))
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 18))
        p.drawRoundedRect(QRectF(0, 0, w, h), 4, 4)
        if self._v > 0.005:
            fw = max(8.0, w * self._v)
            g = QLinearGradient(0, 0, fw, 0)
            g.setColorAt(0, QColor(C_CYAN))
            g.setColorAt(1, QColor(C_GOLD))
            p.setBrush(QBrush(g))
            p.drawRoundedRect(QRectF(0, 0, fw, h), 4, 4)
        p.end()


class InstallerWindow(QWidget):
    sig_progress = Signal(float, str)
    sig_log = Signal(str)
    sig_done = Signal(bool, str)
    sig_ready = Signal(str)

    def __init__(self, payload_exe=None):
        super().__init__()
        self.payload_exe = payload_exe or self_exe_path()
        self.installing = False
        self.installed_launcher = None
        self.setWindowTitle(APP_TITLE)
        ico = resource_path("icon.ico")
        if os.path.isfile(ico):
            self.setWindowIcon(QIcon(ico))
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(780, 590)
        self._logo = QPixmap(resource_path("logo.png"))
        self._build()
        self._style()
        self.sig_progress.connect(self._on_progress)
        self.sig_log.connect(self._on_log)
        self.sig_done.connect(self._on_done)

    def _style(self):
        self.setStyleSheet(r"""
* { outline: none; }
QWidget { color: #EEF2FF; font-family: "Segoe UI"; font-size: 13px; }
QLabel { background: transparent; color: #EEF2FF; }
QLabel[role="muted"] { color: #8C9BC4; font-size: 12px; }
QLabel[role="dim"] { color: #5F6F99; font-size: 11px; }
QLabel[role="value"] { color: #E9C57F; font-size: 12px; font-weight: 700; }
QFrame#card { background-color: rgba(11, 18, 42, 0.74); border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 16px; }
QFrame#card QLabel { background: transparent; }
QLineEdit { background-color: rgba(5, 9, 22, 0.72); border: 1px solid rgba(255, 255, 255, 0.10); border-radius: 10px; padding: 8px 12px; color: #EEF2FF; font-size: 12px; }
QLineEdit:focus { border-color: #6FD6FF; }
QPushButton { font-size: 12px; }
QPushButton[kind="secondary"] { background-color: rgba(255, 255, 255, 9); border: 1px solid rgba(255, 255, 255, 26); border-radius: 10px; padding: 8px 14px; color: #DCE6FA; font-weight: 600; }
QPushButton[kind="secondary"]:hover { background-color: rgba(111, 214, 255, 22); border-color: rgba(111, 214, 255, 120); color: #FFFFFF; }
QPushButton[kind="secondary"]:disabled { color: #4E5C80; border-color: rgba(255, 255, 255, 12); }
QPushButton[kind="primary"] { background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #F6DCA4, stop:0.5 #E9C57F, stop:1 #D2A258); color: #171329; border: 1px solid #F8E5BC; border-radius: 14px; padding: 12px 26px; font-size: 13px; font-weight: 700; }
QPushButton[kind="primary"]:hover { background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #FCEBC2, stop:0.5 #F0D090, stop:1 #DCB06A); }
QPushButton[kind="primary"]:disabled { background-color: rgba(255, 255, 255, 12); color: #55628A; border-color: rgba(255, 255, 255, 14); }
QPushButton[kind="win"] { background: transparent; border: none; border-radius: 7px; padding: 0px; }
QPushButton[kind="win"]:hover { background-color: rgba(232, 90, 100, 210); }
""")

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(30, 24, 30, 22)
        lay.setSpacing(14)

        # шапка
        head = QHBoxLayout()
        head.setSpacing(12)
        logo = QLabel()
        if not self._logo.isNull():
            logo.setPixmap(self._logo.scaled(64, 64, Qt.AspectRatioMode.KeepAspectRatio,
                                             Qt.TransformationMode.SmoothTransformation))
        head.addWidget(logo)
        htxt = QVBoxLayout()
        htxt.setSpacing(0)
        t = QLabel("Istratius")
        t.setFont(brand_font(24, True))
        t.setStyleSheet(f"color: {C_GOLD_HI};")
        htxt.addWidget(t)
        s = QLabel("AUDIOBOOKS STUDIO  ·  УСТАНОВКА ПРОГРАММЫ")
        s.setFont(font(10, True))
        s.setStyleSheet(f"color: {C_CYAN};")
        htxt.addWidget(s)
        head.addLayout(htxt)
        head.addStretch(1)
        self.btn_min = QPushButton("—")
        self.btn_min.setProperty("kind", "win")
        self.btn_min.setFixedSize(34, 28)
        self.btn_min.setFont(font(13, True))
        self.btn_min.clicked.connect(self.showMinimized)
        self.btn_close = QPushButton("✕")
        self.btn_close.setProperty("kind", "win")
        self.btn_close.setFixedSize(34, 28)
        self.btn_close.setFont(font(12, True))
        self.btn_close.clicked.connect(self.close)
        head.addWidget(self.btn_min)
        head.addWidget(self.btn_close)
        lay.addLayout(head)

        # карточка описания
        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(22, 16, 22, 16)
        cl.setSpacing(7)
        desc = QLabel("Студия озвучки книг: живой голос Qwen3-TTS, космический эмбиент "
                      "и готовые MP3 по главам.")
        desc.setFont(brand_font(15, True))
        desc.setStyleSheet(f"color: {C_TEXT};")
        desc.setWordWrap(True)
        cl.addWidget(desc)
        for line in (
            "• В комплекте уже всё: Python, PySide6, PyTorch CUDA, модель Qwen3-TTS 1.7B, ffmpeg и 4 голоса",
            "• Интернет во время работы не нужен",
            "• Нужна видеокарта NVIDIA (рекомендуется от 8 ГБ видеопамяти); на CPU тоже запустится, но медленно",
            "• Объём после установки — около 11 ГБ",
        ):
            l = QLabel(line)
            l.setProperty("role", "muted")
            l.setWordWrap(True)
            cl.addWidget(l)
        lay.addWidget(card)

        # папка установки
        dcard = QFrame()
        dcard.setObjectName("card")
        dl = QVBoxLayout(dcard)
        dl.setContentsMargins(22, 14, 22, 14)
        dl.setSpacing(8)
        lt = QLabel("К У Д А   У С Т А Н О В И Т Ь")
        lt.setFont(font(10, True))
        lt.setStyleSheet(f"color: {C_MUTED};")
        dl.addWidget(lt)
        row = QHBoxLayout()
        row.setSpacing(8)
        default_dir = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
                                   "Programs", "Istratius Audiobooks")
        self.dir_edit = QLineEdit(default_dir)
        row.addWidget(self.dir_edit, 1)
        self.btn_browse = QPushButton("Обзор…")
        self.btn_browse.setProperty("kind", "secondary")
        self.btn_browse.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_browse.clicked.connect(self._browse)
        row.addWidget(self.btn_browse)
        dl.addLayout(row)
        lay.addWidget(dcard)

        # опции
        orow = QHBoxLayout()
        orow.setSpacing(10)
        l1 = QLabel("Ярлык на рабочем столе")
        l1.setProperty("role", "muted")
        orow.addWidget(l1)
        self.sw_desktop = Switch(True)
        orow.addWidget(self.sw_desktop)
        orow.addSpacing(18)
        l2 = QLabel("Запустить после установки")
        l2.setProperty("role", "muted")
        orow.addWidget(l2)
        self.sw_run = Switch(True)
        orow.addWidget(self.sw_run)
        orow.addStretch(1)
        lay.addLayout(orow)

        # прогресс
        self.progress = ProgressBar()
        lay.addWidget(self.progress)
        srow = QHBoxLayout()
        self.status = QLabel("Нажмите «Установить», чтобы начать")
        self.status.setProperty("role", "muted")
        srow.addWidget(self.status, 1)
        self.pct = QLabel("0%")
        self.pct.setFont(brand_font(12, True))
        self.pct.setStyleSheet(f"color: {C_GOLD};")
        srow.addWidget(self.pct)
        lay.addLayout(srow)

        self.log_label = QLabel("")
        self.log_label.setProperty("role", "dim")
        self.log_label.setFixedHeight(16)
        lay.addWidget(self.log_label)

        # кнопки
        brow = QHBoxLayout()
        brow.addStretch(1)
        self.btn_close2 = QPushButton("Закрыть")
        self.btn_close2.setProperty("kind", "secondary")
        self.btn_close2.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close2.clicked.connect(self.close)
        brow.addWidget(self.btn_close2)
        self.btn_go = QPushButton("Установить")
        self.btn_go.setProperty("kind", "primary")
        self.btn_go.setFont(brand_font(13, True))
        self.btn_go.setFixedHeight(48)
        self.btn_go.setMinimumWidth(200)
        self.btn_go.setCursor(Qt.CursorShape.PointingHandCursor)
        sh = QGraphicsDropShadowEffect(self.btn_go)
        sh.setBlurRadius(30)
        sh.setOffset(0, 5)
        sh.setColor(QColor(233, 197, 127, 85))
        self.btn_go.setGraphicsEffect(sh)
        self.btn_go.clicked.connect(self._on_go)
        brow.addWidget(self.btn_go)
        lay.addLayout(brow)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, w, h), 18, 18)
        p.setClipPath(path)
        g = QLinearGradient(0, 0, w * 0.35, h)
        g.setColorAt(0.0, QColor("#060A1B"))
        g.setColorAt(0.45, QColor("#0A102B"))
        g.setColorAt(1.0, QColor("#05060F"))
        p.fillRect(QRectF(0, 0, w, h), QBrush(g))
        rg = QRadialGradient(QPointF(w * 0.88, 0), w * 0.6)
        rg.setColorAt(0.0, QColor(96, 72, 210, 80))
        rg.setColorAt(0.5, QColor(58, 44, 138, 30))
        rg.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(0, 0, w, h), QBrush(rg))
        rg = QRadialGradient(QPointF(0, h), w * 0.5)
        rg.setColorAt(0.0, QColor(22, 118, 148, 55))
        rg.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(0, 0, w, h), QBrush(rg))
        import random
        rng = random.Random(9)
        p.setPen(Qt.PenStyle.NoPen)
        for _ in range(110):
            x, y = rng.random() * w, rng.random() * h
            r = rng.choice([0.6, 0.8, 1.0, 1.3])
            p.setBrush(QColor(226, 238, 255, rng.randint(40, 140)))
            p.drawEllipse(QPointF(x, y), r, r)
        p.setClipping(False)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 26), 1.0))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 18, 18)
        p.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() < 80:
            wh = self.windowHandle()
            if wh is not None:
                wh.startSystemMove()
        super().mousePressEvent(event)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Куда установить программу", self.dir_edit.text())
        if d:
            if not d.lower().endswith("istratius audiobooks"):
                d = os.path.join(d, "Istratius Audiobooks")
            self.dir_edit.setText(d)

    def _on_go(self):
        if self.installing:
            return
        if self.installed_launcher:
            self._launch()
            return
        dest = self.dir_edit.text().strip()
        if not dest:
            self.status.setText("Укажите папку установки")
            return
        self.installing = True
        self.btn_go.setEnabled(False)
        self.btn_browse.setEnabled(False)
        self.dir_edit.setEnabled(False)
        self.sw_desktop.setEnabled(False)
        self.sw_run.setEnabled(False)
        self.status.setText("Начинаю установку…")
        shortcuts = bool(self.sw_desktop.isChecked())

        def job():
            try:
                launcher = do_install(
                    dest, self.payload_exe, shortcuts=shortcuts,
                    progress=lambda p, s: self.sig_progress.emit(float(p), str(s)),
                    log=lambda s: self.sig_log.emit(str(s)),
                )
                self.sig_done.emit(True, launcher)
            except Exception as e:
                self.sig_done.emit(False, str(e))

        threading.Thread(target=job, daemon=True).start()

    def _on_progress(self, p, s):
        self.progress.set_value(p)
        self.status.setText(s)
        self.pct.setText(f"{int(round(p * 100))}%")

    def _on_log(self, s):
        self.log_label.setText(s)

    def _on_done(self, ok, info):
        self.installing = False
        if ok:
            self.installed_launcher = info
            self.progress.set_value(1.0)
            self.pct.setText("100%")
            self.status.setText("Готово! Программа установлена.")
            self.log_label.setText("Ярлыки созданы, запись в «Установке и удалении программ» добавлена.")
            self.btn_go.setEnabled(True)
            self.btn_go.setText("Запустить")
            self.btn_close2.setText("Закрыть")
            if self.sw_run.isChecked():
                self._launch()
        else:
            self.status.setText("Ошибка установки")
            self.log_label.setText(info[:180])
            self.btn_go.setEnabled(True)
            self.btn_browse.setEnabled(True)
            self.dir_edit.setEnabled(True)
            self.sw_desktop.setEnabled(True)
            self.sw_run.setEnabled(True)

    def _launch(self):
        try:
            fn = self.installed_launcher
            if fn and os.path.isfile(fn):
                subprocess.Popen([fn], cwd=os.path.dirname(fn), creationflags=0x00000008)
        except Exception as e:
            self.status.setText(f"Не удалось запустить: {e}")
            return
        QTimer.singleShot(300, self.close)


def run_silent(args):
    dest = None
    shortcuts = True
    for a in args:
        if a.startswith("--dir="):
            dest = a.split("=", 1)[1].strip('"')
        elif a == "--no-shortcuts":
            shortcuts = False
    if not dest:
        dest = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
                            "Programs", "Istratius Audiobooks")
    payload_exe = self_exe_path()
    for a in args:
        if a.startswith("--exe="):
            payload_exe = a.split("=", 1)[1]
    try:
        do_install(dest, payload_exe, shortcuts=shortcuts, log=lambda s: None)
        return 0
    except Exception as e:
        try:
            with open(os.path.join(os.environ.get("TEMP", "."), "istratius_setup_error.txt"), "w", encoding="utf-8") as f:
                f.write(str(e))
        except Exception:
            pass
        return 1


def main():
    if "--silent" in sys.argv:
        sys.exit(run_silent(sys.argv[1:]))
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME + " Setup")
    load_fonts()
    win = InstallerWindow()
    scr = app.primaryScreen()
    if scr is not None:
        g = scr.availableGeometry()
        win.move(g.center().x() - win.width() // 2, g.center().y() - win.height() // 2 - 10)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
