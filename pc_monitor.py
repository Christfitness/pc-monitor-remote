"""
PC Monitor 1.1 - native desktop app with the retro synthwave look, plus phone pairing.

Run from source:  pip install psutil nvidia-ml-py PySide6 qrcode
                  python pc_monitor.py
Build the .exe:   double-click build_exe.bat

The phone still uses the web page served by pcm_core.py (port 8000).
CPU temp/power: run LibreHardwareMonitor (admin) with Options > Remote Web Server > Run.
Local AI page: works with Ollama (http://localhost:11434).
Optional: put Orbitron-Black.ttf (free from Google Fonts) in a "fonts" folder next to the
.exe or this script and the GPU banner will use it.
"""
import glob
import os
import random
import re
import sys
import threading
import time

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QFontDatabase, QFontMetricsF, QIcon, QLinearGradient,
                           QPainter, QPainterPath, QPen, QPixmap, QRadialGradient, QTransform)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QScrollArea, QSizePolicy,
                               QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget)

import pcm_core as core

# ---------------- look ----------------
BASE = {"bg": "#0a0914", "tx": "#ece9f7", "mut": "#9b97b3", "ok": "#3ee6a0", "warn": "#ffc24b", "crit": "#ff5a6e"}
BRANDS = {
    "generic": {"acc": "#b388ff", "acc2": "#ff3ea5", "sun1": "#ffd23f", "sun2": "#ff3ea5", "sky1": "#150a3b", "sky2": "#5b1d7e"},
    "nvidia": {"acc": "#8bff5a", "acc2": "#1ee6d0", "sun1": "#ffe45e", "sun2": "#ff3ea5", "sky1": "#12073a", "sky2": "#6a1b8f"},
    "amd": {"acc": "#ff5a4d", "acc2": "#ff9d2e", "sun1": "#fff07a", "sun2": "#ff3b3b", "sky1": "#260612", "sky2": "#86173a"},
    "intel": {"acc": "#4db8ff", "acc2": "#8a7bff", "sun1": "#a6f5ff", "sun2": "#4d6bff", "sky1": "#06123a", "sky2": "#1d3f9a"},
}
P = dict(BASE, brand="generic", **BRANDS["generic"])   # current palette, follows the GPU brand
DASH = "—"
DOT = "  ·  "
TITLE_FONT = "Arial Black"
UI_FONT = "Segoe UI"
ICON_FONT = None
GLYPH = {"min": "—", "max": "□", "restore": "❐", "close": "✕", "power": "⏻"}
APP_ICON = None


def rgba(hexcol, a):
    c = QColor(hexcol)
    return "rgba({},{},{},{})".format(c.red(), c.green(), c.blue(), a)


def qc(hexcol, a=255):
    c = QColor(hexcol)
    c.setAlpha(a)
    return c


def level(v, warn, crit):
    v = v or 0
    return "crit" if v >= crit else "warn" if v >= warn else "ok"


def load_word(v):
    return DASH if v is None else "Idle" if v < 8 else "Light" if v < 35 else "Busy" if v < 70 else "Heavy"


def mem_word(v):
    return DASH if v is None else "Plenty free" if v < 60 else "Filling up" if v < 85 else "Nearly full"


def temp_word(t, warn, crit):
    return "Too hot" if t >= crit else "Hot" if t >= warn else "Warm" if t >= 60 else "Cool"


def fmt_up(s):
    d, h, m = int(s // 86400), int(s % 86400 // 3600), int(s % 3600 // 60)
    return "On for " + (str(d) + "d " if d else "") + "{}h {}m".format(h, m)


def ago(t):
    s = time.time() - t
    if s < 10:
        return "just now"
    if s < 60:
        return "{}s ago".format(int(s))
    if s < 3600:
        return "{} min ago".format(int(s // 60))
    return "{} h ago".format(int(s // 3600))


def num(v, unit="", d=0):
    return DASH if v is None else "{:.{}f}{}".format(v, d, unit)


def qss():
    acc, mut, tx = P["acc"], P["mut"], P["tx"]
    icon = 'font-family: "{}"; font-size: 10pt;'.format(ICON_FONT) if ICON_FONT else "font-size: 12pt;"
    return """
* { color: %(tx)s; font-family: "%(ui)s"; font-size: 10pt; }
QWidget#frame { background: #05040b; }
QFrame#root { background: %(bg)s; border: 1px solid %(acc_line)s; }
QFrame#titlebar { background: #07060f; border-bottom: 1px solid rgba(255,255,255,18); }
QLabel[role="appname"] { font-family: "%(title)s"; font-weight: 900; font-style: italic; font-size: 10.5pt; color: %(acc)s; }
QPushButton#tb, QPushButton#tbclose { %(icon)s background: transparent; border: none; border-radius: 0;
    min-width: 46px; max-width: 46px; min-height: 38px; max-height: 38px; padding: 0; color: %(tx)s; }
QPushButton#tb:hover { background: rgba(255,255,255,22); }
QPushButton#tbclose:hover { background: #e81123; color: white; }
QPushButton#tb::menu-indicator { image: none; width: 0; }
QFrame#sidebar { background: #0d0b1a; border-right: 1px solid rgba(255,255,255,18); }
QPushButton#nav { text-align: left; padding: 11px 18px; border: none; border-left: 3px solid transparent;
    border-radius: 0; background: transparent; color: %(mut)s; font-size: 10.5pt; }
QPushButton#nav:hover { color: %(tx)s; background: rgba(255,255,255,10); }
QPushButton#nav:checked { color: %(acc)s; border-left: 3px solid %(acc)s; background: %(acc_bg)s; font-weight: 600; }
QFrame#card { background: rgba(255,255,255,11); border: 1px solid rgba(255,255,255,23); border-radius: 14px; }
QFrame#stat { background: rgba(0,0,0,60); border: 1px solid rgba(255,255,255,23); border-radius: 10px; }
QFrame#chip { background: rgba(255,255,255,11); border: 1px solid rgba(255,255,255,23); border-radius: 10px; }
QWidget#page, QWidget#vp { background: transparent; }
QScrollArea { background: transparent; border: none; }
QLabel { background: transparent; border: none; }
QLabel[role="mut"] { color: %(mut)s; }
QLabel[role="small"] { color: %(mut)s; font-size: 8.5pt; }
QLabel[role="note"] { color: %(mut)s; font-size: 9pt; }
QLabel[role="b"] { font-weight: 600; }
QLabel[role="h"] { font-size: 11pt; font-weight: 600; }
QLabel[role="big"] { font-size: 27pt; font-weight: 700; }
QLabel[role="unit"] { font-size: 13pt; color: %(mut)s; }
QLabel[role="mid"] { font-size: 16pt; font-weight: 600; }
QLabel[role="page"] { font-family: "%(title)s"; font-size: 19pt; font-weight: 900; font-style: italic; color: %(acc)s; }
QLabel[role="pin"] { font-size: 30pt; font-weight: 700; color: %(acc)s; }
QLabel[role="url"] { color: %(mut)s; font-size: 9pt; }
QLabel#alert_warn { background: rgba(255,194,75,30); border: 1px solid rgba(255,194,75,128); color: #ffe2a0;
    border-radius: 10px; padding: 10px 14px; font-weight: 600; }
QLabel#alert_crit { background: rgba(255,90,110,45); border: 1px solid rgba(255,90,110,160); color: #ffd0d6;
    border-radius: 10px; padding: 10px 14px; font-weight: 600; }
QLabel#toast { background: #1d1b2e; border: 1px solid %(acc)s; border-radius: 10px; padding: 10px 18px; }
QPushButton { background: rgba(255,255,255,20); border: 1px solid rgba(255,255,255,26); border-radius: 8px;
    padding: 7px 16px; min-height: 20px; }
QPushButton:hover { background: rgba(255,255,255,34); }
QPushButton:pressed { background: rgba(255,255,255,14); }
QPushButton:disabled { color: %(mut)s; background: rgba(255,255,255,8); }
QPushButton[kind="primary"] { background: %(acc)s; color: #0a0914; font-weight: 600; border: 1px solid %(acc)s; }
QPushButton[kind="primary"]:disabled { background: rgba(255,255,255,20); color: %(mut)s; border-color: transparent; }
QPushButton[kind="danger"] { border-color: rgba(255,90,110,120); color: #ffc2ca; }
QPushButton[kind="danger"]:hover { background: rgba(255,90,110,40); }
QPushButton[kind="x"] { background: transparent; border: none; color: %(crit)s; padding: 2px 10px; font-weight: 700; }
QPushButton[kind="x"]:hover { background: rgba(255,90,110,40); }
QLineEdit { background: rgba(255,255,255,20); border: 1px solid rgba(255,255,255,26); border-radius: 8px; padding: 7px 10px; }
QLineEdit:focus { border-color: %(acc)s; }
QCheckBox { spacing: 10px; padding: 4px 0; }
QCheckBox::indicator { width: 18px; height: 18px; border-radius: 4px; border: 1px solid rgba(255,255,255,70);
    background: rgba(255,255,255,15); }
QCheckBox::indicator:checked { background: %(acc)s; border-color: %(acc)s; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: rgba(255,255,255,45); border-radius: 4px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QMenu { background: #171528; border: 1px solid rgba(255,255,255,30); padding: 4px; }
QMenu::item { padding: 7px 26px; border-radius: 4px; }
QMenu::item:selected { background: %(acc_bg2)s; }
QMenu::separator { height: 1px; background: rgba(255,255,255,30); margin: 4px 8px; }
QMessageBox { background: #171528; }
QToolTip { background: #171528; color: %(tx)s; border: 1px solid rgba(255,255,255,40); padding: 4px; }
""" % {"tx": tx, "mut": mut, "acc": acc, "bg": P["bg"], "crit": P["crit"], "ui": UI_FONT, "title": TITLE_FONT,
       "icon": icon, "acc_line": rgba(acc, 90), "acc_bg": rgba(acc, 30), "acc_bg2": rgba(acc, 60)}


# ---------------- small building blocks ----------------
def lab(text="", role=None, wrap=False, select=False):
    w = QLabel(text)
    if role:
        w.setProperty("role", role)
    if wrap:
        w.setWordWrap(True)
    if select:
        w.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return w


def btn(text, kind=None, cb=None):
    b = QPushButton(text)
    b.setCursor(Qt.PointingHandCursor)
    if kind:
        b.setProperty("kind", kind)
    if cb:
        b.clicked.connect(cb)
    return b


def clear(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().deleteLater()
        elif item.layout():
            clear(item.layout())


class Bar(QWidget):
    def __init__(self, height=8):
        super().__init__()
        self.v, self.c = 0.0, QColor(BASE["ok"])
        self.setFixedHeight(height)

    def set(self, v, lv="ok"):
        v = 0.0 if v is None else max(0.0, min(100.0, float(v)))
        c = QColor(BASE[lv])
        if v != self.v or c != self.c:
            self.v, self.c = v, c
            self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.NoPen)
        r = QRectF(self.rect())
        rad = r.height() / 2
        p.setBrush(QColor(255, 255, 255, 22))
        p.drawRoundedRect(r, rad, rad)
        if self.v > 0:
            p.setBrush(self.c)
            p.drawRoundedRect(QRectF(0, 0, max(r.height(), r.width() * self.v / 100), r.height()), rad, rad)
        p.end()


class Spark(QWidget):
    """Line + area history graph, 0-100 scale, last 60 samples (2 minutes)."""

    def __init__(self, height=36):
        super().__init__()
        self.h, self.c = [], QColor(BASE["ok"])
        self.setFixedHeight(height)

    def push(self, v, lv="ok"):
        if v is not None:
            self.h.append(max(0.0, min(100.0, float(v))))
            self.h = self.h[-60:]
        self.c = QColor(BASE[lv])
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        if h > 60:
            p.setPen(QPen(QColor(255, 255, 255, 18), 1, Qt.DashLine))
            for k in (0.25, 0.5, 0.75):
                p.drawLine(QPointF(0, h * k), QPointF(w, h * k))
        n = len(self.h)
        if n >= 2:
            pts = [QPointF(w - (n - 1 - i) * w / 59.0, h - 2 - v / 100.0 * (h - 4)) for i, v in enumerate(self.h)]
            line = QPainterPath(pts[0])
            for pt in pts[1:]:
                line.lineTo(pt)
            area = QPainterPath(line)
            area.lineTo(pts[-1].x(), h)
            area.lineTo(pts[0].x(), h)
            area.closeSubpath()
            fill = QColor(self.c)
            fill.setAlpha(38)
            p.fillPath(area, fill)
            p.setPen(QPen(self.c, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(line)
        p.end()


class Card(QFrame):
    def __init__(self, title=None, sub=""):
        super().__init__()
        self.setObjectName("card")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(18, 14, 18, 16)
        self.lay.setSpacing(6)
        if title is not None:
            h = QHBoxLayout()
            self.title, self.sub = lab(title, "h"), lab(sub, "mut")
            h.addWidget(self.title)
            h.addStretch(1)
            h.addWidget(self.sub)
            self.lay.addLayout(h)
            self.lay.addSpacing(4)

    def add(self, w):
        self.lay.addWidget(w)
        return w

    def kv(self, name, bar=False):
        row = QHBoxLayout()
        row.addWidget(lab(name, "mut"))
        row.addStretch(1)
        v = lab(DASH, "b")
        row.addWidget(v)
        self.lay.addLayout(row)
        if not bar:
            return v
        b = Bar()
        self.lay.addWidget(b)
        self.lay.addSpacing(4)
        return v, b


class Stat(QFrame):
    def __init__(self, name):
        super().__init__()
        self.setObjectName("stat")
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 10, 14, 10)
        v.setSpacing(2)
        v.addWidget(lab(name, "mut"))
        self.val, self.sub = lab(DASH, "mid"), lab(" ", "small")
        v.addWidget(self.val)
        v.addWidget(self.sub)


class Tile(QFrame):
    def __init__(self, name, unit="%"):
        super().__init__()
        self.setObjectName("card")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 10)
        v.setSpacing(2)
        h = QHBoxLayout()
        h.addWidget(lab(name, "mut"))
        h.addStretch(1)
        self.pill = QLabel(DASH)
        h.addWidget(self.pill)
        v.addLayout(h)
        n = QHBoxLayout()
        n.setSpacing(4)
        self.num = lab(DASH, "big")
        n.addWidget(self.num, 0, Qt.AlignBottom)
        n.addWidget(lab(unit, "unit"), 0, Qt.AlignBottom)
        n.addStretch(1)
        v.addLayout(n)
        self.sub = lab(" ", "small")
        v.addWidget(self.sub)
        self.spark = Spark(36)
        v.addWidget(self.spark)
        self._lv = None

    def set(self, val, word, lv, sub):
        self.num.setText(num(val))
        self.pill.setText(word)
        self.sub.setText(sub or " ")
        if lv != self._lv:
            self._lv = lv
            c = BASE[lv]
            self.pill.setStyleSheet("color:{};background:{};border-radius:9px;padding:2px 10px;font-size:8.5pt;"
                                    .format(c, rgba(c, 46)))
        self.spark.push(val, lv)


class Chip(QFrame):
    def __init__(self, name):
        super().__init__()
        self.setObjectName("chip")
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 7, 12, 8)
        v.setSpacing(0)
        v.addWidget(lab(name, "small"))
        self.val = lab("", "b", wrap=True)
        v.addWidget(self.val)


class QR(QWidget):
    def __init__(self, size=196):
        super().__init__()
        self.m, self.qs = None, size
        self.setFixedSize(size + 28, size + 28)

    def set(self, text):
        try:
            import qrcode
            q = qrcode.QRCode(border=0, error_correction=qrcode.constants.ERROR_CORRECT_M)
            q.add_data(text)
            q.make(fit=True)
            self.m = q.get_matrix()
        except Exception:
            self.m = None
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("white"))
        p.drawRoundedRect(QRectF(self.rect()), 12, 12)
        if not self.m:
            p.setPen(QColor("#333"))
            p.drawText(self.rect(), Qt.AlignCenter, "QR library missing.\nUse the link below.")
            p.end()
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        n = len(self.m)
        cell = self.qs / n
        p.setBrush(QColor("#0a0914"))
        for y, row in enumerate(self.m):
            for x, on in enumerate(row):
                if on:
                    p.drawRect(QRectF(14 + x * cell, 14 + y * cell, cell + 0.6, cell + 0.6))
        p.end()


# ---------------- synthwave banner ----------------
class Banner(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(210)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.kick, self.arch, self.tag, self.title, self.sub = "Graphics", "", "", "Detecting GPU", ""
        self.load, self.phase, self.spd, self.last = 0.0, 0.0, 12.0, time.monotonic()
        rnd = random.Random(7)
        self.stars = [(rnd.random(), rnd.random(), rnd.choice((0.7, 0.9, 1.2)), rnd.randint(110, 255)) for _ in range(46)]
        t = QTimer(self)
        t.timeout.connect(self._tick)
        t.start(33)

    def set_build(self, b):
        g = b.get("gpu") or {}
        self.kick = " ".join(x for x in (g.get("vendor"), g.get("family")) if x) or "Graphics"
        self.arch, self.tag = g.get("arch") or "", g.get("tag") or ""
        self.title = g.get("model") or "Unknown GPU"
        vram = "{} GB video memory".format(b["vram_gb"]) if b.get("vram_gb") else ""
        self.sub = "   ·   ".join(x for x in (vram, b.get("host") or "") if x)
        self.update()

    def _tick(self):
        now = time.monotonic()
        dt, self.last = min(0.1, now - self.last), now
        if not self.isVisible():
            return
        self.spd += (10 + self.load * 0.9 - self.spd) * min(1.0, dt * 2)   # grid speed follows GPU load
        self.phase = (self.phase + self.spd * dt / 54.0) % 1.0
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())
        outline = QRectF(0.5, 0.5, w - 1, h - 1)
        clip = QPainterPath()
        clip.addRoundedRect(outline, 18, 18)
        p.setClipPath(clip)
        hz = h * 0.60
        fh = h - hz

        sky = QLinearGradient(0, 0, 0, hz)
        sky.setColorAt(0, QColor(P["sky1"]))
        sky.setColorAt(1, QColor(P["sky2"]))
        p.fillRect(QRectF(0, 0, w, hz + 1), sky)

        p.setPen(Qt.NoPen)
        for x, y, r, a in self.stars:
            p.setBrush(QColor(255, 255, 255, a))
            p.drawEllipse(QPointF(x * w, y * hz * 0.85), r, r)

        # striped sun, half sunk behind the floor
        d = min(150.0, w * 0.4)
        sx, sy = w - w * 0.06 - d, hz + 30 - d
        c = QPointF(sx + d / 2, sy + d / 2)
        glow = QRadialGradient(c, d * 0.85)
        glow.setColorAt(0, qc(P["acc"], 95))
        glow.setColorAt(1, qc(P["acc"], 0))
        p.setBrush(glow)
        p.drawEllipse(c, d * 0.85, d * 0.85)
        sun = QPainterPath()
        sun.addEllipse(QRectF(sx + d * 0.02, sy + d * 0.02, d * 0.96, d * 0.96))
        for top, hh in ((112, 4), (130, 6), (149, 8), (168, 11), (188, 14)):
            cut = QPainterPath()
            cut.addRect(QRectF(sx - 2, sy + d * top / 200, d + 4, d * hh / 200))
            sun = sun.subtracted(cut)
        sg = QLinearGradient(0, sy, 0, sy + d)
        sg.setColorAt(0, QColor(P["sun1"]))
        sg.setColorAt(1, QColor(P["sun2"]))
        p.fillPath(sun, sg)

        # floor with a moving perspective grid
        fl = QLinearGradient(0, hz, 0, h)
        fl.setColorAt(0, QColor(P["sky1"]).darker(170))
        fl.setColorAt(1, QColor("#07060f"))
        p.fillRect(QRectF(0, hz, w, fh), fl)
        p.save()
        p.setClipRect(QRectF(0, hz, w, fh), Qt.IntersectClip)
        cx = w / 2
        vg = QLinearGradient(0, hz, 0, h)
        vg.setColorAt(0, qc(P["acc"], 0))
        vg.setColorAt(0.4, qc(P["acc"], 140))
        vg.setColorAt(1, qc(P["acc"], 180))
        p.setPen(QPen(QBrush(vg), 1.5))
        for j in range(-18, 19):
            p.drawLine(QPointF(cx + j * 9, hz), QPointF(cx + j * 80, h + 10))
        for i in range(20):
            z = i + 1 - self.phase
            if z <= 0.05:
                continue
            y = hz + fh * 1.6 / z
            if y > h + 2:
                continue
            k = min(1.0, (y - hz) / fh)
            p.setPen(QPen(qc(P["acc"], int(30 + 170 * k)), 1.0 + 1.2 * k))
            p.drawLine(QPointF(0, y), QPointF(w, y))
        p.restore()
        for wd, a in ((9, 35), (4, 80), (2, 255)):
            p.setPen(QPen(qc(P["acc"], a), wd))
            p.drawLine(QPointF(0, hz), QPointF(w, hz))

        # scanlines
        scan = QColor(0, 0, 0, 50)
        for y in range(0, int(h), 3):
            p.fillRect(QRectF(0, y, w, 1), scan)

        # chips (vendor / architecture / laptop)
        f = QFont(UI_FONT)
        f.setPointSizeF(8.5)
        f.setBold(True)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.6)
        p.setFont(f)
        fm = QFontMetricsF(f)
        x = 20.0
        for text, col in ((self.kick, P["acc"]), (self.arch, P["acc2"]), (self.tag, P["acc2"])):
            if not text:
                continue
            text = text.upper()
            box = QRectF(x, 16, fm.horizontalAdvance(text) + 22, 24)
            p.setBrush(QColor(0, 0, 0, 70))
            p.setPen(QPen(QColor(col), 1))
            p.drawRoundedRect(box, 4, 4)
            p.drawText(box, Qt.AlignCenter, text)
            x += box.width() + 8

        # big chrome GPU name
        text = self.title.upper()
        tf = QFont(TITLE_FONT)
        tf.setWeight(QFont.Weight.Black)
        tf.setItalic(True)
        px = 58 if len(text) <= 12 else 44 if len(text) <= 19 else 32
        tf.setPixelSize(px)
        while px > 18 and QFontMetricsF(tf).horizontalAdvance(text) > w - 70:
            px -= 2
            tf.setPixelSize(px)
        base = hz - 14
        path = QPainterPath()
        path.addText(22, base, tf, text)
        path = QTransform(1, 0, -0.1, 1, 0.1 * base, 0).map(path)   # forward lean
        p.setBrush(Qt.NoBrush)
        for wd, a in ((16, 24), (9, 42)):
            p.strokePath(path, QPen(qc(P["acc"], a), wd, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.fillPath(path.translated(0, 3), QColor(0, 0, 0, 150))
        br = path.boundingRect()
        tg = QLinearGradient(0, br.top(), 0, br.bottom())
        tg.setColorAt(0, QColor("white"))
        tg.setColorAt(0.44, QColor("white"))
        tg.setColorAt(0.5, QColor(P["acc"]))
        tg.setColorAt(1, QColor(P["acc2"]))
        p.fillPath(path, tg)

        # caption under the horizon
        if self.sub:
            f2 = QFont(UI_FONT)
            f2.setPointSizeF(8.5)
            f2.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.8)
            sub = self.sub.upper()
            box = QRectF(20, h - 36, min(QFontMetricsF(f2).horizontalAdvance(sub) + 22, w - 40), 24)
            p.setFont(f2)
            p.setBrush(QColor(7, 6, 15, 190))
            p.setPen(QPen(qc(P["acc"], 110), 1))
            p.drawRoundedRect(box, 4, 4)
            p.setPen(QColor("white"))
            p.drawText(box, Qt.AlignCenter, sub)

        p.setClipping(False)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(qc(P["acc"], 110), 1))
        p.drawRoundedRect(outline, 18, 18)
        p.end()


# ---------------- pages ----------------
class Page(QScrollArea):
    def __init__(self, main, title=None, sub=""):
        super().__init__()
        self.main = main
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.viewport().setObjectName("vp")
        inner = QWidget()
        inner.setObjectName("page")
        self.setWidget(inner)
        self.v = QVBoxLayout(inner)
        self.v.setContentsMargins(26, 20, 26, 26)
        self.v.setSpacing(14)
        if title is not None:
            self.head, self.subl = lab(title, "page"), lab(sub, "mut", wrap=True)
            hv = QVBoxLayout()
            hv.setSpacing(2)
            hv.addWidget(self.head)
            hv.addWidget(self.subl)
            self.v.addLayout(hv)

    def row(self, *widgets, stretch=None):
        h = QHBoxLayout()
        h.setSpacing(14)
        for i, w in enumerate(widgets):
            h.addWidget(w, (stretch or [1] * len(widgets))[i])
        self.v.addLayout(h)
        return h

    def update_stats(self, s):
        pass


class HomePage(Page):
    def __init__(self, main):
        super().__init__(main)
        self.banner = Banner()
        self.v.addWidget(self.banner)
        st = QHBoxLayout()
        self.host, self.up = lab("", "b"), lab("", "mut")
        st.addWidget(self.host)
        st.addSpacing(10)
        st.addWidget(self.up)
        st.addStretch(1)
        self.v.addLayout(st)
        chips = QHBoxLayout()
        chips.setSpacing(8)
        self.chips = {}
        for name in ("Processor", "Memory", "Motherboard", "System"):
            c = Chip(name)
            c.hide()
            self.chips[name] = c
            chips.addWidget(c, 1)
        self.v.addLayout(chips)
        self.alerts = QVBoxLayout()
        self.alerts.setSpacing(6)
        self.v.addLayout(self.alerts)
        self._alerts, self._build = None, None
        g = QGridLayout()
        g.setSpacing(12)
        self.tCpu, self.tGpu, self.tRam, self.tVram = Tile("Processor"), Tile("Graphics"), Tile("Memory"), Tile("Video memory")
        for i, t in enumerate((self.tCpu, self.tGpu, self.tRam, self.tVram)):
            g.addWidget(t, 0, i)
            g.setColumnStretch(i, 1)
        self.v.addLayout(g)

        net = Card("Network", "right now")
        nh = QHBoxLayout()
        nh.setSpacing(10)
        self.down, self.upl = Stat("Download"), Stat("Upload")
        nh.addWidget(self.down)
        nh.addWidget(self.upl)
        net.lay.addLayout(nh)
        ph = Card("Phone", "")
        self.ph_state = ph.add(lab("", wrap=True))
        ph.lay.addStretch(1)
        b = QHBoxLayout()
        b.addWidget(btn("Pair a phone", "primary", lambda: main.go("Phone")))
        b.addStretch(1)
        ph.lay.addLayout(b)
        self.row(net, ph, stretch=[3, 2])
        self.v.addStretch(1)

    def update_stats(self, s):
        B, g = s["build"], s["gpu"]
        key = repr(B)
        if key != self._build:
            self._build = key
            self.banner.set_build(B)
            vals = {"Processor": B["cpu"] + (" ({} cores, {} threads)".format(B["cores"], B["threads"]) if B["cpu"] and B["cores"] else ""),
                    "Memory": "{} GB {}".format(B["ram_gb"], B["ram_type"]).strip() if B["ram_gb"] else "",
                    "Motherboard": B["board"], "System": B["os"]}
            for name, c in self.chips.items():
                c.val.setText(vals[name])
                c.setVisible(bool(vals[name]))
        self.host.setText(s["host"])
        self.up.setText(fmt_up(s["uptime"]))

        cpu = s["cpu"]
        extra = [num(s["cpu_temp"], " °C") if s["cpu_temp"] is not None else "",
                 num(s["cpu_power"], " W") if s["cpu_power"] is not None else ""]
        self.tCpu.set(cpu, load_word(cpu), level(cpu, 70, 90), DOT.join(x for x in extra if x))
        if g:
            self.banner.load = g["load"] or 0
            extra = [num(g["power"], " W") if g["power"] is not None else "",
                     "{} MHz".format(g["clock"]) if g["clock"] is not None else ""]
            self.tGpu.set(g["load"], load_word(g["load"]), level(g["load"], 70, 95), DOT.join(x for x in extra if x))
            vp = g["vram_used"] / g["vram_total"] * 100 if g.get("vram_total") else None
            vgb = B["vram_gb"] or (round(g["vram_total"]) if g.get("vram_total") else 0)
            self.tVram.set(vp, mem_word(vp), level(vp, 85, 95),
                           "{:.1f} of {} GB".format(g["vram_used"], vgb) if vp is not None else "")
        else:
            self.banner.load = 0
            self.tGpu.set(None, DASH, "ok", "no live data")
            self.tVram.set(None, DASH, "ok", "")
        rt = B["ram_gb"] or round(s["ram_total"])
        self.tRam.set(s["ram"], mem_word(s["ram"]), level(s["ram"], 90, 97), "{:.1f} of {} GB".format(s["ram_used"], rt))
        self.down.val.setText(num(s["down"], " MB/s", 2))
        self.upl.val.setText(num(s["up"], " MB/s", 2))

        key = repr(s["alerts"])
        if key != self._alerts:
            self._alerts = key
            clear(self.alerts)
            for a in s["alerts"]:
                w = QLabel("⚠  " + a["msg"])
                w.setObjectName("alert_" + a["level"])
                self.alerts.addWidget(w)

        if not core.SERVER["up"]:
            self.ph_state.setText("Phone access is off: " + core.SERVER["error"])
        else:
            live = [v for v in core.PHONES.values() if time.time() - v["seen"] < 60]
            self.ph_state.setText("{} connected right now.".format(", ".join(v["device"] for v in live)) if live else
                                  "Scan a QR code once and your phone can watch and control this PC.")


class GraphicsPage(Page):
    def __init__(self, main):
        super().__init__(main, "Graphics card", "")
        c = Card()
        self.v.addWidget(c)
        self.load, self.bLoad = c.kv("Load", bar=True)
        r = QHBoxLayout()
        r.setSpacing(10)
        self.pow, self.clk, self.tmp = Stat("Power"), Stat("Core clock"), Stat("Temperature")
        for w in (self.pow, self.clk, self.tmp):
            r.addWidget(w)
        c.lay.addLayout(r)
        c.lay.addSpacing(8)
        self.powpct, self.bPow = c.kv("Power vs limit", bar=True)
        self.vram, self.bVram = c.kv("Video memory", bar=True)
        self.fan = c.kv("Fan speed")
        self.mclk = c.kv("Memory clock")
        self.note = c.add(lab("", "note", wrap=True))
        self.note.hide()
        h = Card("History", "last 2 minutes")
        self.v.addWidget(h)
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        self.hLoad, self.hTemp = Spark(110), Spark(110)
        grid.addWidget(lab("Load %", "small"), 0, 0)
        grid.addWidget(lab("Temperature °C", "small"), 0, 1)
        grid.addWidget(self.hLoad, 1, 0)
        grid.addWidget(self.hTemp, 1, 1)
        h.lay.addLayout(grid)
        self.v.addStretch(1)

    def update_stats(self, s):
        g, B = s["gpu"], s["build"]
        gi = B.get("gpu") or {}
        self.head.setText(gi.get("raw") or (g or {}).get("name") or "Graphics card")
        bits = [gi.get("arch") or "", "{} GB video memory".format(B["vram_gb"]) if B.get("vram_gb") else "",
                "via LibreHardwareMonitor" if g and g["source"] == "lhm" else ""]
        self.subl.setText(DOT.join(x for x in bits if x))
        if not g:
            self.note.setText("No live graphics data yet. NVIDIA cards need the NVIDIA driver (nvidia-ml-py). AMD and Intel "
                              "cards need LibreHardwareMonitor running with Options > Remote Web Server turned on.")
            self.note.show()
            return
        self.note.hide()
        self.load.setText(num(g["load"], "%"))
        self.bLoad.set(g["load"], level(g["load"], 70, 95))
        self.pow.val.setText(num(g["power"], " W"))
        self.pow.sub.setText(("limit {:.0f} W".format(g["power_limit"]) if g["power_limit"] else "limit unknown")
                             + DOT + "peak {:.0f} W".format(g.get("peak_power") or 0))
        self.clk.val.setText(num(g["clock"], " MHz"))
        self.clk.sub.setText("max {} MHz".format(g["clock_max"]) if g["clock_max"] else " ")
        self.tmp.val.setText(num(g["temp"], " °C"))
        self.tmp.sub.setText(temp_word(g["temp"], 80, 88) + DOT + "peak {} °C".format(g.get("peak_temp"))
                             if g["temp"] is not None else " ")
        pp = g["power"] / g["power_limit"] * 100 if g["power"] is not None and g["power_limit"] else None
        self.powpct.setText(num(pp, "% of limit"))
        self.bPow.set(pp, level(pp, 90, 98))
        vp = g["vram_used"] / g["vram_total"] * 100 if g.get("vram_total") else None
        vgb = B["vram_gb"] or (round(g["vram_total"]) if g.get("vram_total") else 0)
        self.vram.setText("{:.1f} of {} GB".format(g["vram_used"], vgb) if vp is not None else DASH)
        self.bVram.set(vp, level(vp, 85, 95))
        self.fan.setText(num(g["fan"], "%"))
        self.mclk.setText(num(g["mem_clock"], " MHz"))
        self.hLoad.push(g["load"], level(g["load"], 70, 95))
        self.hTemp.push(g["temp"], level(g["temp"], 80, 88))


class CoreCell(QWidget):
    def __init__(self, i):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(3)
        h = QHBoxLayout()
        h.addWidget(lab("Core {}".format(i), "small"))
        h.addStretch(1)
        self.pct = lab("", "small")
        h.addWidget(self.pct)
        v.addLayout(h)
        self.bar = Bar(6)
        v.addWidget(self.bar)


class ProcessorPage(Page):
    def __init__(self, main):
        super().__init__(main, "Processor", "")
        c = Card()
        self.v.addWidget(c)
        self.load, self.bLoad = c.kv("Load", bar=True)
        self.temp = c.kv("Temperature")
        self.power = c.kv("Package power")
        self.note = c.add(lab("Temperature and power need LibreHardwareMonitor. Run it as administrator and turn on "
                              "Options > Remote Web Server.", "note", wrap=True))
        cc = Card("Cores", "load per thread")
        self.v.addWidget(cc)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(16)
        self.grid.setVerticalSpacing(10)
        cc.lay.addLayout(self.grid)
        self.cells = []
        h = Card("History", "last 2 minutes")
        self.v.addWidget(h)
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        self.hLoad, self.hTemp = Spark(110), Spark(110)
        grid.addWidget(lab("Load %", "small"), 0, 0)
        grid.addWidget(lab("Temperature °C", "small"), 0, 1)
        grid.addWidget(self.hLoad, 1, 0)
        grid.addWidget(self.hTemp, 1, 1)
        h.lay.addLayout(grid)
        self.v.addStretch(1)

    def update_stats(self, s):
        B = s["build"]
        self.head.setText(B["cpu"] or "Processor")
        self.subl.setText("{} cores, {} threads".format(B["cores"], B["threads"]) if B["cores"] else "")
        cpu, t = s["cpu"], s["cpu_temp"]
        self.load.setText(num(cpu, "%"))
        self.bLoad.set(cpu, level(cpu, 70, 90))
        self.temp.setText(num(t, " °C") + DOT + temp_word(t, 85, 92) if t is not None else "not available")
        self.power.setText(num(s["cpu_power"], " W") if s["cpu_power"] is not None else "not available")
        self.note.setVisible(t is None)
        cores = s["cores"] or []
        if len(cores) != len(self.cells):
            clear(self.grid)
            self.cells = [CoreCell(i) for i in range(len(cores))]
            cols = 8 if len(cores) > 16 else 4
            for i, cell in enumerate(self.cells):
                self.grid.addWidget(cell, i // cols, i % cols)
        for cell, v in zip(self.cells, cores):
            cell.pct.setText("{:.0f}%".format(v))
            cell.bar.set(v, level(v, 70, 90))
        self.hLoad.push(cpu, level(cpu, 70, 90))
        self.hTemp.push(t, level(t, 85, 92))


class DriveRow(QWidget):
    def __init__(self, mount):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 4, 0, 4)
        v.setSpacing(5)
        h = QHBoxLayout()
        h.addWidget(lab(mount, "mut"))
        h.addStretch(1)
        self.val = lab("", "b")
        h.addWidget(self.val)
        v.addLayout(h)
        self.bar = Bar()
        v.addWidget(self.bar)


class MemoryPage(Page):
    def __init__(self, main):
        super().__init__(main, "Memory and drives", "")
        c = Card("Memory")
        self.v.addWidget(c)
        self.used, self.bar = c.kv("In use", bar=True)
        self.free = c.kv("Free")
        c.add(lab("Last 2 minutes", "small"))
        self.hist = c.add(Spark(90))
        d = Card("Drives")
        self.v.addWidget(d)
        self.dl = QVBoxLayout()
        self.dl.setSpacing(4)
        d.lay.addLayout(self.dl)
        self.rows, self._mounts = {}, None
        self.v.addStretch(1)

    def update_stats(self, s):
        B = s["build"]
        rt = B["ram_gb"] or round(s["ram_total"])
        self.subl.setText("{} GB {}".format(rt, B["ram_type"]).strip())
        lv = level(s["ram"], 90, 97)
        self.used.setText("{:.0f}%{}{:.1f} of {} GB".format(s["ram"], DOT, s["ram_used"], rt))
        self.bar.set(s["ram"], lv)
        self.free.setText("{:.1f} GB".format(max(0.0, s["ram_total"] - s["ram_used"])))
        self.hist.push(s["ram"], lv)
        mounts = [x["mount"] for x in s["disks"]]
        if mounts != self._mounts:
            self._mounts = mounts
            clear(self.dl)
            self.rows = {m: DriveRow(m) for m in mounts}
            for m in mounts:
                self.dl.addWidget(self.rows[m])
        for x in s["disks"]:
            r = self.rows[x["mount"]]
            r.val.setText("{:.0f} of {:.0f} GB{}{:.0f} GB free".format(x["used"], x["total"], DOT, x["total"] - x["used"]))
            r.bar.set(x["pct"], level(x["pct"], 85, 95))


class ProcRow(QWidget):
    def __init__(self, page):
        super().__init__()
        self.pid, self.pname = 0, ""
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 2, 0, 2)
        self.name, self.pidl, self.mem = lab("", "b"), lab("", "small"), lab("", "b")
        h.addWidget(self.name)
        h.addWidget(self.pidl)
        h.addStretch(1)
        h.addWidget(self.mem)
        b = btn("End", "x", lambda: page.end(self.pid, self.pname))
        b.setToolTip("End this app")
        h.addWidget(b)


class AppsPage(Page):
    def __init__(self, main):
        super().__init__(main, "Apps", "The programs using the most memory right now.")
        c = Card("Biggest memory users", "% of total memory")
        self.v.addWidget(c)
        self.rows = [c.add(ProcRow(self)) for _ in range(8)]
        c.add(lab("Windows system processes are protected and can't be ended from here.", "note", wrap=True))
        self.v.addStretch(1)

    def update_stats(self, s):
        for row, p in zip(self.rows, s["top"] + [None] * 8):
            row.setVisible(p is not None)
            if p:
                row.pid, row.pname = p["pid"], p["name"] or "?"
                row.name.setText(row.pname)
                row.pidl.setText("#{}".format(p["pid"]))
                row.mem.setText("{}%".format(p["mem"]))

    def end(self, pid, name):
        if not self.main.confirm("End {}?".format(name), "Unsaved work in it will be lost.", "End app"):
            return
        self.main.run(lambda: core.kill_process(pid, name), lambda r: self.main.toast(r[1]))


class AIPage(Page):
    def __init__(self, main):
        super().__init__(main, "Local AI", "Ollama runs AI models on your graphics card.")
        c = Card("Ollama")
        self.v.addWidget(c)
        self.state = c.kv("Status")
        self.list = QVBoxLayout()
        self.list.setSpacing(6)
        c.lay.addSpacing(6)
        c.lay.addLayout(self.list)
        self.last = c.add(lab("", "note", wrap=True))
        self.v.addStretch(1)
        self.sig, self.busy = None, False

    def update_stats(self, s):
        a = s["ai"]
        self.state.setText("running" if a.get("up") else "not running")
        loaded = {m["name"]: m["vram"] for m in a.get("loaded", [])}
        sig = (a.get("up"), tuple(a.get("installed", [])), tuple(sorted(loaded.items())), self.busy)
        if sig != self.sig:
            self.sig = sig
            clear(self.list)
            if not a.get("up"):
                b = btn("Start Ollama", "primary", lambda: self.act("start", ""))
                b.setEnabled(not self.busy)
                h = QHBoxLayout()
                h.addWidget(b)
                h.addStretch(1)
                self.list.addLayout(h)
            else:
                if not a.get("installed"):
                    self.list.addWidget(lab("No models yet. Install one with: ollama pull <model>", "note"))
                for name in a.get("installed", []):
                    on = name in loaded
                    h = QHBoxLayout()
                    h.addWidget(lab(name, "b"))
                    if on:
                        h.addWidget(lab("using {:.1f} GB".format(loaded[name]), "small"))
                    h.addStretch(1)
                    for text, action in (("Unload" if on else "Load", "unload" if on else "load"), ("Speed test", "bench")):
                        b = btn(text, None, lambda _=False, ac=action, n=name: self.act(ac, n))
                        b.setEnabled(not self.busy)
                        h.addWidget(b)
                    self.list.addLayout(h)
                h = QHBoxLayout()
                b = btn("Stop Ollama", "danger", lambda: self.act("stop", ""))
                b.setEnabled(not self.busy)
                h.addWidget(b)
                h.addStretch(1)
                self.list.addSpacing(8)
                self.list.addLayout(h)
        last = a.get("last") or {}
        self.last.setText("Last speed test: {}, {} tokens per second ({} ago)".format(
            last["model"], last["tps"], ago(last["t"]).replace(" ago", "")) if last.get("tps") else "")

    def act(self, action, model):
        if action == "stop" and not self.main.confirm("Stop Ollama?", "All loaded models will be unloaded.", "Stop Ollama"):
            return
        self.busy = True
        self.main.toast("Testing speed, this can take a minute..." if action == "bench" else "Working...")

        def done(r):
            self.busy = False
            self.main.toast(r[1])
            self.main.poll()
        self.main.run(lambda: core.ai_action(action, model), done)
        self.main.poll()


class PhonePage(Page):
    def __init__(self, main):
        super().__init__(main, "Phone", "Scan once per phone, then in Chrome choose menu > Add to Home screen. "
                                        "The phone gets the full dashboard and can control this PC with the PIN.")
        self.qr1, self.qr2 = QR(), QR()
        c1 = Card("On your Wi-Fi")
        c1.lay.addWidget(self.qr1, 0, Qt.AlignHCenter)
        self.url1 = c1.add(lab("", "url", wrap=True, select=True))
        b = QHBoxLayout()
        b.addWidget(btn("Copy link", None, lambda: self.copy(self.url1.text())))
        b.addStretch(1)
        c1.lay.addLayout(b)
        c2 = Card("Away from home (Tailscale)")
        self.ts_box = QWidget()
        tv = QVBoxLayout(self.ts_box)
        tv.setContentsMargins(0, 0, 0, 0)
        tv.addWidget(self.qr2, 0, Qt.AlignHCenter)
        self.url2 = lab("", "url", wrap=True, select=True)
        tv.addWidget(self.url2)
        c2.add(self.ts_box)
        self.ts_help = c2.add(lab("Install Tailscale on this PC and your phone and sign in to the same account. "
                                  "A second QR code appears here, and it works from anywhere.", "mut", wrap=True))
        c2.lay.addStretch(1)
        self.row(c1, c2)

        pin = Card("Control PIN", "unlocks power buttons and ending apps on the phone")
        self.v.addWidget(pin)
        h = QHBoxLayout()
        self.pin = lab("", "pin")
        f = QFont(UI_FONT)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 6)
        self.pin.setFont(f)
        h.addWidget(self.pin)
        h.addStretch(1)
        self.show_b = btn("Show", None, self.toggle_pin)
        h.addWidget(self.show_b)
        pin.lay.addLayout(h)
        h = QHBoxLayout()
        self.new = QLineEdit()
        self.new.setPlaceholderText("New PIN (4-12 digits)")
        self.new.setEchoMode(QLineEdit.EchoMode.Password)
        self.new.setMaxLength(12)
        self.new.returnPressed.connect(self.change_pin)
        h.addWidget(self.new, 1)
        h.addWidget(btn("Change PIN", "primary", self.change_pin))
        pin.lay.addLayout(h)
        self.shown = False

        ph = Card("Paired phones", "")
        self.v.addWidget(ph)
        self.phones = ph.add(lab("", wrap=True))
        ph.add(lab("Phones stay paired until you unpair them. Unpairing makes every phone scan a new QR code.", "note", wrap=True))
        h = QHBoxLayout()
        h.addWidget(btn("Unpair all phones", "danger", self.unpair))
        h.addStretch(1)
        ph.lay.addLayout(h)
        self.server = lab("", "note", wrap=True)
        self.v.addWidget(self.server)
        self.v.addStretch(1)
        self.refresh()

    def refresh(self):
        u1 = core.phone_url()
        self.qr1.set(u1)
        self.url1.setText(u1)
        ts = core.tailscale_ip()
        self.ts_box.setVisible(bool(ts))
        self.ts_help.setVisible(not ts)
        if ts:
            u2 = core.phone_url(ts)
            self.qr2.set(u2)
            self.url2.setText(u2)
        self.pin.setText(core.CFG["pin"] if self.shown else "•" * len(core.CFG["pin"]))
        self.server.setText("Phone server: listening on port {}.".format(core.PORT) if core.SERVER["up"]
                            else "Phone access is off. " + core.SERVER["error"])

    def showEvent(self, e):
        self.refresh()
        super().showEvent(e)

    def copy(self, text):
        QApplication.clipboard().setText(text)
        self.main.toast("Link copied")

    def toggle_pin(self):
        self.shown = not self.shown
        self.show_b.setText("Hide" if self.shown else "Show")
        self.refresh()

    def change_pin(self):
        ok, msg = core.set_pin(self.new.text())
        self.main.toast(msg)
        if ok:
            self.new.clear()
            self.refresh()

    def unpair(self):
        if self.main.confirm("Unpair all phones?", "Every phone will need to scan the new QR code again.", "Unpair"):
            core.reset_pairing()
            self.refresh()
            self.main.toast("All phones unpaired. Scan the new QR code to pair again.")

    def update_stats(self, s):
        if not self.isVisible():
            return
        items = sorted(core.PHONES.items(), key=lambda kv: -kv[1]["seen"])
        self.phones.setText("\n".join("{}  ·  {}  ·  {}".format(v["device"], ip, ago(v["seen"])) for ip, v in items)
                            or "No phones have checked in since PC Monitor started.")


class SettingsPage(Page):
    def __init__(self, main):
        super().__init__(main, "Settings", "")
        c = Card("Startup and tray")
        self.v.addWidget(c)
        self.auto = c.add(QCheckBox("Start with Windows (opens quietly in the tray)"))
        self.auto.setEnabled(os.name == "nt")
        self.tray = c.add(QCheckBox("Keep running in the tray when I close the window"))
        self.notify = c.add(QCheckBox("Show a pop-up when something is critical (too hot, power limit, memory full)"))
        self.sync()
        self.auto.toggled.connect(self.set_auto)
        self.tray.toggled.connect(lambda on: self.save("close_to_tray", on))
        self.notify.toggled.connect(lambda on: self.save("notify", on))

        s = Card("Sensors")
        self.v.addWidget(s)
        self.s_nv = s.kv("NVIDIA driver")
        self.s_lhm = s.kv("LibreHardwareMonitor")
        self.s_ai = s.kv("Ollama")
        s.add(lab("CPU temperature/power and AMD or Intel graphics come from LibreHardwareMonitor. Run it as "
                  "administrator and turn on Options > Remote Web Server.", "note", wrap=True))

        a = Card("About")
        self.v.addWidget(a)
        a.kv("Version").setText("PC Monitor " + core.VERSION)
        a.kv("Phone server port").setText(str(core.PORT))
        a.add(lab("Settings file: " + core.cfg_file(), "note", wrap=True, select=True))
        self.v.addStretch(1)

    def sync(self):
        for box, val in ((self.auto, core.autostart_enabled()), (self.tray, core.CFG["close_to_tray"]),
                         (self.notify, core.CFG["notify"])):
            box.blockSignals(True)
            box.setChecked(bool(val))
            box.blockSignals(False)

    def set_auto(self, on):
        try:
            core.set_autostart(on)
            self.main.toast("PC Monitor will start with Windows" if on else "PC Monitor won't start with Windows")
        except Exception as e:
            self.main.toast("Couldn't change that: {}".format(e))
        self.sync()

    def save(self, key, on):
        core.CFG[key] = bool(on)
        core.save_cfg()

    def showEvent(self, e):
        self.sync()
        super().showEvent(e)

    def update_stats(self, s):
        if not self.isVisible():
            return
        self.s_nv.setText("connected" if core.GPU else "not found")
        self.s_lhm.setText("connected" if core._lhm["data"] else "not running")
        self.s_ai.setText("running" if s["ai"].get("up") else "not running")


# ---------------- window chrome ----------------
class TitleBar(QFrame):
    def __init__(self, win):
        super().__init__()
        self.setObjectName("titlebar")
        self.setFixedHeight(38)
        h = QHBoxLayout(self)
        h.setContentsMargins(12, 0, 0, 0)
        h.setSpacing(8)
        ic = QLabel()
        ic.setPixmap(APP_ICON.pixmap(18, 18))
        h.addWidget(ic)
        h.addWidget(lab("PC MONITOR", "appname"))
        h.addWidget(lab("v" + core.VERSION, "small"))
        h.addStretch(1)
        self.live = lab("● Live")
        h.addWidget(self.live)
        h.addSpacing(10)
        self.set_live(True)
        pw = self._b(GLYPH["power"], "Power")
        self.menu = QMenu(pw)
        for text, act in (("Lock", "lock"), ("Sleep", "sleep"), ("Restart", "restart"), ("Shut down", "shutdown"),
                          (None, None), ("Cancel shutdown", "cancel")):
            if text is None:
                self.menu.addSeparator()
            else:
                self.menu.addAction(text).triggered.connect(lambda _=False, a=act: win.do_power(a))
        pw.setMenu(self.menu)
        self._b(GLYPH["min"], "Minimize", win.showMinimized)
        self.mx = self._b(GLYPH["max"], "Maximize", win.toggle_max)
        self._b(GLYPH["close"], "Close", win.close).setObjectName("tbclose")

    def _b(self, glyph, tip, cb=None):
        b = QPushButton(glyph)
        b.setObjectName("tb")
        b.setToolTip(tip)
        b.setFocusPolicy(Qt.NoFocus)
        if cb:
            b.clicked.connect(cb)
        self.layout().addWidget(b)
        return b

    def set_live(self, ok):
        self.live.setText("● Live" if ok else "● Offline")
        self.live.setStyleSheet("color:{};font-weight:600;font-size:9pt;".format(BASE["ok"] if ok else BASE["crit"]))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and not self.window().isMaximized():
            self.window().windowHandle().startSystemMove()

    def mouseDoubleClickEvent(self, e):
        self.window().toggle_max()


class Toast(QLabel):
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("toast")
        self.hide()
        self.t = QTimer(self)
        self.t.setSingleShot(True)
        self.t.timeout.connect(self.hide)

    def show_msg(self, text):
        self.setText(text)
        self.adjustSize()
        self.place()
        self.show()
        self.raise_()
        self.t.start(4000)

    def place(self):
        p = self.parentWidget()
        self.move((p.width() - self.width()) // 2, p.height() - self.height() - 26)


class Bridge(QObject):
    """Carries results from background threads back to the window thread."""
    stats = Signal(object)
    done = Signal(object, object)


NAV = [("Home", "Home", HomePage), ("Graphics", "Graphics", GraphicsPage), ("Processor", "Processor", ProcessorPage),
       ("Memory", "Memory and drives", MemoryPage), ("Apps", "Apps", AppsPage), ("AI", "Local AI", AIPage),
       ("Phone", "Phone and PIN", PhonePage), ("Settings", "Settings", SettingsPage)]


class Main(QWidget):
    EDGE = 6

    def __init__(self):
        super().__init__()
        self.setObjectName("frame")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        self.setWindowTitle("PC Monitor")
        self.setWindowIcon(APP_ICON)
        self.setMouseTracking(True)
        self.resize(1240, 820)
        self.setMinimumSize(1020, 660)
        self.tray, self.quitting, self.told_tray, self.notified = None, False, False, {}
        self.polling = False
        self.bridge = Bridge()
        self.bridge.stats.connect(self.on_stats)
        self.bridge.done.connect(lambda cb, res: cb(res))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(self.EDGE, self.EDGE, self.EDGE, self.EDGE)
        self.outer = outer
        self.root = QFrame()
        self.root.setObjectName("root")
        outer.addWidget(self.root)
        rl = QVBoxLayout(self.root)
        rl.setContentsMargins(1, 1, 1, 1)
        rl.setSpacing(0)
        self.tb = TitleBar(self)
        rl.addWidget(self.tb)
        body = QHBoxLayout()
        body.setSpacing(0)
        rl.addLayout(body, 1)

        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(210)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(0, 16, 0, 14)
        sv.setSpacing(2)
        self.stack = QStackedWidget()
        body.addWidget(side)
        body.addWidget(self.stack, 1)
        self.group = QButtonGroup(self)
        self.pages, self.navb = {}, {}
        for key, text, cls in NAV:
            if key == "Phone":
                sv.addStretch(1)
            b = QPushButton(text)
            b.setObjectName("nav")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self.go(k))
            self.group.addButton(b)
            sv.addWidget(b)
            page = cls(self)
            self.stack.addWidget(page)
            self.pages[key], self.navb[key] = page, b
        sv.addSpacing(10)
        self.side_note = lab("", "small", wrap=True)
        self.side_note.setContentsMargins(18, 0, 12, 0)
        sv.addWidget(self.side_note)
        self.go("Home")

        self.toast_w = Toast(self.root)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(2000)
        QTimer.singleShot(50, self.poll)

    # -- navigation / window --
    def go(self, key):
        self.navb[key].setChecked(True)
        self.stack.setCurrentWidget(self.pages[key])

    def bring_front(self):
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def toggle_max(self):
        self.showNormal() if self.isMaximized() else self.showMaximized()

    def changeEvent(self, e):
        if e.type() == QEvent.Type.WindowStateChange:
            m = 0 if self.isMaximized() else self.EDGE
            self.outer.setContentsMargins(m, m, m, m)
            self.tb.mx.setText(GLYPH["restore"] if self.isMaximized() else GLYPH["max"])
            self.tb.mx.setToolTip("Restore" if self.isMaximized() else "Maximize")
        super().changeEvent(e)

    def resizeEvent(self, e):
        if self.toast_w.isVisible():
            self.toast_w.place()
        super().resizeEvent(e)

    def _edges(self, pos):
        if self.isMaximized():
            return None
        m, x, y, w, h = self.EDGE + 2, pos.x(), pos.y(), self.width(), self.height()
        found = [e for e, hit in ((Qt.LeftEdge, x < m), (Qt.RightEdge, x > w - m),
                                  (Qt.TopEdge, y < m), (Qt.BottomEdge, y > h - m)) if hit]
        if not found:
            return None
        edges = found[0]
        for e in found[1:]:
            edges = edges | e
        return edges, found

    def mouseMoveEvent(self, e):
        r = self._edges(e.position().toPoint())
        if not r:
            self.unsetCursor()
            return
        f = r[1]
        horiz = Qt.LeftEdge in f or Qt.RightEdge in f
        vert = Qt.TopEdge in f or Qt.BottomEdge in f
        if horiz and vert:
            diag = (Qt.LeftEdge in f) == (Qt.TopEdge in f)
            self.setCursor(Qt.SizeFDiagCursor if diag else Qt.SizeBDiagCursor)
        else:
            self.setCursor(Qt.SizeHorCursor if horiz else Qt.SizeVerCursor)

    def mousePressEvent(self, e):
        r = self._edges(e.position().toPoint())
        if r and e.button() == Qt.LeftButton:
            self.windowHandle().startSystemResize(r[0])

    def closeEvent(self, e):
        if not self.quitting and core.CFG.get("close_to_tray") and self.tray:
            e.ignore()
            self.hide()
            if not self.told_tray:
                self.told_tray = True
                self.tray.showMessage("PC Monitor is still running",
                                      "It's in the tray so your phone stays connected. Right-click the icon to quit.",
                                      QSystemTrayIcon.MessageIcon.Information, 4000)
            return
        e.accept()
        self.quit()

    def quit(self):
        self.quitting = True
        if self.tray:
            self.tray.hide()
        QApplication.quit()

    # -- helpers for pages --
    def toast(self, text):
        self.toast_w.show_msg(str(text))

    def confirm(self, title, text, ok):
        m = QMessageBox(self)
        m.setWindowTitle(title)
        m.setText("<b>{}</b>".format(title))
        m.setInformativeText(text)
        yes = m.addButton(ok, QMessageBox.ButtonRole.AcceptRole)
        yes.setProperty("kind", "danger")
        m.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        m.exec()
        return m.clickedButton() is yes

    def run(self, fn, cb):
        def work():
            try:
                res = fn()
            except Exception as ex:
                res = (False, "Error: {}".format(str(ex)[:150]))
            self.bridge.done.emit(cb, res)
        threading.Thread(target=work, daemon=True).start()

    def do_power(self, act):
        if act in ("sleep", "restart", "shutdown"):
            word = {"sleep": "Sleep", "restart": "Restart", "shutdown": "Shut down"}[act]
            note = "Your PC will go to sleep now." if act == "sleep" else "This happens in 10 seconds. Use Cancel shutdown to stop it."
            if not self.confirm(word + " the PC?", note, word):
                return
        self.toast(core.power(act)[1])

    # -- live data --
    def poll(self):
        if self.polling:
            return
        self.polling = True

        def work():
            try:
                s = core.get_stats()
            except Exception:
                s = None
            self.polling = False
            self.bridge.stats.emit(s)
        threading.Thread(target=work, daemon=True).start()

    def on_stats(self, s):
        self.tb.set_live(s is not None)
        if s is None:
            return
        b = s["build"]
        brand = b["gpu"].get("brand", "generic") if b.get("ready") else P["brand"]
        if brand != P["brand"]:
            P.update(BRANDS.get(brand, BRANDS["generic"]))
            P["brand"] = brand
            QApplication.instance().setStyleSheet(qss())
        for page in self.pages.values():
            try:
                page.update_stats(s)
            except Exception as ex:
                core.log("page update failed: {}".format(ex))
        self.side_note.setText(("Phone server on port {}".format(core.PORT) if core.SERVER["up"] else "Phone access off")
                               + "\n" + s["host"])
        g = s["gpu"]
        if self.tray:
            self.tray.setToolTip("PC Monitor\nCPU {:.0f}%{}\nRAM {:.0f}%".format(
                s["cpu"], "\nGPU {}%".format(g["load"]) if g and g["load"] is not None else "", s["ram"]))
            if core.CFG.get("notify"):
                now = time.time()
                for a in s["alerts"]:
                    k = re.sub(r"[\d.]+", "", a["msg"])
                    if a["level"] == "crit" and now - self.notified.get(k, 0) > 120 and not self.isActiveWindow():
                        self.notified[k] = now
                        self.tray.showMessage("PC Monitor alert", a["msg"], QSystemTrayIcon.MessageIcon.Warning, 6000)


# ---------------- startup ----------------
def icon_pixmap(size):
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    k = size / 64.0
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#0f1115"))
    p.drawRoundedRect(QRectF(0, 0, size, size), 14 * k, 14 * k)
    p.setBrush(QColor("#4ade80"))
    p.drawEllipse(QRectF(6 * k, 6 * k, 52 * k, 52 * k))
    p.setBrush(QColor("#0f1115"))
    for x, y in ((18, 36), (29, 26), (40, 16)):
        p.drawRect(QRectF(x * k, y * k, 6 * k, (48 - y) * k))
    p.end()
    return pm


def setup_fonts():
    global TITLE_FONT, UI_FONT, ICON_FONT, GLYPH
    here = os.path.dirname(os.path.abspath(__file__))
    for d in {getattr(sys, "_MEIPASS", here), here, os.path.dirname(os.path.abspath(sys.argv[0]))}:
        for f in glob.glob(os.path.join(d, "fonts", "*.ttf")) + glob.glob(os.path.join(d, "fonts", "*.otf")):
            QFontDatabase.addApplicationFont(f)
    fams = set(QFontDatabase.families())
    TITLE_FONT = next((f for f in ("Orbitron", "Arial Black", "Impact", "Segoe UI Black") if f in fams), TITLE_FONT)
    UI_FONT = "Segoe UI" if "Segoe UI" in fams else QApplication.font().family()
    ICON_FONT = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in fams), None)
    if ICON_FONT:
        GLYPH = {"min": "", "max": "", "restore": "", "close": "", "power": ""}


def main():
    global APP_ICON
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PCMonitor.App.1")  # own taskbar icon
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName("PC Monitor")
    app.setQuitOnLastWindowClosed(False)

    # only one copy: a second launch just brings the first window forward
    name = "PCMonitor-single-instance"
    sock = QLocalSocket()
    sock.connectToServer(name)
    if sock.waitForConnected(400):
        sock.write(b"show")
        sock.flush()
        sock.waitForBytesWritten(400)
        return 0
    QLocalServer.removeServer(name)
    inst = QLocalServer()
    inst.listen(name)

    setup_fonts()
    APP_ICON = QIcon()
    for sz in (16, 20, 24, 32, 48, 64, 128, 256):
        APP_ICON.addPixmap(icon_pixmap(sz))
    app.setWindowIcon(APP_ICON)
    app.setFont(QFont(UI_FONT, 10))
    core.start()
    app.setStyleSheet(qss())

    win = Main()
    if QSystemTrayIcon.isSystemTrayAvailable():
        tray = QSystemTrayIcon(APP_ICON)
        menu = QMenu()
        menu.addAction("Open PC Monitor").triggered.connect(win.bring_front)
        menu.addAction("Phone and PIN").triggered.connect(lambda: (win.go("Phone"), win.bring_front()))
        menu.addSeparator()
        menu.addAction("Quit").triggered.connect(win.quit)
        tray.setContextMenu(menu)
        tray.activated.connect(lambda r: win.bring_front() if r in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick) else None)
        tray.setToolTip("PC Monitor")
        tray.show()
        win.tray, win.tray_menu = tray, menu
    inst.newConnection.connect(lambda: (inst.nextPendingConnection(), win.bring_front()))

    if core.CFG.get("first_run"):
        win.go("Phone")
    if "--tray" in sys.argv and win.tray:
        if not core.SERVER["up"]:
            win.tray.showMessage("PC Monitor: phone access is off", core.SERVER["error"], QSystemTrayIcon.MessageIcon.Warning, 8000)
    else:
        win.show()
        if not core.SERVER["up"]:
            QTimer.singleShot(600, lambda: QMessageBox.warning(win, "Phone access is off", core.SERVER["error"]))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
