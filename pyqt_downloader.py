import sys
import os
import gc
import time
from collections import OrderedDict
import threading
import re
import subprocess
import json
import math
import logging
import logging.handlers
import tempfile
import textwrap
import contextlib
import shutil
import uuid
import traceback
import faulthandler
from collections import deque


def _fast_preimport_ipc_handoff() -> bool:
    """Wake an already-running BrassFork instance BEFORE importing PyQt6 (~15-25 ms)."""
    if __name__ != "__main__":
        return False
    ipc_path = os.path.expanduser("~/.brassfork_ipc.json")
    if not os.path.isfile(ipc_path):
        return False
    try:
        with open(ipc_path, "r", encoding="utf-8") as fh:
            meta = json.load(fh)
        port = int(meta.get("port", 0))
        token = str(meta.get("token", ""))
        if not port or not token:
            return False
        sources = []
        argv_items = list(sys.argv[1:])
        skip_next = False
        for idx, raw in enumerate(argv_items):
            if skip_next:
                skip_next = False
                continue
            arg = str(raw or "").strip().strip('"').strip("'")
            if not arg:
                continue
            if arg == "--create-torrent" and idx + 1 < len(argv_items):
                target = str(argv_items[idx + 1] or "").strip().strip('"').strip("'")
                if target:
                    sources.append("__CREATE_TORRENT__:" + os.path.normpath(target))
                skip_next = True
                continue
            if arg.startswith("--create-torrent="):
                target = arg.split("=", 1)[1].strip().strip('"').strip("'")
                if target:
                    sources.append("__CREATE_TORRENT__:" + os.path.normpath(target))
                continue
            if arg.startswith("-"):
                continue
            low = arg.lower()
            if low.startswith("magnet:?") or low.endswith(".torrent") or low.startswith(("http://", "https://")):
                sources.append(arg)
        import socket as _sock
        payload = (json.dumps({"token": token, "sources": sources or ["__ACTIVATE__"]}) + "\n").encode("utf-8")
        with _sock.create_connection(("127.0.0.1", port), timeout=0.06) as conn:
            conn.settimeout(0.08)
            conn.sendall(payload)
            reply = conn.recv(64)
        return reply.strip().startswith(b"OK")
    except Exception:
        return False


if _fast_preimport_ipc_handoff():
    sys.exit(0)

LOG_PATH = os.path.expanduser("~/.silverspoon.log")
CRASH_LOG_PATH = os.path.expanduser("~/.silverspoon_crash.log")
# Rotate so the log can't grow without bound: 1 MB per file, 5 backups
# (.silverspoon.log.1 ... .5). delay=True avoids creating an empty log.
logging.basicConfig(
    handlers=[logging.handlers.RotatingFileHandler(
        LOG_PATH, maxBytes=1_000_000, backupCount=5,
        encoding='utf-8', delay=True)],
    level=logging.ERROR,
    format='%(asctime)s - %(levelname)s - %(message)s'
)

try:
    if os.path.isfile(CRASH_LOG_PATH) and os.path.getsize(CRASH_LOG_PATH) > 2 * 1024 * 1024:
        with open(CRASH_LOG_PATH, "rb") as _rf:
            _rf.seek(-256 * 1024, os.SEEK_END)
            _tail = _rf.read()
        with open(CRASH_LOG_PATH, "wb") as _wf:
            _wf.write(_tail)
    _crash_fh = open(CRASH_LOG_PATH, "a", encoding="utf-8")
    faulthandler.enable(file=_crash_fh, all_threads=True)
except Exception:
    _crash_fh = None


def _is_error_popup_suppressed():
    try:
        sp = os.path.expanduser("~/.silverspoon_settings.json")
        if os.path.exists(sp):
            with open(sp, "r", encoding="utf-8") as sf:
                return bool(json.load(sf).get("suppress_error_popups", False))
    except Exception:
        pass
    return False


def _set_error_popup_suppressed(flag=True):
    try:
        sp = os.path.expanduser("~/.silverspoon_settings.json")
        data = {}
        if os.path.exists(sp):
            with open(sp, "r", encoding="utf-8") as sf:
                data = json.load(sf)
        data["suppress_error_popups"] = bool(flag)
        with open(sp, "w", encoding="utf-8") as sf:
            json.dump(data, sf, indent=4)
    except Exception:
        pass


def _log_unhandled_exception(exc_type, exc_value, exc_tb, context="Unhandled exception", show_dialog=False):
    if issubclass(exc_type, KeyboardInterrupt):
        return
    tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    logging.error("%s:\n%s", context, tb_text)
    try:
        with open(CRASH_LOG_PATH, "a", encoding="utf-8") as cf:
            cf.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} {context} ---\n{tb_text}\n")
    except Exception:
        pass
    if not show_dialog or _is_error_popup_suppressed():
        return
    try:
        from PyQt6.QtWidgets import QApplication, QMessageBox, QCheckBox
        app = QApplication.instance()
        if app is not None and threading.current_thread() is threading.main_thread():
            box = QMessageBox()
            box.setIcon(QMessageBox.Icon.Critical)
            box.setWindowTitle("BrassFork Error")
            box.setText(
                f"BrassFork hit an unexpected error:\n\n{exc_type.__name__}: {exc_value}\n\n"
                f"Full details were saved to:\n{CRASH_LOG_PATH}"
            )
            cb = QCheckBox("Don't warn me again")
            box.setCheckBox(cb)
            try:
                box.exec()
                checked = cb.isChecked()
            finally:
                box.setParent(None)
                box.deleteLater()
            if checked:
                _set_error_popup_suppressed(True)
    except Exception:
        pass


# Non-fatal Qt/Python exceptions log silently to ~/.silverspoon_crash.log without interrupting startup
sys.excepthook = lambda t, v, tb: _log_unhandled_exception(t, v, tb, "Unhandled exception", show_dialog=False)
if hasattr(threading, "excepthook"):
    threading.excepthook = lambda args: _log_unhandled_exception(
        args.exc_type, args.exc_value, args.exc_traceback, f"Thread crash ({args.thread.name})", show_dialog=False
    )

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QTextEdit, QPlainTextEdit, QListWidget, QTreeWidget,
    QTreeWidgetItem, QHeaderView, QColorDialog, QFileDialog, QAbstractItemView,
    QCheckBox, QDialog, QFormLayout, QSpinBox, QDoubleSpinBox, QDialogButtonBox,
    QMessageBox, QInputDialog, QMenu, QStyledItemDelegate,
    QComboBox, QFrame, QGridLayout, QProgressBar, QSizePolicy,
    QDateEdit, QRadioButton, QButtonGroup, QGroupBox,
    QDockWidget, QTabWidget, QBoxLayout, QSystemTrayIcon, QScrollArea, QSplitter
)
from PyQt6.QtGui import (
    QAction, QActionGroup, QDesktopServices, QIcon, QImage, QImageReader, QPixmap, QPixmapCache, QColor, QBrush, 
    QKeySequence, QPalette, QPainter, QLinearGradient, QPen, QFont,
    QPainterPath
)
from PyQt6.QtCore import (
    Qt, QTimer, QUrl, QEvent, QEventLoop, QRect, QRectF, QSize, QPoint, QPointF, QDate,
    QBuffer, QByteArray, QIODevice, QThread, pyqtSignal, pyqtProperty, QLockFile, QPropertyAnimation, QEasingCurve
)
from theme_styles import DARK_THEME_QSS, LIGHT_THEME_QSS
import layout_manager
import queue_manager
from title_bar import (
    CustomTitleBar, FramelessResizeHelper, ThemedModalDialog, ThemedInfoDialog,
    dispose_dialog, build_titlebar_menubar_qss,
    TopMenuBackdropCoordinator, WindowAnimator, install_menu_fade,
)
from theme_manager import (
    BUILTIN_THEMES, get_active_theme, set_active_theme,
    list_theme_names, resolve_theme, invalidate_theme_cache,
    get_bundled_themes_dir, get_user_themes_dir, parse_color_rgba,
    has_custom_background_paint,
)

def _qcolor(value, fallback="#ffffff", alpha_override=None):
    r, g, b, a = parse_color_rgba(value, parse_color_rgba(fallback))
    if alpha_override is not None:
        a = max(0, min(255, int(alpha_override)))
    return QColor(r, g, b, a)

class LiveSpeedGraph(QWidget):
    _ARROW_KEYS = {
        Qt.Key.Key_Up: "up",
        Qt.Key.Key_Down: "down",
        Qt.Key.Key_Left: "left",
        Qt.Key.Key_Right: "right",
    }

    def __init__(self, max_points=30, parent=None):
        super().__init__(parent)
        self.history = deque([0.0] * max_points, maxlen=max_points)
        self.setMinimumHeight(34)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, False)
        # ClickFocus so Tab navigation and app hotkeys are never intercepted unless clicked
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._downloads_active = False
        self._runner = None
        self._paint_telemetry_runner = None
        self._runner_timer = QTimer(self)
        self._runner_timer.setInterval(16)
        self._runner_timer.timeout.connect(self._on_runner_tick)
        self._last_tick_time = 0.0

    def add_sample(self, speed_mb):
        val = float(speed_mb)
        self.history.append(val)
        if val > 0.0:
            self.set_downloads_active(True)
        self.update()

    def set_downloads_active(self, active: bool):
        active = bool(active)
        self._downloads_active = active
        if active and self._runner is not None and self._runner.is_active:
            self._runner_timer.stop()
            self._runner.disarm()
            if self.hasFocus():
                self.clearFocus()
            self.update()

    def _ensure_runner(self):
        if self._runner is None:
            from telemetry_runner import TelemetryRunnerEngine, paint_telemetry_runner
            self._runner = TelemetryRunnerEngine()
            self._paint_telemetry_runner = paint_telemetry_runner
        return self._runner

    def _can_play_runner(self) -> bool:
        return not self._downloads_active

    def _on_runner_tick(self):
        if not self._can_play_runner() or self._runner is None or not self._runner.needs_tick:
            self._runner_timer.stop()
            return
        now = time.perf_counter()
        dt = now - self._last_tick_time if self._last_tick_time > 0.0 else 0.016
        self._last_tick_time = now
        self._runner.step(dt)
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._can_play_runner():
            # Stay completely invisible on click; runner only reveals on an arrow key press
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            if self._runner is not None and self._runner.state == "game_over":
                self._runner.handle_arrow_press("up")
                if self._runner.needs_tick and not self._runner_timer.isActive():
                    self._last_tick_time = time.perf_counter()
                    self._runner_timer.start()
                self.update()
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        # Never intercept modified shortcuts (Ctrl+Shift+L, Ctrl+V, Alt+..., etc.)
        if event.modifiers() != Qt.KeyboardModifier.NoModifier or not self._can_play_runner():
            super().keyPressEvent(event)
            return

        key = event.key()
        if key == Qt.Key.Key_Escape and self._runner is not None and self._runner.is_active:
            self._runner_timer.stop()
            self._runner.disarm()
            self.clearFocus()
            self.update()
            event.accept()
            return

        if key == Qt.Key.Key_M and self._runner is not None and self._runner.is_active and not event.isAutoRepeat():
            self._runner.toggle_mute()
            self.update()
            event.accept()
            return

        direction = self._ARROW_KEYS.get(key)
        if direction is not None:
            if not event.isAutoRepeat() or direction == "down":
                self._ensure_runner().handle_arrow_press(direction)
                if self._runner.needs_tick and not self._runner_timer.isActive():
                    self._last_tick_time = time.perf_counter()
                    self._runner_timer.start()
                self.update()
            event.accept()
            return

        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.isAutoRepeat():
            super().keyReleaseEvent(event)
            return
        direction = self._ARROW_KEYS.get(event.key())
        if direction is not None and self._runner is not None and self._runner.is_active:
            self._runner.handle_arrow_release(direction)
            event.accept()
            return
        super().keyReleaseEvent(event)

    def focusOutEvent(self, event):
        if self._runner is not None and self._runner.is_active:
            self._runner_timer.stop()
            self._runner.disarm()
            self.update()
        super().focusOutEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = self.rect()
        w = float(rect.width())
        h = float(rect.height())

        if w <= 0 or h <= 0:
            return

        w_tokens = get_active_theme().get("widgets", {})
        window_bg = self.palette().color(QPalette.ColorRole.Window)
        is_dark = window_bg.lightness() < 128

        # Draw subtle frame background
        bg_col = _qcolor(w_tokens.get("speed_graph_bg"), "#0a0c10" if is_dark else "#f1f5f9")
        border_col = _qcolor(w_tokens.get("speed_graph_border"), "#222731" if is_dark else "#cbd5e1")
        painter.setPen(QPen(border_col, 1))
        painter.setBrush(QBrush(bg_col))
        painter.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), 2, 2)

        # Render Knight-with-a-Fork pixel Easter egg when armed/playing on an idle flatline
        if self._runner is not None and self._runner.is_active and self._can_play_runner():
            self._paint_telemetry_runner(painter, rect, self._runner, is_dark)
            return

        data = list(self.history)
        n = len(data)
        if n < 2:
            return

        max_val = max(data)
        if max_val <= 0.05:
            max_val = 1.0  # baseline scale
        else:
            max_val = max_val * 1.25  # 25% headroom

        top_padding = 4.0
        bottom_padding = 4.0
        draw_h = h - top_padding - bottom_padding

        step_x = (w - 2.0) / (n - 1)
        points = []
        for i, val in enumerate(data):
            px = 1.0 + i * step_x
            ratio = min(1.0, max(0.0, val / max_val))
            py = (h - bottom_padding) - (ratio * draw_h)
            points.append(QPointF(px, py))

        # Filled area underneath the graph line
        fill_path = QPainterPath()
        fill_path.moveTo(points[0].x(), h - 1.0)
        for pt in points:
            fill_path.lineTo(pt)
        fill_path.lineTo(points[-1].x(), h - 1.0)
        fill_path.closeSubpath()

        grad = QLinearGradient(0, 0, 0, h)
        line_hex = w_tokens.get("speed_graph_line", "#3fb950" if is_dark else "#1a7f37")
        grad.setColorAt(0.0, _qcolor(line_hex, alpha_override=75 if is_dark else 60))
        grad.setColorAt(1.0, _qcolor(line_hex, alpha_override=5))
        line_color = _qcolor(line_hex, alpha_override=230)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(grad))
        painter.drawPath(fill_path)

        # Line on top
        line_path = QPainterPath()
        line_path.moveTo(points[0])
        for pt in points[1:]:
            line_path.lineTo(pt)

        painter.setPen(QPen(line_color, 1.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(line_path)


class ScheduleDot(QWidget):
    """Alt C — mini clock icon (20px). Hidden when disabled, hover shows
    the full schedule. Hands point to the window's start time so the icon
    itself is informational at a glance with a crisp, high-visibility outline."""

    clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(20, 20)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._armed_text = ""
        self._window_active = False
        self._start_hhmm = ""  # "HH:mm" 24h for hand angles

    def set_state(self, text: str, window_active: bool = False, start_hhmm: str = ""):
        self._armed_text = text or ""
        self._window_active = bool(window_active)
        self._start_hhmm = str(start_hhmm or "")
        armed = bool(self._armed_text)
        self.setVisible(armed)
        if armed:
            # Multi-line hover: schedule is the hero, state + action underneath
            state_line = "Window open • downloading" if self._window_active else "Waiting for window"
            tip = f"{self._armed_text}\n{state_line}\nClick to edit schedule"
            self.setToolTip(tip)
        else:
            self.setToolTip("")
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def paintEvent(self, event):
        if not self._armed_text:
            return
        import math
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        window_bg = self.palette().color(QPalette.ColorRole.Window)
        is_dark = window_bg.lightness() < 128
        rect = self.rect()
        cx = rect.width() / 2.0
        cy = rect.height() / 2.0

        w_tokens = get_active_theme().get("widgets", {})
        active_hex = w_tokens.get("clock_active", "#3fb950" if is_dark else "#1a7f37")
        idle_hex = w_tokens.get("clock_idle", "#58a6ff" if is_dark else "#0969da")

        # Outer subtle halo
        halo_col = _qcolor(
            active_hex if self._window_active else idle_hex,
            alpha_override=(35 if self._window_active else 30) if is_dark else (25 if self._window_active else 20),
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(halo_col))
        painter.drawEllipse(QRectF(cx - 9.5, cy - 9.5, 19, 19))

        # Distinct high-contrast outer bezel/outline
        r = 7.2  # dial radius
        face_fill = _qcolor(w_tokens.get("clock_face"), "#0d1117" if is_dark else "#ffffff")
        bezel_color = _qcolor(active_hex if self._window_active else idle_hex)

        painter.setBrush(QBrush(face_fill))
        bezel_pen = QPen(bezel_color, 1.6)
        painter.setPen(bezel_pen)
        painter.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))

        # Ticks at 12/3/6/9 — high-contrast crisp marks
        tick_col = _qcolor(w_tokens.get("clock_tick"), "rgba(139, 148, 158, 0.78)" if is_dark else "rgba(101, 109, 118, 0.75)")
        painter.setPen(QPen(tick_col, 1))
        # 12 o'clock
        painter.drawLine(QPointF(cx, cy - r + 1.2), QPointF(cx, cy - r + 3.0))
        # 3
        painter.drawLine(QPointF(cx + r - 1.2, cy), QPointF(cx + r - 3.0, cy))
        # 6
        painter.drawLine(QPointF(cx, cy + r - 1.2), QPointF(cx, cy + r - 3.0))
        # 9
        painter.drawLine(QPointF(cx - r + 1.2, cy), QPointF(cx - r + 3.0, cy))

        # Resolve hand angles from start time; fallback to 10:10 (readable V)
        try:
            hh_s, mm_s = self._start_hhmm.split(":")
            hh, mm = int(hh_s), int(mm_s)
        except Exception:
            hh, mm = 10, 10
            if self._start_hhmm == "" and self._armed_text:
                pass
        hh = max(0, min(23, hh))
        mm = max(0, min(59, mm))
        minute_angle_deg = mm * 6.0  # 0 at 12, clockwise
        hour_angle_deg = (hh % 12) * 30.0 + mm * 0.5

        def polar(angle_deg, length):
            a = math.radians(angle_deg)
            return cx + math.sin(a) * length, cy - math.cos(a) * length

        hand_col = _qcolor(w_tokens.get("clock_hand"), "#f0f6fc" if is_dark else "#1f2328")
        hand_active = _qcolor(active_hex)

        # Hour hand — bold, shorter
        hx, hy = polar(hour_angle_deg, 3.8)
        _pen = QPen(hand_active if self._window_active else hand_col, 1.6)
        _pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(_pen)
        painter.drawLine(QPointF(cx, cy), QPointF(hx, hy))

        # Minute hand — longer, crisp
        mx, my = polar(minute_angle_deg, 5.2)
        m_col = hand_col if not self._window_active else (QColor(180, 240, 195) if is_dark else QColor(35, 90, 45))
        _pen2 = QPen(m_col, 1.2)
        _pen2.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(_pen2)
        painter.drawLine(QPointF(cx, cy), QPointF(mx, my))

        # Center pin
        pin_fill = hand_active if self._window_active else bezel_color
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(pin_fill))
        painter.drawEllipse(QRectF(cx - 1.3, cy - 1.3, 2.6, 2.6))
        if is_dark:
            painter.setBrush(QBrush(QColor(255, 255, 255, 120)))
            painter.drawEllipse(QRectF(cx - 0.6, cy - 0.8, 1.0, 1.0))


_INDETERMINATE_PROGRESS_STATUSES = frozenset({
    "Starting...",
    "Solving CAPTCHA...",
    "Waiting for you to solve CAPTCHA",
    "Resolving Container...",
    "Fetching Metadata...",
    "Checking Files...",
})


def clamp_progress(value) -> float:
    """Clamp any percentage value strictly into [0.0, 100.0]."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return 0.0
    if v != v:  # NaN guard
        return 0.0
    return min(100.0, max(0.0, v))


def is_indeterminate_progress_status(status, progress: float = 0.0) -> bool:
    """Return True when the progress cell should display an animated sweeping bar."""
    if not isinstance(status, str):
        return False
    if status in _INDETERMINATE_PROGRESS_STATUSES or status.startswith("Waiting ("):
        return True
    if status in ("Extracting...", "Verifying...") and clamp_progress(progress) <= 0.0:
        return True
    return False


class ModernTaskDelegate(QStyledItemDelegate):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._status_color_cache = {}
        self._status_cache_theme_id = None

    def paint(self, painter: QPainter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        item = self.parent().itemFromIndex(index)
        col = index.column()
        rect = option.rect

        # Retrieve task progress and status data
        progress = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        status = item.data(1, Qt.ItemDataRole.UserRole) if item else ""
        if status is None:
            status = item.text(2) if item else ""

        # Column 0: Clean native render (no background tinting for maximum text clarity)
        if col == 0:
            pass

        # Column 2: Status Tag (Crisp subtle border, minimal rounding, theme-aware contrast)
        elif col == 2:
            status_text = item.text(2) if item else ""
            if status_text:
                is_error = "Error" in status_text or status_text in ("Contains Errors", "CAPTCHA Timeout", "Corrupt")
                is_done = status_text in ("Completed", "Completed ✓", "Extracted", "Verified")
                is_active = status_text in ("Downloading", "Active", "Extracting...", "Verifying...", "Solving CAPTCHA...", "Waiting for you to solve CAPTCHA", "Starting...")
                is_paused = status_text in ("Paused", "Pausing...", "Cancelled", "Extract Cancelled")

                # Detect if the app is currently running in dark or light mode based on window palette
                window_bg = option.palette.color(QPalette.ColorRole.Window)
                is_dark = window_bg.lightness() < 128

                w_tokens = get_active_theme().get("widgets", {})
                theme_id = id(w_tokens)
                if self._status_cache_theme_id != theme_id:
                    self._status_color_cache.clear()
                    self._status_cache_theme_id = theme_id
                if is_error:
                    status_kind = "error"
                elif is_done:
                    status_kind = "done"
                elif is_active:
                    status_kind = "active"
                elif is_paused:
                    status_kind = "paused"
                else:
                    status_kind = "idle"
                ckey = (status_kind, is_dark)
                cached_colors = self._status_color_cache.get(ckey)
                if cached_colors is not None:
                    bg_color, border_color, text_color = cached_colors
                else:
                    if is_dark:
                        if status_kind == "error":
                            key, bg_a, bd_a, fb, fb_t = "status_error", 32, 145, "#ef4444", "#fca5a5"
                        elif status_kind == "done":
                            key, bg_a, bd_a, fb, fb_t = "status_done", 28, 145, "#22c55e", "#86efac"
                        elif status_kind == "active":
                            key, bg_a, bd_a, fb, fb_t = "status_active", 28, 145, "#0ea5e9", "#7dd3fc"
                        elif status_kind == "paused":
                            key, bg_a, bd_a, fb, fb_t = "status_paused", 24, 130, "#eab308", "#fde047"
                        else:
                            key, bg_a, bd_a, fb, fb_t = "status_idle", 24, 90, "#64748b", "#cbd5e1"
                        base_hex = w_tokens.get(key, fb)
                        bg_color = _qcolor(base_hex, fb, alpha_override=bg_a)
                        border_color = _qcolor(base_hex, fb, alpha_override=bd_a)
                        text_color = _qcolor(w_tokens.get(f"{key}_text", fb_t), fb_t)
                    else:
                        if status_kind == "error":
                            bg_color = QColor(254, 242, 242)
                            border_color = _qcolor(w_tokens.get("status_error"), "#f87171")
                            text_color = _qcolor(w_tokens.get("status_error_text"), "#991b1b")
                        elif status_kind == "done":
                            bg_color = QColor(240, 253, 244)
                            border_color = _qcolor(w_tokens.get("status_done"), "#4ade80")
                            text_color = _qcolor(w_tokens.get("status_done_text"), "#166534")
                        elif status_kind == "active":
                            bg_color = QColor(240, 249, 255)
                            border_color = _qcolor(w_tokens.get("status_active"), "#38bdf8")
                            text_color = _qcolor(w_tokens.get("status_active_text"), "#075985")
                        elif status_kind == "paused":
                            bg_color = QColor(254, 252, 232)
                            border_color = _qcolor(w_tokens.get("status_paused"), "#facc15")
                            text_color = _qcolor(w_tokens.get("status_paused_text"), "#854d0e")
                        else:
                            bg_color = QColor(248, 250, 252)
                            border_color = _qcolor(w_tokens.get("status_idle"), "#cbd5e1")
                            text_color = _qcolor(w_tokens.get("status_idle_text"), "#334155")
                    self._status_color_cache[ckey] = (bg_color, border_color, text_color)

                tag_height = 18
                tag_y = rect.y() + (rect.height() - tag_height) / 2
                
                # Measure text width
                font = painter.font()
                font.setPointSize(9)
                font.setBold(True)
                painter.setFont(font)
                metrics = painter.fontMetrics()
                text_w = metrics.horizontalAdvance(status_text)

                # Clamp the pill to the column so it never overflows into the
                # next column; elide the label (e.g. "Solving CAPTCHA...") if it
                # doesn't fit the available width.
                max_tag_w = max(24, rect.width() - 6)
                tag_w = min(text_w + 12, max_tag_w)
                tag_rect = QRectF(rect.x() + 2, tag_y, tag_w, tag_height)

                painter.setBrush(QBrush(bg_color))
                painter.setPen(QPen(border_color, 1))
                painter.drawRoundedRect(tag_rect, 2, 2)

                elided = metrics.elidedText(
                    status_text, Qt.TextElideMode.ElideRight, int(tag_w) - 8)
                painter.setPen(text_color)
                painter.drawText(tag_rect, Qt.AlignmentFlag.AlignCenter, elided)
                painter.restore()
                return

        # Column 3: Progress Bar (Linear precision bar)
        elif col == 3:
            if progress is not None and isinstance(progress, (int, float)):
                bar_h = 14
                bar_y = rect.y() + (rect.height() - bar_h) / 2
                bar_w = rect.width() - 8
                bar_rect = QRectF(rect.x() + 4, bar_y, bar_w, bar_h)

                window_bg = option.palette.color(QPalette.ColorRole.Window)
                is_dark = window_bg.lightness() < 128

                w_tokens = get_active_theme().get("widgets", {})
                # Background trough
                trough_color = _qcolor(
                    w_tokens.get("progress_trough"),
                    "rgba(28, 34, 44, 0.55)" if is_dark else "#e2e8f0",
                )
                trough_border = _qcolor(
                    w_tokens.get("progress_trough_border"),
                    "rgba(45, 55, 70, 0.47)" if is_dark else "#cbd5e1",
                )

                painter.setPen(QPen(trough_border, 1))
                painter.setBrush(QBrush(trough_color))
                painter.drawRoundedRect(bar_rect, 2, 2)

                clamped_progress = clamp_progress(progress)
                indeterminate = is_indeterminate_progress_status(status, clamped_progress)

                # Active progress fill
                fill_w = max(0.0, bar_w * (clamped_progress / 100.0))
                if fill_w > 0:
                    fill_rect = QRectF(rect.x() + 4, bar_y, fill_w, bar_h)
                    
                    is_error = "Error" in status or status in ("Contains Errors", "Corrupt")
                    is_done = status in ("Completed", "Completed ✓", "Extracted", "Extract Cancelled", "Verified")
                    
                    # Progress bar stays standard neutral/blue fill, or emerald on complete;
                    # violet while extracting so it reads differently from a download.
                    if status in ("Extracting...", "Verifying..."):
                        g_start = _qcolor(w_tokens.get("progress_extract_start"), "#a78bfa" if is_dark else "#7c3aed")
                        g_end = _qcolor(w_tokens.get("progress_extract_end"), "#6d28d9" if is_dark else "#5b21b6")
                    elif is_done:
                        g_start = _qcolor(w_tokens.get("progress_done_start"), "#22c55e" if is_dark else "#16a34a")
                        g_end = _qcolor(w_tokens.get("progress_done_end"), "#15803d")
                    elif is_error:
                        # Muted slate fill on error so it doesn't scream red alongside the red error tag
                        g_start = _qcolor(w_tokens.get("progress_error_start"), "#64748b" if is_dark else "#94a3b8")
                        g_end = _qcolor(w_tokens.get("progress_error_end"), "#475569" if is_dark else "#64748b")
                    else:
                        g_start = _qcolor(w_tokens.get("progress_download_start"), "#38bdf8" if is_dark else "#0284c7")
                        g_end = _qcolor(w_tokens.get("progress_download_end"), "#1d4ed8" if is_dark else "#0369a1")

                    p_grad = QLinearGradient(fill_rect.topLeft(), fill_rect.bottomRight())
                    p_grad.setColorAt(0, g_start)
                    p_grad.setColorAt(1, g_end)

                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QBrush(p_grad))
                    painter.drawRoundedRect(fill_rect, 2, 2)

                # Animated sweeping loading bar for Turnstile/CAPTCHA/startup/metadata states
                if indeterminate and bar_w > 8:
                    painter.save()
                    painter.setClipRect(bar_rect)
                    sweep_w = max(24.0, bar_w * 0.34)
                    phase = (time.monotonic() * 0.95) % 1.0
                    sweep_x = bar_rect.x() - sweep_w + phase * (bar_w + sweep_w)
                    sweep_rect = QRectF(sweep_x, bar_y, sweep_w, bar_h)
                    if status in ("Extracting...", "Verifying..."):
                        s_mid = _qcolor(w_tokens.get("progress_extract_start"), "#a78bfa" if is_dark else "#7c3aed")
                    else:
                        s_mid = _qcolor(w_tokens.get("progress_download_start"), "#38bdf8" if is_dark else "#0284c7")
                    s_edge = QColor(s_mid.red(), s_mid.green(), s_mid.blue(), 0)
                    s_core = QColor(s_mid.red(), s_mid.green(), s_mid.blue(), 210 if fill_w <= 0 else 155)
                    s_grad = QLinearGradient(sweep_rect.left(), bar_y, sweep_rect.right(), bar_y)
                    s_grad.setColorAt(0.0, s_edge)
                    s_grad.setColorAt(0.35, s_core)
                    s_grad.setColorAt(0.65, s_core)
                    s_grad.setColorAt(1.0, s_edge)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QBrush(s_grad))
                    painter.drawRoundedRect(sweep_rect, 2, 2)
                    painter.restore()

                # Progress text (always clamped to [0.0, 100.0])
                if status == "Extracting...":
                    # 0 until the extractor reports (WinRAR never does).
                    prog_str = f"{clamped_progress:.1f}%" if clamped_progress > 0 else "Extracting..."
                elif indeterminate and clamped_progress <= 0:
                    if status == "Fetching Metadata...":
                        prog_str = "Metadata..."
                    elif status in ("Solving CAPTCHA...", "Waiting for you to solve CAPTCHA"):
                        prog_str = "Resolving..."
                    elif status == "Resolving Container...":
                        prog_str = "Resolving..."
                    elif status == "Verifying...":
                        prog_str = "Verifying..."
                    else:
                        prog_str = "Starting..."
                else:
                    prog_str = f"{clamped_progress:.1f}%" if status not in ("Extracted", "Extract Error") else "--"
                font = painter.font()
                font.setPointSize(8)
                font.setBold(True)
                painter.setFont(font)
                
                # Text contrast logic based on fill width
                if fill_w > bar_w * 0.4:
                    text_color = QColor("#ffffff")
                else:
                    text_color = QColor("#ffffff") if is_dark else QColor("#1e293b")
                    
                painter.setPen(text_color)
                painter.drawText(bar_rect, Qt.AlignmentFlag.AlignCenter, prog_str)
                painter.restore()
                return

        painter.restore()
        super().paint(painter, option, index)

ProgressBarDelegate = ModernTaskDelegate

from PyQt6.QtCore import QMetaObject, Q_ARG
from libtorrent_installer import (
    LibtorrentInstallWorker,
    activate_installed_libtorrent,
    get_libtorrent_status,
    is_libtorrent_installed,
    uninstall_libtorrent,
)
from torrent_inspector import TorrentInspectorPanel, StandalonePieceMapPanel
from download_backends import (
    ACTIVE_TRANSFER_STATUSES,
    BackendRegistry,
    HttpDownloadBackend,
    TorrentDownloadBackend,
    detect_backend_type,
)
from torrent_engine import (
    BATCH_ACTIVE_STATUSES,
    DEFAULT_SEED_RATIO_LIMIT,
    BATCH_COMPLETED_STATUSES,
    LoopbackIpcServer,
    TORRENT_ACTIVE_STATUSES,
    TorrentEngine,
    cleanup_empty_task_folder,
    compute_vpn_indicator_state,
    default_torrent_settings,
    format_torrent_speed,
    format_torrent_status,
    format_torrent_tooltip,
    get_torrent_state_dir,
    send_ipc_sources,
    get_windows_association_status,
    inspect_torrent_file,
    list_network_interfaces,
    open_windows_default_apps_settings,
    parse_torrent_display_name,
    get_windows_explorer_context_menu_status,
    register_windows_explorer_context_menu,
    register_windows_torrent_associations,
    extract_magnet_info_hash,
    resolve_existing_save_dir_from_info,
    resolve_post_process_status,
    sanitize_torrent_settings,
    unregister_windows_explorer_context_menu,
)
import torrent_creator
import datetime as _dt
import scheduler as offpeak
from ui_style import button_style
from providers import (
    needs_resolution, needs_form_resolution, resolve_form_link, ResolveError,
    filename_from_link, RESOLVER_HOSTS, download_resolved_directly,
    filename_from_content_disposition,
)
from segmented import SegmentedDownload, probe as probe_ranges, state_path as segment_state_path, MIN_SEGMENT

CURRENT_VERSION = "v1.0.4.1"
INTERNAL_BUILD_NUMBER = 87

# Download queue column definitions: (key, label, default_width, default_visible, common_bt_default)
QUEUE_COLUMNS = (
    ("filename", "Filename / Folder", 320, True, False),
    ("sel", "Sel", 38, True, False),
    ("status", "Status", 110, True, False),
    ("progress", "Progress", 110, True, False),
    ("speed", "Speed", 90, True, False),
    ("eta", "ETA", 80, True, False),
    ("size", "Size", 120, True, False),
    ("seeds", "Seeds", 85, False, True),
    ("peers", "Peers", 85, False, True),
    ("up_speed", "Up Speed", 95, False, True),
    ("ratio", "Ratio", 65, False, True),
    ("uploaded", "Uploaded", 95, False, False),
    ("availability", "Availability", 85, False, False),
    ("tracker", "Tracker", 180, False, False),
    ("save_path", "Save Path", 210, False, False),
    ("added_on", "Added On", 135, False, False),
    ("completed_on", "Completed On", 135, False, False),
    ("info_hash", "Info Hash", 145, False, False),
)
COMMON_BT_COLUMN_KEYS = tuple(c[0] for c in QUEUE_COLUMNS if c[4])


def format_build_label(version: str = CURRENT_VERSION, build_number: int = INTERNAL_BUILD_NUMBER) -> str:
    return f"{version} (Build #{int(build_number)})"
UPSTREAM_SILVERSPOON_VERSION = "v1.6.0"
GITHUB_REPO = "veritasfidei/BrassFork"
def _normalize_ingest_source(raw: str) -> str:
    import urllib.request, urllib.error, urllib.parse
    text = (raw or "").strip().strip('"').strip("'")
    if not text:
        return ""
    if text.lower().startswith("file://"):
        try:
            path = urllib.parse.unquote(urllib.parse.urlsplit(text).path)
            if sys.platform == "win32" and path.startswith("/") and len(path) > 2 and path[2] == ":":
                path = path[1:]
            return os.path.normpath(path)
        except Exception:
            return text
    return text


CREATE_TORRENT_IPC_PREFIX = "__CREATE_TORRENT__:"


def _extract_cli_create_torrent_path(argv_list) -> str:
    """Return the target file or folder passed after --create-torrent, or ''."""
    args = list(argv_list or [])
    for idx, arg in enumerate(args):
        if not isinstance(arg, str):
            continue
        if arg == "--create-torrent" and idx + 1 < len(args):
            target = str(args[idx + 1]).strip().strip('"')
            if target:
                return os.path.normpath(target)
        elif arg.startswith("--create-torrent="):
            target = arg.split("=", 1)[1].strip().strip('"')
            if target:
                return os.path.normpath(target)
    return ""


def _extract_cli_sources(argv_list) -> list:
    """Extract magnet URIs, .torrent file paths, or HTTP URLs from CLI arguments."""
    sources = []
    args = list(argv_list or [])
    skip_next = False
    for arg in args:
        if skip_next:
            skip_next = False
            continue
        if not isinstance(arg, str):
            continue
        if arg == "--create-torrent":
            skip_next = True
            continue
        if arg.startswith("--create-torrent="):
            continue
        cleaned = _normalize_ingest_source(arg)
        if not cleaned or cleaned.startswith("-"):
            continue
        low = cleaned.lower()
        if low.startswith(("magnet:", "http://", "https://")) or low.endswith(".torrent"):
            sources.append(cleaned)
    return sources



def set_windows_startup_tray(enabled: bool) -> bool:
    """Register or remove BrassFork from HKCU Run with --background (Everything-style instant wake)."""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                if getattr(sys, "frozen", False):
                    cmd = f'"{sys.executable}" --background'
                else:
                    cmd = f'"{sys.executable}" "{os.path.abspath(__file__)}" --background'
                winreg.SetValueEx(key, "BrassFork", 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, "BrassFork")
                except FileNotFoundError:
                    pass
        return True
    except Exception as exc:
        logging.warning("Windows startup registry update failed: %s", exc)
        return False


def get_settings_path():
    return os.path.expanduser("~/.silverspoon_settings.json")

def load_settings():
    if sys.platform == "win32":
        default_downloads = os.path.join(os.path.expanduser("~"), "Downloads")
        if not os.path.exists(default_downloads):
            try:
                os.makedirs(default_downloads, exist_ok=True)
            except Exception:
                default_downloads = os.path.abspath(".")
    else:
        default_downloads = os.path.abspath(".")
        
    default_settings = {
        "theme": "",
        "default_save_dir": default_downloads,
        "max_workers": 3,
        "max_connections": 4,
        "extract_after_download": False,
        "auto_retry_errors": False,
        "captcha_timeout": 10,
        "show_solver_browser": False,
        "column_widths": {},
        "visible_columns": {},
        "skip_delete_confirmation": False,
        "show_warning_dialog": True,
        "last_update_check": 0.0,
        "layout_preset": layout_manager.DEFAULT_PRESET,
        "qt_window_state": "",
        "panel_visibility": {"ingest": True, "telemetry": True, "controls": True, "torrent_details": False, "search_bar": True},
        "suppress_error_popups": False,
        "close_to_tray": False,
        "start_minimized_on_login": False,
        "experimental_window_animations": False,
        "first_launch_setup_done": False,
        "theme_studio_intro_seen": False,
        "separate_completed_downloads": True,
        "auto_start_on_add": True,
        "auto_start_on_boot": False,
        "auto_verify_archives": False,
        "auto_check_updates": True,
        "start_folders_collapsed": True,
        "hide_bittorrent_prompt": False,
        "include_torrent_details_in_layouts": False,
        "show_bt_columns_by_default": False,
        "torrent_settings": default_torrent_settings(),
        "floating_panel_geometries": {},
        "queue_sort_mode": "auto:smart_default"
    }
    settings_path = get_settings_path()
    loaded = None
    default_panel_vis = dict(default_settings["panel_visibility"])
    if os.path.exists(settings_path):
        try:
            with open(settings_path, 'r', encoding='utf-8') as f:
                loaded = json.load(f)
                if isinstance(loaded, dict):
                    default_settings.update(loaded)
                    if isinstance(loaded.get("panel_visibility"), dict):
                        merged_vis = dict(default_panel_vis)
                        merged_vis.update(loaded["panel_visibility"])
                        default_settings["panel_visibility"] = merged_vis
                    else:
                        default_settings["panel_visibility"] = dict(default_panel_vis)
        except Exception:
            loaded = None
    if not default_settings.get("theme"):
        default_settings["theme"] = "Vespers Twilight" if "Vespers Twilight" in list_theme_names() else "Dark"

    default_settings["torrent_settings"] = sanitize_torrent_settings(
        default_settings.get("torrent_settings")
    )
    if loaded is None or loaded != default_settings:
        save_settings(default_settings)
    
    return default_settings

def _atomic_write_json(target_path: str, payload) -> None:
    """Atomically write JSON via same-directory temp file + fsync + os.replace with Windows retry."""
    target_dir = os.path.dirname(os.path.abspath(target_path)) or "."
    os.makedirs(target_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=target_dir, prefix=".bf_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=4)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        for attempt in range(5):
            try:
                os.replace(tmp_path, target_path)
                return
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.02 * (attempt + 1))
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        raise


def save_settings(settings):
    settings_path = get_settings_path()
    try:
        _atomic_write_json(settings_path, settings)
    except Exception as e:
        logging.error("Failed to save settings: %s", e)

_LAST_APPLIED_THEME_NAME = None
_LAST_APPLIED_STYLE_NAME = None
_LAST_APPLIED_BASE_TONE = None
_LAST_APPLIED_QSS = None
_APP_BASE_FONT_SET = False
_FAST_QSS_CACHE = {}
_FAST_QSS_CACHE_LOCK = threading.Lock()
def _trim_process_memory(clear_pixmap_cache: bool = False):
    """Release unused Python/Qt objects and trim idle Windows working set pages safely."""
    try:
        gc.collect()
    except Exception:
        pass
    if clear_pixmap_cache:
        try:
            QPixmapCache.clear()
        except Exception:
            pass
    if sys.platform == "win32":
        try:
            import ctypes
            k32 = ctypes.windll.kernel32
            k32.GetCurrentProcess.restype = ctypes.c_void_p
            k32.SetProcessWorkingSetSize.argtypes = [
                ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t
            ]
            k32.SetProcessWorkingSetSize.restype = ctypes.c_bool
            handle = k32.GetCurrentProcess()
            k32.SetProcessWorkingSetSize(handle, ctypes.c_size_t(-1), ctypes.c_size_t(-1))
        except Exception:
            pass


_PREWARMED_BG_IMAGES = {}
_PREWARMED_SCALED_BG = {}
_BG_BYTES_CACHE = OrderedDict()
_BG_BYTES_CACHE_BYTES = 0
_BG_BYTES_CACHE_MAX_BYTES = 3 * 1024 * 1024  # 3 MiB cap for raw compressed wallpaper bytes
_BG_BYTES_CACHE_LOCK = threading.Lock()
_BG_COMPOSITED_MAX_BYTES = 12 * 1024 * 1024  # 12 MiB cap for opaque RGB32 composited backdrops
_LIVE_QSS_APPLY_COUNT = 0
_LIVE_DRAG_ACTIVE = False


def _read_bg_file_bytes(bg_path: str) -> bytes:
    """Tier-1 wallpaper cache: keep compressed JPEG/PNG bytes in a 3 MiB LRU so theme
    toggles never hit disk while using minimal RAM."""
    global _BG_BYTES_CACHE_BYTES
    if not bg_path:
        return b""
    with _BG_BYTES_CACHE_LOCK:
        cached = _BG_BYTES_CACHE.get(bg_path)
        if cached is not None:
            _BG_BYTES_CACHE.move_to_end(bg_path)
            return cached
    if not os.path.isfile(bg_path):
        return b""
    try:
        with open(bg_path, "rb") as f:
            raw = f.read()
    except OSError:
        return b""
    size = len(raw)
    if size <= _BG_BYTES_CACHE_MAX_BYTES:
        with _BG_BYTES_CACHE_LOCK:
            old = _BG_BYTES_CACHE.pop(bg_path, None)
            if old is not None:
                _BG_BYTES_CACHE_BYTES -= len(old)
            while _BG_BYTES_CACHE and (_BG_BYTES_CACHE_BYTES + size) > _BG_BYTES_CACHE_MAX_BYTES:
                _, evicted = _BG_BYTES_CACHE.popitem(last=False)
                _BG_BYTES_CACHE_BYTES -= len(evicted)
            _BG_BYTES_CACHE[bg_path] = raw
            _BG_BYTES_CACHE_BYTES += size
    return raw


def _decode_wallpaper_to_target(bg_path: str, target_w_px: int, target_h_px: int, fit: str = "cover") -> QImage:
    """Fast direct-to-target wallpaper decode using QImageReader + libjpeg-turbo IDCT scaling.
    Avoids allocating full 4K decoded bitmaps in RAM and outputs opaque Format_RGB32."""
    raw = _read_bg_file_bytes(bg_path)
    if not raw:
        return QImage()
    tw = max(1, int(target_w_px))
    th = max(1, int(target_h_px))
    buf = QBuffer()
    buf.setData(raw)
    if not buf.open(QIODevice.OpenModeFlag.ReadOnly):
        return QImage()
    try:
        reader = QImageReader(buf)
        reader.setAutoTransform(True)
        src_size = reader.size()
        if src_size.isValid() and src_size.width() > 0 and src_size.height() > 0:
            sw, sh = src_size.width(), src_size.height()
            if fit == "stretch":
                reader.setScaledSize(QSize(tw, th))
            elif fit == "contain":
                scale = min(tw / float(sw), th / float(sh))
                nw = max(1, int(round(sw * scale)))
                nh = max(1, int(round(sh * scale)))
                reader.setScaledSize(QSize(nw, nh))
            else:
                # "cover": scale to fill and clip directly inside reader
                scale = max(tw / float(sw), th / float(sh))
                nw = max(tw, int(round(sw * scale)))
                nh = max(th, int(round(sh * scale)))
                reader.setScaledSize(QSize(nw, nh))
                cx = max(0, (nw - tw) // 2)
                cy = max(0, (nh - th) // 2)
                reader.setScaledClipRect(QRect(cx, cy, tw, th))
        img = reader.read()
    finally:
        buf.close()
    if img.isNull():
        return QImage()
    if img.format() != QImage.Format.Format_RGB32:
        img = img.convertToFormat(QImage.Format.Format_RGB32)
    return img


def purge_qt_style_caches(app, reset_stylesheet: bool = False):
    """Purge Qt6's global QPixmapCache and (optionally) reset QStyleSheetStyle's
    internal C++ rule/render caches after heavy live-editing sessions."""
    global _LIVE_QSS_APPLY_COUNT, _LAST_APPLIED_QSS
    try:
        QPixmapCache.clear()
    except Exception:
        pass
    if reset_stylesheet and app is not None:
        active_qss = _LAST_APPLIED_QSS
        frozen = [w for w in app.topLevelWidgets() if w.isVisible() and w.updatesEnabled()]
        for w in frozen:
            w.setUpdatesEnabled(False)
        try:
            app.setStyleSheet("")
            if active_qss:
                app.setStyleSheet(active_qss)
        finally:
            for w in frozen:
                w.setUpdatesEnabled(True)
                w.update()
        _LIVE_QSS_APPLY_COUNT = 0
        gc.collect()


def _optimize_qss_for_runtime(raw_qss: str, cache_result: bool = True, spec: dict = None) -> str:
    """Minify QSS, strip global QWidget font-family/font-size rules (set once on QApplication),
    and fold QMenuBar#integratedMenuBar rules into the single app-level stylesheet so Qt6
    performs ONE CSS parse + repolish pass instead of two on every theme switch."""
    menu_qss = build_titlebar_menubar_qss(spec) if spec else ""
    cache_key = (raw_qss, menu_qss)
    with _FAST_QSS_CACHE_LOCK:
        cached = _FAST_QSS_CACHE.get(cache_key)
    if cached is not None:
        return cached
    # Remove CSS comments
    s = re.sub(r"/\*.*?\*/", "", raw_qss, flags=re.S)
    # Strip font-family and font-size ONLY inside top-level QWidget { ... } blocks
    def _strip_qwidget_font(match):
        body = match.group(1)
        body = re.sub(r"font-family\s*:[^;]+;", "", body)
        body = re.sub(r"font-size\s*:[^;]+;", "", body)
        return f"QWidget {{{body}}}"
    s = re.sub(r"(?<![A-Za-z0-9_#:.])QWidget\s*\{([^}]*)\}", _strip_qwidget_font, s)
    # Collapse excess whitespace/blank lines for faster Qt CSS lexing
    s = "\n".join(line.strip() for line in s.splitlines() if line.strip())
    if menu_qss:
        s = f"{s}\n{menu_qss}" if s else menu_qss
    if cache_result:
        with _FAST_QSS_CACHE_LOCK:
            if len(_FAST_QSS_CACHE) >= 32:
                _FAST_QSS_CACHE.clear()
            _FAST_QSS_CACHE[cache_key] = s
    return s


class _ThemeTransitionOverlay(QWidget):
    """Zero-capture cross-fade veil using the outgoing cached backdrop or window_bg color.
    Avoids blocking QWidget.grab() / DWM grabWindow() stalls while keeping a silky transition."""

    def __init__(self, target_window, backdrop_pixmap=None, fill_color=None, duration_ms: int = 140):
        super().__init__(target_window)
        self._pixmap = backdrop_pixmap
        self._fill_color = fill_color or QColor(13, 17, 23)
        self._opacity = 0.78 if backdrop_pixmap is None else 0.88
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setGeometry(target_window.rect())
        self.show()
        self.raise_()

        self._anim = QPropertyAnimation(self, b"opacity", self)
        self._anim.setDuration(max(1, int(duration_ms)))
        self._anim.setStartValue(self._opacity)
        self._anim.setEndValue(0.0)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.finished.connect(self._cleanup)
        self._anim.start()

    def _get_opacity(self) -> float:
        return self._opacity

    def _set_opacity(self, value: float):
        self._opacity = max(0.0, min(1.0, float(value)))
        self.update()

    opacity = pyqtProperty(float, fget=_get_opacity, fset=_set_opacity)

    def cancel(self):
        if self._anim is not None:
            try:
                self._anim.stop()
            except Exception:
                pass
        self._cleanup()

    def _cleanup(self):
        self._pixmap = None
        self.hide()
        self.setParent(None)
        self.deleteLater()

    def paintEvent(self, event):
        if self._opacity <= 0.005:
            return
        painter = QPainter(self)
        painter.setOpacity(self._opacity)
        if self._pixmap is not None and not self._pixmap.isNull():
            painter.drawPixmap(self.rect(), self._pixmap)
        else:
            painter.fillRect(self.rect(), self._fill_color)


def _build_qpalette_from_colors(c: dict) -> QPalette:
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, _qcolor(c.get("palette_window", c["window_bg"])))
    palette.setColor(QPalette.ColorRole.WindowText, _qcolor(c["text"]))
    palette.setColor(QPalette.ColorRole.Base, _qcolor(c.get("palette_base", c["surface_solid"])))
    palette.setColor(QPalette.ColorRole.AlternateBase, _qcolor(c.get("palette_alt_base", c["surface_solid"])))
    palette.setColor(QPalette.ColorRole.ToolTipBase, _qcolor(c["tooltip_bg"]))
    palette.setColor(QPalette.ColorRole.ToolTipText, _qcolor(c["tooltip_text"]))
    palette.setColor(QPalette.ColorRole.Text, _qcolor(c["text"]))
    palette.setColor(QPalette.ColorRole.Button, _qcolor(c["surface_solid"]))
    palette.setColor(QPalette.ColorRole.ButtonText, _qcolor(c["text_secondary"]))
    palette.setColor(QPalette.ColorRole.BrightText, _qcolor(c.get("bright_text", "#ff7b72")))
    palette.setColor(QPalette.ColorRole.Link, _qcolor(c["accent"]))
    palette.setColor(QPalette.ColorRole.Highlight, _qcolor(c["accent_bg"]))
    palette.setColor(QPalette.ColorRole.HighlightedText, _qcolor(c["accent_text"]))
    return palette


def _ensure_app_base_style_and_font(app):
    global _LAST_APPLIED_STYLE_NAME, _APP_BASE_FONT_SET
    if _LAST_APPLIED_STYLE_NAME != "Fusion":
        app.setStyle("Fusion")
        _LAST_APPLIED_STYLE_NAME = "Fusion"
    if not _APP_BASE_FONT_SET:
        base_font = QFont("Segoe UI")
        base_font.setPixelSize(13)
        app.setFont(base_font)
        _APP_BASE_FONT_SET = True


def apply_theme(app, theme_name, force: bool = False):
    global _LAST_APPLIED_THEME_NAME, _LAST_APPLIED_BASE_TONE, _LAST_APPLIED_QSS
    spec = resolve_theme(theme_name)
    applied_name = spec.get("name", theme_name)
    if not force and _LAST_APPLIED_THEME_NAME == applied_name:
        return spec

    set_active_theme(spec)
    c = spec["colors"]
    base_tone = "Light" if spec.get("base") == "Light" or applied_name == "Light" else "Dark"
    fast_qss = _optimize_qss_for_runtime(spec["qss"], spec=spec)

    # Freeze repaints across visible, non-minimized top-level windows so palette + QSS paint in ONE pass
    frozen_widgets = [
        w for w in app.topLevelWidgets()
        if w.isVisible() and not w.isMinimized() and w.updatesEnabled()
    ]
    for w in frozen_widgets:
        w.setUpdatesEnabled(False)
    try:
        _ensure_app_base_style_and_font(app)

        # Only trigger a global QPalette cascade when Dark <-> Light tone actually changes
        if _LAST_APPLIED_BASE_TONE != base_tone:
            app.setPalette(_build_qpalette_from_colors(c))
            _LAST_APPLIED_BASE_TONE = base_tone

        if fast_qss != _LAST_APPLIED_QSS:
            app.setStyleSheet(fast_qss)
            _LAST_APPLIED_QSS = fast_qss

        for widget in app.topLevelWidgets():
            if hasattr(widget, "reload_theme_background"):
                widget.reload_theme_background(async_load=True)
    finally:
        for w in frozen_widgets:
            w.setUpdatesEnabled(True)
            w.update()

    _LAST_APPLIED_THEME_NAME = applied_name
    return spec


def apply_live_theme_spec(app, spec, background_only: bool = False, live_drag: bool = False):
    """Apply an in-memory compiled theme spec immediately for live Theme Studio preview.
    Fast-paths background-only (tint/scrim/opacity) edits in <2ms without reparsing QSS,
    avoids polluting caches during live drags, and periodically purges Qt's internal
    pixmap & stylesheet caches so repeated color edits never accumulate lag."""
    global _LAST_APPLIED_THEME_NAME, _LAST_APPLIED_BASE_TONE, _LAST_APPLIED_QSS
    global _LIVE_QSS_APPLY_COUNT, _LIVE_DRAG_ACTIVE
    if app is None or not spec:
        return spec

    _LIVE_DRAG_ACTIVE = bool(live_drag)
    set_active_theme(spec)
    fast_qss = _optimize_qss_for_runtime(spec.get("qss", ""), cache_result=not live_drag, spec=spec)

    # Ultra-fast path: background/scrim/opacity changes when QSS didn't change
    if background_only and fast_qss == _LAST_APPLIED_QSS:
        for widget in app.topLevelWidgets():
            if hasattr(widget, "reload_theme_background"):
                widget.reload_theme_background()
        _LAST_APPLIED_THEME_NAME = None
        return spec

    c = spec["colors"]
    base_tone = "Light" if spec.get("base") == "Light" else "Dark"

    # Never freeze an open QColorDialog so cursor tracking across the color wheel never stutters
    frozen_widgets = [
        w for w in app.topLevelWidgets()
        if w.isVisible() and w.updatesEnabled() and not isinstance(w, QColorDialog)
    ]
    for w in frozen_widgets:
        w.setUpdatesEnabled(False)
    try:
        _ensure_app_base_style_and_font(app)

        if not live_drag and _LAST_APPLIED_BASE_TONE != base_tone:
            app.setPalette(_build_qpalette_from_colors(c))
            _LAST_APPLIED_BASE_TONE = base_tone

        if fast_qss != _LAST_APPLIED_QSS:
            _LIVE_QSS_APPLY_COUNT += 1
            # Self-clearing budget: flush Qt's global QPixmapCache periodically so
            # rapid live color edits never bloat or fragment Qt's style/pixmap caches
            if _LIVE_QSS_APPLY_COUNT % 15 == 0:
                try:
                    QPixmapCache.clear()
                except Exception:
                    pass
            # On color release (non-drag), reset accumulated C++ QStyleSheetStyle caches if high
            if not live_drag and _LIVE_QSS_APPLY_COUNT >= 30:
                app.setStyleSheet("")
                _LIVE_QSS_APPLY_COUNT = 0
            app.setStyleSheet(fast_qss)
            _LAST_APPLIED_QSS = fast_qss

        for widget in app.topLevelWidgets():
            if hasattr(widget, "reload_theme_background"):
                widget.reload_theme_background()
    finally:
        for w in frozen_widgets:
            w.setUpdatesEnabled(True)
            w.update()

    # Clear cached theme name so Cancel/Save switch_theme() always applies cleanly
    _LAST_APPLIED_THEME_NAME = None
    return spec

def format_error_message(error, max_length=160):
    text = str(error).strip()
    lower_text = text.lower()
    error_type = type(error).__name__

    if "connectionabortederror" in lower_text or "10053" in text:
        return "Connection was aborted by your computer or network security software. Try again, or check firewall/antivirus settings."
    if "connection reset" in lower_text or "connectionreseterror" in lower_text:
        return "Connection was reset by the server or your network. Try again later."
    if "timed out" in lower_text or "timeout" in lower_text:
        return "The connection timed out. Check your network and try again."

    if not text:
        return error_type

    text = re.sub(r"\s+", " ", text)
    if len(text) > max_length:
        text = text[:max_length].rstrip() + "..."
    return f"{error_type}: {text}"


class ChromiumSetupDialog(ThemedModalDialog):
    """Themed first-boot / missing-browser setup dialog that downloads and
    installs the latest Stable Chrome for Testing build into %LOCALAPPDATA%."""

    def __init__(self, parent=None, status_code: str = "missing", detail: str = ""):
        base_dir = getattr(parent, "base_dir", "") if parent is not None else ""
        icon_path = os.path.join(base_dir, "BrassFork.png") if base_dir else ""
        if icon_path and not os.path.exists(icon_path):
            icon_path = os.path.join(base_dir, "BrassFork.ico")
        is_repair = status_code == "corrupt"
        super().__init__(
            title="Playwright Chromium Repair" if is_repair else "Playwright Chromium Setup",
            theme_spec=get_active_theme(),
            icon_path=icon_path,
            parent=parent,
        )
        self.setMinimumWidth(480)
        self._worker = None
        self.installed_version = None

        layout = self.body_layout

        heading = QLabel(
            "<b>Playwright Chromium Integrity Check Failed</b>"
            if is_repair
            else "<b>Playwright Chromium Required</b>"
        )
        heading.setStyleSheet("font-size: 14px; background: transparent;")
        layout.addWidget(heading)

        reason_html = (
            f"{detail}<br><br>"
            "BrassFork can download a fresh, verified Google Chrome for Testing build "
            "into your user folder right now."
            if is_repair
            else "No Playwright Chromium installation was detected for BrassFork.<br><br>"
            "BrassFork downloads the latest official Google Chrome for Testing build "
            "directly into your user folder so the installer stays lightweight and "
            "your browser stays automatically patched."
        )
        desc = QLabel(reason_html)
        desc.setWordWrap(True)
        desc.setStyleSheet("background: transparent;")
        layout.addWidget(desc)

        self.status_label = QLabel("Ready to download and install (~150 MB).")
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("background: transparent; opacity: 0.85;")
        layout.addWidget(self.status_label)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        layout.addWidget(self.progress_bar)

        btn_row = QHBoxLayout()
        btn_row.addStretch()

        self.skip_btn = QPushButton("Skip for Now")
        self.skip_btn.clicked.connect(self._on_skip_or_cancel)
        btn_row.addWidget(self.skip_btn)

        self.install_btn = QPushButton("Download && Install")
        self.install_btn.setProperty("accent", True)
        self.install_btn.setDefault(True)
        self.install_btn.clicked.connect(self._start_install)
        btn_row.addWidget(self.install_btn)

        layout.addLayout(btn_row)

    def _start_install(self):
        if self._worker is not None and self._worker.isRunning():
            return
        self.install_btn.setEnabled(False)
        self.skip_btn.setText("Cancel")
        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, 0)
        self.status_label.setText("Connecting to Google Chrome for Testing...")

        from chromium_updater import ChromiumInstallWorker
        self._worker = ChromiumInstallWorker(parent=self)
        self._worker.progress_changed.connect(self._on_progress)
        self._worker.install_succeeded.connect(self._on_succeeded)
        self._worker.install_failed.connect(self._on_failed)
        self._worker.start()

    def _on_progress(self, text, value, maximum):
        self.status_label.setText(text)
        if maximum <= 0:
            self.progress_bar.setRange(0, 0)
        else:
            if self.progress_bar.maximum() != maximum:
                self.progress_bar.setRange(0, maximum)
            self.progress_bar.setValue(value)

    def _on_succeeded(self, version):
        self.installed_version = version
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)
        self.status_label.setText(f"Playwright Chromium {version} is installed and ready.")
        self.skip_btn.setVisible(False)
        self.install_btn.setText("Continue")
        self.install_btn.setEnabled(True)
        try:
            self.install_btn.clicked.disconnect()
        except Exception:
            pass
        self.install_btn.clicked.connect(self.accept)

    def _on_failed(self, error_msg):
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.status_label.setText(f"Installation failed: {error_msg}")
        self.install_btn.setText("Retry")
        self.install_btn.setEnabled(True)
        self.skip_btn.setText("Skip for Now")
        self.skip_btn.setEnabled(True)

    def _on_skip_or_cancel(self):
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self.status_label.setText("Cancelling download...")
            self.skip_btn.setEnabled(False)
            self._worker.wait(3000)
        self.reject()

    def closeEvent(self, event):
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(2000)
        super().closeEvent(event)


_ACTIVE_INSTALL_WORKERS = set()


class _LibtorrentUninstallWorker(QThread):
    """Runs uninstall_libtorrent() off the UI thread so the Settings loading bar animates smoothly."""

    uninstall_finished = pyqtSignal(bool, str)

    def run(self):
        try:
            uninstall_libtorrent()
            self.uninstall_finished.emit(True, "")
        except Exception as exc:
            self.uninstall_finished.emit(False, str(exc))


class BitTorrentSetupDialog(ThemedModalDialog):
    """Optional setup prompt offering on-demand BitTorrent support."""

    def __init__(self, parent=None):
        base_dir = getattr(parent, "base_dir", "") if parent is not None else ""
        icon_path = os.path.join(base_dir, "BrassFork.png") if base_dir else ""
        if icon_path and not os.path.exists(icon_path):
            icon_path = os.path.join(base_dir, "BrassFork.ico")
        super().__init__(
            title="BitTorrent Support",
            theme_spec=get_active_theme(),
            icon_path=icon_path,
            parent=parent,
        )
        self.setMinimumWidth(480)
        self._worker = None
        self.installed_version = None

        layout = self.body_layout

        heading = QLabel("<b>Planning to download torrents?</b>")
        heading.setStyleSheet("font-size: 14px; background: transparent;")
        layout.addWidget(heading)

        desc = QLabel(
            "BrassFork can download optional BitTorrent support (~5 MB) so you can "
            "open magnet links and .torrent files right inside the app.<br><br>"
            "If you only use BrassFork for regular downloads, you can skip this—"
            "you can always install or remove it later in <b>File &rarr; Settings &rarr; BitTorrent</b>."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("background: transparent;")
        layout.addWidget(desc)

        self.status_label = QLabel("Ready to download and install (~5 MB).")
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("background: transparent; opacity: 0.85;")
        layout.addWidget(self.status_label)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        layout.addWidget(self.progress_bar)

        self.dont_show_checkbox = QCheckBox("Don't show this again")
        self.dont_show_checkbox.setChecked(False)
        layout.addWidget(self.dont_show_checkbox)

        self.include_td_checkbox = QCheckBox("Include Torrent Details panel in built-in layouts by default")
        self.include_td_checkbox.setChecked(True)
        self.include_td_checkbox.setVisible(False)
        self.include_td_checkbox.setToolTip(
            "Automatically show the Torrent Details panel in built-in layouts. "
            "You can change this anytime in File -> Settings -> BitTorrent."
        )
        layout.addWidget(self.include_td_checkbox)

        self.show_bt_cols_checkbox = QCheckBox("Show common BitTorrent columns in download queue by default")
        self.show_bt_cols_checkbox.setChecked(True)
        self.show_bt_cols_checkbox.setVisible(False)
        self.show_bt_cols_checkbox.setToolTip(
            "Automatically display Seeds, Peers, Up Speed, and Ratio columns in the download queue. "
            "You can also toggle any column by right-clicking the queue header bar."
        )
        layout.addWidget(self.show_bt_cols_checkbox)

        btn_row = QHBoxLayout()
        btn_row.addStretch()

        self.later_btn = QPushButton("Maybe Later")
        self.later_btn.clicked.connect(self._on_later_or_cancel)
        btn_row.addWidget(self.later_btn)

        self.install_btn = QPushButton("Download && Install")
        self.install_btn.setProperty("accent", True)
        self.install_btn.setDefault(True)
        self.install_btn.clicked.connect(self._start_install)
        btn_row.addWidget(self.install_btn)

        layout.addLayout(btn_row)

    @property
    def dont_show_again(self) -> bool:
        return self.dont_show_checkbox.isChecked()

    def dont_show_again_checked(self) -> bool:
        return self.dont_show_checkbox.isChecked()

    @property
    def include_torrent_details_in_layouts(self) -> bool:
        return self.include_td_checkbox.isChecked()

    @property
    def show_bt_columns_by_default(self) -> bool:
        return self.show_bt_cols_checkbox.isChecked()

    def _start_install(self):
        if self._worker is not None and self._worker.isRunning():
            return
        self.install_btn.setEnabled(False)
        self.dont_show_checkbox.setEnabled(False)
        self.later_btn.setText("Cancel")
        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, 0)
        self.status_label.setText("Starting download...")

        self._worker = LibtorrentInstallWorker(parent=None)
        _ACTIVE_INSTALL_WORKERS.add(self._worker)
        self._worker.finished.connect(lambda w=self._worker: (_ACTIVE_INSTALL_WORKERS.discard(w), w.deleteLater()))
        self._worker.progress_changed.connect(self._on_progress)
        self._worker.install_succeeded.connect(self._on_succeeded)
        self._worker.install_failed.connect(self._on_failed)
        self._worker.start()

    def _on_progress(self, text, value, maximum):
        self.status_label.setText(text)
        if maximum <= 0:
            self.progress_bar.setRange(0, 0)
        else:
            if self.progress_bar.maximum() != maximum:
                self.progress_bar.setRange(0, maximum)
            self.progress_bar.setValue(value)

    def _on_succeeded(self, version):
        self.installed_version = version
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)
        self.status_label.setText(f"BitTorrent support (v{version}) is installed and ready.")
        self.dont_show_checkbox.setVisible(False)
        self.include_td_checkbox.setVisible(True)
        self.show_bt_cols_checkbox.setVisible(True)
        self.later_btn.setVisible(False)
        self.install_btn.setText("Continue")
        self.install_btn.setEnabled(True)
        try:
            self.install_btn.clicked.disconnect()
        except Exception:
            pass
        self.install_btn.clicked.connect(self.accept)

    def _on_failed(self, error_msg):
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.status_label.setText(f"Installation failed: {error_msg}")
        self.install_btn.setText("Retry")
        self.install_btn.setEnabled(True)
        self.dont_show_checkbox.setEnabled(True)
        self.later_btn.setText("Maybe Later")
        self.later_btn.setEnabled(True)

    def _on_later_or_cancel(self):
        if self._worker is not None and self._worker.isRunning():
            self._worker.request_cancel()
            self.status_label.setText("Cancelling download...")
            self.later_btn.setEnabled(False)
            self._worker.wait(3000)
        self.reject()

    def closeEvent(self, event):
        if self._worker is not None and self._worker.isRunning():
            self._worker.request_cancel()
            self._worker.wait(2000)
        super().closeEvent(event)


class WarningDialog(ThemedModalDialog):
    def __init__(self, settings, parent=None):
        base_dir = getattr(parent, "base_dir", "") if parent is not None else ""
        icon_path = os.path.join(base_dir, "BrassFork.png") if base_dir else ""
        if icon_path and not os.path.exists(icon_path):
            icon_path = os.path.join(base_dir, "BrassFork.ico")
        super().__init__(
            title="Welcome to BrassFork!",
            theme_spec=get_active_theme(),
            icon_path=icon_path,
            parent=parent,
        )
        self.setMinimumWidth(490)
        self.settings = settings
        
        layout = self.body_layout
        
        # Shortcuts Section
        shortcuts_label = QLabel("<b>Keyboard Shortcuts:</b>")
        layout.addWidget(shortcuts_label)
        
        shortcuts_text = (
            "<ul>"
            "<li><b>[S] or [Space]</b>: Start / Resume selected downloads</li>"
            "<li><b>[P] or [Space]</b>: Pause selected downloads</li>"
            "<li><b>[C]</b>: Cancel selected downloads</li>"
            "<li><b>[R]</b>: Retry failed downloads</li>"
            "<li><b>[F]</b>: Force Redownload selected tasks</li>"
            "<li><b>[Delete] or [Backspace]</b>: Delete selected tasks</li>"
            "</ul>"
        )
        shortcuts_display = QLabel(shortcuts_text)
        shortcuts_display.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(shortcuts_display)
        
        # Tips Section
        tips_label = QLabel("<b>Tips &amp; Troubleshooting:</b>")
        layout.addWidget(tips_label)
        
        tips_box = QLabel(
            "• <b>Slow Speeds:</b> If your download speed is too slow, try changing your DNS (e.g., Cloudflare 1.1.1.1 or Google 8.8.8.8) or enabling a VPN.<br>"
            "• <b>CAPTCHA:</b> Cloudflare checks are solved automatically in the background. If a browser window pops up asking you to verify you're human, complete it and the download will continue."
        )
        tips_box.setTextFormat(Qt.TextFormat.RichText)
        tips_box.setWordWrap(True)
        tips_box.setStyleSheet("padding: 8px 10px; border: 1px solid #388bfd; border-radius: 6px; background-color: rgba(56, 139, 253, 0.1); font-size: 12px; line-height: 1.4;")
        layout.addWidget(tips_box)
        
        # Don't show again checkbox
        self.dont_show_checkbox = QCheckBox("Don't show this again")
        layout.addWidget(self.dont_show_checkbox)
        
        # OK Button
        btn_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        btn_box.accepted.connect(self.accept)
        layout.addWidget(btn_box)

    def accept(self):
        if self.dont_show_checkbox.isChecked():
            self.settings["show_warning_dialog"] = False
        super().accept()

class TorrentFileSelectionDialog(ThemedModalDialog):
    """Themed modal letting the user choose which files to download from a .torrent."""

    def __init__(self, torrent_info_dict, parent=None):
        base_dir = getattr(parent, "base_dir", "") if parent is not None else ""
        icon_path = os.path.join(base_dir, "BrassFork.png") if base_dir else ""
        if icon_path and not os.path.exists(icon_path):
            icon_path = os.path.join(base_dir, "BrassFork.ico")
        super().__init__(
            title="Select Torrent Files",
            theme_spec=get_active_theme(),
            icon_path=icon_path,
            parent=parent,
        )
        self.setMinimumSize(560, 420)
        self._info = torrent_info_dict or {}
        self._files = list(self._info.get("files") or [])

        header = QLabel(f"<b>{self._info.get('name', 'Torrent')}</b>")
        header.setWordWrap(True)
        header.setStyleSheet("font-size: 13px; background: transparent;")
        self.body_layout.addWidget(header)

        self.summary_label = QLabel("")
        self.summary_label.setStyleSheet("background: transparent;")
        self.body_layout.addWidget(self.summary_label)

        self.file_tree = QTreeWidget()
        self.file_tree.setHeaderLabels(["File", "Size"])
        self.file_tree.setRootIsDecorated(False)
        self.file_tree.setAlternatingRowColors(True)
        self.file_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.file_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)

        for entry in self._files:
            item = QTreeWidgetItem([entry["path"], self._fmt_bytes(entry.get("size", 0))])
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(0, Qt.CheckState.Checked)
            item.setData(0, Qt.ItemDataRole.UserRole, int(entry["index"]))
            item.setData(1, Qt.ItemDataRole.UserRole, int(entry.get("size", 0)))
            self.file_tree.addTopLevelItem(item)

        self.file_tree.itemChanged.connect(self._update_summary)
        self.body_layout.addWidget(self.file_tree, 1)

        btn_row = QHBoxLayout()
        select_all_btn = QPushButton("Select All")
        select_all_btn.clicked.connect(lambda: self._set_all_checked(True))
        select_none_btn = QPushButton("Select None")
        select_none_btn.clicked.connect(lambda: self._set_all_checked(False))
        btn_row.addWidget(select_all_btn)
        btn_row.addWidget(select_none_btn)
        btn_row.addStretch()

        self.add_btn = QPushButton("Add to Queue")
        self.add_btn.setProperty("accent", True)
        self.add_btn.clicked.connect(self.accept)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(self.add_btn)
        self.body_layout.addLayout(btn_row)

        self._update_summary()

    @staticmethod
    def _fmt_bytes(size_bytes: int) -> str:
        val = float(max(0, int(size_bytes or 0)))
        for unit in ("B", "KB", "MB", "GB", "TB"):
            if val < 1024.0 or unit == "TB":
                return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
            val /= 1024.0
        return f"{val:.1f} TB"

    def _set_all_checked(self, checked: bool):
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        self.file_tree.blockSignals(True)
        for i in range(self.file_tree.topLevelItemCount()):
            self.file_tree.topLevelItem(i).setCheckState(0, state)
        self.file_tree.blockSignals(False)
        self._update_summary()

    def _update_summary(self):
        sel_count = 0
        sel_bytes = 0
        total_count = self.file_tree.topLevelItemCount()
        total_bytes = 0
        for i in range(total_count):
            item = self.file_tree.topLevelItem(i)
            sz = int(item.data(1, Qt.ItemDataRole.UserRole) or 0)
            total_bytes += sz
            if item.checkState(0) == Qt.CheckState.Checked:
                sel_count += 1
                sel_bytes += sz
        self.summary_label.setText(
            f"Selected {sel_count} of {total_count} files ({self._fmt_bytes(sel_bytes)} / {self._fmt_bytes(total_bytes)})"
        )
        self.add_btn.setEnabled(sel_count > 0)

    def get_selected_indices(self):
        indices = []
        for i in range(self.file_tree.topLevelItemCount()):
            item = self.file_tree.topLevelItem(i)
            if item.checkState(0) == Qt.CheckState.Checked:
                indices.append(int(item.data(0, Qt.ItemDataRole.UserRole)))
        return indices



class DeveloperOptionsDialog(ThemedModalDialog):
    """Hidden developer toolkit accessible via About BrassFork -> Right-Click -> Developer Options."""

    def __init__(self, main_window, parent=None):
        self.main_window = main_window
        self.base_dir = getattr(main_window, "base_dir", "")
        icon_path = main_window._resolve_dialog_icon_path() if hasattr(main_window, "_resolve_dialog_icon_path") else ""
        super().__init__(
            title=f"Developer Options — Build #{INTERNAL_BUILD_NUMBER}",
            theme_spec=get_active_theme(),
            icon_path=icon_path,
            parent=parent or main_window,
        )
        self.setMinimumSize(600, 490)

        header_lbl = QLabel(
            f"<b>BrassFork {CURRENT_VERSION}</b> &nbsp;·&nbsp; "
            f"<b>Internal Build #{INTERNAL_BUILD_NUMBER}</b>"
        )
        header_lbl.setStyleSheet("font-size: 13px; background: transparent;")
        self.body_layout.addWidget(header_lbl)

        self._status_line = QLabel("")
        self._status_line.setWordWrap(True)
        self._status_line.setStyleSheet("font-size: 11px; opacity: 0.85; background: transparent;")
        self.body_layout.addWidget(self._status_line)

        tabs = QTabWidget(self)
        self.body_layout.addWidget(tabs, stretch=1)

        # --- Tab 1: Hidden & Triggered Dialogs ---
        dialogs_tab = QWidget()
        dl_layout = QVBoxLayout(dialogs_tab)
        dl_layout.setContentsMargins(10, 10, 10, 10)
        dl_layout.setSpacing(8)

        intro_lbl = QLabel(
            "Launch any first-boot, setup, or trigger-only dialog on demand without altering normal workflows."
        )
        intro_lbl.setWordWrap(True)
        dl_layout.addWidget(intro_lbl)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)

        dialog_buttons = [
            ("Chromium Setup (Missing)", self._open_chromium_missing),
            ("Chromium Repair (Corrupt)", self._open_chromium_corrupt),
            ("BitTorrent Setup Wizard", self._open_bittorrent_setup),
            ("Torrent File Picker (Preview)", self._open_torrent_picker_preview),
            ("First-Boot Welcome Dialog", self._open_welcome_dialog),
            ("Appearance && Layout Setup", self._open_appearance_setup),
            ("Full First-Boot Sequence", self._open_full_first_boot),
            ("Theme Studio Intro Dialog", self._open_theme_studio_intro),
            ("Theme Studio", self._open_theme_studio),
            ("Download Queue Manager", self._open_queue_manager),
            ("Download Scheduler", self._open_scheduler),
            ("Settings Dialog", self._open_settings),
        ]
        for idx, (label, handler) in enumerate(dialog_buttons):
            btn = QPushButton(label)
            btn.clicked.connect(handler)
            grid.addWidget(btn, idx // 2, idx % 2)
        dl_layout.addLayout(grid)
        dl_layout.addStretch()
        tabs.addTab(dialogs_tab, "Hidden && Triggered Dialogs")

        # --- Tab 2: Build & Runtime Toolkit ---
        tools_tab = QWidget()
        tl_layout = QVBoxLayout(tools_tab)
        tl_layout.setContentsMargins(10, 10, 10, 10)
        tl_layout.setSpacing(8)

        self._diag_box = QTextEdit()
        self._diag_box.setReadOnly(True)
        self._diag_box.setMinimumHeight(180)
        self._diag_box.setStyleSheet("font-family: Consolas, 'Courier New', monospace; font-size: 11px;")
        tl_layout.addWidget(self._diag_box, stretch=1)

        actions_grid = QGridLayout()
        actions_grid.setHorizontalSpacing(8)
        actions_grid.setVerticalSpacing(8)
        tool_buttons = [
            ("Copy Diagnostics", self._copy_diagnostics),
            ("Copy Full Support Bundle", self._copy_support_bundle),
            ("Copy Crash Log", self._copy_crash_log),
            ("Copy App Log (Last 200 Lines)", self._copy_app_log),
            ("Open Crash Log", self._open_crash_log),
            ("Refresh Diagnostics", self._refresh_diagnostics),
            ("Trim Process Memory Now", self._trim_memory_now),
            ("Refresh VPN / Proxy Pill", self._refresh_vpn_pill),
            ("Open Settings Folder", self._open_settings_folder),
            ("Open Torrent State Folder", self._open_torrent_state_folder),
            ("Reset First-Boot Flags", self._reset_first_boot_flags),
            ("Force Update Check", self._force_update_check),
        ]
        for idx, (label, handler) in enumerate(tool_buttons):
            btn = QPushButton(label)
            btn.clicked.connect(handler)
            actions_grid.addWidget(btn, idx // 2, idx % 2)
        tl_layout.addLayout(actions_grid)
        tabs.addTab(tools_tab, "Build && Runtime Toolkit")

        # Footer feedback + Close button
        footer = QHBoxLayout()
        self._feedback_lbl = QLabel("")
        self._feedback_lbl.setStyleSheet("font-size: 11px; background: transparent;")
        footer.addWidget(self._feedback_lbl, stretch=1)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        self.body_layout.addLayout(footer)

        self._refresh_diagnostics()

    def _set_feedback(self, msg: str):
        self._feedback_lbl.setText(msg)

    def _collect_diagnostics_text(self) -> str:
        mw = self.main_window
        tasks = list(getattr(mw, "tasks", []))
        tor_count = sum(1 for t in tasks if getattr(t, "backend_type", "http") == "torrent")
        http_count = len(tasks) - tor_count
        seeding = sum(1 for t in tasks if getattr(t, "status", "") == "Seeding")
        lt_ready = False
        try:
            lt_ready = bool(mw.backend_registry.is_torrent_ready())
        except Exception:
            pass
        chromium_ok = False
        try:
            chromium_ok = bool(mw._has_installed_chromium())
        except Exception:
            pass
        vpn_state = compute_vpn_indicator_state(
            mw.settings.get("torrent_settings", {}),
            active_interfaces=None,
        )
        ram_str = "N/A"
        if sys.platform == "win32":
            try:
                import ctypes
                class _PMC(ctypes.Structure):
                    _fields_ = [
                        ("cb", ctypes.c_uint32),
                        ("PageFaultCount", ctypes.c_uint32),
                        ("PeakWorkingSetSize", ctypes.c_size_t),
                        ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t),
                        ("PeakPagefileUsage", ctypes.c_size_t),
                    ]
                pmc = _PMC()
                pmc.cb = ctypes.sizeof(_PMC)
                hproc = ctypes.windll.kernel32.GetCurrentProcess()
                if ctypes.windll.psapi.GetProcessMemoryInfo(hproc, ctypes.byref(pmc), pmc.cb):
                    ram_str = f"{pmc.WorkingSetSize / (1024 * 1024):.1f} MB (peak {pmc.PeakWorkingSetSize / (1024 * 1024):.1f} MB)"
            except Exception:
                pass

        self._status_line.setText(
            f"Python {sys.version.split()[0]} · {'Frozen EXE' if hasattr(sys, 'frozen') else 'Source'} · "
            f"libtorrent: {'Installed' if lt_ready else 'Not Installed'} · "
            f"Chromium: {'Installed' if chromium_ok else 'Missing'}"
        )
        lines = [
            f"Version:         {CURRENT_VERSION}",
            f"Internal Build:  #{INTERNAL_BUILD_NUMBER}",
            f"Runtime:         Python {sys.version.split()[0]} ({'frozen' if hasattr(sys, 'frozen') else 'source'}) on {sys.platform}",
            f"Working Set RAM: {ram_str}",
            f"Active Theme:    {mw.settings.get('theme', 'Dark')}",
            f"Layout Preset:   {mw.settings.get('layout_preset', 'Modern Sidebar')}",
            f"Exp. Animations: {'ON' if mw.settings.get('experimental_window_animations', False) else 'OFF'}",
            f"Queue Tasks:     {len(tasks)} total ({http_count} HTTP, {tor_count} Torrent, {seeding} Seeding)",
            f"libtorrent:      {'Installed' if lt_ready else 'Not Installed'}",
            f"Chromium:        {'Installed' if chromium_ok else 'Missing'}",
            f"VPN/Proxy Pill:  {vpn_state.get('level')} ({vpn_state.get('text') or 'hidden'})",
            f"Settings Path:   {get_settings_path()}",
            f"Torrent State:   {get_torrent_state_dir()}",
            f"Crash Log:       {CRASH_LOG_PATH} ({os.path.getsize(CRASH_LOG_PATH):,} bytes)" if os.path.isfile(CRASH_LOG_PATH) else f"Crash Log:       {CRASH_LOG_PATH} (none)",
            f"App Log:         {LOG_PATH} ({os.path.getsize(LOG_PATH):,} bytes)" if os.path.isfile(LOG_PATH) else f"App Log:         {LOG_PATH} (none)",
        ]
        return "\n".join(lines)

    def _refresh_diagnostics(self):
        self._diag_box.setPlainText(self._collect_diagnostics_text())
        self._set_feedback("Diagnostics refreshed.")

    def _read_log_tail(self, path: str, max_lines: int = 200) -> str:
        if not path or not os.path.isfile(path):
            return ""
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
            return "".join(lines[-max_lines:]).strip()
        except Exception as exc:
            return f"[Failed to read {path}: {exc}]"

    def _copy_diagnostics(self):
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self._diag_box.toPlainText())
            self._set_feedback("Diagnostics copied to clipboard.")

    def _copy_crash_log(self):
        content = self._read_log_tail(CRASH_LOG_PATH, max_lines=400)
        if not content:
            self._set_feedback("No crash log entries found yet.")
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(content)
            self._set_feedback("Crash log copied to clipboard.")

    def _copy_app_log(self):
        content = self._read_log_tail(LOG_PATH, max_lines=200)
        if not content:
            self._set_feedback("No app error log entries found yet.")
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(content)
            self._set_feedback("Recent app log copied to clipboard.")

    def _copy_support_bundle(self):
        diag = self._collect_diagnostics_text()
        crash = self._read_log_tail(CRASH_LOG_PATH, max_lines=250) or "(no crash log entries)"
        applog = self._read_log_tail(LOG_PATH, max_lines=150) or "(no app error log entries)"
        bundle = (
            "=== BRASSFORK DIAGNOSTICS ===\n"
            f"{diag}\n\n"
            "=== CRASH LOG (RECENT) ===\n"
            f"{crash}\n\n"
            "=== APP LOG (RECENT) ===\n"
            f"{applog}\n"
        )
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(bundle)
            self._set_feedback("Full support bundle (diagnostics + logs) copied to clipboard.")

    def _open_crash_log(self):
        if not os.path.isfile(CRASH_LOG_PATH):
            self._set_feedback("No crash log file exists yet.")
            return
        try:
            if sys.platform == "win32":
                os.startfile(CRASH_LOG_PATH)
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(CRASH_LOG_PATH))
            self._set_feedback(f"Opened crash log: {CRASH_LOG_PATH}")
        except Exception as exc:
            self._set_feedback(f"Failed to open crash log: {exc}")

    def _trim_memory_now(self):
        _trim_process_memory(clear_pixmap_cache=True)
        self._refresh_diagnostics()
        self._set_feedback("Process working set and pixmap cache trimmed.")

    def _refresh_vpn_pill(self):
        if hasattr(self.main_window, "_refresh_vpn_indicator"):
            self.main_window._refresh_vpn_indicator(async_probe=True)
            self._set_feedback("Triggered background VPN / proxy probe.")

    def _open_path_in_os(self, folder: str):
        try:
            os.makedirs(folder, exist_ok=True)
            if sys.platform == "win32":
                os.startfile(folder)
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
            self._set_feedback(f"Opened: {folder}")
        except Exception as exc:
            self._set_feedback(f"Failed to open folder: {exc}")

    def _open_settings_folder(self):
        self._open_path_in_os(os.path.dirname(get_settings_path()))

    def _open_torrent_state_folder(self):
        self._open_path_in_os(get_torrent_state_dir())

    def _reset_first_boot_flags(self):
        self.main_window.settings["show_warning_dialog"] = True
        self.main_window.settings["first_launch_setup_done"] = False
        self.main_window.settings["theme_studio_intro_seen"] = False
        save_settings(self.main_window.settings)
        self._set_feedback("First-boot flags reset (will prompt on next launch).")

    def _force_update_check(self):
        self.main_window.manual_update_check()
        self._set_feedback("Update check triggered.")

    # --- Hidden / Triggered Dialog Launchers ---
    def _run_modal(self, dlg):
        try:
            return dlg.exec()
        finally:
            dispose_dialog(dlg)

    def _open_chromium_missing(self):
        self._run_modal(ChromiumSetupDialog(
            parent=self,
            status_code="missing",
            detail="Triggered from Developer Options (simulated missing Chromium).",
        ))

    def _open_chromium_corrupt(self):
        self._run_modal(ChromiumSetupDialog(
            parent=self,
            status_code="corrupt",
            detail="Triggered from Developer Options (simulated corrupt Chromium).",
        ))

    def _open_bittorrent_setup(self):
        self._run_modal(BitTorrentSetupDialog(parent=self))

    def _open_torrent_picker_preview(self):
        sample = {
            "name": "Sample.Release.Pack.v1.0",
            "total_size": 1_542_300_000,
            "files": [
                {"index": 0, "path": "Sample.Release.Pack.v1.0/README.txt", "size": 4_096},
                {"index": 1, "path": "Sample.Release.Pack.v1.0/data.part1.rar", "size": 771_140_000},
                {"index": 2, "path": "Sample.Release.Pack.v1.0/data.part2.rar", "size": 771_155_904},
            ],
        }
        self._run_modal(TorrentFileSelectionDialog(sample, parent=self))

    def _open_welcome_dialog(self):
        self._run_modal(WarningDialog(self.main_window.settings, self))

    def _open_appearance_setup(self):
        self._run_modal(AppearanceSetupDialog(self.main_window, is_first_launch=True, parent=self))

    def _open_full_first_boot(self):
        self._run_modal(WarningDialog(self.main_window.settings, self))
        self._run_modal(AppearanceSetupDialog(self.main_window, is_first_launch=True, parent=self))

    def _open_theme_studio_intro(self):
        if hasattr(self.main_window, "open_theme_studio_intro_dialog"):
            self.main_window.open_theme_studio_intro_dialog()

    def _open_theme_studio(self):
        if hasattr(self.main_window, "open_theme_studio"):
            self.main_window.open_theme_studio()

    def _open_queue_manager(self):
        if hasattr(self.main_window, "open_queue_manager"):
            self.main_window.open_queue_manager()

    def _open_scheduler(self):
        if hasattr(self.main_window, "open_queue_scheduler"):
            self.main_window.open_queue_scheduler()

    def _open_settings(self):
        if hasattr(self.main_window, "open_settings_dialog"):
            self.main_window.open_settings_dialog()


class SettingsDialog(ThemedModalDialog):
    def __init__(self, current_settings, parent=None):
        base_dir = getattr(parent, "base_dir", "") if parent is not None else ""
        icon_path = os.path.join(base_dir, "BrassFork.png") if base_dir else ""
        if icon_path and not os.path.exists(icon_path):
            icon_path = os.path.join(base_dir, "BrassFork.ico")
        super().__init__(
            title="Settings",
            theme_spec=get_active_theme(),
            icon_path=icon_path,
            parent=parent,
        )
        self.setMinimumWidth(560)
        
        self.current_settings = current_settings
        self._bt_worker = None

        self.tabs = QTabWidget()
        self.body_layout.addWidget(self.tabs)

        general_tab = QWidget()
        layout = QFormLayout(general_tab)
        self.tabs.addTab(general_tab, "General")
        
        # Save Directory
        dir_layout = QHBoxLayout()
        default_dir = self.current_settings.get("default_save_dir", os.path.join(os.path.expanduser("~"), "Downloads"))
        self.dir_input = QLineEdit(default_dir)
        self.dir_input.setToolTip("Default folder where newly added downloads are saved.")
        browse_btn = QPushButton("Browse...")
        browse_btn.setToolTip("Choose a default folder for downloaded files.")
        browse_btn.clicked.connect(self.browse_dir)
        dir_layout.addWidget(self.dir_input)
        dir_layout.addWidget(browse_btn)
        layout.addRow("Default Save Directory:", dir_layout)
        
        # Max Workers
        self.workers_spinbox = QSpinBox()
        self.workers_spinbox.setRange(1, 10)
        self.workers_spinbox.setToolTip("Maximum number of files downloaded at the same time (1–10).")
        self.workers_spinbox.setValue(self.current_settings.get("max_workers", 3))
        layout.addRow("Max Concurrent Downloads:", self.workers_spinbox)

        # Connections per download (segmented direct downloads; 1 = off)
        self.connections_spinbox = QSpinBox()
        self.connections_spinbox.setRange(1, 16)
        self.connections_spinbox.setValue(self.current_settings.get("max_connections", 4))
        self.connections_spinbox.setToolTip(
            "Parallel connections per file for direct links (FileKeeper and other "
            "plain download links). 1 turns multi-connection downloads off.")
        layout.addRow("Connections per Download:", self.connections_spinbox)
        
        # Bandwidth Limit
        self.bandwidth_spinbox = QSpinBox()
        self.bandwidth_spinbox.setRange(0, 1000)
        self.bandwidth_spinbox.setToolTip("Limit total download speed across active downloads in MB/s. Set to 0 for unlimited.") # 0 means unlimited
        self.bandwidth_spinbox.setSuffix(" MB/s")
        self.bandwidth_spinbox.setSpecialValueText("Unlimited")
        self.bandwidth_spinbox.setValue(self.current_settings.get("bandwidth_limit", 0))
        layout.addRow("Global Bandwidth Limit:", self.bandwidth_spinbox)
        
        # CAPTCHA Timeout
        self.captcha_spinbox = QSpinBox()
        self.captcha_spinbox.setRange(5, 120)
        self.captcha_spinbox.setToolTip("How many seconds to wait for automatic Cloudflare/CAPTCHA checks before timing out.")
        self.captcha_spinbox.setSuffix(" seconds")
        self.captcha_spinbox.setValue(self.current_settings.get("captcha_timeout", 10))
        layout.addRow("CAPTCHA Solve Timeout:", self.captcha_spinbox)

        # The CAPTCHA browser runs off-screen unless asked to show it
        self.show_solver_checkbox = QCheckBox()
        self.show_solver_checkbox.setChecked(self.current_settings.get("show_solver_browser", False))
        self.show_solver_checkbox.setToolTip(
            "Show the browser window that solves Cloudflare checks for FuckingFast and "
            "DataNodes. Off: it runs off-screen. Applies the next time it starts.")
        layout.addRow("Show the CAPTCHA browser window:", self.show_solver_checkbox)
        
        # Extract Option
        self.extract_checkbox = QCheckBox()
        self.extract_checkbox.setChecked(self.current_settings.get("extract_after_download", False))
        self.extract_checkbox.setToolTip("Pre-check Auto-Extract so finished archives (.zip, .rar, .7z) unpack automatically.")
        layout.addRow("Extract after download by default:", self.extract_checkbox)
        
        # Auto-retry Errors Option
        self.auto_retry_checkbox = QCheckBox()
        self.auto_retry_checkbox.setChecked(self.current_settings.get("auto_retry_errors", False))
        self.auto_retry_checkbox.setToolTip("Automatically retry failed downloads up to 3 times before marking them as failed.")
        layout.addRow("Automatically retry failed downloads (up to 3 times):", self.auto_retry_checkbox)
        
        # Skip Delete Confirmation Option
        self.skip_delete_checkbox = QCheckBox()
        self.skip_delete_checkbox.setChecked(self.current_settings.get("skip_delete_confirmation", False))
        self.skip_delete_checkbox.setToolTip("Remove items from the download queue immediately without asking for confirmation.")
        layout.addRow("Skip delete confirmation:", self.skip_delete_checkbox)

        # Close to System Tray Option
        self.close_to_tray_checkbox = QCheckBox()
        self.close_to_tray_checkbox.setChecked(self.current_settings.get("close_to_tray", False))
        self.close_to_tray_checkbox.setToolTip(
            "When enabled, clicking the window's X button hides BrassFork to the system tray "
            "and keeps downloads running in the background. Minimizing still minimizes normally "
            "to the taskbar. Use File -> Exit or the tray icon menu to quit completely.")
        layout.addRow("Close to system tray (run in background):", self.close_to_tray_checkbox)

        self.start_on_login_checkbox = QCheckBox()
        self.start_on_login_checkbox.setChecked(self.current_settings.get("start_minimized_on_login", False))
        self.start_on_login_checkbox.setToolTip(
            "Launch BrassFork quietly in the system tray when Windows starts so opening BrassFork wakes in ~20 ms."
        )
        self.start_on_login_checkbox.toggled.connect(
            lambda checked: self.close_to_tray_checkbox.setChecked(True) if checked else None
        )
        layout.addRow("Start minimized to tray at Windows login (Instant Wake):", self.start_on_login_checkbox)

        # Auto-Start Downloads Once Added (ON by default)
        self.auto_start_add_checkbox = QCheckBox()
        self.auto_start_add_checkbox.setChecked(self.current_settings.get("auto_start_on_add", True))
        self.auto_start_add_checkbox.setToolTip(
            "Automatically begin downloading newly added links, .torrent files, and magnet links right away."
        )
        layout.addRow("Auto-start downloads once added:", self.auto_start_add_checkbox)

        # Auto-Start Downloads on Boot (Smallest Folder First)
        self.auto_start_boot_checkbox = QCheckBox()
        self.auto_start_boot_checkbox.setChecked(self.current_settings.get("auto_start_on_boot", False))
        self.auto_start_boot_checkbox.setToolTip(
            "Automatically start unfinished downloads when BrassFork opens, ordering "
            "individual folders from smallest total size to largest (not smallest file within a folder).")
        layout.addRow("Auto-start downloads on launch (smallest folder first):", self.auto_start_boot_checkbox)

        # Auto-Verify Archive Integrity After Download (OFF by default)
        self.auto_verify_checkbox = QCheckBox()
        self.auto_verify_checkbox.setChecked(self.current_settings.get("auto_verify_archives", False))
        self.auto_verify_checkbox.setToolTip(
            "Automatically verify archive integrity (size, RAR/ZIP/7z headers, and CRC) once a folder "
            "finishes downloading, without extracting. Corrupt files are flagged so you can re-download only those parts.")
        layout.addRow("Auto-verify archive integrity after download:", self.auto_verify_checkbox)

        # Start Download Folders Collapsed on Startup (ON by default)
        self.start_folders_collapsed_checkbox = QCheckBox()
        self.start_folders_collapsed_checkbox.setChecked(self.current_settings.get("start_folders_collapsed", True))
        self.start_folders_collapsed_checkbox.setToolTip(
            "Keep download folders collapsed in the Download Queue when BrassFork starts up."
        )
        layout.addRow("Start download folders collapsed by default:", self.start_folders_collapsed_checkbox)

        # Auto-Check for Updates on Launch (ON by default)
        self.auto_check_updates_checkbox = QCheckBox()
        self.auto_check_updates_checkbox.setChecked(self.current_settings.get("auto_check_updates", True))
        self.auto_check_updates_checkbox.setToolTip(
            "Silently check GitHub Releases for a newer version each time BrassFork starts. "
            "You will only be notified if an update is available.")
        layout.addRow("Check for updates on startup:", self.auto_check_updates_checkbox)
        
        # BitTorrent Tab (scrollable so all controls fit cleanly on any display)
        bt_scroll = QScrollArea()
        bt_scroll.setWidgetResizable(True)
        bt_scroll.setFrameShape(QFrame.Shape.NoFrame)
        bt_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        bt_tab = QWidget()
        bt_tab.setStyleSheet("QWidget#btTabContainer { background: transparent; }")
        bt_tab.setObjectName("btTabContainer")
        bt_layout = QVBoxLayout(bt_tab)
        bt_layout.setSpacing(10)
        bt_layout.setContentsMargins(6, 6, 10, 6)

        # --- Add-on Status & Installer ---
        addon_group = QGroupBox("BitTorrent Add-on")
        addon_layout = QVBoxLayout(addon_group)
        addon_layout.setSpacing(6)

        bt_desc = QLabel(
            "Optional add-on for opening magnet links and .torrent files directly in BrassFork. "
            "Kept separate from the main installer so BrassFork stays lightweight if you don't use torrents."
        )
        bt_desc.setWordWrap(True)
        bt_desc.setStyleSheet("background: transparent;")
        addon_layout.addWidget(bt_desc)

        self.bt_status_label = QLabel("")
        self.bt_status_label.setWordWrap(True)
        self.bt_status_label.setStyleSheet("background: transparent;")
        addon_layout.addWidget(self.bt_status_label)

        self.bt_progress_bar = QProgressBar()
        self.bt_progress_bar.setRange(0, 100)
        self.bt_progress_bar.setValue(0)
        self.bt_progress_bar.setVisible(False)
        addon_layout.addWidget(self.bt_progress_bar)

        bt_btn_row = QHBoxLayout()
        self.bt_install_btn = QPushButton("Download && Install")
        self.bt_install_btn.setToolTip("Download and install optional BitTorrent support (~5 MB) into your user folder.")
        self.bt_install_btn.setProperty("accent", True)
        self.bt_install_btn.clicked.connect(self._start_bt_install)
        bt_btn_row.addWidget(self.bt_install_btn)

        self.bt_cancel_btn = QPushButton("Cancel")
        self.bt_cancel_btn.setVisible(False)
        self.bt_cancel_btn.clicked.connect(self._cancel_bt_install)
        bt_btn_row.addWidget(self.bt_cancel_btn)

        self.bt_uninstall_btn = QPushButton("Uninstall")
        self.bt_uninstall_btn.setToolTip("Remove the optional BitTorrent add-on from BrassFork.")
        self.bt_uninstall_btn.clicked.connect(self._uninstall_bt)
        bt_btn_row.addWidget(self.bt_uninstall_btn)
        bt_btn_row.addStretch()
        addon_layout.addLayout(bt_btn_row)

        self.show_bt_prompt_checkbox = QCheckBox("Ask to install BitTorrent support on startup if not installed")
        self.show_bt_prompt_checkbox.setChecked(not self.current_settings.get("hide_bittorrent_prompt", False))
        addon_layout.addWidget(self.show_bt_prompt_checkbox)

        self.include_td_in_layouts_checkbox = QCheckBox(
            "Include Torrent Details panel in built-in layouts by default"
        )
        self.include_td_in_layouts_checkbox.setToolTip(
            "When checked (with BitTorrent support installed), built-in layouts show the Torrent Details panel at the bottom by default. "
            "You can always show or hide Torrent Details manually from View -> Layout -> Panels."
        )
        self.include_td_in_layouts_checkbox.setChecked(
            bool(self.current_settings.get("include_torrent_details_in_layouts", False))
        )
        addon_layout.addWidget(self.include_td_in_layouts_checkbox)

        self.show_bt_columns_checkbox = QCheckBox(
            "Show common BitTorrent columns in download queue by default"
        )
        self.show_bt_columns_checkbox.setToolTip(
            "When checked (with BitTorrent support installed), automatically displays Seeds, Peers, Up Speed, and Ratio columns in the download queue. "
            "You can always right-click the download queue column header bar to show or hide any column manually."
        )
        self.show_bt_columns_checkbox.setChecked(
            bool(self.current_settings.get("show_bt_columns_by_default", False))
        )
        addon_layout.addWidget(self.show_bt_columns_checkbox)

        # Windows Default App registration for .torrent files and magnet: links
        self.bt_assoc_status_label = QLabel("")
        self.bt_assoc_status_label.setWordWrap(True)
        self.bt_assoc_status_label.setStyleSheet("background: transparent;")
        addon_layout.addWidget(self.bt_assoc_status_label)

        assoc_row = QHBoxLayout()
        self.bt_register_assoc_btn = QPushButton("Set as Default for .torrent && Magnet Links")
        self.bt_register_assoc_btn.setToolTip(
            "Register BrassFork in Windows so clicking magnet: links or opening .torrent files launches BrassFork."
        )
        self.bt_register_assoc_btn.clicked.connect(self._register_bt_associations)
        assoc_row.addWidget(self.bt_register_assoc_btn)

        self.bt_open_default_apps_btn = QPushButton("Windows Default Apps...")
        self.bt_open_default_apps_btn.setToolTip("Open Windows Settings -> Apps -> Default apps.")
        self.bt_open_default_apps_btn.clicked.connect(self._open_windows_default_apps)
        assoc_row.addWidget(self.bt_open_default_apps_btn)
        assoc_row.addStretch()
        addon_layout.addLayout(assoc_row)

        self.bt_explorer_ctx_status_label = QLabel("")
        self.bt_explorer_ctx_status_label.setWordWrap(True)
        self.bt_explorer_ctx_status_label.setStyleSheet("background: transparent;")
        addon_layout.addWidget(self.bt_explorer_ctx_status_label)

        ctx_row = QHBoxLayout()
        self.bt_explorer_ctx_btn = QPushButton("Add 'Create .torrent' to Explorer Right-Click Menu")
        self.bt_explorer_ctx_btn.setToolTip(
            "Adds 'Create .torrent with BrassFork' when you right-click any file or folder in "
            "Windows Explorer (no admin rights needed; on Windows 11 look under Show more options)."
        )
        self.bt_explorer_ctx_btn.clicked.connect(self._toggle_explorer_context_menu)
        ctx_row.addWidget(self.bt_explorer_ctx_btn)
        ctx_row.addStretch()
        addon_layout.addLayout(ctx_row)

        if sys.platform != "win32":
            self.bt_assoc_status_label.setVisible(False)
            self.bt_register_assoc_btn.setVisible(False)
            self.bt_open_default_apps_btn.setVisible(False)
            self.bt_explorer_ctx_status_label.setVisible(False)
            self.bt_explorer_ctx_btn.setVisible(False)
        bt_layout.addWidget(addon_group)

        # --- Privacy & Network ---
        net_group = QGroupBox("Privacy && Network")
        net_form = QFormLayout(net_group)
        net_form.setSpacing(6)

        iface_row = QHBoxLayout()
        self.bt_interface_combo = QComboBox()
        self.bt_interface_combo.setToolTip(
            "Lock all BitTorrent traffic to a specific network adapter (such as your VPN). "
            "If that adapter disconnects, torrent traffic stops automatically."
        )
        self.bt_interface_combo.currentIndexChanged.connect(self._on_bt_interface_changed)
        self.bt_refresh_ifaces_btn = QPushButton("Refresh")
        self.bt_refresh_ifaces_btn.setToolTip("Re-scan available network adapters")
        self.bt_refresh_ifaces_btn.clicked.connect(lambda: self._populate_bt_interfaces())
        iface_row.addWidget(self.bt_interface_combo, 1)
        iface_row.addWidget(self.bt_refresh_ifaces_btn)
        net_form.addRow("Network Adapter (VPN Lock):", iface_row)

        self.bt_port_spin = QSpinBox()
        self.bt_port_spin.setRange(0, 65535)
        self.bt_port_spin.setSpecialValueText("Random")
        self.bt_port_spin.setToolTip("Port used for incoming peer connections. Set to 0 for a random port.")
        net_form.addRow("Listening Port:", self.bt_port_spin)

        self.bt_encryption_combo = QComboBox()
        self.bt_encryption_combo.addItem("Required (recommended)", "required")
        self.bt_encryption_combo.addItem("Preferred", "preferred")
        self.bt_encryption_combo.addItem("Allowed (fallback to unencrypted)", "allowed")
        self.bt_encryption_combo.setToolTip(
            "Controls encrypted peer connections. 'Required' rejects unencrypted peers."
        )
        net_form.addRow("Connection Encryption:", self.bt_encryption_combo)

        self.bt_anon_checkbox = QCheckBox("Hide client name && version from peers (Anonymous Mode)")
        self.bt_anon_checkbox.setToolTip(
            "Stops BrassFork from sending its app name, version, or local host info to peers and trackers."
        )
        net_form.addRow("", self.bt_anon_checkbox)

        disc_grid = QGridLayout()
        disc_grid.setContentsMargins(0, 2, 0, 2)
        disc_grid.setHorizontalSpacing(12)
        disc_grid.setVerticalSpacing(4)
        self.bt_dht_checkbox = QCheckBox("DHT (trackerless peers)")
        self.bt_dht_checkbox.setToolTip("Find peers without relying only on trackers.")
        self.bt_pex_checkbox = QCheckBox("PEX (peer exchange)")
        self.bt_pex_checkbox.setToolTip("Share peer lists directly with connected peers.")
        self.bt_lsd_checkbox = QCheckBox("Local network (LSD)")
        self.bt_lsd_checkbox.setToolTip("Look for peers on your local Wi-Fi or LAN.")
        self.bt_upnp_checkbox = QCheckBox("Auto port-forward (UPnP)")
        self.bt_upnp_checkbox.setToolTip(
            "Ask your router to open the torrent port automatically. Disabled when locked to a VPN adapter."
        )
        disc_grid.addWidget(self.bt_dht_checkbox, 0, 0)
        disc_grid.addWidget(self.bt_pex_checkbox, 0, 1)
        disc_grid.addWidget(self.bt_lsd_checkbox, 1, 0)
        disc_grid.addWidget(self.bt_upnp_checkbox, 1, 1)
        net_form.addRow("Peer Discovery:", disc_grid)
        bt_layout.addWidget(net_group)

        # --- Proxy (Optional) ---
        proxy_group = QGroupBox("Proxy (Optional)")
        proxy_form = QFormLayout(proxy_group)
        proxy_form.setSpacing(6)

        self.bt_proxy_type_combo = QComboBox()
        self.bt_proxy_type_combo.setToolTip("Choose a proxy protocol for BitTorrent traffic, or None to connect directly.")
        self.bt_proxy_type_combo.addItem("None (Direct)", "none")
        self.bt_proxy_type_combo.addItem("SOCKS5", "socks5")
        self.bt_proxy_type_combo.addItem("SOCKS5 (with login)", "socks5_pw")
        self.bt_proxy_type_combo.addItem("HTTP", "http")
        self.bt_proxy_type_combo.addItem("HTTP (with login)", "http_pw")
        self.bt_proxy_type_combo.currentIndexChanged.connect(self._on_bt_proxy_type_changed)
        proxy_form.addRow("Proxy Type:", self.bt_proxy_type_combo)

        proxy_addr_row = QHBoxLayout()
        self.bt_proxy_host_input = QLineEdit()
        self.bt_proxy_host_input.setToolTip("Hostname or IP address of your SOCKS5 or HTTP proxy server.")
        self.bt_proxy_host_input.setPlaceholderText("e.g. 127.0.0.1 or proxy.example.com")
        self.bt_proxy_port_spin = QSpinBox()
        self.bt_proxy_port_spin.setToolTip("Port number used by your proxy server (1–65535).")
        self.bt_proxy_port_spin.setRange(1, 65535)
        self.bt_proxy_port_spin.setPrefix("Port: ")
        proxy_addr_row.addWidget(self.bt_proxy_host_input, 1)
        proxy_addr_row.addWidget(self.bt_proxy_port_spin)
        proxy_form.addRow("Server && Port:", proxy_addr_row)

        proxy_auth_row = QHBoxLayout()
        self.bt_proxy_user_input = QLineEdit()
        self.bt_proxy_user_input.setToolTip("Proxy login username (only used for proxy types with authentication).")
        self.bt_proxy_user_input.setPlaceholderText("Username")
        self.bt_proxy_pass_input = QLineEdit()
        self.bt_proxy_pass_input.setToolTip("Proxy login password (only used for proxy types with authentication).")
        self.bt_proxy_pass_input.setPlaceholderText("Password")
        self.bt_proxy_pass_input.setEchoMode(QLineEdit.EchoMode.Password)
        proxy_auth_row.addWidget(self.bt_proxy_user_input, 1)
        proxy_auth_row.addWidget(self.bt_proxy_pass_input, 1)
        proxy_form.addRow("Credentials:", proxy_auth_row)

        self.bt_proxy_dns_checkbox = QCheckBox("Route DNS lookups, peers, and trackers through proxy")
        self.bt_proxy_dns_checkbox.setToolTip(
            "Prevents DNS and direct peer IP leaks when a proxy is active."
        )
        proxy_form.addRow("", self.bt_proxy_dns_checkbox)
        bt_layout.addWidget(proxy_group)

        # --- Speed & Seeding ---
        limits_group = QGroupBox("Speed && Seeding")
        limits_form = QFormLayout(limits_group)
        limits_form.setSpacing(6)

        self.bt_max_conns_spin = QSpinBox()
        self.bt_max_conns_spin.setRange(10, 2000)
        self.bt_max_conns_spin.setSingleStep(25)
        self.bt_max_conns_spin.setToolTip("Maximum total peer connections across all active torrents.")
        limits_form.addRow("Max Peer Connections:", self.bt_max_conns_spin)

        self.bt_upload_limit_spin = QDoubleSpinBox()
        self.bt_upload_limit_spin.setRange(0.0, 1000.0)
        self.bt_upload_limit_spin.setDecimals(1)
        self.bt_upload_limit_spin.setSingleStep(0.5)
        self.bt_upload_limit_spin.setSuffix(" MB/s")
        self.bt_upload_limit_spin.setSpecialValueText("Unlimited")
        self.bt_upload_limit_spin.setToolTip("Cap total BitTorrent upload speed. 0.0 means unlimited.")
        limits_form.addRow("Upload Speed Limit:", self.bt_upload_limit_spin)

        ratio_row = QHBoxLayout()
        ratio_row.setSpacing(8)
        self.bt_seed_ratio_spin = QDoubleSpinBox()
        self.bt_seed_ratio_spin.setRange(0.0, 100000.0)
        self.bt_seed_ratio_spin.setDecimals(2)
        self.bt_seed_ratio_spin.setSingleStep(0.25)
        self.bt_seed_ratio_spin.setSpecialValueText("0.00 (Stop immediately)")
        self.bt_seed_ratio_spin.setToolTip(
            "Automatically stop seeding once a torrent reaches this upload-to-download ratio "
            "(default 1.00). Set to 0.00 to stop immediately after completion, or check Unlimited."
        )
        ratio_row.addWidget(self.bt_seed_ratio_spin)

        self.bt_seed_ratio_unlimited_cb = QCheckBox("Unlimited")
        self.bt_seed_ratio_unlimited_cb.setToolTip(
            "Keep seeding indefinitely without an automatic ratio cap."
        )
        self.bt_seed_ratio_unlimited_cb.toggled.connect(
            lambda checked: self.bt_seed_ratio_spin.setEnabled(not checked)
        )
        ratio_row.addWidget(self.bt_seed_ratio_unlimited_cb)
        ratio_row.addStretch()
        limits_form.addRow("Stop Seeding at Ratio:", ratio_row)
        bt_layout.addWidget(limits_group)
        bt_layout.addStretch()

        bt_scroll.setWidget(bt_tab)
        self.tabs.addTab(bt_scroll, "BitTorrent")
        self._load_bt_settings(self.current_settings.get("torrent_settings"))
        self._refresh_bt_tab_state()

        # Experimental Features Tab
        exp_tab = QWidget()
        exp_layout = QVBoxLayout(exp_tab)
        exp_layout.setContentsMargins(12, 12, 12, 12)
        exp_layout.setSpacing(10)

        exp_note = QLabel(
            "Opt-in features currently in development. These are disabled by default for maximum speed and stability."
        )
        exp_note.setWordWrap(True)
        exp_note.setStyleSheet("background: transparent; opacity: 0.85;")
        exp_layout.addWidget(exp_note)

        exp_group = QGroupBox("Interface")
        exp_form = QFormLayout(exp_group)
        exp_form.setSpacing(8)

        self.exp_window_anim_checkbox = QCheckBox()
        self.exp_window_anim_checkbox.setChecked(
            bool(self.current_settings.get("experimental_window_animations", False))
        )
        self.exp_window_anim_checkbox.setToolTip(
            "Enable custom pure-Qt animations for window launch, minimize, restore, maximize, and close. "
            "Disabled by default for instant native transitions."
        )
        exp_form.addRow("Window animations (open, minimize, maximize, restore, close):", self.exp_window_anim_checkbox)
        exp_layout.addWidget(exp_group)
        exp_layout.addStretch()

        self.tabs.addTab(exp_tab, "Experimental Features")

        # Buttons (shared below tabs)
        button_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        self.reset_btn = button_box.addButton("Reset Defaults", QDialogButtonBox.ButtonRole.ResetRole)
        self.reset_btn.setToolTip("Restore all settings, column layouts, and dismissed prompts to their defaults.")
        self.reset_btn.clicked.connect(self.reset_to_defaults)
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        self.body_layout.addWidget(button_box)

    def browse_dir(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Save Directory", self.dir_input.text())
        if folder:
            self.dir_input.setText(os.path.abspath(folder))

    def reset_to_defaults(self):
        reply = QMessageBox.question(
            self, 'Confirm Reset', 
            "Are you sure you want to reset all settings to their default values? (Includes showing warnings and UI sizes)",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            if sys.platform == "win32":
                default_dir = os.path.join(os.path.expanduser("~"), "Downloads")
            else:
                default_dir = os.path.abspath(".")
            
            self.dir_input.setText(default_dir)
            self.workers_spinbox.setValue(3)
            self.connections_spinbox.setValue(4)
            self.bandwidth_spinbox.setValue(0)
            self.captcha_spinbox.setValue(10)
            self.show_solver_checkbox.setChecked(False)
            self.extract_checkbox.setChecked(False)
            self.auto_retry_checkbox.setChecked(False)
            self.skip_delete_checkbox.setChecked(False)
            self.close_to_tray_checkbox.setChecked(False)
            self.start_on_login_checkbox.setChecked(False)
            self.exp_window_anim_checkbox.setChecked(False)
            self.auto_start_add_checkbox.setChecked(True)
            self.auto_start_boot_checkbox.setChecked(False)
            self.auto_verify_checkbox.setChecked(False)
            self.start_folders_collapsed_checkbox.setChecked(True)
            self.auto_check_updates_checkbox.setChecked(True)
            self.show_bt_prompt_checkbox.setChecked(True)
            self.include_td_in_layouts_checkbox.setChecked(False)
            self.show_bt_columns_checkbox.setChecked(False)
            self._load_bt_settings(default_torrent_settings())
            
            # Reset background invisible settings as well
            self.current_settings["column_widths"] = {}
            self.current_settings["visible_columns"] = {}
            self.current_settings["show_warning_dialog"] = True

    def get_updated_settings(self):
        return {
            "theme": self.current_settings.get("theme", "Dark"),
            "default_save_dir": self.dir_input.text(),
            "max_workers": self.workers_spinbox.value(),
            "max_connections": self.connections_spinbox.value(),
            "bandwidth_limit": self.bandwidth_spinbox.value(),
            "captcha_timeout": self.captcha_spinbox.value(),
            "show_solver_browser": self.show_solver_checkbox.isChecked(),
            "extract_after_download": self.extract_checkbox.isChecked(),
            "auto_retry_errors": self.auto_retry_checkbox.isChecked(),
            "skip_delete_confirmation": self.skip_delete_checkbox.isChecked(),
            "column_widths": self.current_settings.get("column_widths", {}),
            "visible_columns": self.current_settings.get("visible_columns", {}),
            "show_warning_dialog": self.current_settings.get("show_warning_dialog", True),
            "last_update_check": self.current_settings.get("last_update_check", 0.0),
            "layout_preset": self.current_settings.get("layout_preset", layout_manager.DEFAULT_PRESET),
            "qt_window_state": self.current_settings.get("qt_window_state", ""),
            "panel_visibility": self.current_settings.get("panel_visibility", {"ingest": True, "telemetry": True, "controls": True, "search_bar": True}),
            "suppress_error_popups": self.current_settings.get("suppress_error_popups", False),
            "close_to_tray": self.close_to_tray_checkbox.isChecked(),
            "start_minimized_on_login": self.start_on_login_checkbox.isChecked(),
            "experimental_window_animations": self.exp_window_anim_checkbox.isChecked(),
            "first_launch_setup_done": self.current_settings.get("first_launch_setup_done", False),
            "separate_completed_downloads": self.current_settings.get("separate_completed_downloads", True),
            "auto_start_on_add": self.auto_start_add_checkbox.isChecked(),
            "auto_start_on_boot": self.auto_start_boot_checkbox.isChecked(),
            "auto_verify_archives": self.auto_verify_checkbox.isChecked(),
            "start_folders_collapsed": self.start_folders_collapsed_checkbox.isChecked(),
            "auto_check_updates": self.auto_check_updates_checkbox.isChecked(),
            "hide_bittorrent_prompt": not self.show_bt_prompt_checkbox.isChecked(),
            "include_torrent_details_in_layouts": self.include_td_in_layouts_checkbox.isChecked(),
            "show_bt_columns_by_default": self.show_bt_columns_checkbox.isChecked(),
            "torrent_settings": self._collect_bt_settings(),
            "floating_panel_geometries": self.current_settings.get("floating_panel_geometries", {}),
            "queue_sort_mode": self.current_settings.get("queue_sort_mode", "auto:smart_default"),
            "queue_toolbar_v1022_restored": self.current_settings.get("queue_toolbar_v1022_restored", True)
        }

    def _populate_bt_interfaces(self, selected_iface=None):
        """Populate network adapter dropdown while preserving any disconnected saved adapter."""
        if selected_iface is None:
            selected_iface = self.bt_interface_combo.currentData() or ""
        selected_iface = str(selected_iface or "").strip()

        self.bt_interface_combo.blockSignals(True)
        self.bt_interface_combo.clear()
        self.bt_interface_combo.addItem("Any network (no VPN lock)", "")

        seen_names = set()
        for name, ip in list_network_interfaces():
            if not name or name in seen_names:
                continue
            seen_names.add(name)
            label = f"{name} ({ip})" if ip else name
            self.bt_interface_combo.addItem(label, name)

        if selected_iface and selected_iface not in seen_names:
            self.bt_interface_combo.addItem(f"{selected_iface} (currently disconnected)", selected_iface)

        idx = self.bt_interface_combo.findData(selected_iface)
        self.bt_interface_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.bt_interface_combo.blockSignals(False)
        self._on_bt_interface_changed()

    def _on_bt_interface_changed(self):
        bound = bool(self.bt_interface_combo.currentData())
        self.bt_upnp_checkbox.setEnabled(not bound)
        if bound:
            self.bt_upnp_checkbox.setToolTip(
                "Disabled automatically while locked to a specific network adapter (VPN lock)."
            )
        else:
            self.bt_upnp_checkbox.setToolTip(
                "Ask your router to open the torrent port automatically. Disabled when locked to a VPN adapter."
            )

    def _on_bt_proxy_type_changed(self):
        p_type = str(self.bt_proxy_type_combo.currentData() or "none")
        active = p_type != "none"
        needs_auth = p_type in ("socks5_pw", "http_pw")
        self.bt_proxy_host_input.setEnabled(active)
        self.bt_proxy_port_spin.setEnabled(active)
        self.bt_proxy_dns_checkbox.setEnabled(active)
        self.bt_proxy_user_input.setEnabled(needs_auth)
        self.bt_proxy_pass_input.setEnabled(needs_auth)

    def _load_bt_settings(self, raw_cfg):
        cfg = sanitize_torrent_settings(raw_cfg)
        self._populate_bt_interfaces(cfg.get("bind_interface", ""))
        self.bt_port_spin.setValue(int(cfg.get("listen_port", 6881)))

        enc_idx = self.bt_encryption_combo.findData(cfg.get("encryption_mode", "required"))
        self.bt_encryption_combo.setCurrentIndex(enc_idx if enc_idx >= 0 else 0)

        self.bt_anon_checkbox.setChecked(bool(cfg.get("anonymous_mode", True)))
        self.bt_dht_checkbox.setChecked(bool(cfg.get("enable_dht", True)))
        self.bt_pex_checkbox.setChecked(bool(cfg.get("enable_pex", True)))
        self.bt_lsd_checkbox.setChecked(bool(cfg.get("enable_lsd", False)))
        self.bt_upnp_checkbox.setChecked(bool(cfg.get("enable_upnp", False)))

        proxy_idx = self.bt_proxy_type_combo.findData(cfg.get("proxy_type", "none"))
        self.bt_proxy_type_combo.setCurrentIndex(proxy_idx if proxy_idx >= 0 else 0)
        self.bt_proxy_host_input.setText(str(cfg.get("proxy_host", "")))
        self.bt_proxy_port_spin.setValue(int(cfg.get("proxy_port", 1080)))
        self.bt_proxy_user_input.setText(str(cfg.get("proxy_username", "")))
        self.bt_proxy_pass_input.setText(str(cfg.get("proxy_password", "")))
        dns_route = (
            bool(cfg.get("proxy_hostnames", True))
            and bool(cfg.get("proxy_peer_connections", True))
            and bool(cfg.get("proxy_tracker_connections", True))
        )
        self.bt_proxy_dns_checkbox.setChecked(dns_route)
        self._on_bt_proxy_type_changed()

        self.bt_max_conns_spin.setValue(int(cfg.get("max_connections", 200)))
        self.bt_upload_limit_spin.setValue(float(cfg.get("upload_limit_mb_s", 0.0)))
        _raw_ratio = cfg.get("seed_ratio_limit", DEFAULT_SEED_RATIO_LIMIT)
        _f_ratio = DEFAULT_SEED_RATIO_LIMIT if _raw_ratio is None else float(_raw_ratio)
        if _f_ratio < 0.0:
            self.bt_seed_ratio_unlimited_cb.setChecked(True)
            self.bt_seed_ratio_spin.setEnabled(False)
            self.bt_seed_ratio_spin.setValue(DEFAULT_SEED_RATIO_LIMIT)
        else:
            self.bt_seed_ratio_unlimited_cb.setChecked(False)
            self.bt_seed_ratio_spin.setEnabled(True)
            self.bt_seed_ratio_spin.setValue(_f_ratio)

    def _collect_bt_settings(self):
        dns_route = self.bt_proxy_dns_checkbox.isChecked()
        return sanitize_torrent_settings({
            "bind_interface": self.bt_interface_combo.currentData() or "",
            "listen_port": self.bt_port_spin.value(),
            "encryption_mode": self.bt_encryption_combo.currentData() or "required",
            "anonymous_mode": self.bt_anon_checkbox.isChecked(),
            "enable_dht": self.bt_dht_checkbox.isChecked(),
            "enable_pex": self.bt_pex_checkbox.isChecked(),
            "enable_lsd": self.bt_lsd_checkbox.isChecked(),
            "enable_upnp": self.bt_upnp_checkbox.isChecked(),
            "proxy_type": self.bt_proxy_type_combo.currentData() or "none",
            "proxy_host": self.bt_proxy_host_input.text().strip(),
            "proxy_port": self.bt_proxy_port_spin.value(),
            "proxy_username": self.bt_proxy_user_input.text(),
            "proxy_password": self.bt_proxy_pass_input.text(),
            "proxy_hostnames": dns_route,
            "proxy_peer_connections": dns_route,
            "proxy_tracker_connections": dns_route,
            "max_connections": self.bt_max_conns_spin.value(),
            "upload_limit_mb_s": self.bt_upload_limit_spin.value(),
            "seed_ratio_limit": (
                -1.0 if self.bt_seed_ratio_unlimited_cb.isChecked()
                else self.bt_seed_ratio_spin.value()
            ),
        })

    def _refresh_bt_tab_state(self):
        installed, ver_or_code, detail = get_libtorrent_status()
        if installed:
            self.bt_status_label.setText(f"<b>Status:</b> Installed (v{ver_or_code})")
            self.bt_install_btn.setText("Reinstall / Update")
            self.bt_uninstall_btn.setVisible(True)
        else:
            status_word = "Needs Repair / Update" if ver_or_code in ("abi_mismatch", "corrupt") else "Not Installed"
            self.bt_status_label.setText(f"<b>Status:</b> {status_word} &mdash; {detail}")
            self.bt_install_btn.setText("Download && Install")
            self.bt_uninstall_btn.setVisible(False)
        self.bt_install_btn.setEnabled(True)
        self.bt_uninstall_btn.setEnabled(True)
        self.bt_cancel_btn.setVisible(False)
        if hasattr(self, "include_td_in_layouts_checkbox"):
            self.include_td_in_layouts_checkbox.setEnabled(bool(installed))
        if hasattr(self, "show_bt_columns_checkbox"):
            self.show_bt_columns_checkbox.setEnabled(bool(installed))
        self._refresh_bt_assoc_status()
        self._refresh_explorer_ctx_status()

    def _refresh_bt_assoc_status(self):
        if sys.platform != "win32":
            return
        st = get_windows_association_status()
        if st.get("registered") and st.get("magnet"):
            self.bt_assoc_status_label.setText(
                "<b>Windows Default App:</b> Registered for .torrent files &amp; magnet: links"
            )
            self.bt_register_assoc_btn.setText("Re-register .torrent && Magnet Links")
        else:
            self.bt_assoc_status_label.setText(
                "<b>Windows Default App:</b> Not registered yet"
            )
            self.bt_register_assoc_btn.setText("Set as Default for .torrent && Magnet Links")

    def _register_bt_associations(self):
        ok, msg = register_windows_torrent_associations()
        self._refresh_bt_assoc_status()
        if ok:
            QMessageBox.information(
                self,
                "Default App Registered",
                f"{msg}\n\n"
                "Magnet links now open directly in BrassFork. If Windows still asks which app to use "
                "for .torrent files, click 'Windows Default Apps...' and pick BrassFork.",
            )
        else:
            QMessageBox.warning(self, "Registration Failed", msg)

    def _open_windows_default_apps(self):
        if not open_windows_default_apps_settings():
            QMessageBox.information(
                self,
                "Default Apps",
                "Open Windows Settings -> Apps -> Default apps and search for BrassFork.",
            )

    def _refresh_explorer_ctx_status(self):
        if sys.platform != "win32" or not hasattr(self, "bt_explorer_ctx_status_label"):
            return
        st = get_windows_explorer_context_menu_status()
        if st.get("registered"):
            self.bt_explorer_ctx_status_label.setText(
                "<b>Windows Explorer Menu:</b> 'BrassFork &rarr; Create .torrent with BrassFork' submenu is enabled"
            )
            self.bt_explorer_ctx_btn.setText("Remove BrassFork Submenu from Explorer")
        else:
            self.bt_explorer_ctx_status_label.setText(
                "<b>Windows Explorer Menu:</b> Not added yet"
            )
            self.bt_explorer_ctx_btn.setText("Add BrassFork Submenu to Explorer Right-Click Menu")

    def _toggle_explorer_context_menu(self):
        st = get_windows_explorer_context_menu_status()
        if st.get("registered"):
            ok, msg = unregister_windows_explorer_context_menu()
            title = "Explorer Menu Removed"
        else:
            ok, msg = register_windows_explorer_context_menu()
            title = "Explorer Menu Added"
        self._refresh_explorer_ctx_status()
        if ok:
            QMessageBox.information(self, title, msg)
        else:
            QMessageBox.warning(self, "Explorer Menu Error", msg)

    def _start_bt_install(self):
        if self._bt_worker is not None and self._bt_worker.isRunning():
            return
        self.bt_install_btn.setEnabled(False)
        self.bt_uninstall_btn.setEnabled(False)
        self.bt_cancel_btn.setVisible(True)
        self.bt_cancel_btn.setEnabled(True)
        self.bt_progress_bar.setVisible(True)
        self.bt_progress_bar.setRange(0, 0)
        self.bt_status_label.setText("Starting download...")

        self._bt_worker = LibtorrentInstallWorker(parent=None)
        _ACTIVE_INSTALL_WORKERS.add(self._bt_worker)
        self._bt_worker.finished.connect(
            lambda w=self._bt_worker: (_ACTIVE_INSTALL_WORKERS.discard(w), w.deleteLater())
        )
        self._bt_worker.progress_changed.connect(self._on_bt_progress)
        self._bt_worker.install_succeeded.connect(self._on_bt_succeeded)
        self._bt_worker.install_failed.connect(self._on_bt_failed)
        self._bt_worker.start()

    def _on_bt_progress(self, text, value, maximum):
        self.bt_status_label.setText(text)
        if maximum <= 0:
            self.bt_progress_bar.setRange(0, 0)
        else:
            if self.bt_progress_bar.maximum() != maximum:
                self.bt_progress_bar.setRange(0, maximum)
            self.bt_progress_bar.setValue(value)

    def _on_bt_succeeded(self, version):
        self.bt_progress_bar.setRange(0, 100)
        self.bt_progress_bar.setValue(100)
        self._refresh_bt_tab_state()

    def _on_bt_failed(self, error_msg):
        self.bt_progress_bar.setRange(0, 100)
        self.bt_progress_bar.setValue(0)
        self.bt_progress_bar.setVisible(False)
        self._refresh_bt_tab_state()
        self.bt_status_label.setText(f"<b>Status:</b> Installation failed &mdash; {error_msg}")

    def _cancel_bt_install(self):
        if self._bt_worker is not None and self._bt_worker.isRunning():
            self._bt_worker.request_cancel()
            self.bt_cancel_btn.setEnabled(False)
            self.bt_status_label.setText("Cancelling download...")

    def _uninstall_bt(self):
        if getattr(self, "_bt_uninstall_worker", None) is not None and self._bt_uninstall_worker.isRunning():
            return
        reply = QMessageBox.question(
            self,
            "Remove BitTorrent Support",
            "Remove the optional BitTorrent support files? You can re-download them anytime.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.bt_install_btn.setEnabled(False)
        self.bt_uninstall_btn.setEnabled(False)
        self.bt_cancel_btn.setVisible(False)
        self.bt_progress_bar.setVisible(True)
        self.bt_progress_bar.setRange(0, 0)
        self.bt_status_label.setText("Removing BitTorrent support...")

        worker = _LibtorrentUninstallWorker(parent=None)
        self._bt_uninstall_worker = worker
        _ACTIVE_INSTALL_WORKERS.add(worker)
        worker.finished.connect(
            lambda w=worker: (_ACTIVE_INSTALL_WORKERS.discard(w), w.deleteLater())
        )
        worker.uninstall_finished.connect(self._on_bt_uninstall_finished)
        worker.start()

    def _on_bt_uninstall_finished(self, ok, err_msg):
        self._bt_uninstall_worker = None
        self.bt_progress_bar.setRange(0, 100)
        self.bt_progress_bar.setValue(0)
        self.bt_progress_bar.setVisible(False)
        self._refresh_bt_tab_state()
        if not ok and err_msg:
            self.bt_status_label.setText(f"<b>Status:</b> Uninstall error &mdash; {err_msg}")

    def _stop_bt_worker(self):
        worker = self._bt_worker
        self._bt_worker = None
        if worker is not None:
            for sig, slot in (
                (worker.progress_changed, self._on_bt_progress),
                (worker.install_succeeded, self._on_bt_succeeded),
                (worker.install_failed, self._on_bt_failed),
            ):
                try:
                    sig.disconnect(slot)
                except Exception:
                    pass
            if worker.isRunning():
                worker.request_cancel()
                worker.wait(1500)
        u_worker = getattr(self, "_bt_uninstall_worker", None)
        self._bt_uninstall_worker = None
        if u_worker is not None:
            try:
                u_worker.uninstall_finished.disconnect(self._on_bt_uninstall_finished)
            except Exception:
                pass
            if u_worker.isRunning():
                u_worker.wait(1500)

    def done(self, result):
        self._stop_bt_worker()
        super().done(result)

    def closeEvent(self, event):
        self._stop_bt_worker()
        super().closeEvent(event)


class TimePicker(QWidget):
    """Hour / minute / AM-PM dropdowns. Reads and writes 24-hour 'HH:mm'
    internally so the stored schedule format is unchanged; the user sees a
    clear 12-hour time with an explicit AM/PM instead of a bare spinbox."""

    def __init__(self, parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.hour = QComboBox()
        self.hour.addItems([f"{h:02d}" for h in range(1, 13)])
        self.minute = QComboBox()
        self.minute.addItems([f"{m:02d}" for m in range(60)])
        self.ampm = QComboBox()
        self.ampm.addItems(["AM", "PM"])
        row.addWidget(self.hour)
        row.addWidget(QLabel(":"))
        row.addWidget(self.minute)
        row.addWidget(self.ampm)
        row.addStretch()

    def set_hhmm(self, value):
        h12, m, ampm = offpeak.split_12h(value)
        self.hour.setCurrentText(f"{h12:02d}")
        self.minute.setCurrentText(f"{m:02d}")
        self.ampm.setCurrentText(ampm)

    def get_hhmm(self):
        return offpeak.join_24h(int(self.hour.currentText()),
                                int(self.minute.currentText()),
                                self.ampm.currentText())


class DownloadSchedulerDialog(ThemedModalDialog):
    """Configure a recurring (or one-off) download window, either for the whole
    queue or for a specific set of selected downloads (scope_label)."""

    def __init__(self, schedule, scope_label="entire queue", parent=None):
        base_dir = getattr(parent, "base_dir", "") if parent is not None else ""
        icon_path = os.path.join(base_dir, "BrassFork.png") if base_dir else ""
        if icon_path and not os.path.exists(icon_path):
            icon_path = os.path.join(base_dir, "BrassFork.ico")
        super().__init__(
            title="Download Scheduler",
            theme_spec=get_active_theme(),
            icon_path=icon_path,
            parent=parent,
        )
        self.setMinimumWidth(440)
        layout = self.body_layout

        scope = QLabel(f"Scheduling: <b>{scope_label}</b>")
        layout.addWidget(scope)

        # --- Window times ---
        times_box = QGroupBox("Window")
        times_form = QFormLayout(times_box)
        self.start_edit = TimePicker()
        self.start_edit.set_hhmm(schedule.get("start", "02:00"))
        self.end_edit = TimePicker()
        self.end_edit.set_hhmm(schedule.get("end", "06:00"))
        times_form.addRow("Start:", self.start_edit)
        times_form.addRow("End:", self.end_edit)
        times_form.addRow(QLabel("<i>End before start = window crosses midnight.</i>"))
        layout.addWidget(times_box)

        # --- Recurrence ---
        rec_box = QGroupBox("Recurrence")
        rec_layout = QVBoxLayout(rec_box)
        self.rec_group = QButtonGroup(self)
        self.weekly_radio = QRadioButton("Repeat weekly on:")
        self.once_radio = QRadioButton("Run once on:")
        self.rec_group.addButton(self.weekly_radio)
        self.rec_group.addButton(self.once_radio)
        rec_layout.addWidget(self.weekly_radio)

        days_row = QHBoxLayout()
        self.day_checks = []
        active_days = set(schedule.get("days", list(range(7))))
        for i, name in enumerate(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]):
            cb = QCheckBox(name)
            cb.setChecked(i in active_days)
            self.day_checks.append(cb)
            days_row.addWidget(cb)
        rec_layout.addLayout(days_row)

        once_row = QHBoxLayout()
        once_row.addWidget(self.once_radio)
        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("yyyy-MM-dd")
        d = schedule.get("date") or _dt.date.today().isoformat()
        self.date_edit.setDate(QDate.fromString(d, "yyyy-MM-dd"))
        once_row.addWidget(self.date_edit)
        once_row.addStretch()
        rec_layout.addLayout(once_row)
        layout.addWidget(rec_box)

        if schedule.get("recurrence") == "once":
            self.once_radio.setChecked(True)
        else:
            self.weekly_radio.setChecked(True)
        self.rec_group.buttonToggled.connect(self._sync_recurrence_enabled)
        self._sync_recurrence_enabled()

        # --- Power / behaviour ---
        self.wake_cb = QCheckBox("Wake the computer to run downloads (Windows only)")
        self.wake_cb.setChecked(schedule.get("wake_timer", False))
        self.keep_awake_cb = QCheckBox("Keep the computer awake while the window is open")
        self.keep_awake_cb.setChecked(schedule.get("keep_awake", True))
        layout.addWidget(self.wake_cb)
        layout.addWidget(self.keep_awake_cb)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_btn.setText("Add Schedule")
        self.remove_btn = buttons.addButton("Remove Schedule", QDialogButtonBox.ButtonRole.DestructiveRole)
        self.remove_btn.clicked.connect(self._remove_schedule)
        self.remove_btn.setVisible(schedule.get("enabled", False))
        self.is_removed = False
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _remove_schedule(self):
        self.is_removed = True
        self.accept()

    def accept(self):
        if getattr(self, "is_removed", False):
            super().accept()
            return

        # Guard: a weekly schedule with no weekday ticked would never fire.
        if (self.weekly_radio.isChecked()
                and not any(cb.isChecked() for cb in self.day_checks)):
            QMessageBox.warning(self, "No days selected",
                                "Pick at least one day, or choose Run once.")
            return

        # Guard: a one-off schedule with a date that is completely in the past.
        if self.once_radio.isChecked():
            start_date = self.date_edit.date().toPyDate()
            start_t = offpeak.parse_hhmm(self.start_edit.get_hhmm())
            end_t = offpeak.parse_hhmm(self.end_edit.get_hhmm())
            end_date = start_date + _dt.timedelta(days=1) if end_t <= start_t else start_date
            end_dt = _dt.datetime.combine(end_date, end_t)
            if _dt.datetime.now() >= end_dt:
                QMessageBox.warning(self, "Invalid Date",
                                    "The selected one-off schedule window has already passed.\n"
                                    "Please select a current or future date.")
                return
        super().accept()

    def _sync_recurrence_enabled(self, *args):
        weekly = self.weekly_radio.isChecked()
        for cb in self.day_checks:
            cb.setEnabled(weekly)
        self.date_edit.setEnabled(not weekly)

    def get_schedule(self):
        if getattr(self, "is_removed", False):
            return {
                "enabled": False,
                "start": self.start_edit.get_hhmm(),
                "end": self.end_edit.get_hhmm(),
                "recurrence": "once" if self.once_radio.isChecked() else "weekly",
                "days": [i for i, cb in enumerate(self.day_checks) if cb.isChecked()],
                "date": self.date_edit.date().toString("yyyy-MM-dd"),
                "wake_timer": self.wake_cb.isChecked(),
                "keep_awake": self.keep_awake_cb.isChecked(),
            }
        return {
            "enabled": True,
            "start": self.start_edit.get_hhmm(),
            "end": self.end_edit.get_hhmm(),
            "recurrence": "once" if self.once_radio.isChecked() else "weekly",
            "days": [i for i, cb in enumerate(self.day_checks) if cb.isChecked()],
            "date": self.date_edit.date().toString("yyyy-MM-dd"),
            "wake_timer": self.wake_cb.isChecked(),
            "keep_awake": self.keep_awake_cb.isChecked(),
        }

class DownloadTask:
    def __init__(self, link, base_save_dir, folder_name=None):
        self.link = link.strip()
        self.base_save_dir = base_save_dir

        self.backend_type = detect_backend_type(self.link)
        if self.backend_type == "torrent":
            self.filename = parse_torrent_display_name(self.link)
        else:
            self.filename = filename_from_link(self.link)
        self.file_id = self.link.rstrip('/').split('/')[-1].split('#')[0]
        
        if folder_name:
            self.folder_name = folder_name
        else:
            # Fallback calculate smart directory grouping based on prefix
            match = re.search(r'(.*?)(\.part\d+\.rar|\.rar)$', self.filename, re.IGNORECASE)
            if match:
                self.folder_name = match.group(1).strip('._-')
            else:
                self.folder_name = self.filename.rsplit('.', 1)[0]
            
        self.save_dir = os.path.normpath(os.path.join(self.base_save_dir, self.folder_name))
        self.filepath = os.path.normpath(os.path.join(self.save_dir, self.filename))
        
        # Stable per-instance id: survives restart (persisted) and uniquely
        # identifies this task even when two tasks share the same link.
        self.uid = uuid.uuid4().hex
        self.status = "Queued"
        self.progress = 0.0
        self.speed = 0.0
        self.downloaded_bytes = 0
        self.total_bytes = 0
        self.error_message = ""
        self.retry_count = 0
        
        self.pause_flag = False
        self.cancel_flag = False
        self.tree_item = None
        self.is_selected = False

        # App-update tasks download a plain URL (no CAPTCHA/direct-link step)
        # and, once complete, offer to install instead of being extracted.
        self.is_update = False
        self.update_version = None
        # Set once the install prompt has been answered (incl. "Not yet") so it
        # isn't shown again on every launch; installing later goes through the
        # task's "Install Update" menu item.
        self.install_handled = False
        self.auto_start = False
        # Optional BitTorrent telemetry/metadata (unused for HTTP tasks)
        self.upload_speed = 0.0
        self.peers = 0
        self.seeds = 0
        self.total_peers = 0
        self.total_seeds = 0
        self.uploaded_bytes = 0
        self.availability = 0.0
        self.current_tracker = ""
        self.added_on = time.time()
        self.completed_on = 0.0
        self.ratio = 0.0
        self.seed_ratio_limit = None  # None = global default, -1.0 = unlimited, >= 0.0 = custom ratio
        self.seed_mode = False
        self.info_hash = ""
        self.selected_files = None
        self.torrent_verified = False
        self.torrent_extracted = False
        self.post_process_note = ""

        # Extraction progress (0-100) while status is "Extracting...", or None
        # when the extractor doesn't report one. Not persisted.
        self.extract_progress = None

    def to_dict(self):
        return {
            "uid": self.uid,
            "link": self.link,
            "base_save_dir": self.base_save_dir,
            "save_dir": self.save_dir,
            "folder_name": self.folder_name,
            "status": self.status,
            "error_message": self.error_message,
            "downloaded_bytes": self.downloaded_bytes,
            "total_bytes": self.total_bytes,
            "progress": self.progress,
            "is_update": self.is_update,
            "update_version": self.update_version,
            "install_handled": self.install_handled,
            "filename": self.filename,
            "auto_start": self.auto_start,
            "backend_type": self.backend_type,
            "info_hash": self.info_hash,
            "selected_files": self.selected_files,
            "torrent_verified": self.torrent_verified,
            "torrent_extracted": self.torrent_extracted,
            "post_process_note": self.post_process_note,
            "added_on": self.added_on,
            "completed_on": self.completed_on,
            "uploaded_bytes": self.uploaded_bytes,
            "ratio": self.ratio,
            "seed_ratio_limit": self.seed_ratio_limit,
            "seed_mode": bool(getattr(self, "seed_mode", False)),
        }
        
    @classmethod
    def from_dict(cls, data):
        task = cls(data["link"], data["base_save_dir"], data["folder_name"])
        if data.get("save_dir"):
            task.save_dir = os.path.normpath(data["save_dir"])
            task.filepath = os.path.normpath(os.path.join(task.save_dir, task.filename))
        task.seed_mode = bool(data.get("seed_mode", False))
        # Ensure it doesn't auto-start if it was active when closed, except torrents marked for seeding
        if task.seed_mode and data["status"] in ("Pending", "Queued"):
            task.status = "Seeding"
            task.pause_flag = False
        elif data["status"] in ("Downloading", "Pending", "Starting...", "Resolving Container...", "Pausing...", "Solving CAPTCHA...", "Waiting for you to solve CAPTCHA"):
            task.status = "Paused"
            task.pause_flag = True
        else:
            task.status = data["status"]
            
        # Keep the persisted uid so scheduled targets survive a restart; older
        # history without one keeps the freshly generated uid.
        if data.get("uid"):
            task.uid = data["uid"]
        task.downloaded_bytes = data.get("downloaded_bytes", 0)
        task.total_bytes = data.get("total_bytes", 0)
        task.progress = data.get("progress", 0.0)
        task.error_message = data.get("error_message", "")
        if data.get("added_on"):
            task.added_on = float(data.get("added_on", 0.0))
        task.completed_on = float(data.get("completed_on", 0.0) or 0.0)
        task.uploaded_bytes = int(data.get("uploaded_bytes", 0) or 0)
        task.ratio = float(data.get("ratio", 0.0) or 0.0)
        task.is_update = data.get("is_update", False)
        task.update_version = data.get("update_version")
        task.install_handled = data.get("install_handled", False)
        task.auto_start = bool(data.get("auto_start", False))
        task.backend_type = data.get("backend_type") or detect_backend_type(task.link)
        task.info_hash = data.get("info_hash", "") or ""
        task.selected_files = data.get("selected_files")
        task.torrent_verified = bool(data.get("torrent_verified", False))
        task.torrent_extracted = bool(data.get("torrent_extracted", False))
        task.post_process_note = data.get("post_process_note", "") or ""
        raw_task_ratio = data.get("seed_ratio_limit", None)
        if raw_task_ratio is None or raw_task_ratio == "":
            task.seed_ratio_limit = None
        else:
            try:
                rv = float(raw_task_ratio)
                task.seed_ratio_limit = -1.0 if rv < 0.0 else round(min(100000.0, rv), 2)
            except (TypeError, ValueError):
                task.seed_ratio_limit = None
        if task.status in ("Checking Files...",):
            task.status = "Paused"
            task.pause_flag = True
        elif task.status in ("Extracting...", "Verifying..."):
            if float(getattr(task, "progress", 0.0) or 0.0) < 100.0 and getattr(task, "backend_type", "http") == "torrent":
                task.status = "Paused"
                task.pause_flag = True
            else:
                task.status = resolve_post_process_status(task, is_seeding=False)
        # A name taken from the server (links like bzzhr.to/<id> carry none).
        if data.get("filename") and data["filename"] != task.filename:
            task.filename = data["filename"]
            task.filepath = os.path.normpath(os.path.join(task.save_dir, task.filename))
        return task

def get_history_path():
    return os.path.expanduser("~/.silverspoon_history.json")

def load_history():
    history_path = get_history_path()
    tasks = []
    if os.path.exists(history_path):
        try:
            with open(history_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                if isinstance(data, list):
                    for item_data in data:
                        if not isinstance(item_data, dict):
                            continue
                        try:
                            tasks.append(DownloadTask.from_dict(item_data))
                        except Exception as item_exc:
                            logging.warning("Skipping malformed history entry: %s", item_exc)
        except Exception:
            pass
    return tasks

def save_history(tasks):
    history_path = get_history_path()
    try:
        _atomic_write_json(history_path, [t.to_dict() for t in tasks])
    except Exception as e:
        logging.error("Failed to save history: %s", e)

class LayoutThumbnailWidget(QWidget):
    """Minimal theme-aware wireframe preview of a layout preset."""

    def __init__(self, preset_name, parent=None, include_torrent_details=False):
        super().__init__(parent)
        self.preset_name = preset_name
        self.include_torrent_details = bool(include_torrent_details)
        self.setFixedSize(92, 58)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        spec = get_active_theme()
        colors = spec.get("colors", {})
        bg = _qcolor(colors.get("window_bg", "#0f111a"))
        panel = _qcolor(colors.get("surface_solid", "#1a2030"))
        accent = _qcolor(colors.get("accent", "#58a6ff"))
        border = _qcolor(colors.get("border", "#30363d"))

        w, h = self.width(), self.height()
        painter.setPen(QPen(border, 1))
        painter.setBrush(QBrush(bg))
        painter.drawRoundedRect(1, 1, w - 2, h - 2, 5, 5)

        def block(rx, ry, rw, rh, highlight=False, subtle_accent=False):
            if highlight:
                fill = QColor(accent.red(), accent.green(), accent.blue(), 65)
                pen = QPen(accent, 1)
            elif subtle_accent:
                fill = QColor(accent.red(), accent.green(), accent.blue(), 28)
                pen = QPen(QColor(accent.red(), accent.green(), accent.blue(), 160), 1)
            else:
                fill = panel
                pen = QPen(border, 1)
            painter.setPen(pen)
            painter.setBrush(QBrush(fill))
            painter.drawRoundedRect(int(rx), int(ry), int(rw), int(rh), 3, 3)

        p = self.preset_name
        if self.include_torrent_details:
            if p == "Modern Sidebar":
                block(5, 5, 25, 18)          # Ingest
                block(5, 25, 25, 12)         # Telemetry
                block(33, 5, 54, 32, True)   # Queue Hero
            elif p == "Classic Bento":
                block(5, 5, 52, 13)          # Ingest
                block(60, 5, 27, 13)         # Telemetry
                block(5, 20, 82, 17, True)   # Queue
            elif p == "Command Center":
                block(5, 5, 21, 32)          # Ingest
                block(29, 5, 34, 32, True)   # Queue
                block(66, 5, 21, 32)         # Telemetry
            else:  # Compact Focus
                block(5, 5, 58, 32, True)    # Queue Hero
                block(66, 5, 21, 32)         # Tabbed Side
            block(5, 39, 82, 6)              # Controls
            block(5, 47, 82, 6, subtle_accent=True)  # Bottom Torrent Details
        else:
            if p == "Modern Sidebar":
                block(5, 5, 25, 22)          # Ingest
                block(5, 30, 25, 13)         # Telemetry
                block(33, 5, 54, 38, True)   # Queue Hero
                block(5, 46, 82, 7)          # Controls
            elif p == "Classic Bento":
                block(5, 5, 52, 16)          # Ingest
                block(60, 5, 27, 16)         # Telemetry
                block(5, 24, 82, 19, True)   # Queue
                block(5, 46, 82, 7)          # Controls
            elif p == "Command Center":
                block(5, 5, 21, 38)          # Ingest
                block(29, 5, 34, 38, True)   # Queue
                block(66, 5, 21, 38)         # Telemetry
                block(5, 46, 82, 7)          # Controls
            else:  # Compact Focus
                block(5, 5, 58, 38, True)    # Queue Hero
                block(66, 5, 21, 38)         # Tabbed Side
                block(5, 46, 82, 7)          # Controls


class _TorrentCreateWorker(QThread):
    """Background worker that hashes files and writes a .torrent file without freezing the UI."""
    progress = pyqtSignal(int, int)
    finished_ok = pyqtSignal(dict)
    failed = pyqtSignal(str)
    cancelled = pyqtSignal()

    def __init__(self, params: dict, parent=None):
        super().__init__(parent)
        self._params = dict(params)
        self._cancel_requested = False

    def request_cancel(self):
        self._cancel_requested = True

    def run(self):
        try:
            res = torrent_creator.create_torrent_file(
                source_path=self._params["source_paths"],
                output_path=self._params["output_path"],
                piece_length=self._params.get("piece_length", 0),
                trackers=self._params.get("trackers"),
                web_seeds=self._params.get("web_seeds"),
                comment=self._params.get("comment", ""),
                private=bool(self._params.get("private", False)),
                created_by=f"BrassFork {CURRENT_VERSION}",
                torrent_name=self._params.get("torrent_name", ""),
                progress_cb=lambda done, total: self.progress.emit(done, total),
                cancel_check=lambda: self._cancel_requested,
            )
            self.finished_ok.emit(res)
        except torrent_creator.TorrentCreationCancelled:
            self.cancelled.emit()
        except Exception as exc:
            self.failed.emit(str(exc))


class _SourceDropListWidget(QListWidget):
    """File/folder list widget accepting drag-and-drop and Delete key removal."""
    paths_dropped = pyqtSignal(list)
    delete_pressed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)

    def dragEnterEvent(self, event):
        if event.mimeData() is not None and event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData() is not None and event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event):
        if event.mimeData() is not None and event.mimeData().hasUrls():
            paths = []
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    local = url.toLocalFile()
                    if local:
                        paths.append(local)
            if paths:
                self.paths_dropped.emit(paths)
                event.acceptProposedAction()
                return
        super().dropEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_pressed.emit()
            return
        super().keyPressEvent(event)


class CreateTorrentDialog(ThemedModalDialog):
    """Modal dialog for creating a standard .torrent file from one or more files or folders."""

    def __init__(self, main_window, source_paths=None, parent=None):
        base_dir = getattr(main_window, "base_dir", "")
        icon_path = os.path.join(base_dir, "BrassFork.png") if base_dir else ""
        if icon_path and not os.path.exists(icon_path):
            icon_path = os.path.join(base_dir, "BrassFork.ico")
        super().__init__(
            title="Create .torrent File",
            theme_spec=get_active_theme(),
            icon_path=icon_path,
            parent=parent or main_window,
        )
        self.main_window = main_window
        self._worker = None
        self._source_paths = []
        self._name_edited_manually = False
        self._output_edited_manually = False
        self._last_result = None

        self.setMinimumSize(660, 640)
        self.resize(700, 690)

        outer = self.body_layout
        outer.setContentsMargins(18, 14, 18, 16)
        outer.setSpacing(9)

        # Sources list (supports single file, folder, or multi-file/folder selection)
        src_hdr_row = QHBoxLayout()
        src_hdr = QLabel("SOURCE FILES / FOLDERS (DROP ITEMS HERE OR USE ADD BUTTONS)")
        src_hdr.setObjectName("sectionTitle")
        src_hdr_row.addWidget(src_hdr)
        src_hdr_row.addStretch()
        self.source_count_label = QLabel("0 items")
        self.source_count_label.setObjectName("statLabel")
        src_hdr_row.addWidget(self.source_count_label)
        outer.addLayout(src_hdr_row)

        self.sources_list = _SourceDropListWidget(self)
        self.sources_list.setFixedHeight(108)
        self.sources_list.setToolTip(
            "Files and folders to include in the .torrent. You can drag and drop items here or select multiple files in Windows Explorer."
        )
        self.sources_list.paths_dropped.connect(self.add_source_paths)
        self.sources_list.delete_pressed.connect(self._remove_selected_sources)
        outer.addWidget(self.sources_list)

        src_btn_row = QHBoxLayout()
        src_btn_row.setSpacing(6)
        self.browse_files_btn = QPushButton("Add Files...")
        self.browse_files_btn.clicked.connect(self._browse_source_files)
        src_btn_row.addWidget(self.browse_files_btn)

        self.browse_folder_btn = QPushButton("Add Folder...")
        self.browse_folder_btn.clicked.connect(self._browse_source_folder)
        src_btn_row.addWidget(self.browse_folder_btn)

        self.remove_src_btn = QPushButton("Remove Selected")
        self.remove_src_btn.clicked.connect(self._remove_selected_sources)
        src_btn_row.addWidget(self.remove_src_btn)

        self.clear_src_btn = QPushButton("Clear")
        self.clear_src_btn.clicked.connect(self._clear_sources)
        src_btn_row.addWidget(self.clear_src_btn)
        src_btn_row.addStretch()
        outer.addLayout(src_btn_row)

        # Torrent name & Output .torrent path
        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        name_row.addWidget(QLabel("Torrent Name:"))
        self.torrent_name_edit = QLineEdit()
        self.torrent_name_edit.setPlaceholderText("Auto-filled from selected file or folder")
        self.torrent_name_edit.textEdited.connect(self._on_name_edited)
        name_row.addWidget(self.torrent_name_edit, stretch=1)
        outer.addLayout(name_row)

        out_row = QHBoxLayout()
        out_row.setSpacing(8)
        out_row.addWidget(QLabel("Save .torrent As:"))
        self.output_edit = QLineEdit()
        self.output_edit.setPlaceholderText("Output .torrent file path...")
        self.output_edit.textEdited.connect(self._on_output_edited)
        out_row.addWidget(self.output_edit, stretch=1)

        self.browse_out_btn = QPushButton("Browse...")
        self.browse_out_btn.clicked.connect(self._browse_output_file)
        out_row.addWidget(self.browse_out_btn)
        outer.addLayout(out_row)

        # Options card
        opts_card = QFrame()
        opts_card.setObjectName("bentoCard")
        opts_l = QGridLayout(opts_card)
        opts_l.setContentsMargins(12, 9, 12, 9)
        opts_l.setSpacing(8)

        opts_l.addWidget(QLabel("Piece Size:"), 0, 0)
        self.piece_size_combo = QComboBox()
        for label, val in torrent_creator.PIECE_SIZE_OPTIONS:
            self.piece_size_combo.addItem(label, val)
        self.piece_size_combo.setToolTip(
            "Auto picks a standard power-of-2 piece size based on the total payload size."
        )
        opts_l.addWidget(self.piece_size_combo, 0, 1)

        self.private_cb = QCheckBox("Private torrent (disable DHT && PEX)")
        self.private_cb.setToolTip(
            "Sets private=1 in the torrent metadata. Required by most private trackers."
        )
        opts_l.addWidget(self.private_cb, 0, 2)

        self.start_seeding_cb = QCheckBox("Start seeding immediately in BrassFork")
        self.start_seeding_cb.setChecked(is_libtorrent_installed())
        self.start_seeding_cb.setToolTip(
            "Adds the new .torrent to your queue pointed at the existing file or folder so it verifies and seeds right away. "
            "For custom multi-file selections, only single-file or single-folder torrents can seed directly in place."
        )
        opts_l.addWidget(self.start_seeding_cb, 1, 0, 1, 3)
        outer.addWidget(opts_card)

        # Trackers & Web Seeds
        tr_lbl = QLabel("TRACKERS (ONE URL PER LINE; BLANK LINE SEPARATES TIERS)")
        tr_lbl.setObjectName("sectionTitle")
        outer.addWidget(tr_lbl)

        self.trackers_edit = QPlainTextEdit()
        self.trackers_edit.setPlaceholderText(
            "udp://tracker.opentrackr.org:1337/announce\nhttps://tracker.example.com/announce"
        )
        self.trackers_edit.setFixedHeight(70)
        outer.addWidget(self.trackers_edit)

        ws_lbl = QLabel("WEB SEEDS / HTTP SOURCES (OPTIONAL, ONE URL PER LINE)")
        ws_lbl.setObjectName("sectionTitle")
        outer.addWidget(ws_lbl)

        self.webseeds_edit = QPlainTextEdit()
        self.webseeds_edit.setPlaceholderText("https://mirror.example.com/files/")
        self.webseeds_edit.setFixedHeight(48)
        outer.addWidget(self.webseeds_edit)

        cmt_row = QHBoxLayout()
        cmt_row.setSpacing(8)
        cmt_row.addWidget(QLabel("Comment:"))
        self.comment_edit = QLineEdit()
        self.comment_edit.setPlaceholderText("Optional note embedded in the .torrent file")
        cmt_row.addWidget(self.comment_edit, stretch=1)
        outer.addLayout(cmt_row)

        # Progress & result area
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        outer.addWidget(self.progress_bar)

        self.status_label = QLabel("")
        self.status_label.setObjectName("statLabel")
        self.status_label.setWordWrap(True)
        outer.addWidget(self.status_label)

        self.result_row = QHBoxLayout()
        self.result_row.setSpacing(6)
        self.copy_magnet_btn = QPushButton("Copy Magnet Link")
        self.copy_magnet_btn.setVisible(False)
        self.copy_magnet_btn.clicked.connect(self._copy_magnet_link)
        self.result_row.addWidget(self.copy_magnet_btn)

        self.open_folder_btn = QPushButton("Open Containing Folder")
        self.open_folder_btn.setVisible(False)
        self.open_folder_btn.clicked.connect(self._open_output_folder)
        self.result_row.addWidget(self.open_folder_btn)
        self.result_row.addStretch()
        outer.addLayout(self.result_row)

        # Footer buttons
        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addStretch()

        self.cancel_btn = QPushButton("Close")
        self.cancel_btn.clicked.connect(self._on_cancel_clicked)
        footer.addWidget(self.cancel_btn)

        self.create_btn = QPushButton("Create .torrent")
        self.create_btn.setObjectName("primaryBtn")
        self.create_btn.clicked.connect(self._start_creation)
        footer.addWidget(self.create_btn)
        outer.addLayout(footer)

        if source_paths:
            if isinstance(source_paths, str):
                self.add_source_paths([source_paths])
            else:
                self.add_source_paths(list(source_paths))

    def add_source_paths(self, paths):
        """Append one or more files/folders to the source list (deduplicated)."""
        if self._worker is not None and self._worker.isRunning():
            return
        existing_keys = {os.path.normcase(p) for p in self._source_paths}
        added = False
        for p in torrent_creator.normalize_source_paths(paths):
            key = os.path.normcase(p)
            if key not in existing_keys:
                existing_keys.add(key)
                self._source_paths.append(p)
                added = True
        if added:
            self._refresh_sources_ui()

    def _refresh_sources_ui(self):
        self.sources_list.clear()
        for p in self._source_paths:
            kind = "[Folder] " if os.path.isdir(p) else ""
            self.sources_list.addItem(f"{kind}{p}")
        n = len(self._source_paths)
        self.source_count_label.setText(f"{n} {'item' if n == 1 else 'items'}")

        if n > 0:
            suggested_name, suggested_out = torrent_creator.default_torrent_name_and_output(
                self._source_paths
            )
            if not self._name_edited_manually and suggested_name:
                self.torrent_name_edit.setText(suggested_name)
            if not self._output_edited_manually and suggested_out:
                self.output_edit.setText(suggested_out)
        else:
            if not self._name_edited_manually:
                self.torrent_name_edit.clear()
            if not self._output_edited_manually:
                self.output_edit.clear()

        can_in_place = n == 1
        self.start_seeding_cb.setEnabled(can_in_place)
        if not can_in_place:
            self.start_seeding_cb.setChecked(False)

    def _on_name_edited(self, text: str):
        self._name_edited_manually = bool(text.strip())
        if not self._output_edited_manually and self._source_paths and text.strip():
            _, suggested_out = torrent_creator.default_torrent_name_and_output(self._source_paths)
            out_dir = os.path.dirname(suggested_out)
            clean_name = text.strip()
            self.output_edit.setText(
                os.path.join(out_dir, f"{clean_name}.torrent") if out_dir else f"{clean_name}.torrent"
            )

    def _on_output_edited(self, _text: str):
        self._output_edited_manually = True

    def _browse_source_files(self):
        start_dir = self.main_window.settings.get("default_save_dir", os.path.expanduser("~"))
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Select Source File(s)", start_dir, "All Files (*)"
        )
        if paths:
            self.add_source_paths(paths)

    def _browse_source_folder(self):
        start_dir = self.main_window.settings.get("default_save_dir", os.path.expanduser("~"))
        path = QFileDialog.getExistingDirectory(self, "Select Source Folder", start_dir)
        if path:
            self.add_source_paths([path])

    def _remove_selected_sources(self):
        if self._worker is not None and self._worker.isRunning():
            return
        rows = sorted({idx.row() for idx in self.sources_list.selectedIndexes()}, reverse=True)
        for row in rows:
            if 0 <= row < len(self._source_paths):
                self._source_paths.pop(row)
        if rows:
            self._refresh_sources_ui()

    def _clear_sources(self):
        if self._worker is not None and self._worker.isRunning():
            return
        self._source_paths.clear()
        self._name_edited_manually = False
        self._output_edited_manually = False
        self._refresh_sources_ui()

    def _browse_output_file(self):
        current = self.output_edit.text().strip() or self.main_window.settings.get(
            "default_save_dir", os.path.expanduser("~")
        )
        path, _ = QFileDialog.getSaveFileName(
            self, "Save .torrent File", current, "BitTorrent Files (*.torrent)"
        )
        if path:
            if not path.lower().endswith(".torrent"):
                path += ".torrent"
            self._output_edited_manually = True
            self.output_edit.setText(os.path.normpath(path))

    def _set_inputs_enabled(self, enabled: bool):
        for w in (
            self.sources_list,
            self.browse_files_btn,
            self.browse_folder_btn,
            self.remove_src_btn,
            self.clear_src_btn,
            self.torrent_name_edit,
            self.output_edit,
            self.browse_out_btn,
            self.piece_size_combo,
            self.private_cb,
            self.trackers_edit,
            self.webseeds_edit,
            self.comment_edit,
            self.create_btn,
        ):
            w.setEnabled(enabled)
        self.start_seeding_cb.setEnabled(enabled and len(self._source_paths) == 1)

    def _start_creation(self):
        if not self._source_paths:
            QMessageBox.warning(self, "Missing Source", "Add at least one file or folder first.")
            return
        out = self.output_edit.text().strip().strip('"')
        if not out:
            out = torrent_creator.default_output_torrent_path(self._source_paths)
            self.output_edit.setText(out)
        if not out.lower().endswith(".torrent"):
            out += ".torrent"
            self.output_edit.setText(out)

        self._last_result = None
        self.copy_magnet_btn.setVisible(False)
        self.open_folder_btn.setVisible(False)
        self._set_inputs_enabled(False)
        self.cancel_btn.setText("Cancel")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.status_label.setText("Hashing pieces...")

        params = {
            "source_paths": list(self._source_paths),
            "output_path": out,
            "torrent_name": self.torrent_name_edit.text().strip(),
            "piece_length": int(self.piece_size_combo.currentData() or 0),
            "trackers": torrent_creator.parse_tracker_tiers(self.trackers_edit.toPlainText()),
            "web_seeds": torrent_creator.parse_web_seeds(self.webseeds_edit.toPlainText()),
            "comment": self.comment_edit.text().strip(),
            "private": self.private_cb.isChecked(),
        }
        self._worker = _TorrentCreateWorker(params, parent=self)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished_ok.connect(self._on_finished_ok)
        self._worker.failed.connect(self._on_failed)
        self._worker.cancelled.connect(self._on_cancelled)
        self._worker.start()

    def _on_progress(self, done: int, total: int):
        if total > 0:
            pct = int(min(100, round(done * 100 / total)))
            self.progress_bar.setValue(pct)
            self.status_label.setText(f"Hashing pieces: {done} / {total} ({pct}%)")

    def _on_finished_ok(self, res: dict):
        self._last_result = res
        self._set_inputs_enabled(True)
        self.cancel_btn.setText("Close")
        self.progress_bar.setValue(100)
        self.copy_magnet_btn.setVisible(True)
        self.open_folder_btn.setVisible(True)

        info_hash = res.get("info_hash", "")
        piece_count = res.get("piece_count", 0)
        file_count = res.get("file_count", 1)
        out_path = res.get("output_path", "")
        self.status_label.setText(
            f"Created {os.path.basename(out_path)} ({file_count} {'file' if file_count == 1 else 'files'}, "
            f"{piece_count} pieces) | Info Hash: {info_hash}"
        )

        if self.start_seeding_cb.isChecked() and res.get("can_seed_in_place"):
            save_dir = res.get("save_dir", "")
            if out_path and save_dir:
                self.main_window.add_created_torrent_for_seeding(
                    out_path,
                    save_dir,
                    total_bytes=int(res.get("total_bytes") or 0),
                    info_hash=info_hash,
                )

    def _on_failed(self, err_msg: str):
        self._set_inputs_enabled(True)
        self.cancel_btn.setText("Close")
        self.progress_bar.setVisible(False)
        self.status_label.setText(f"Error: {err_msg}")
        QMessageBox.warning(self, "Could Not Create .torrent", err_msg)

    def _on_cancelled(self):
        self._set_inputs_enabled(True)
        self.cancel_btn.setText("Close")
        self.progress_bar.setVisible(False)
        self.status_label.setText("Torrent creation cancelled.")

    def _copy_magnet_link(self):
        if not self._last_result:
            return
        uri = self._last_result.get("magnet_uri", "")
        if uri and QApplication.clipboard() is not None:
            QApplication.clipboard().setText(uri)
            self.status_label.setText("Magnet link copied to clipboard.")

    def _open_output_folder(self):
        if not self._last_result:
            return
        out_path = self._last_result.get("output_path", "")
        folder = os.path.dirname(out_path) if out_path else ""
        if folder and os.path.isdir(folder):
            if sys.platform == "win32":
                try:
                    os.startfile(folder)
                except Exception:
                    pass
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def _on_cancel_clicked(self):
        if self._worker is not None and self._worker.isRunning():
            self._worker.request_cancel()
            self.status_label.setText("Cancelling...")
            return
        self.reject()

    def closeEvent(self, event):
        if self._worker is not None and self._worker.isRunning():
            self._worker.request_cancel()
            self._worker.wait(1500)
        super().closeEvent(event)


class AppearanceSetupDialog(ThemedModalDialog):
    """First-launch & on-demand Theme + Layout Preset picker with live preview."""

    def __init__(self, main_window, is_first_launch=False, parent=None):
        base_dir = getattr(main_window, "base_dir", "")
        icon_path = os.path.join(base_dir, "BrassFork.png") if base_dir else ""
        if icon_path and not os.path.exists(icon_path):
            icon_path = os.path.join(base_dir, "BrassFork.ico")
        dlg_title = (
            "Welcome to BrassFork — Appearance & Layout"
            if is_first_launch else "Appearance & Layout Setup"
        )
        super().__init__(
            title=dlg_title,
            theme_spec=get_active_theme(),
            icon_path=icon_path,
            parent=parent or main_window,
        )
        self.main_window = main_window
        self.is_first_launch = is_first_launch
        self.orig_theme = main_window.settings.get("theme", "Dark")
        self.orig_layout = main_window.settings.get("layout_preset", layout_manager.DEFAULT_PRESET)
        self.orig_separate_completed = bool(main_window.settings.get("separate_completed_downloads", True))
        self.selected_separate_completed = self.orig_separate_completed
        self.selected_theme = self.orig_theme
        self.selected_layout = (
            self.orig_layout if self.orig_layout in layout_manager.LAYOUT_PRESETS
            else layout_manager.DEFAULT_PRESET
        )

        self.include_torrent_details_in_layouts = bool(
            main_window.settings.get("include_torrent_details_in_layouts", False)
        )

        self.setMinimumSize(740, 560)
        self.resize(790, 620)

        outer = self.body_layout
        outer.setContentsMargins(18, 14, 18, 16)
        outer.setSpacing(12)

        # Header
        title = QLabel(
            "Make BrassFork Yours" if is_first_launch else "Appearance & Layout Setup"
        )
        title.setStyleSheet("font-size: 18px; font-weight: 700; background: transparent;")
        outer.addWidget(title)

        subtitle = QLabel(
            "Pick a theme and layout preset to get started. Everything previews live—and you can "
            "change or drag & drop panels anytime under View."
        )
        subtitle.setObjectName("statLabel")
        subtitle.setWordWrap(True)
        outer.addWidget(subtitle)

        # Scrollable content area so extra custom themes never crowd the dialog
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        body = QWidget()
        body.setStyleSheet("background: transparent;")
        body_l = QVBoxLayout(body)
        body_l.setContentsMargins(0, 4, 4, 4)
        body_l.setSpacing(14)

        # --- SECTION 1: THEME PICKER ---
        theme_hdr = QLabel("1. CHOOSE YOUR THEME")
        theme_hdr.setObjectName("sectionTitle")
        body_l.addWidget(theme_hdr)

        theme_grid = QGridLayout()
        theme_grid.setSpacing(8)
        theme_grid.setColumnStretch(0, 1)
        theme_grid.setColumnStretch(1, 1)
        self._theme_group = QButtonGroup(self)
        self._theme_group.setExclusive(True)

        theme_names = list_theme_names()
        for idx, tname in enumerate(theme_names):
            spec = resolve_theme(tname)
            colors = spec.get("colors", {})
            is_custom = not spec.get("is_builtin", False)

            btn = QPushButton()
            btn.setObjectName("setupCard")
            btn.setCheckable(True)
            btn.setChecked(tname == self.selected_theme)
            btn.setMinimumHeight(60)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)

            card_l = QHBoxLayout(btn)
            card_l.setContentsMargins(12, 8, 12, 8)
            card_l.setSpacing(10)

            text_col = QVBoxLayout()
            text_col.setSpacing(2)
            name_lbl = QLabel(tname)
            name_lbl.setStyleSheet("font-size: 13px; font-weight: 700; background: transparent;")
            name_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            badge_lbl = QLabel("Custom Theme" if is_custom else "Built-in Theme")
            badge_lbl.setObjectName("statLabel")
            badge_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            text_col.addWidget(name_lbl)
            text_col.addWidget(badge_lbl)
            card_l.addLayout(text_col, stretch=1)

            # 4 color swatches from the theme's palette
            swatch_row = QHBoxLayout()
            swatch_row.setSpacing(4)
            for key in ("window_bg", "surface_solid", "accent", "text"):
                sw = QFrame()
                sw.setFixedSize(14, 14)
                sw.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                cval = colors.get(key, "#58a6ff")
                sw.setStyleSheet(
                    f"background-color: {cval}; border: 1px solid rgba(255,255,255,0.28); border-radius: 7px;"
                )
                swatch_row.addWidget(sw)
            card_l.addLayout(swatch_row)

            btn.clicked.connect(lambda checked=False, t=tname: self._preview_theme(t))
            self._theme_group.addButton(btn)
            theme_grid.addWidget(btn, idx // 2, idx % 2)

        body_l.addLayout(theme_grid)

        # --- SECTION 2: LAYOUT PRESET PICKER ---
        layout_hdr = QLabel("2. CHOOSE YOUR LAYOUT PRESET")
        layout_hdr.setObjectName("sectionTitle")
        body_l.addWidget(layout_hdr)

        layout_grid = QGridLayout()
        layout_grid.setSpacing(10)
        layout_grid.setColumnStretch(0, 1)
        layout_grid.setColumnStretch(1, 1)
        self._layout_group = QButtonGroup(self)
        self._layout_group.setExclusive(True)
        self._thumbs = []

        include_td = self.include_torrent_details_in_layouts
        card_min_h = 92 if include_td else 82

        for idx, pname in enumerate(layout_manager.list_preset_names()):
            btn = QPushButton()
            btn.setObjectName("setupCard")
            btn.setCheckable(True)
            btn.setChecked(pname == self.selected_layout)
            btn.setMinimumHeight(card_min_h)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)

            card_l = QHBoxLayout(btn)
            card_l.setContentsMargins(12, 9, 12, 9)
            card_l.setSpacing(12)

            thumb = LayoutThumbnailWidget(pname, btn, include_torrent_details=include_td)
            self._thumbs.append(thumb)
            card_l.addWidget(thumb, alignment=Qt.AlignmentFlag.AlignVCenter)

            text_col = QVBoxLayout()
            text_col.setContentsMargins(0, 0, 0, 0)
            text_col.setSpacing(3)
            plbl = QLabel(pname)
            plbl.setStyleSheet("font-size: 13px; font-weight: 700; background: transparent;")
            plbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            desc_text = layout_manager.get_preset_description(
                pname, include_torrent_details=include_td
            )
            dlbl = QLabel(desc_text)
            dlbl.setObjectName("statLabel")
            dlbl.setWordWrap(True)
            dlbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            dlbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            dlbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            text_col.addWidget(plbl)
            text_col.addWidget(dlbl)
            card_l.addLayout(text_col, stretch=1)

            btn.clicked.connect(lambda checked=False, p=pname: self._preview_layout(p))
            self._layout_group.addButton(btn)
            layout_grid.addWidget(btn, idx // 2, idx % 2)

        body_l.addLayout(layout_grid)

        # --- SECTION 3: QUEUE ORGANIZATION ---
        queue_hdr = QLabel("3. QUEUE ORGANIZATION")
        queue_hdr.setObjectName("sectionTitle")
        body_l.addWidget(queue_hdr)

        sep_card = QFrame()
        sep_card.setObjectName("bentoCard")
        sep_l = QHBoxLayout(sep_card)
        sep_l.setContentsMargins(12, 8, 12, 8)
        self.separate_completed_cb = QCheckBox(
            "Separate completed downloads below a Completed divider (reduces queue clutter)"
        )
        self.separate_completed_cb.setChecked(self.selected_separate_completed)
        self.separate_completed_cb.toggled.connect(self._preview_separate_completed)
        sep_l.addWidget(self.separate_completed_cb)
        body_l.addWidget(sep_card)

        body_l.addStretch()
        scroll.setWidget(body)
        outer.addWidget(scroll, stretch=1)

        # Footer
        footer = QHBoxLayout()
        footer.setSpacing(8)
        tip = QLabel("Tip: Press Ctrl+Shift+L anytime to drag & drop panels freely.")
        tip.setObjectName("statLabel")
        footer.addWidget(tip, stretch=1)

        cancel_btn = QPushButton("Skip" if is_first_launch else "Cancel")
        cancel_btn.clicked.connect(self.reject)
        footer.addWidget(cancel_btn)

        apply_btn = QPushButton("Apply && Continue" if is_first_launch else "Apply")
        apply_btn.setObjectName("primaryBtn")
        apply_btn.clicked.connect(self.accept)
        footer.addWidget(apply_btn)
        outer.addLayout(footer)

    def _preview_theme(self, theme_name):
        self.selected_theme = theme_name
        self.main_window.switch_theme(theme_name)
        self.apply_dialog_theme(get_active_theme())
        for t in self._thumbs:
            t.update()

    def _preview_layout(self, preset_name):
        self.selected_layout = preset_name
        self.main_window.apply_layout_preset(preset_name, save=False)

    def _preview_separate_completed(self, checked):
        self.selected_separate_completed = bool(checked)
        self.main_window.set_separate_completed_downloads(self.selected_separate_completed, save=False)

    def reject(self):
        if self.selected_theme != self.orig_theme:
            self.main_window.switch_theme(self.orig_theme)
            self.apply_dialog_theme(get_active_theme())
        if self.selected_layout != self.orig_layout:
            if self.orig_layout in layout_manager.LAYOUT_PRESETS:
                self.main_window.apply_layout_preset(self.orig_layout, save=False)
            else:
                self.main_window._restore_initial_layout()
        if self.selected_separate_completed != self.orig_separate_completed:
            self.main_window.set_separate_completed_downloads(self.orig_separate_completed, save=False)
        super().reject()


class DockDragHandle(QFrame):
    """Custom dock title bar shown in Customize Mode and on popped-out floating panels.

    Supports native Qt drag-to-move/dock, double-click to pop out or dock back in,
    right-click context menu, and a one-click Pop Out / Dock button.
    """

    def __init__(self, panel_id, title_text, is_floating, on_toggle_popout, on_context_menu, parent=None):
        super().__init__(parent)
        self.panel_id = panel_id
        self._on_toggle_popout = on_toggle_popout
        self._on_context_menu = on_context_menu
        self.setObjectName("dockDragHandle")
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip(
            "Drag to move or dock — double-click to dock back into main window"
            if is_floating
            else "Drag to move or stack — double-click to pop out as its own window"
        )

        hl = QHBoxLayout(self)
        hl.setContentsMargins(10, 4, 6, 4)
        hl.setSpacing(6)

        lbl = QLabel(title_text, self)
        lbl.setObjectName("dockDragTitle")
        lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        hl.addWidget(lbl)
        hl.addStretch()

        btn = QPushButton("↙ Dock" if is_floating else "↗ Pop Out", self)
        btn.setObjectName("dockPopoutBtn")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.setToolTip("Dock back into main window" if is_floating else "Pop out into an independent resizable window")
        btn.clicked.connect(lambda: self._on_toggle_popout(self.panel_id))
        hl.addWidget(btn)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._on_toggle_popout(self.panel_id)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event):
        self._on_context_menu(self.panel_id, event.globalPos())
        event.accept()


class ModularDockWidget(QDockWidget):
    """Theme-aware resizable QDockWidget that docks cleanly back on close when floating."""

    def __init__(self, panel_id, title, main_window):
        super().__init__(title, main_window)
        self.panel_id = panel_id
        self._main_window = main_window
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMouseTracking(True)
        self._resize_helper = FramelessResizeHelper(self, margin=10, only_when_floating=True)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self._resize_helper)
            self.destroyed.connect(lambda _=None, h=self._resize_helper, a=app: a.removeEventFilter(h))

    def paintEvent(self, event):
        if self.isFloating():
            spec = get_active_theme()
            colors = spec.get("colors", {})
            painter = QPainter(self)
            bg = _qcolor(colors.get("window_bg"), "#0d1117")
            painter.fillRect(self.rect(), bg)
            border = _qcolor(colors.get("border_hover", colors.get("menubar_border")), "#30363d")
            painter.setPen(QPen(border, 1))
            painter.drawRect(0, 0, self.width() - 1, self.height() - 1)
            return
        super().paintEvent(event)

    def closeEvent(self, event):
        if self.isFloating() and not getattr(self._main_window, "_closing", False):
            event.ignore()
            self._main_window.dock_panel_back(self.panel_id)
            return
        super().closeEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.isFloating() and not getattr(self._main_window, "_applying_layout", False):
            self._main_window._record_floating_geometry(self.panel_id)
            if self.panel_id == "controls":
                orient = (
                    Qt.DockWidgetArea.LeftDockWidgetArea
                    if self.height() > self.width() * 1.15
                    else Qt.DockWidgetArea.BottomDockWidgetArea
                )
                self._main_window._adapt_controls_orientation(orient)

    def moveEvent(self, event):
        super().moveEvent(event)
        if self.isFloating() and not getattr(self._main_window, "_applying_layout", False):
            self._main_window._record_floating_geometry(self.panel_id)


class MainWindow(QMainWindow):
    # Emitted from the connectivity-probe thread once a window-open probe
    # succeeds; carries `now` and is handled on the GUI thread.
    _offpeak_open_ready = pyqtSignal(object)
    _verify_finished = pyqtSignal(str, object, object, bool)
    _ipc_sources_received = pyqtSignal(list)
    _bg_ready = pyqtSignal(str, object, object)
    _vpn_interfaces_ready = pyqtSignal(int, object)

    def __init__(self, initial_settings=None):
        super().__init__()
        self.setWindowTitle(f"BrassFork {CURRENT_VERSION}")
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowSystemMenuHint
            | Qt.WindowType.WindowMinimizeButtonHint
            | Qt.WindowType.WindowMaximizeButtonHint
        )
        self._window_animator = WindowAnimator(self)
        self._first_show_animated = False
        self.resize(1000, 650)
        self.custom_title_bar = None
        self._resize_helper = FramelessResizeHelper(self)
        _app_inst = QApplication.instance()
        if _app_inst is not None:
            _app_inst.installEventFilter(self._resize_helper)
        
        if hasattr(sys, '_MEIPASS'):
            self.base_dir = sys._MEIPASS
        else:
            self.base_dir = os.path.dirname(os.path.abspath(__file__))
            
        icon_path = os.path.join(self.base_dir, 'BrassFork.ico')
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))
        
        self.settings = initial_settings if isinstance(initial_settings, dict) else load_settings()
        
        self.tasks = []
        self.max_workers = self.settings.get("max_workers", 3)
        self._turnstile_solver = None
        self._turnstile_solver_lock = threading.Lock()
        self._dl_session = None
        self._dl_session_lock = threading.Lock()
        self.is_all_selected = False
        self.extracted_folders = set()
        self.verified_folders = set()
        self._verify_finished.connect(self._on_verify_finished)
        self._bg_ready.connect(self._on_bg_ready)
        self._vpn_interfaces_ready.connect(self._on_vpn_interfaces_ready)
        self._vpn_refresh_gen = 0
        self._vpn_last_indicator_sig = None
        self._vpn_poll_timer = None
        self._closing = False
        self._force_quit = False
        self._tray_icon = None
        self._tray_notified = False
        self._completed_separator_item = None
        self._last_completed_layout_sig = None
        self._boot_sequence_scheduled = False
        self._chromium_updater = None

        self.backend_registry = BackendRegistry(
            http_backend=HttpDownloadBackend(
                worker_starter=lambda t: threading.Thread(
                    target=self.download_worker, args=(t,), daemon=True
                ).start()
            ),
            torrent_backend=TorrentDownloadBackend(engine=TorrentEngine(torrent_config=self.settings.get("torrent_settings"))),
        )
        self.backend_registry.apply_bandwidth_limit(self.settings.get("bandwidth_limit", 0))

        # Off-peak scheduler state (lightweight in-memory init before UI renders)
        self.schedule = self.settings.get("schedule") or offpeak.default_schedule()
        self.offpeak_controller = offpeak.OffPeakScheduler(self.schedule)
        self.offpeak_session = None
        self.offpeak_session_uids = None
        self._offpeak_probing = False
        self._offpeak_open_ready.connect(self._do_offpeak_open)

        self._history_hydrated = False
        self._theme_menu_built = False
        self.setup_ui()
        self._refresh_schedule_indicator()

        # Defer history hydration, tray shell registration, theme menu scan, and background services
        # until immediately after the first frame paints on screen.
        QTimer.singleShot(0, self._deferred_boot_init)

    @property
    def dl_session(self):
        if self._dl_session is None:
            with self._dl_session_lock:
                if self._dl_session is None:
                    from curl_cffi import requests as curl_requests
                    self._dl_session = curl_requests.Session(impersonate="chrome")
        return self._dl_session

    @property
    def turnstile_solver(self):
        if self._turnstile_solver is None:
            with self._turnstile_solver_lock:
                if self._turnstile_solver is None:
                    from cf_turnstile import TurnstileSolver
                    self._turnstile_solver = TurnstileSolver(
                        timeout=self.settings.get("captcha_timeout", 10),
                        show_window=self.settings.get("show_solver_browser", False),
                    )
        return self._turnstile_solver

    def _deferred_boot_init(self):
        """Hydrate history, tray, IPC, and background services immediately after Frame 0 paints."""
        if self._closing:
            return
        if not getattr(self, "_history_hydrated", False):
            self._history_hydrated = True
            self.load_tasks_from_history()
        if self._tray_icon is None:
            self._setup_tray_icon()
        self._sync_tray_behavior()
        if getattr(self, "_ipc_server", None) is None:
            self._start_ipc_server()
        if not getattr(self, "_theme_menu_built", False):
            self._theme_menu_built = True
            self.theme_actions = {}
        self.theme_menu.aboutToShow.connect(self._ensure_theme_menu_built)
        try:
            from chromium_updater import apply_pending_chromium_update
            apply_pending_chromium_update()
        except Exception as _exc:
            logging.warning("Pending Chromium update swap skipped: %s", _exc)

        activate_installed_libtorrent()

        self.manager_thread = threading.Thread(target=self.download_manager, daemon=True)
        self.manager_thread.start()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_ui)
        self.timer.start(500)

        self._progress_anim_timer = QTimer(self)
        self._progress_anim_timer.setInterval(33)
        self._progress_anim_timer.timeout.connect(self._tick_progress_animation)

        self.sched_timer = QTimer(self)
        self.sched_timer.timeout.connect(self.scheduler_tick)
        self.sched_timer.start(30_000)

        self._chromium_check_timer = QTimer(self)
        self._chromium_check_timer.timeout.connect(lambda: self._start_chromium_update_check(force=False))
        self._chromium_check_timer.start(12 * 3600 * 1000)

        if sys.platform == "win32" and hasattr(sys, 'frozen'):
            if self.settings.get("auto_check_updates", True):
                from update_logic import UpdateCheckerThread
                self.update_checker = UpdateCheckerThread(
                    CURRENT_VERSION,
                    GITHUB_REPO,
                    get_settings_path(),
                    force=False,
                    respect_cooldown=False,
                )
                self.update_checker.update_available.connect(self.prompt_update)
                self.update_checker.check_finished.connect(self.update_last_check_time)
                self.update_checker.start()
            if self._has_installed_chromium():
                self._start_chromium_update_check(force=False)

        self._refresh_wake_task()
        self._refresh_vpn_indicator(async_probe=True)
        QTimer.singleShot(350, self._run_boot_auto_start)
        QTimer.singleShot(800, self._check_pending_update)
        QTimer.singleShot(1200, self.scheduler_tick)
        QTimer.singleShot(2500, lambda: _trim_process_memory(clear_pixmap_cache=True))

        # First-launch Appearance & Layout Setup is chained after Welcome in _run_first_boot_sequence

    def _setup_tray_icon(self):
        try:
            if not QSystemTrayIcon.isSystemTrayAvailable():
                self._tray_icon = None
                return
            icon = self.windowIcon()
            if icon.isNull():
                ico_path = os.path.join(self.base_dir, "BrassFork.ico")
                png_path = os.path.join(self.base_dir, "BrassFork.png")
                if os.path.exists(ico_path):
                    icon = QIcon(ico_path)
                elif os.path.exists(png_path):
                    icon = QIcon(png_path)

            tray = QSystemTrayIcon(icon, self)
            tray.setToolTip(f"BrassFork {CURRENT_VERSION}")

            tray_menu = QMenu(self)
            show_act = QAction("Show BrassFork", self)
            show_act.triggered.connect(self.restore_from_tray)
            tray_menu.addAction(show_act)

            tray_menu.addSeparator()

            start_act = QAction("Start / Resume Downloads", self)
            start_act.triggered.connect(self.start_downloads)
            tray_menu.addAction(start_act)

            pause_act = QAction("Pause All Downloads", self)
            pause_act.triggered.connect(self._pause_all_from_tray)
            tray_menu.addAction(pause_act)

            tray_menu.addSeparator()

            quit_act = QAction("Exit BrassFork", self)
            quit_act.triggered.connect(self.quit_application)
            tray_menu.addAction(quit_act)

            tray.setContextMenu(tray_menu)
            tray.activated.connect(self._on_tray_activated)
            tray.hide()
            self._tray_icon = tray
        except Exception as exc:
            logging.error("Failed to initialize system tray icon: %s", exc)
            self._tray_icon = None

    def _sync_tray_behavior(self):
        enabled = bool(self.settings.get("close_to_tray", False))
        if sys.platform == "win32" and getattr(self, "_last_startup_tray_sync", None) != bool(self.settings.get("start_minimized_on_login", False)):
            self._last_startup_tray_sync = bool(self.settings.get("start_minimized_on_login", False))
            set_windows_startup_tray(self._last_startup_tray_sync)
        try:
            app = QApplication.instance()
            if app is not None:
                app.setQuitOnLastWindowClosed(not enabled)
        except Exception:
            pass
        if not enabled and self._tray_icon is not None and self._tray_icon.isVisible():
            self._tray_icon.hide()
            if not self.isVisible():
                self.showNormal()

    def _on_tray_activated(self, reason):
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.restore_from_tray()

    def restore_from_tray(self):
        if self._tray_icon is not None and self._tray_icon.isVisible():
            self._tray_icon.hide()
        self.showNormal()
        animator = getattr(self, "_window_animator", None)
        if animator is not None and self._window_animations_enabled():
            animator.animate_restore()
        elif self.windowOpacity() < 0.99:
            self.setWindowOpacity(1.0)
        self.raise_()
        self.activateWindow()

    def _pause_all_from_tray(self):
        changed = False
        for task in self.tasks:
            if (
                task.status in (
                    "Downloading", "Starting...", "Fetching Metadata...", "Checking Files...", "Seeding",
                    "Queued", "Pending", "Solving CAPTCHA...",
                    "Waiting for you to solve CAPTCHA", "Resolving Container...",
                )
                or (isinstance(task.status, str) and task.status.startswith("Waiting ("))
            ):
                if hasattr(self, "backend_registry"):
                    self.backend_registry.pause_task(task)
                else:
                    task.pause_flag = True
                    if task.status in ("Queued", "Pending"):
                        task.status = "Paused"
                changed = True
        if changed:
            self.trigger_history_save()

    def quit_application(self):
        self._force_quit = True
        self.close()

    def _window_animations_enabled(self) -> bool:
        return bool(self.settings.get("experimental_window_animations", False))

    def animate_minimize(self):
        animator = getattr(self, "_window_animator", None)
        if animator is not None and self._window_animations_enabled():
            animator.animate_minimize()
        else:
            self.showMinimized()

    def animate_toggle_maximize(self):
        animator = getattr(self, "_window_animator", None)
        if animator is not None and self._window_animations_enabled():
            animator.animate_toggle_maximize()
        elif self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def closeEvent(self, event):
        if (
            not self._force_quit
            and bool(self.settings.get("close_to_tray", False))
            and self._tray_icon is not None
            and QSystemTrayIcon.isSystemTrayAvailable()
        ):
            try:
                app = QApplication.instance()
                if app is not None:
                    app.setQuitOnLastWindowClosed(False)
                def _do_hide_to_tray():
                    self._tray_icon.show()
                    self.hide()
                    QTimer.singleShot(50, lambda: _trim_process_memory(clear_pixmap_cache=True))
                animator = getattr(self, "_window_animator", None)
                if animator is not None and self._window_animations_enabled():
                    animator.animate_hide_to_tray(_do_hide_to_tray)
                else:
                    _do_hide_to_tray()
                if not self._tray_notified:
                    self._tray_notified = True
                    self._tray_icon.showMessage(
                        "BrassFork",
                        "Still running in the background. Click the tray icon to restore, or right-click to exit.",
                        QSystemTrayIcon.MessageIcon.Information,
                        3000,
                    )
                event.ignore()
                return
            except Exception as exc:
                logging.error("Close-to-tray failed, exiting normally: %s", exc)

        animator = getattr(self, "_window_animator", None)
        if not self._closing and animator is not None and self._window_animations_enabled() and animator.intercept_close():
            event.ignore()
            return
        if self._closing:
            event.accept()
            return
        self._closing = True
        app = QApplication.instance()

        # 1. Capture layout & column widths while window is still valid (<1 ms)
        col_widths = dict(self.settings.get("column_widths") or {})
        for i in range(self.tree.columnCount()):
            if not self.tree.isColumnHidden(i):
                w = self.tree.columnWidth(i)
                if w > 0:
                    col_widths[str(i)] = w
        self.settings["column_widths"] = col_widths
        if hasattr(self, "_capture_layout_state"):
            self._capture_layout_state()

        # 2. Stop all UI timers immediately so no callbacks fire during teardown
        for _tname in (
            "timer",
            "sched_timer",
            "_chromium_check_timer",
            "_settings_save_timer",
            "_history_save_timer",
            "_vpn_poll_timer",
            "_progress_anim_timer",
        ):
            _tmr = getattr(self, _tname, None)
            if _tmr is not None:
                try:
                    _tmr.stop()
                except Exception:
                    pass
        if getattr(self, "torrent_inspector", None) is not None:
            try:
                self.torrent_inspector._refresh_timer.stop()
            except Exception:
                pass

        # 3. Hide-first instant visual exit: tray + main window + floating docks + dialogs vanish in <15 ms
        if self._tray_icon is not None:
            try:
                self._tray_icon.hide()
            except Exception:
                pass
        if hasattr(self, "backend_registry"):
            self.backend_registry.shutdown_all()
        if self._turnstile_solver is not None:
            self._turnstile_solver.stop()
        event.accept()
        app = QApplication.instance()
        if app is not None:
            try:
                app.setQuitOnLastWindowClosed(False)
                for _w in app.topLevelWidgets():
                    try:
                        _w.hide()
                    except Exception:
                        pass
                app.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
            except Exception:
                pass
        else:
            self.hide()

        # 4. Kill Chromium solver process tree immediately (<5 ms, zero lingering windows)
        if self._turnstile_solver is not None:
            try:
                self._turnstile_solver.stop_immediate()
            except Exception:
                pass

        # 5. Remove event filters, release sleep lock, stop IPC, and persist JSON atomically (invisible)
        if getattr(self, "_resize_helper", None) is not None and app is not None:
            try:
                app.removeEventFilter(self._resize_helper)
            except Exception:
                pass
        if getattr(self, "_ipc_server", None) is not None:
            try:
                self._ipc_server.stop()
            except Exception:
                pass
        offpeak.allow_sleep()
        save_history(self.tasks)
        save_settings(self.settings)

        # 6. Flush BitTorrent fastresume & stop HTTP backends on a bounded daemon thread, then hard-exit
        event.accept()
        def _bg_finalize():
            try:
                if hasattr(self, "backend_registry"):
                    self.backend_registry.shutdown_all()
            except Exception:
                pass

        t_fin = threading.Thread(target=_bg_finalize, name="BrassFork-Shutdown", daemon=True)
        t_fin.start()
        t_fin.join(timeout=2.0)
        try:
            logging.shutdown()
        except Exception:
            pass
        os._exit(0)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            animator = getattr(self, "_window_animator", None)
            was_minimized = bool(event.oldState() & Qt.WindowState.WindowMinimized)
            if animator is not None and not animator.is_suppressing_state_change and not self.isMinimized() and (was_minimized or self.windowOpacity() < 0.99):
                if self._window_animations_enabled():
                    animator.animate_restore()
                else:
                    self.setWindowOpacity(1.0)
            if self.isMinimized():
                QTimer.singleShot(50, lambda: _trim_process_memory(clear_pixmap_cache=True))
            if getattr(self, "custom_title_bar", None) is not None:
                self.custom_title_bar.sync_maximized_state(self.isMaximized())
            self.update()

    def setup_ui(self):
        png_icon_path = os.path.join(self.base_dir, 'BrassFork.png')
        ico_icon_path = os.path.join(self.base_dir, 'BrassFork.ico')
        tb_icon = png_icon_path if os.path.exists(png_icon_path) else ico_icon_path
        self.custom_title_bar = CustomTitleBar(self, icon_path=tb_icon, parent=self)
        self.setMenuWidget(self.custom_title_bar)
        self.custom_title_bar.apply_theme_spec(get_active_theme())
        menu_bar = self.custom_title_bar.menu_bar

        file_menu = menu_bar.addMenu("&File")
        
        open_torrent_action = QAction("&Open .torrent File...", self)
        open_torrent_action.setShortcut(QKeySequence("Ctrl+O"))
        open_torrent_action.triggered.connect(self.open_torrent_file_dialog)
        file_menu.addAction(open_torrent_action)

        create_torrent_action = QAction("&Create .torrent...", self)
        create_torrent_action.setShortcut(QKeySequence("Ctrl+Shift+N"))
        create_torrent_action.triggered.connect(lambda: self.open_create_torrent_dialog())
        file_menu.addAction(create_torrent_action)

        import_action = QAction("&Import Links from File...", self)
        import_action.triggered.connect(self.import_links_from_file)
        file_menu.addAction(import_action)
        
        settings_action = QAction("&Settings", self)
        settings_action.triggered.connect(self.open_settings_dialog)
        file_menu.addAction(settings_action)

        schedule_action = QAction("&Download Scheduler...", self)
        schedule_action.triggered.connect(self.open_queue_scheduler)
        file_menu.addAction(schedule_action)

        manage_queue_action = QAction("&Manage Queue Order...", self)
        manage_queue_action.triggered.connect(self.open_queue_manager)
        file_menu.addAction(manage_queue_action)

        file_menu.addSeparator()

        exit_action = QAction("&Exit", self)
        exit_action.triggered.connect(self.quit_application)
        file_menu.addAction(exit_action)

        view_menu = menu_bar.addMenu("&View")
        
        self.theme_menu = view_menu.addMenu("&Theme")
        self.theme_actions = {}
        self._bg_pixmap = None
        self._bg_pixmap_path = ""
        self._bg_raw_cache = {}
        self._bg_scaled_cache = {}
        self._bg_composited_cache = OrderedDict()
        self._bg_composited_bytes = 0
        self._bg_decode_pending_path = ""
        self._theme_transition_overlay = None
        self._settings_save_timer = QTimer(self)
        self._settings_save_timer.setSingleShot(True)
        self._settings_save_timer.timeout.connect(lambda: save_settings(self.settings))
        self._rebuild_theme_menu()
        self.reload_theme_background(async_load=True, apply_title_bar=False)

        self.layout_menu = view_menu.addMenu("&Layout")
        self.layout_preset_actions = {}
        self.panel_toggle_actions = {}
        self._customize_mode = False
        self._applying_layout = False
        self._queue_filter_category = "All"

        for preset_name in layout_manager.list_preset_names():
            act = QAction(preset_name, self)
            act.setCheckable(True)
            act.triggered.connect(lambda checked=False, p=preset_name: self.apply_layout_preset(p))
            self.layout_menu.addAction(act)
            self.layout_preset_actions[preset_name] = act

        self.custom_layout_action = QAction("Custom (Saved)", self)
        self.custom_layout_action.setCheckable(True)
        self.custom_layout_action.setEnabled(False)
        self.layout_menu.addAction(self.custom_layout_action)

        self.layout_menu.addSeparator()

        self.customize_layout_action = QAction("Customize Layout (Drag && Drop)", self)
        self.customize_layout_action.setCheckable(True)
        self.customize_layout_action.setShortcut(QKeySequence("Ctrl+Shift+L"))
        self.customize_layout_action.triggered.connect(self.set_customize_mode)
        self.layout_menu.addAction(self.customize_layout_action)

        self.layout_menu.addSeparator()

        self.panels_menu = self.layout_menu.addMenu("Panels")
        for pid in layout_manager.CORE_PANEL_IDS:
            p_act = QAction(layout_manager.PANEL_META[pid]["title"].replace("&", "&&"), self)
            p_act.setCheckable(True)
            p_act.setChecked(pid != "torrent_details")
            p_act.triggered.connect(lambda checked=False, p=pid: self._toggle_panel_visibility(p, checked))
            self.panels_menu.addAction(p_act)
            self.panel_toggle_actions[pid] = p_act

        self.search_bar_toggle_action = QAction("Queue Search Bar", self)
        self.search_bar_toggle_action.setCheckable(True)
        self.search_bar_toggle_action.setChecked(True)
        self.search_bar_toggle_action.triggered.connect(self._toggle_search_bar)
        self.panels_menu.addAction(self.search_bar_toggle_action)

        self.panels_menu.addSeparator()
        self.torrent_panels_menu = self.panels_menu.addMenu("Torrent Panels")
        for pid in layout_manager.TORRENT_SUBPANEL_IDS:
            p_act = QAction(layout_manager.PANEL_META[pid]["title"].replace("&", "&&"), self)
            p_act.setCheckable(True)
            p_act.setChecked(False)
            p_act.triggered.connect(lambda checked=False, p=pid: self._toggle_panel_visibility(p, checked))
            self.torrent_panels_menu.addAction(p_act)
            self.panel_toggle_actions[pid] = p_act

        self.separate_completed_action = QAction("Separate Completed Downloads", self)
        self.separate_completed_action.setCheckable(True)
        self.separate_completed_action.setChecked(bool(self.settings.get("separate_completed_downloads", True)))
        self.separate_completed_action.triggered.connect(
            lambda checked=False: self.set_separate_completed_downloads(checked, save=True)
        )
        self.layout_menu.addAction(self.separate_completed_action)

        self.layout_menu.addSeparator()

        dock_all_action = QAction("Dock All Floating Panels", self)
        dock_all_action.triggered.connect(self.dock_all_floating_panels)
        self.layout_menu.addAction(dock_all_action)

        reset_layout_action = QAction("Reset Current Layout", self)
        reset_layout_action.triggered.connect(self.reset_current_layout)
        self.layout_menu.addAction(reset_layout_action)

        view_menu.addSeparator()
        appearance_setup_action = QAction("&Appearance && Layout Setup...", self)
        appearance_setup_action.triggered.connect(lambda: self.open_appearance_setup_dialog(is_first_launch=False))
        view_menu.addAction(appearance_setup_action)

        help_menu = menu_bar.addMenu("&Help")
        
        github_action = QAction("&GitHub Repository", self)
        github_action.triggered.connect(self.open_github_link)
        help_menu.addAction(github_action)
        
        contributing_action = QAction("C&ontributing Guide", self)
        contributing_action.triggered.connect(self.show_contributing_dialog)
        help_menu.addAction(contributing_action)
        
        help_menu.addSeparator()
        
        welcome_action = QAction("&Welcome", self)
        welcome_action.triggered.connect(self.show_warning_dialog_manual)
        help_menu.addAction(welcome_action)
        
        check_update_action = QAction("Check for &Updates...", self)
        check_update_action.triggered.connect(self.manual_update_check)
        help_menu.addAction(check_update_action)

        about_menu = menu_bar.addMenu("&About")
        
        about_action = QAction("&About BrassFork", self)
        about_action.triggered.connect(self.show_about_dialog)
        about_menu.addAction(about_action)

        # Apply subtle translucency, fade-in, and lighter window dim to all top dropdown menus and submenus
        self._menu_backdrop_coordinator = TopMenuBackdropCoordinator(self)
        for _top_menu in (
            file_menu,
            view_menu,
            self.theme_menu,
            self.layout_menu,
            self.panels_menu,
            help_menu,
            about_menu,
        ):
            install_menu_fade(_top_menu, backdrop_coordinator=self._menu_backdrop_coordinator)
        
        # Enable modern nested & tabbed drag-and-drop docking
        self.setDockOptions(
            QMainWindow.DockOption.AnimatedDocks
            | QMainWindow.DockOption.AllowNestedDocks
            | QMainWindow.DockOption.AllowTabbedDocks
        )
        try:
            self.setTabPosition(
                Qt.DockWidgetArea.LeftDockWidgetArea
                | Qt.DockWidgetArea.RightDockWidgetArea
                | Qt.DockWidgetArea.TopDockWidgetArea
                | Qt.DockWidgetArea.BottomDockWidgetArea,
                QTabWidget.TabPosition.North,
            )
        except Exception as exc:
            logging.error("setTabPosition failed: %s", exc)

        # CENTRAL HERO CANVAS: Customize Banner + Queue Filter Toolbar + Queue Tree
        central_widget = QWidget()
        central_widget.setObjectName("centralCanvas")
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(8, 6, 8, 6)
        main_layout.setSpacing(6)

        # Floating Customize Mode Banner (hidden unless Customize Layout is enabled)
        self.customize_banner = QFrame()
        self.customize_banner.setObjectName("customizeBanner")
        banner_layout = QHBoxLayout(self.customize_banner)
        banner_layout.setContentsMargins(12, 6, 10, 6)
        banner_layout.setSpacing(10)
        banner_lbl = QLabel("Customize Mode: Drag any panel by its ⋮⋮ handle to move or stack — double-click a handle (or right-click any panel) to pop it out as its own window.")
        banner_lbl.setObjectName("customizeBannerText")
        banner_lbl.setWordWrap(True)
        banner_layout.addWidget(banner_lbl, stretch=1)
        done_custom_btn = QPushButton("Done Customizing")
        done_custom_btn.setToolTip("Exit layout customize mode and lock panel positions.")
        done_custom_btn.setObjectName("primaryBtn")
        done_custom_btn.clicked.connect(lambda: self.set_customize_mode(False))
        banner_layout.addWidget(done_custom_btn)
        self.customize_banner.setVisible(False)
        main_layout.addWidget(self.customize_banner)

        # Modern Queue Filter & Search Toolbar
        self.queue_toolbar = QFrame()
        self.queue_toolbar.setObjectName("queueToolbar")
        qt_layout = QHBoxLayout(self.queue_toolbar)
        qt_layout.setContentsMargins(10, 5, 10, 5)
        qt_layout.setSpacing(8)

        queue_title = QLabel("DOWNLOAD QUEUE")
        queue_title.setObjectName("sectionTitle")
        qt_layout.addWidget(queue_title)

        self.queue_search_input = QLineEdit()
        self.queue_search_input.setToolTip("Filter the download queue by filename, folder name, or status.")
        self.queue_search_input.setPlaceholderText("Filter queue by filename or status...")
        self.queue_search_input.setClearButtonEnabled(True)
        self.queue_search_input.textChanged.connect(self._apply_queue_filter)
        qt_layout.addWidget(self.queue_search_input, stretch=1)

        self.filter_pills = {}
        self._filter_btn_group = QButtonGroup(self)
        self._filter_btn_group.setExclusive(True)
        for cat in ("All", "Active", "Done", "Errors"):
            pill = QPushButton(cat)
            pill.setObjectName("filterPill")
            pill.setCheckable(True)
            pill.setChecked(cat == "All")
            pill.clicked.connect(lambda checked=False, c=cat: self._set_queue_filter_category(c))
            self._filter_btn_group.addButton(pill)
            qt_layout.addWidget(pill)
            self.filter_pills[cat] = pill

        self.inspector_toggle_btn = QPushButton("Torrent Details")
        self.inspector_toggle_btn.setObjectName("filterPill")
        self.inspector_toggle_btn.setCheckable(True)
        self.inspector_toggle_btn.setChecked(True)
        self.inspector_toggle_btn.setToolTip("Show or hide the dockable Torrent Details panel (General, Graph, Trackers, Peers, Content, HTTP Sources)")
        self.inspector_toggle_btn.toggled.connect(self._toggle_torrent_inspector)
        qt_layout.addWidget(self.inspector_toggle_btn)

        self.manage_queue_btn = QPushButton("Manage Queue")
        self.manage_queue_btn.setToolTip("Open Download Queue Manager to drag-and-drop folders or files, or auto-sort")
        self.manage_queue_btn.clicked.connect(self.open_queue_manager)
        qt_layout.addWidget(self.manage_queue_btn)

        main_layout.addWidget(self.queue_toolbar)

        # MAIN QUEUE TREE
        self.tree = QTreeWidget()
        self.tree.setUniformRowHeights(True)
        self.tree.setColumnCount(len(QUEUE_COLUMNS))
        self.tree.setHeaderLabels([c[1] for c in QUEUE_COLUMNS])
        self.tree.setItemDelegate(ProgressBarDelegate(self.tree))

        hdr = self.tree.header()
        saved_widths = self.settings.get("column_widths", {}) or {}
        for i, (_ckey, _clbl, default_w, _def_vis, _bt_vis) in enumerate(QUEUE_COLUMNS):
            hdr.setSectionResizeMode(i, QHeaderView.ResizeMode.Interactive)
            w = saved_widths.get(str(i))
            self.tree.setColumnWidth(i, int(w) if (w and int(w) > 0) else default_w)

        hdr.moveSection(1, 0)
        hdr.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        hdr.customContextMenuRequested.connect(self._show_queue_header_menu)
        self._apply_queue_column_visibility()
        self.tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.show_tree_context_menu)
        self.tree.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.tree.installEventFilter(self)
        self.tree.itemClicked.connect(self.handle_item_clicked)
        self.tree.itemSelectionChanged.connect(self.handle_item_selection_changed)
        self._inspector_user_closed = False
        main_layout.addWidget(self.tree, stretch=1)

        # --- MODULAR DOCK 1: INGEST & LINKS ---
        ingest_wrap = QWidget()
        ingest_wrap_l = QVBoxLayout(ingest_wrap)
        ingest_wrap_l.setContentsMargins(6, 4, 6, 4)
        ingest_wrap_l.setSpacing(0)

        left_card = QFrame()
        left_card.setObjectName("bentoCard")
        left_layout = QVBoxLayout(left_card)
        left_layout.setContentsMargins(10, 8, 10, 8)
        left_layout.setSpacing(7)

        left_header = QHBoxLayout()
        left_header.setSpacing(6)
        left_title = QLabel("DOWNLOAD QUEUE INGEST")
        left_title.setObjectName("sectionTitle")
        left_header.addWidget(left_title)
        left_header.addStretch()

        open_tor_btn = QPushButton("Open .torrent...")
        open_tor_btn.setToolTip("Open one or more .torrent files from your computer")
        open_tor_btn.clicked.connect(self.open_torrent_file_dialog)
        left_header.addWidget(open_tor_btn)

        paste_btn = QPushButton("Paste Clipboard")
        paste_btn.setToolTip("Paste download URLs or magnet links from your clipboard into the box below.")
        paste_btn.clicked.connect(self.paste_from_clipboard)
        left_header.addWidget(paste_btn)
        left_layout.addLayout(left_header)

        self.text_links = QTextEdit()
        self.text_links.setPlaceholderText("Paste download URLs, magnet:? links, or drop .torrent files here...")
        self.setAcceptDrops(True)
        self.text_links.setAcceptRichText(False)
        self.text_links.setMinimumHeight(68)
        self.text_links.installEventFilter(self)
        left_layout.addWidget(self.text_links, stretch=1)

        dir_row = QHBoxLayout()
        dir_row.setSpacing(6)
        dir_label = QLabel("Save To:")
        dir_label.setObjectName("statLabel")
        dir_row.addWidget(dir_label)

        default_dir = self.settings.get("default_save_dir", os.path.join(os.path.expanduser("~"), "Downloads"))
        self.dir_input = QLineEdit(default_dir)
        dir_row.addWidget(self.dir_input, stretch=1)

        browse_btn = QPushButton("Browse")
        browse_btn.clicked.connect(self.browse_dir)
        dir_row.addWidget(browse_btn)
        left_layout.addLayout(dir_row)

        add_btn = QPushButton("Add to Queue")
        add_btn.setToolTip("Add the links or magnet URLs above to the download queue.")
        add_btn.setObjectName("primaryBtn")
        add_btn.clicked.connect(self.add_links)
        left_layout.addWidget(add_btn)

        ingest_wrap_l.addWidget(left_card)

        # --- MODULAR DOCK 2: LIVE TELEMETRY ---
        telemetry_wrap = QWidget()
        telemetry_wrap_l = QVBoxLayout(telemetry_wrap)
        telemetry_wrap_l.setContentsMargins(6, 4, 6, 4)
        telemetry_wrap_l.setSpacing(0)

        right_card = QFrame()
        right_card.setObjectName("statusCard")
        right_layout = QVBoxLayout(right_card)
        right_layout.setContentsMargins(10, 8, 10, 8)
        right_layout.setSpacing(5)

        status_header = QHBoxLayout()
        status_header.setSpacing(6)
        right_title = QLabel("LIVE TELEMETRY")
        right_title.setObjectName("sectionTitle")
        status_header.addWidget(right_title)

        self.schedule_dot = ScheduleDot()
        self.schedule_dot.clicked.connect(self.open_queue_scheduler)
        self.schedule_dot.setVisible(False)
        status_header.addWidget(self.schedule_dot)

        self.vpn_indicator_label = QLabel("")
        self.vpn_indicator_label.setObjectName("vpnIndicator")
        self.vpn_indicator_label.setVisible(False)
        status_header.addWidget(self.vpn_indicator_label)

        status_header.addStretch()

        self.global_speed_label = QLabel("0.00 MB/s")
        self.global_speed_label.setObjectName("speedDisplay")
        status_header.addWidget(self.global_speed_label)
        right_layout.addLayout(status_header)

        self.speed_graph = LiveSpeedGraph(max_points=35)
        self.speed_graph.setMinimumHeight(42)
        self.speed_graph.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        right_layout.addWidget(self.speed_graph, stretch=1)

        stats_grid = QGridLayout()
        stats_grid.setContentsMargins(0, 2, 0, 0)
        stats_grid.setHorizontalSpacing(10)
        stats_grid.setVerticalSpacing(1)

        self.stat_active_val = QLabel("0")
        self.stat_active_val.setObjectName("statValue")
        stat_active_lbl = QLabel("Active")
        stat_active_lbl.setObjectName("statLabel")
        stats_grid.addWidget(self.stat_active_val, 0, 0)
        stats_grid.addWidget(stat_active_lbl, 1, 0)

        self.stat_queued_val = QLabel("0")
        self.stat_queued_val.setObjectName("statValue")
        stat_queued_lbl = QLabel("Queued")
        stat_queued_lbl.setObjectName("statLabel")
        stats_grid.addWidget(self.stat_queued_val, 0, 1)
        stats_grid.addWidget(stat_queued_lbl, 1, 1)

        self.stat_done_val = QLabel("0")
        self.stat_done_val.setObjectName("statValue")
        stat_done_lbl = QLabel("Done")
        stat_done_lbl.setObjectName("statLabel")
        stats_grid.addWidget(self.stat_done_val, 0, 2)
        stats_grid.addWidget(stat_done_lbl, 1, 2)

        right_layout.addLayout(stats_grid)
        telemetry_wrap_l.addWidget(right_card)

        # --- MODULAR DOCK 3: ACTION CONTROLS ---
        controls_wrap = QWidget()
        controls_wrap_l = QVBoxLayout(controls_wrap)
        controls_wrap_l.setContentsMargins(6, 4, 6, 6)
        controls_wrap_l.setSpacing(0)

        controls_card = QFrame()
        controls_card.setObjectName("bentoCard")
        self.controls_box_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, controls_card)
        self.controls_box_layout.setContentsMargins(10, 6, 10, 6)
        self.controls_box_layout.setSpacing(7)

        self.select_all_btn = QPushButton("Select All")
        self.select_all_btn.setToolTip("Select or deselect all visible items in the download queue.")
        self.select_all_btn.clicked.connect(self.toggle_select_all)
        self.controls_box_layout.addWidget(self.select_all_btn)

        self.collapse_btn = QPushButton("Collapse")
        self.collapse_btn.setToolTip("Collapse the selected download folder(s). Use with Select All to collapse everything.")
        self.collapse_btn.clicked.connect(self.collapse_selected)
        self.controls_box_layout.addWidget(self.collapse_btn)

        self.expand_btn = QPushButton("Expand")
        self.expand_btn.setToolTip("Expand the selected download folder(s). Use with Select All to expand everything.")
        self.expand_btn.clicked.connect(self.expand_selected)
        self.controls_box_layout.addWidget(self.expand_btn)

        self.start_btn = QPushButton("Start / Resume")
        self.start_btn.setObjectName("successBtn")
        self.start_btn.setToolTip("Start queued downloads or resume paused ones.")
        self.start_btn.clicked.connect(self.start_downloads)
        self.controls_box_layout.addWidget(self.start_btn)

        self.pause_btn = QPushButton("Pause")
        self.pause_btn.setObjectName("warningBtn")
        self.pause_btn.setToolTip("Pause the selected active download(s).")
        self.pause_btn.clicked.connect(self.pause_selected)
        self.controls_box_layout.addWidget(self.pause_btn)

        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setObjectName("dangerBtn")
        self.cancel_btn.setToolTip("Cancel the selected active download(s) and stop their transfers.")
        self.cancel_btn.clicked.connect(self.cancel_selected)
        self.controls_box_layout.addWidget(self.cancel_btn)

        self.retry_btn = QPushButton("Retry")
        self.retry_btn.setObjectName("purpleBtn")
        self.retry_btn.setToolTip("Retry the selected failed or canceled download(s).")
        self.retry_btn.clicked.connect(self.retry_selected)
        self.controls_box_layout.addWidget(self.retry_btn)

        self.force_redownload_btn = QPushButton("Force Redownload")
        self.force_redownload_btn.setObjectName("darkRedBtn")
        self.force_redownload_btn.setToolTip("Re-download the selected item(s) from scratch, overwriting existing files.")
        self.force_redownload_btn.clicked.connect(self.force_redownload_selected)
        self.controls_box_layout.addWidget(self.force_redownload_btn)

        self.copy_log_btn = QPushButton("Copy Error Details")
        self.copy_log_btn.setToolTip("Copy the error message and details for the selected item(s) to the clipboard.")
        self.copy_log_btn.clicked.connect(self.copy_selected_error_log)
        self.controls_box_layout.addWidget(self.copy_log_btn)

        self.delete_btn = QPushButton("Delete")
        self.delete_btn.setToolTip("Remove the selected item(s) from the download queue.")
        self.delete_btn.clicked.connect(self.delete_selected)
        self.controls_box_layout.addWidget(self.delete_btn)

        self.controls_box_layout.addStretch()

        self.extract_checkbox = QCheckBox("Auto-Extract")
        self.extract_checkbox.setChecked(self.settings.get("extract_after_download", False))
        self.extract_checkbox.setToolTip("Automatically extract supported archives (.zip, .rar, .7z) once finished.")
        self.controls_box_layout.addWidget(self.extract_checkbox)

        clear_btn = QPushButton("Clear Done")
        clear_btn.setToolTip("Remove all completed items from the queue list (keeps downloaded files on disk).")
        clear_btn.clicked.connect(self.clear_finished)
        self.controls_box_layout.addWidget(clear_btn)

        controls_wrap_l.addWidget(controls_card)

        # --- MODULAR DOCK 4: TORRENT DETAILS ---
        torrent_details_wrap = QWidget()
        torrent_details_wrap_l = QVBoxLayout(torrent_details_wrap)
        torrent_details_wrap_l.setContentsMargins(6, 4, 6, 6)
        torrent_details_wrap_l.setSpacing(0)

        self.torrent_inspector = TorrentInspectorPanel(
            get_engine_cb=self._get_torrent_engine,
            get_accent_cb=lambda: (get_active_theme() or {}).get("accent", "#d4a24c"),
            on_task_mutated_cb=self._on_inspector_task_mutated,
            parent=torrent_details_wrap,
        )
        self.torrent_inspector.closed_by_user.connect(self._on_inspector_closed_by_user)
        self.torrent_inspector.pieces_popout_requested.connect(
            lambda: self._pop_out_torrent_subpanel("torrent_pieces", float_window=True)
        )
        self.torrent_inspector.tab_popout_requested.connect(
            lambda pid, gpos: self._pop_out_torrent_subpanel(pid, float_window=True, global_pos=gpos)
        )
        torrent_details_wrap_l.addWidget(self.torrent_inspector)

        # --- STANDALONE MODULAR TORRENT SUBPANELS (Pieces Bar + detachable tabs) ---
        self._torrent_subpanel_layouts = {}
        subpanel_widgets = []
        pieces_wrap = QWidget()
        pieces_wrap_l = QVBoxLayout(pieces_wrap)
        pieces_wrap_l.setContentsMargins(6, 4, 6, 6)
        pieces_wrap_l.setSpacing(0)
        self.standalone_pieces_panel = StandalonePieceMapPanel(pieces_wrap)
        pieces_wrap_l.addWidget(self.standalone_pieces_panel)
        self.torrent_inspector.register_external_pieces_panel(self.standalone_pieces_panel)
        subpanel_widgets.append(("torrent_pieces", pieces_wrap))

        for sub_pid in layout_manager.TORRENT_SUBPANEL_IDS:
            if sub_pid == "torrent_pieces":
                continue
            sw = QWidget()
            sl = QVBoxLayout(sw)
            sl.setContentsMargins(6, 4, 6, 6)
            sl.setSpacing(0)
            self._torrent_subpanel_layouts[sub_pid] = sl
            subpanel_widgets.append((sub_pid, sw))

        # Register modular pop-out QDockWidgets
        self.docks = {}
        self._dock_drag_handles = {}
        self._popout_in_progress = set()
        panel_ctx_targets = {
            "ingest": (ingest_wrap, left_card, left_title),
            "telemetry": (telemetry_wrap, right_card, right_title),
            "controls": (controls_wrap, controls_card),
            "torrent_details": (torrent_details_wrap, self.torrent_inspector, self.torrent_inspector.title_lbl),
        }
        for sub_pid, sw in subpanel_widgets:
            panel_ctx_targets[sub_pid] = (sw,)

        self.torrent_inspector.set_external_visibility_cb(
            lambda: any(
                pid in self.docks and self.docks[pid].isVisible()
                for pid in layout_manager.TORRENT_SUBPANEL_IDS
            )
        )

        for pid, content_widget in [
            ("ingest", ingest_wrap),
            ("telemetry", telemetry_wrap),
            ("controls", controls_wrap),
            ("torrent_details", torrent_details_wrap),
        ] + subpanel_widgets:
            meta = layout_manager.PANEL_META[pid]
            dock = ModularDockWidget(pid, f"BrassFork — {meta['title']}", self)
            dock.setObjectName(meta["object_name"])
            dock.setWidget(content_widget)
            dock.setAllowedAreas(Qt.DockWidgetArea.AllDockWidgetAreas)
            dock.setFeatures(
                QDockWidget.DockWidgetFeature.DockWidgetMovable
                | QDockWidget.DockWidgetFeature.DockWidgetFloatable
                | QDockWidget.DockWidgetFeature.DockWidgetClosable
            )
            dock.dockLocationChanged.connect(lambda area, p=pid: self._on_dock_changed(p, area))
            dock.topLevelChanged.connect(lambda floating, p=pid: self._on_dock_top_level_changed(p, floating))
            dock.visibilityChanged.connect(lambda vis, p=pid: self._sync_panel_check(p, vis))
            for ctx_w in (dock, *panel_ctx_targets[pid]):
                ctx_w.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                ctx_w.customContextMenuRequested.connect(
                    lambda pos, p=pid, w=ctx_w: self._show_panel_context_menu(p, w.mapToGlobal(pos))
                )
            self.docks[pid] = dock

        # Restore saved layout or apply Modern Sidebar preset
        self._restore_initial_layout()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_selected()
        elif event.key() == Qt.Key.Key_F:
            self.force_redownload_selected()
        else:
            super().keyPressEvent(event)

    def eventFilter(self, source, event):
        if source == self.text_links and event.type() == QEvent.Type.KeyPress:
            if event.matches(QKeySequence.StandardKey.Paste):
                self.paste_from_clipboard()
                return True
        if source == self.text_links and event.type() == QEvent.Type.DragEnter:
            if self._mime_has_ingest_sources(event.mimeData()):
                event.acceptProposedAction()
                return True
        if source == self.text_links and event.type() == QEvent.Type.Drop:
            sources = self._sources_from_mime(event.mimeData())
            if sources:
                event.acceptProposedAction()
                self.ingest_sources(sources, from_external=True)
                return True
        if hasattr(self, 'tree') and source == self.tree and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
                self.delete_selected()
                return True
            if event.key() == Qt.Key.Key_F:
                self.force_redownload_selected()
                return True
            if event.key() == Qt.Key.Key_S:
                self.start_downloads()
                return True
            if event.key() == Qt.Key.Key_P:
                self.pause_selected()
                return True
            if event.key() == Qt.Key.Key_Space:
                selected = self.get_selected_tasks()
                if selected:
                    if selected[0].status in ("Downloading", "Starting..."):
                        self.pause_selected()
                    else:
                        self.start_downloads()
                return True
            if event.key() == Qt.Key.Key_C:
                self.cancel_selected()
                return True
            if event.key() == Qt.Key.Key_R:
                self.retry_selected()
                return True
        return super().eventFilter(source, event)

    def _sync_theme_menu_checks(self, active_name: str = None):
        target = active_name or self.settings.get("theme", "Dark")
        for name, action in getattr(self, "theme_actions", {}).items():
            action.setChecked(name == target)

    def _ensure_theme_menu_built(self):
        if not getattr(self, "_theme_menu_built", False):
            self._theme_menu_built = True
            self._rebuild_theme_menu()
        else:
            self._sync_theme_menu_checks()

    def _rebuild_theme_menu(self):
        self.theme_menu.clear()
        self.theme_actions = {}
        self._theme_action_group = QActionGroup(self.theme_menu)
        self._theme_action_group.setExclusive(True)
        available = list_theme_names()
        current_theme = self.settings.get("theme", "Dark")
        if current_theme not in available:
            current_theme = "Dark"

        custom_themes = [name for name in available if name not in BUILTIN_THEMES]

        for name in BUILTIN_THEMES:
            action = QAction(f"{name} Theme", self.theme_menu, checkable=True)
            self._theme_action_group.addAction(action)
            action.setChecked(name == current_theme)
            action.triggered.connect(lambda checked=False, t=name: (self.theme_menu.hide(), QTimer.singleShot(0, lambda tn=t: self.switch_theme(tn))))
            self.theme_menu.addAction(action)
            self.theme_actions[name] = action

        if custom_themes:
            self.theme_menu.addSeparator()
            for name in custom_themes:
                action = QAction(name, self.theme_menu, checkable=True)
                self._theme_action_group.addAction(action)
                action.setChecked(name == current_theme)
                action.triggered.connect(lambda checked=False, t=name: (self.theme_menu.hide(), QTimer.singleShot(0, lambda tn=t: self.switch_theme(tn))))
                self.theme_menu.addAction(action)
                self.theme_actions[name] = action

        self.theme_menu.addSeparator()
        studio_action = QAction("Theme Studio...", self)
        studio_action.triggered.connect(self.open_theme_studio)
        self.theme_menu.addAction(studio_action)

        reload_action = QAction("Reload Themes", self)
        reload_action.triggered.connect(self.reload_themes)
        self.theme_menu.addAction(reload_action)

        open_folder_action = QAction("Open Themes Folder...", self)
        open_folder_action.triggered.connect(self.open_themes_folder)
        self.theme_menu.addAction(open_folder_action)

    def _start_theme_prewarm(self):
        """Pre-resolve theme specs, warm Tier-1 compressed wallpaper bytes (<= 3 MiB), and
        pre-decode 1 wallpaper at physical target pixels off the UI thread."""
        if getattr(self, "_closing", False):
            return
        dpr = max(1.0, float(self.devicePixelRatioF() or 1.0))
        phys_w = max(1, int(round(self.width() * dpr)))
        phys_h = max(1, int(round(self.height() * dpr)))
        def _worker():
            try:
                for name in list_theme_names():
                    spec = resolve_theme(name)
                    # Pre-populate compiled runtime QSS cache too
                    _optimize_qss_for_runtime(spec.get("qss", ""), cache_result=True, spec=spec)
                    bg = spec.get("background", {})
                    bg_path = bg.get("resolved_image", "")
                    fit = bg.get("fit", "cover")
                    if bg_path and os.path.isfile(bg_path):
                        _read_bg_file_bytes(bg_path)
                        skey = (bg_path, phys_w, phys_h, fit)
                        if skey not in _PREWARMED_SCALED_BG and len(_PREWARMED_SCALED_BG) < 1:
                            img = _decode_wallpaper_to_target(bg_path, phys_w, phys_h, fit)
                            if not img.isNull():
                                _PREWARMED_SCALED_BG[skey] = img
            except Exception:
                pass
        threading.Thread(target=_worker, name="BrassFork-ThemePrewarm", daemon=True).start()

    def reload_themes(self):
        invalidate_theme_cache()
        _PREWARMED_BG_IMAGES.clear()
        _PREWARMED_SCALED_BG.clear()
        self._clear_bg_caches()
        with _BG_BYTES_CACHE_LOCK:
            _BG_BYTES_CACHE.clear()
            global _BG_BYTES_CACHE_BYTES
            _BG_BYTES_CACHE_BYTES = 0
        self._bg_pixmap = None
        self._bg_pixmap_path = ""
        current = self.settings.get("theme", "Dark")
        self._rebuild_theme_menu()
        self.switch_theme(current, force=True)

    def open_themes_folder(self):
        user_dir = get_user_themes_dir()
        try:
            os.makedirs(user_dir, exist_ok=True)
        except OSError:
            pass
        QDesktopServices.openUrl(QUrl.fromLocalFile(user_dir))

    def open_theme_studio(self):
        global _LIVE_DRAG_ACTIVE
        from theme_editor import ThemeStudioDialog
        dlg = ThemeStudioDialog(
            main_window=self,
            apply_live_fn=lambda spec, background_only=False, live_drag=False: apply_live_theme_spec(QApplication.instance(), spec, background_only=background_only, live_drag=live_drag),
            on_saved_fn=self._on_theme_studio_saved,
            on_themes_changed_fn=self._on_theme_studio_changed,
            parent=self,
        )
        try:
            dlg.exec()
        finally:
            _LIVE_DRAG_ACTIVE = False
            dispose_dialog(dlg)
            self._bg_live_scratch = None
            # Only perform the heavy double-QSS reset after intense live-drag sessions
            purge_qt_style_caches(QApplication.instance(), reset_stylesheet=(_LIVE_QSS_APPLY_COUNT >= 12))

    def _on_theme_studio_saved(self, saved_name: str):
        global _LIVE_QSS_APPLY_COUNT
        invalidate_theme_cache()
        # Keep Tier-1 compressed wallpaper bytes warm; only clear composited tint/scrim cache
        self._bg_composited_cache.clear()
        self._bg_composited_bytes = 0
        self.settings["theme"] = saved_name
        self._rebuild_theme_menu()
        self.switch_theme(saved_name, force=True)
        _LIVE_QSS_APPLY_COUNT = 0

    def _on_theme_studio_changed(self, active_override: str = None):
        invalidate_theme_cache()
        self._bg_composited_cache.clear()
        self._bg_composited_bytes = 0
        available = list_theme_names()
        if active_override and active_override in available:
            self.settings["theme"] = active_override
        elif self.settings.get("theme", "Dark") not in available:
            self.settings["theme"] = "Dark"
        self._rebuild_theme_menu()

    def _composited_cache_key(self, spec: dict, rect, dpr: float):
        bg = spec.get("background", {})
        fit = bg.get("fit", "cover")
        opacity = float(bg.get("opacity", 0.50))
        scrim_opacity = float(bg.get("scrim_opacity", 0.50))
        scrim_color = bg.get("scrim_color", spec["colors"]["window_bg"])
        win_bg = spec["colors"]["window_bg"]
        phys_w = max(1, int(round(rect.width() * dpr)))
        phys_h = max(1, int(round(rect.height() * dpr)))
        return (
            self._bg_pixmap_path, phys_w, phys_h, round(dpr, 2), fit,
            round(opacity, 3), round(scrim_opacity, 3), str(scrim_color), str(win_bg),
        )

    def _put_composited_bg(self, cache_key, pm: QPixmap):
        """Tier-2 byte-budgeted LRU (<= 12 MiB) for opaque composited backdrops.
        Holds 2-3 themes at 1080p/720p for 0 ms instant toggling; caps to 1 at 4K."""
        pm_bytes = max(1, pm.width() * pm.height() * 4)
        old = self._bg_composited_cache.pop(cache_key, None)
        if old is not None:
            self._bg_composited_bytes = max(0, self._bg_composited_bytes - max(1, old.width() * old.height() * 4))
        while self._bg_composited_cache and (self._bg_composited_bytes + pm_bytes) > _BG_COMPOSITED_MAX_BYTES:
            _, evicted = self._bg_composited_cache.popitem(last=False)
            self._bg_composited_bytes = max(0, self._bg_composited_bytes - max(1, evicted.width() * evicted.height() * 4))
        self._bg_composited_cache[cache_key] = pm
        self._bg_composited_bytes += pm_bytes

    def _clear_bg_caches(self):
        self._bg_raw_cache.clear()
        self._bg_scaled_cache.clear()
        self._bg_composited_cache.clear()
        self._bg_composited_bytes = 0

    def _on_bg_ready(self, bg_path: str, decoded_img, meta):
        if getattr(self, "_closing", False) or bg_path != self._bg_pixmap_path:
            return
        self._bg_decode_pending_path = ""
        if decoded_img is not None and not decoded_img.isNull():
            sp = QPixmap.fromImage(decoded_img)
            if not sp.isNull():
                phys_w, phys_h, fit = meta
                skey = (bg_path, phys_w, phys_h, fit)
                self._bg_scaled_cache.clear()
                self._bg_scaled_cache[skey] = sp
                self._bg_pixmap = sp
                self.update()

    def reload_theme_background(self, async_load: bool = False, apply_title_bar: bool = True):
        spec = get_active_theme()
        bg = spec.get("background", {})
        bg_path = bg.get("resolved_image", "")
        dpr = max(1.0, float(self.devicePixelRatioF() or 1.0))
        rect = self.rect()
        if bg_path != self._bg_pixmap_path:
            self._bg_pixmap_path = bg_path
            if not bg_path:
                self._bg_pixmap = None
                self._bg_decode_pending_path = ""
            else:
                # Fast-path: if exact composited backdrop is already in Tier-2 LRU, zero decode needed!
                ckey = self._composited_cache_key(spec, rect, dpr)
                if ckey in self._bg_composited_cache:
                    self._bg_composited_cache.move_to_end(ckey)
                    self._bg_pixmap = self._bg_composited_cache[ckey]
                    self._bg_decode_pending_path = ""
                else:
                    phys_w = max(1, int(round(rect.width() * dpr)))
                    phys_h = max(1, int(round(rect.height() * dpr)))
                    fit = bg.get("fit", "cover")
                    skey = (bg_path, phys_w, phys_h, fit)
                    pre_img = _PREWARMED_SCALED_BG.pop(skey, None)
                    if pre_img is not None and not pre_img.isNull():
                        sp = QPixmap.fromImage(pre_img)
                        self._bg_scaled_cache.clear()
                        self._bg_scaled_cache[skey] = sp
                        self._bg_pixmap = sp
                        self._bg_decode_pending_path = ""
                    elif async_load and os.path.isfile(bg_path):
                        self._bg_pixmap = None
                        self._bg_decode_pending_path = bg_path
                        def _decode_worker():
                            img = QImage()
                            try:
                                img = _decode_wallpaper_to_target(bg_path, phys_w, phys_h, fit)
                            except Exception:
                                img = QImage()
                            try:
                                self._bg_ready.emit(bg_path, img, (phys_w, phys_h, fit))
                            except Exception:
                                pass
                        threading.Thread(target=_decode_worker, name="BrassFork-BgDecode", daemon=True).start()
                    else:
                        img = _decode_wallpaper_to_target(bg_path, phys_w, phys_h, fit)
                        if not img.isNull():
                            sp = QPixmap.fromImage(img)
                            self._bg_scaled_cache.clear()
                            self._bg_scaled_cache[skey] = sp
                            self._bg_pixmap = sp
                        else:
                            self._bg_pixmap = None
        if apply_title_bar and getattr(self, "custom_title_bar", None) is not None:
            self.custom_title_bar.apply_theme_spec(spec)
        for dock in getattr(self, "docks", {}).values():
            if dock.isVisible() and dock.isFloating():
                dock.update()
        self.update()

    def _get_scaled_bg_pixmap(self, bg_path: str, phys_w: int, phys_h: int, fit: str):
        if not bg_path:
            return None
        skey = (bg_path, phys_w, phys_h, fit)
        cached = self._bg_scaled_cache.get(skey)
        if cached is not None:
            return cached
        pre_img = _PREWARMED_SCALED_BG.pop(skey, None)
        if pre_img is not None and not pre_img.isNull():
            scaled = QPixmap.fromImage(pre_img)
        else:
            img = _decode_wallpaper_to_target(bg_path, phys_w, phys_h, fit)
            if img.isNull():
                return None
            scaled = QPixmap.fromImage(img)
        self._bg_scaled_cache.clear()
        self._bg_scaled_cache[skey] = scaled
        return scaled

    def _get_composited_background(self, spec: dict, rect):
        bg = spec.get("background", {})
        fit = bg.get("fit", "cover")
        opacity = float(bg.get("opacity", 0.50))
        scrim_opacity = float(bg.get("scrim_opacity", 0.50))
        scrim_color = bg.get("scrim_color", spec["colors"]["window_bg"])
        win_bg = spec["colors"]["window_bg"]
        dpr = max(1.0, float(self.devicePixelRatioF() or 1.0))
        phys_w = max(1, int(round(rect.width() * dpr)))
        phys_h = max(1, int(round(rect.height() * dpr)))
        cache_key = self._composited_cache_key(spec, rect, dpr)
        cached = self._bg_composited_cache.get(cache_key)
        if cached is not None:
            self._bg_composited_cache.move_to_end(cache_key)
            self._last_painted_bg = cached
            return cached

        # During live color dragging, reuse a single scratch QPixmap instead of allocating
        # and caching dozens of multi-megabyte GDI pixmaps in _bg_composited_cache
        target_sz = QSize(phys_w, phys_h)
        if _LIVE_DRAG_ACTIVE:
            scratch = getattr(self, "_bg_live_scratch", None)
            if scratch is None or scratch.size() != target_sz:
                scratch = QPixmap(target_sz)
                scratch.setDevicePixelRatio(dpr)
                self._bg_live_scratch = scratch
            composed = scratch
        else:
            composed = QPixmap(target_sz)
            composed.setDevicePixelRatio(dpr)
        composed.fill(_qcolor(win_bg, "#101421"))
        cp = QPainter(composed)

        bg_pending = (getattr(self, "_bg_decode_pending_path", "") == self._bg_pixmap_path and self._bg_pixmap is None)
        if self._bg_pixmap_path and bg.get("resolved_image") and opacity > 0.005 and not bg_pending:
            scaled = self._get_scaled_bg_pixmap(self._bg_pixmap_path, phys_w, phys_h, fit)
            if scaled is not None and not scaled.isNull():
                scaled.setDevicePixelRatio(dpr)
                lw = scaled.width() / dpr
                lh = scaled.height() / dpr
                x = int(round((rect.width() - lw) * 0.5))
                y = int(round((rect.height() - lh) * 0.5))
                if opacity >= 0.995:
                    cp.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
                    cp.drawPixmap(x, y, scaled)
                    cp.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
                else:
                    cp.setOpacity(max(0.0, min(1.0, opacity)))
                    cp.drawPixmap(x, y, scaled)
                    cp.setOpacity(1.0)

        if scrim_opacity > 0.005:
            scrim_base = _qcolor(scrim_color, "#0d111e")
            top_alpha = max(0, min(255, int(round(min(1.0, scrim_opacity + 0.08) * 255))))
            mid_alpha = max(0, min(255, int(round(scrim_opacity * 255))))
            bot_alpha = max(0, min(255, int(round(min(1.0, scrim_opacity + 0.12) * 255))))
            scrim_grad = QLinearGradient(0, 0, 0, rect.height())
            scrim_grad.setColorAt(0.0, QColor(scrim_base.red(), scrim_base.green(), scrim_base.blue(), top_alpha))
            scrim_grad.setColorAt(0.5, QColor(scrim_base.red(), scrim_base.green(), scrim_base.blue(), mid_alpha))
            scrim_grad.setColorAt(1.0, QColor(scrim_base.red(), scrim_base.green(), scrim_base.blue(), bot_alpha))
            cp.fillRect(rect, QBrush(scrim_grad))
        cp.end()

        if not _LIVE_DRAG_ACTIVE and not bg_pending:
            self._put_composited_bg(cache_key, composed)
            self._bg_scaled_cache.clear()  # Never hold duplicate scaled + composited copies
        self._last_painted_bg = composed
        return composed

    def paintEvent(self, event):
        spec = get_active_theme()
        bg = spec.get("background", {})
        has_wallpaper = bool(self._bg_pixmap_path and bg.get("resolved_image"))
        if not has_wallpaper and not has_custom_background_paint(spec):
            super().paintEvent(event)
            if not self.isMaximized() and not self.isFullScreen():
                border_painter = QPainter(self)
                border_color = _qcolor(
                    spec["colors"].get("border_hover", spec["colors"].get("menubar_border")),
                    "#30363d",
                )
                border_painter.setPen(QPen(border_color, 1))
                border_painter.drawRect(0, 0, self.width() - 1, self.height() - 1)
            return

        rect = self.rect()
        composed = self._get_composited_background(spec, rect)
        painter = QPainter(self)
        # Fast opaque partial-rect blit (1:1 physical pixels, no alpha blend or smooth filter)
        dirty = event.rect().intersected(rect)
        if not dirty.isEmpty():
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            dpr = composed.devicePixelRatio()
            if abs(dpr - 1.0) > 1e-3:
                src_rect = QRectF(
                    dirty.x() * dpr, dirty.y() * dpr,
                    dirty.width() * dpr, dirty.height() * dpr,
                )
                painter.drawPixmap(QRectF(dirty), composed, src_rect)
            else:
                painter.drawPixmap(dirty, composed, dirty)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

        if not self.isMaximized() and not self.isFullScreen():
            border_color = _qcolor(
                spec["colors"].get("border_hover", spec["colors"].get("menubar_border")),
                "#30363d",
            )
            painter.setPen(QPen(border_color, 1))
            painter.drawRect(0, 0, rect.width() - 1, rect.height() - 1)

    def switch_theme(self, theme_name, force: bool = False):
        if not force and _LAST_APPLIED_THEME_NAME == theme_name:
            self._sync_theme_menu_checks(theme_name)
            return
        # Zero-capture cross-fade veil: reuse outgoing cached backdrop or window_bg color (0 ms DWM stall)
        prev_spec = get_active_theme()
        prev_bg_pixmap = getattr(self, "_last_painted_bg", None) if self._bg_pixmap_path else None
        prev_fill = _qcolor(prev_spec.get("colors", {}).get("window_bg", "#0d1117"), "#0d1117")
        show_veil = self.isVisible() and self.width() > 0 and self.height() > 0
        if show_veil and getattr(self, "_theme_transition_overlay", None) is not None:
            try:
                self._theme_transition_overlay.cancel()
            except Exception:
                pass
            self._theme_transition_overlay = None

        spec = apply_theme(QApplication.instance(), theme_name, force=force)
        applied_name = spec.get("name", theme_name)
        self.settings["theme"] = applied_name
        if getattr(self, "_settings_save_timer", None) is not None:
            self._settings_save_timer.start(180)
        else:
            save_settings(self.settings)
        if hasattr(self, "theme_actions"):
            for name, action in self.theme_actions.items():
                action.setChecked(name == applied_name)

        if show_veil:
            self._theme_transition_overlay = _ThemeTransitionOverlay(
                self, backdrop_pixmap=prev_bg_pixmap, fill_color=prev_fill, duration_ms=140
            )


    # ------------------------------------------------------------------
    # Modular Layout Presets, Click-and-Drag Customize Mode & Filtering
    # ------------------------------------------------------------------
    def _make_drag_handle(self, pid, is_floating=False, parent=None):
        return DockDragHandle(
            panel_id=pid,
            title_text=layout_manager.PANEL_META[pid]["handle"],
            is_floating=is_floating,
            on_toggle_popout=self.toggle_panel_popout,
            on_context_menu=self._show_panel_context_menu,
            parent=parent,
        )

    def _apply_single_dock_chrome(self, pid, customize_enabled):
        if getattr(self, "_closing", False):
            return
        dock = self.docks.get(pid)
        if dock is None:
            return
        try:
            old = dock.titleBarWidget()
            is_floating = dock.isFloating()
            if customize_enabled or is_floating:
                new_bar = self._make_drag_handle(pid, is_floating=is_floating, parent=dock)
            else:
                # Zero-height title bar keeps the UI crisp and modern when docked & locked
                new_bar = QWidget(dock)
                new_bar.setMinimumHeight(0)
                new_bar.setMaximumHeight(0)
            dock.setTitleBarWidget(new_bar)
            self._dock_drag_handles[pid] = new_bar
            if old is not None and old is not new_bar:
                old.hide()
                old.setParent(None)
                old.deleteLater()
        except Exception as exc:
            logging.error("Failed to update dock chrome for %s: %s", pid, exc)

    def _apply_dock_chrome(self, customize_enabled):
        if getattr(self, "_closing", False):
            return
        for pid in self.docks:
            self._apply_single_dock_chrome(pid, customize_enabled)

    def _record_floating_geometry(self, pid):
        dock = self.docks.get(pid)
        if dock is None or not dock.isFloating():
            return
        geom = dock.geometry()
        if geom.width() <= 0 or geom.height() <= 0:
            return
        saved = dict(self.settings.get("floating_panel_geometries") or {})
        saved[pid] = {
            "x": geom.x(),
            "y": geom.y(),
            "w": geom.width(),
            "h": geom.height(),
        }
        self.settings["floating_panel_geometries"] = saved

    def _get_screen_avail_rect(self, widget):
        try:
            scr = widget.screen() or self.screen() or QApplication.primaryScreen()
            if scr is not None:
                ag = scr.availableGeometry()
                return (ag.x(), ag.y(), ag.width(), ag.height())
        except Exception:
            pass
        return None

    def _apply_floating_window_bounds(self, pid, dock, target_rect):
        if getattr(self, "_closing", False) or not dock.isFloating():
            return
        tx, ty, tw, th = target_rect
        is_vertical = (pid == "controls" and th > tw)
        min_w, min_h = layout_manager.get_panel_min_size(pid, is_vertical=is_vertical)
        dock.setMinimumSize(min_w, min_h)
        dock.setMaximumSize(16777215, 16777215)
        if not self.windowIcon().isNull():
            dock.setWindowIcon(self.windowIcon())
        dock.resize(tw, th)
        dock.move(tx, ty)
        if pid == "controls":
            orient = (
                Qt.DockWidgetArea.LeftDockWidgetArea
                if th > tw * 1.15
                else Qt.DockWidgetArea.BottomDockWidgetArea
            )
            self._adapt_controls_orientation(orient)
        dock.update()

    def pop_out_panel(self, pid):
        dock = self.docks.get(pid)
        if dock is None or getattr(self, "_closing", False):
            return
        if not dock.isVisible():
            dock.setVisible(True)
        if dock.isFloating():
            dock.raise_()
            dock.activateWindow()
            return

        # Capture current docked size & screen coordinates before detaching
        top_left = dock.mapToGlobal(QPoint(0, 0))
        current_rect = (top_left.x(), top_left.y(), max(1, dock.width()), max(1, dock.height()))
        saved_geom = (self.settings.get("floating_panel_geometries") or {}).get(pid)
        screen_rect = self._get_screen_avail_rect(dock)
        target_rect = layout_manager.compute_popout_geometry(
            pid, current_rect, saved_geom=saved_geom, screen_rect=screen_rect
        )

        self._popout_in_progress.add(pid)
        try:
            dock.setFloating(True)
            self._apply_single_dock_chrome(pid, self._customize_mode)
            self._apply_floating_window_bounds(pid, dock, target_rect)
            # Re-apply once after Qt's floating layout pass so size is strictly preserved
            QTimer.singleShot(0, lambda p=pid, d=dock, r=target_rect: self._apply_floating_window_bounds(p, d, r))
            dock.raise_()
            dock.activateWindow()
        finally:
            self._popout_in_progress.discard(pid)

        self._record_floating_geometry(pid)
        self._on_dock_changed(pid, None)

    def dock_panel_back(self, pid):
        dock = self.docks.get(pid)
        if dock is None or getattr(self, "_closing", False):
            return
        if dock.isFloating():
            self._record_floating_geometry(pid)
            dock.setMinimumSize(0, 0)
            dock.setFloating(False)
            self._apply_single_dock_chrome(pid, self._customize_mode)
            area = self.dockWidgetArea(dock)
            if pid == "controls":
                self._adapt_controls_orientation(area)
            self._on_dock_changed(pid, area)

    def toggle_panel_popout(self, pid):
        dock = self.docks.get(pid)
        if dock is None:
            return
        if dock.isFloating():
            self.dock_panel_back(pid)
        else:
            self.pop_out_panel(pid)

    def dock_all_floating_panels(self):
        for pid, dock in list(self.docks.items()):
            if dock.isFloating():
                self.dock_panel_back(pid)

    def _on_dock_top_level_changed(self, pid, floating):
        if getattr(self, "_closing", False):
            return
        dock = self.docks.get(pid)
        if dock is None:
            return
        if floating and pid not in self._popout_in_progress and not self._applying_layout:
            # User dragged panel out by hand -> ensure themed chrome & resizable bounds
            top_left = dock.mapToGlobal(QPoint(0, 0))
            current_rect = (top_left.x(), top_left.y(), max(1, dock.width()), max(1, dock.height()))
            screen_rect = self._get_screen_avail_rect(dock)
            target_rect = layout_manager.compute_popout_geometry(
                pid, current_rect, saved_geom=None, screen_rect=screen_rect
            )
            self._apply_single_dock_chrome(pid, self._customize_mode)
            QTimer.singleShot(0, lambda p=pid, d=dock, r=target_rect: self._apply_floating_window_bounds(p, d, r))
        elif not floating:
            dock.setMinimumSize(0, 0)
            self._apply_single_dock_chrome(pid, self._customize_mode)
        self._on_dock_changed(pid, None if floating else self.dockWidgetArea(dock))

    def _show_panel_context_menu(self, pid, global_pos):
        dock = self.docks.get(pid)
        if dock is None:
            return
        menu = QMenu(self)
        if dock.isFloating():
            resize_act = QAction("Resize Window", menu)
            resize_act.triggered.connect(lambda: dock._resize_helper.start_interactive_resize())
            menu.addAction(resize_act)

            dock_act = QAction("Dock Back into Main Window", menu)
            dock_act.triggered.connect(lambda: self.dock_panel_back(pid))
            menu.addAction(dock_act)
        else:
            pop_act = QAction("Pop Out to Window", menu)
            pop_act.triggered.connect(lambda: self.pop_out_panel(pid))
            menu.addAction(pop_act)

        menu.addSeparator()
        cust_act = QAction("Customize Layout (Drag && Drop)", menu)
        cust_act.setCheckable(True)
        cust_act.setChecked(self._customize_mode)
        cust_act.triggered.connect(lambda checked: self.set_customize_mode(checked))
        menu.addAction(cust_act)

        if any(d.isFloating() for d in self.docks.values()):
            dock_all_act = QAction("Dock All Floating Panels", menu)
            dock_all_act.triggered.connect(self.dock_all_floating_panels)
            menu.addAction(dock_all_act)

        if pid in self._torrent_subpanel_layouts:
            menu.addSeparator()
            reattach_act = QAction("Dock Back into Torrent Details", menu)
            reattach_act.triggered.connect(lambda: self._toggle_panel_visibility(pid, False))
            menu.addAction(reattach_act)

        menu.addSeparator()
        hide_act = QAction("Hide Panel", menu)
        hide_act.triggered.connect(lambda: self._toggle_panel_visibility(pid, False))
        menu.addAction(hide_act)

        try:
            menu.exec(global_pos)
        finally:
            dispose_dialog(menu)

    def set_customize_mode(self, enabled):
        self._customize_mode = bool(enabled)
        if hasattr(self, "customize_layout_action"):
            self.customize_layout_action.blockSignals(True)
            self.customize_layout_action.setChecked(self._customize_mode)
            self.customize_layout_action.blockSignals(False)
        if hasattr(self, "customize_banner"):
            self.customize_banner.setVisible(self._customize_mode)
        if hasattr(self, "torrent_inspector"):
            self.torrent_inspector.set_customize_mode(self._customize_mode)
        self._apply_dock_chrome(self._customize_mode)
        if not self._customize_mode:
            self._capture_layout_state()
            save_settings(self.settings)

    def _qt_area(self, name):
        return {
            "left": Qt.DockWidgetArea.LeftDockWidgetArea,
            "right": Qt.DockWidgetArea.RightDockWidgetArea,
            "top": Qt.DockWidgetArea.TopDockWidgetArea,
            "bottom": Qt.DockWidgetArea.BottomDockWidgetArea,
        }.get(name, Qt.DockWidgetArea.LeftDockWidgetArea)

    def _adapt_controls_orientation(self, area):
        if not hasattr(self, "controls_box_layout"):
            return
        try:
            if area in (Qt.DockWidgetArea.LeftDockWidgetArea, Qt.DockWidgetArea.RightDockWidgetArea):
                self.controls_box_layout.setDirection(QBoxLayout.Direction.TopToBottom)
            else:
                self.controls_box_layout.setDirection(QBoxLayout.Direction.LeftToRight)
        except Exception as exc:
            logging.error("Failed to adapt controls orientation: %s", exc)

    def _on_dock_changed(self, pid, area):
        if getattr(self, "_closing", False):
            return
        try:
            if pid == "controls" and area is not None:
                self._adapt_controls_orientation(area)
            if self._applying_layout:
                return
            # User dragged a panel manually -> switch active indicator to Custom (Saved)
            self.settings["layout_preset"] = "Custom"
            self._update_layout_menu_checks("Custom")
            self._capture_layout_state()
            save_settings(self.settings)
        except Exception as exc:
            logging.error("Dock change handler error: %s", exc)

    def _sync_panel_check(self, pid, visible):
        if getattr(self, "_closing", False):
            return
        act = self.panel_toggle_actions.get(pid)
        if act is not None:
            act.blockSignals(True)
            act.setChecked(bool(visible))
            act.blockSignals(False)
        if pid == "torrent_details" and hasattr(self, "inspector_toggle_btn"):
            self.inspector_toggle_btn.blockSignals(True)
            self.inspector_toggle_btn.setChecked(bool(visible))
            self.inspector_toggle_btn.blockSignals(False)
        if pid in getattr(self, "_torrent_subpanel_layouts", {}):
            if visible:
                self._attach_torrent_tab_to_dock(pid)
            else:
                self._return_torrent_tab_to_inspector(pid)
        elif pid == "torrent_pieces" and hasattr(self, "torrent_inspector"):
            self.torrent_inspector.ensure_live_refresh()

    def _attach_torrent_tab_to_dock(self, pid: str):
        lay = self._torrent_subpanel_layouts.get(pid)
        if lay is None or not hasattr(self, "torrent_inspector"):
            return
        w = self.torrent_inspector.detach_tab_widget(pid)
        if w is not None and lay.indexOf(w) < 0:
            lay.addWidget(w)
            w.show()
        self.torrent_inspector.ensure_live_refresh()

    def _return_torrent_tab_to_inspector(self, pid: str):
        lay = self._torrent_subpanel_layouts.get(pid)
        if lay is None or not hasattr(self, "torrent_inspector"):
            return
        w = self.torrent_inspector._tab_widgets.get(pid)
        if w is not None and lay.indexOf(w) >= 0:
            lay.removeWidget(w)
        self.torrent_inspector.reattach_tab_widget(pid)

    def _pop_out_torrent_subpanel(self, pid: str, float_window: bool = True, global_pos=None):
        dock = self.docks.get(pid)
        if dock is None:
            return
        if pid in self._torrent_subpanel_layouts:
            self._attach_torrent_tab_to_dock(pid)
        dock.setVisible(True)
        if float_window:
            self.pop_out_panel(pid)
            if global_pos is not None:
                try:
                    dock.move(max(0, global_pos.x() - 60), max(0, global_pos.y() - 18))
                except Exception:
                    pass
        dock.raise_()
        if hasattr(self, "torrent_inspector"):
            self.torrent_inspector.ensure_live_refresh()
        self._capture_layout_state()
        save_settings(self.settings)

    def _toggle_panel_visibility(self, pid, visible):
        dock = self.docks.get(pid)
        if dock is not None:
            dock.setVisible(bool(visible))
            self._capture_layout_state()
            save_settings(self.settings)

    def _toggle_search_bar(self, visible):
        if hasattr(self, "queue_toolbar"):
            self.queue_toolbar.setVisible(bool(visible))
        vis = dict(self.settings.get("panel_visibility") or {})
        vis["search_bar"] = bool(visible)
        self.settings["panel_visibility"] = vis
        save_settings(self.settings)

    def _update_layout_menu_checks(self, active_name):
        for name, act in self.layout_preset_actions.items():
            act.blockSignals(True)
            act.setChecked(name == active_name)
            act.blockSignals(False)
        self.custom_layout_action.blockSignals(True)
        self.custom_layout_action.setChecked(active_name == "Custom")
        self.custom_layout_action.blockSignals(False)

    def _capture_layout_state(self):
        try:
            state_b64 = self.saveState().toBase64().data().decode("ascii")
            self.settings["qt_window_state"] = state_b64
        except Exception:
            pass
        try:
            vis = {pid: (not dock.isHidden()) for pid, dock in self.docks.items()}
            vis["search_bar"] = (not self.queue_toolbar.isHidden()) if hasattr(self, "queue_toolbar") else True
            self.settings["panel_visibility"] = vis
        except Exception:
            pass

    def _apply_preset_sizes(self, spec):
        if getattr(self, "_closing", False):
            return
        try:
            sizes = spec.get("sizes", {})
            if "left_width" in sizes:
                left_docks = [self.docks[p] for p, a in spec["areas"].items() if a == "left"]
                if left_docks:
                    self.resizeDocks(left_docks, [int(sizes["left_width"])] * len(left_docks), Qt.Orientation.Horizontal)
            if "right_width" in sizes:
                right_docks = [self.docks[p] for p, a in spec["areas"].items() if a == "right"]
                if right_docks:
                    self.resizeDocks(right_docks, [int(sizes["right_width"])] * len(right_docks), Qt.Orientation.Horizontal)
            if "telemetry_height" in sizes:
                self.resizeDocks([self.docks["telemetry"]], [int(sizes["telemetry_height"])], Qt.Orientation.Vertical)
            if "torrent_details_height" in sizes and "torrent_details" in self.docks:
                self.resizeDocks([self.docks["torrent_details"]], [int(sizes["torrent_details_height"])], Qt.Orientation.Vertical)
            if "top_height" in sizes:
                top_docks = [self.docks[p] for p, a in spec["areas"].items() if a == "top"]
                if top_docks:
                    self.resizeDocks(top_docks, [int(sizes["top_height"])] * len(top_docks), Qt.Orientation.Vertical)
        except Exception as exc:
            logging.error("Deferred resizeDocks error: %s", exc)

    def _should_default_show_torrent_details(self) -> bool:
        return bool(
            self.settings.get("include_torrent_details_in_layouts", False)
            and is_libtorrent_installed()
        )

    def apply_layout_preset(self, preset_name, save=True):
        resolved_name, spec = layout_manager.resolve_preset(preset_name)
        self._applying_layout = True
        try:
            for pid, dock in self.docks.items():
                if dock.isFloating():
                    dock.setFloating(False)
                area = self._qt_area(spec["areas"][pid])
                self.addDockWidget(area, dock)
                if pid == "torrent_details":
                    visible_flag = self._should_default_show_torrent_details()
                elif pid in layout_manager.TORRENT_SUBPANEL_IDS:
                    visible_flag = False
                    if pid in getattr(self, "_torrent_subpanel_layouts", {}):
                        self._return_torrent_tab_to_inspector(pid)
                else:
                    visible_flag = bool(spec["visible"].get(pid, True))
                dock.setVisible(visible_flag)

            for first, second, orient in spec.get("splits", []):
                qt_orient = Qt.Orientation.Vertical if orient == "vertical" else Qt.Orientation.Horizontal
                self.splitDockWidget(self.docks[first], self.docks[second], qt_orient)

            for first, second in spec.get("tabify", []):
                self.tabifyDockWidget(self.docks[first], self.docks[second])
                self.docks[first].raise_()

            self._adapt_controls_orientation(self._qt_area(spec["areas"]["controls"]))

            show_search = bool(spec["visible"].get("search_bar", True))
            self.queue_toolbar.setVisible(show_search)
            self.search_bar_toggle_action.blockSignals(True)
            self.search_bar_toggle_action.setChecked(show_search)
            self.search_bar_toggle_action.blockSignals(False)

            self._apply_dock_chrome(self._customize_mode)
            self._update_layout_menu_checks(resolved_name)

            # Defer resizeDocks until Qt finishes the layout pass (prevents startup/pre-show crashes)
            QTimer.singleShot(0, lambda s=spec: self._apply_preset_sizes(s))
        except Exception as exc:
            logging.error("apply_layout_preset(%s) error: %s", preset_name, exc, exc_info=True)
        finally:
            self._applying_layout = False

        if save:
            self.settings["layout_preset"] = resolved_name
            self._capture_layout_state()
            save_settings(self.settings)

    def _get_bundled_chromium_dir(self) -> str:
        app_dir = (
            os.path.dirname(os.path.abspath(sys.executable))
            if getattr(sys, "frozen", False)
            else os.path.dirname(os.path.abspath(__file__))
        )
        return os.path.join(app_dir, "playwright-chromium")

    def _has_installed_chromium(self) -> bool:
        from chromium_updater import has_playwright_chromium
        return has_playwright_chromium(bundled_dir=self._get_bundled_chromium_dir())

    def open_chromium_setup_dialog(self, status_code: str = "missing", detail: str = ""):
        dlg = ChromiumSetupDialog(parent=self, status_code=status_code, detail=detail)
        try:
            dlg.exec()
        finally:
            dispose_dialog(dlg)

    def _apply_bittorrent_wizard_choices(self, installed_version, include_td: bool, show_bt_cols: bool):
        if not installed_version:
            return
        self.settings["include_torrent_details_in_layouts"] = bool(include_td)
        self.settings["show_bt_columns_by_default"] = bool(show_bt_cols)
        if self.settings.get("layout_preset", layout_manager.DEFAULT_PRESET) != "Custom":
            self._toggle_panel_visibility("torrent_details", self._should_default_show_torrent_details())
        vis = dict(self.settings.get("visible_columns") or self._default_queue_column_visibility())
        for k in COMMON_BT_COLUMN_KEYS:
            vis[k] = bool(show_bt_cols)
        self.settings["visible_columns"] = vis
        self._apply_queue_column_visibility()
        save_settings(self.settings)

    def open_bittorrent_setup_dialog(self):
        dlg = BitTorrentSetupDialog(parent=self)
        try:
            dlg.exec()
            dont_show = bool(dlg.dont_show_again)
            installed_ver = dlg.installed_version
            inc_td = bool(dlg.include_torrent_details_in_layouts)
            show_cols = bool(dlg.show_bt_columns_by_default)
        finally:
            dispose_dialog(dlg)
        self._apply_bittorrent_wizard_choices(installed_ver, inc_td, show_cols)
        if dont_show and not self.settings.get("hide_bittorrent_prompt", False):
            self.settings["hide_bittorrent_prompt"] = True
            save_settings(self.settings)

    def showEvent(self, event):
        super().showEvent(event)
        if not getattr(self, "_first_show_animated", False):
            self._first_show_animated = True
            animator = getattr(self, "_window_animator", None)
            if animator is not None and self._window_animations_enabled():
                animator.animate_open()
        if not getattr(self, "_boot_sequence_scheduled", False):
            self._boot_sequence_scheduled = True
            QTimer.singleShot(120, self._run_first_boot_sequence)

    def _run_first_boot_sequence(self):
        if getattr(self, "_closing", False):
            return
        for step in layout_manager.get_first_boot_dialog_sequence(self.settings):
            if getattr(self, "_closing", False):
                return
            if step == "welcome":
                self.show_warning_dialog()
            elif step == "appearance_setup":
                self.open_appearance_setup_dialog(is_first_launch=True)
        if not getattr(self, "_closing", False):
            from chromium_updater import verify_chromium_installation
            ok, status_code, detail = verify_chromium_installation(
                bundled_dir=self._get_bundled_chromium_dir()
            )
            if not ok:
                logging.warning("Boot Chromium integrity check failed (%s): %s", status_code, detail)
                self.open_chromium_setup_dialog(status_code=status_code, detail=detail)
        if (
            not getattr(self, "_closing", False)
            and not self.settings.get("hide_bittorrent_prompt", False)
            and not is_libtorrent_installed()
        ):
            self.open_bittorrent_setup_dialog()
        if not getattr(self, "_closing", False) and not self.settings.get("theme_studio_intro_seen", False):
            self.settings["theme_studio_intro_seen"] = True
            save_settings(self.settings)
            self.open_theme_studio_intro_dialog()

    def open_theme_studio_intro_dialog(self):
        from theme_editor import ThemeStudioIntroDialog
        dlg = ThemeStudioIntroDialog(
            main_window=self,
            on_open_studio_fn=self.open_theme_studio,
            parent=self,
        )
        try:
            dlg.exec()
            open_req = bool(getattr(dlg, "open_requested", False))
        finally:
            dispose_dialog(dlg)
        if open_req and not getattr(self, "_closing", False):
            QTimer.singleShot(80, self.open_theme_studio)

    def _maybe_show_first_launch_setup(self):
        if self.settings.get("first_launch_setup_done", False) or getattr(self, "_closing", False):
            return
        self.open_appearance_setup_dialog(is_first_launch=True)

    def open_appearance_setup_dialog(self, is_first_launch=False):
        dlg = AppearanceSetupDialog(self, is_first_launch=is_first_launch, parent=self)
        try:
            accepted = dlg.exec() == QDialog.DialogCode.Accepted
            chosen_theme = dlg.selected_theme if accepted else None
            chosen_layout = getattr(dlg, "selected_layout", None) if accepted else None
        finally:
            dispose_dialog(dlg)
        if accepted:
            self.switch_theme(chosen_theme)
            self.apply_layout_preset(chosen_layout, save=True)
            self.set_separate_completed_downloads(dlg.selected_separate_completed, save=True)
        if is_first_launch or accepted:
            self.settings["first_launch_setup_done"] = True
            save_settings(self.settings)

    def reset_current_layout(self):
        current = self.settings.get("layout_preset", layout_manager.DEFAULT_PRESET)
        target = current if current in layout_manager.LAYOUT_PRESETS else layout_manager.DEFAULT_PRESET
        self.apply_layout_preset(target, save=True)

    def _restore_initial_layout(self):
        saved_preset = self.settings.get("layout_preset", layout_manager.DEFAULT_PRESET)
        saved_state = self.settings.get("qt_window_state", "")

        # Always initialize with a valid preset first so docks exist in clean areas
        base_preset = saved_preset if saved_preset in layout_manager.LAYOUT_PRESETS else layout_manager.DEFAULT_PRESET
        self.apply_layout_preset(base_preset, save=False)

        if saved_preset == "Custom" and isinstance(saved_state, str) and saved_state:
            self._applying_layout = True
            try:
                raw = QByteArray.fromBase64(saved_state.encode("ascii"))
                if self.restoreState(raw):
                    self._update_layout_menu_checks("Custom")
                    ctrl_dock = self.docks["controls"]
                    if ctrl_dock.isFloating():
                        orient = (
                            Qt.DockWidgetArea.LeftDockWidgetArea
                            if ctrl_dock.height() > ctrl_dock.width() * 1.15
                            else Qt.DockWidgetArea.BottomDockWidgetArea
                        )
                        self._adapt_controls_orientation(orient)
                    else:
                        self._adapt_controls_orientation(self.dockWidgetArea(ctrl_dock))
                    self._apply_dock_chrome(self._customize_mode)
                    for pid, dock in self.docks.items():
                        if dock.isFloating():
                            saved_g = (self.settings.get("floating_panel_geometries") or {}).get(pid)
                            g = dock.geometry()
                            cur_rect = (g.x(), g.y(), max(1, g.width()), max(1, g.height()))
                            scr = self._get_screen_avail_rect(dock)
                            target_rect = layout_manager.compute_popout_geometry(
                                pid, cur_rect, saved_geom=saved_g, screen_rect=scr
                            )
                            self._apply_floating_window_bounds(pid, dock, target_rect)
            except Exception as exc:
                logging.error("restoreState failed, using preset fallback: %s", exc)
            finally:
                self._applying_layout = False

        vis = dict(self.settings.get("panel_visibility") or {})
        if not self.settings.get("queue_toolbar_v1022_restored", False):
            vis["search_bar"] = True
            self.settings["panel_visibility"] = vis
            self.settings["queue_toolbar_v1022_restored"] = True
            save_settings(self.settings)
        if not self.settings.get("torrent_details_panel_b52_init", False) and "torrent_details" in self.docks:
            td_dock = self.docks["torrent_details"]
            ctrl_dock = self.docks.get("controls")
            if not td_dock.isFloating():
                self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, td_dock)
                if ctrl_dock is not None and not ctrl_dock.isFloating() and self.dockWidgetArea(ctrl_dock) == Qt.DockWidgetArea.BottomDockWidgetArea:
                    self.splitDockWidget(ctrl_dock, td_dock, Qt.Orientation.Vertical)
            show_td = self._should_default_show_torrent_details()
            if saved_preset != "Custom":
                td_dock.setVisible(show_td)
                vis["torrent_details"] = show_td
            self.settings["panel_visibility"] = vis
            self.settings["torrent_details_panel_b52_init"] = True
            self._capture_layout_state()
            save_settings(self.settings)
        show_bar = bool(vis.get("search_bar", True))
        self.queue_toolbar.setVisible(show_bar)
        self.search_bar_toggle_action.blockSignals(True)
        self.search_bar_toggle_action.setChecked(show_bar)
        self.search_bar_toggle_action.blockSignals(False)

    def _set_queue_filter_category(self, category):
        self._queue_filter_category = category
        self._apply_queue_filter()

    def _is_separator_item(self, item):
        if item is None:
            return False
        try:
            return item.data(0, Qt.ItemDataRole.UserRole + 10) == "completed_separator"
        except Exception:
            return False

    def _is_batch_completed(self, batch_item):
        child_count = batch_item.childCount()
        if child_count == 0:
            return batch_item.text(2) in layout_manager.COMPLETED_STATUSES
        for j in range(child_count):
            st = batch_item.child(j).text(2)
            if st not in layout_manager.COMPLETED_STATUSES:
                return False
        return True

    def set_separate_completed_downloads(self, enabled, save=True):
        enabled = bool(enabled)
        self.settings["separate_completed_downloads"] = enabled
        if hasattr(self, "separate_completed_action"):
            self.separate_completed_action.blockSignals(True)
            self.separate_completed_action.setChecked(enabled)
            self.separate_completed_action.blockSignals(False)
        self._last_completed_layout_sig = None
        self._reorganize_completed_section(force=True)
        if save:
            save_settings(self.settings)

    def _style_separator_item(self, sep_item, completed_count):
        spec = get_active_theme()
        colors = spec.get("colors", {})
        accent = _qcolor(colors.get("accent", "#58a6ff"))
        surface = _qcolor(colors.get("surface_solid", "#161b22"), alpha_override=160)
        sep_item.setText(0, f"───  COMPLETED ({completed_count})  ───")
        sep_item.setText(2, "Completed")
        sep_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        sep_item.setFirstColumnSpanned(True)
        sep_item.setData(0, Qt.ItemDataRole.UserRole + 10, "completed_separator")
        font = QFont()
        font.setBold(True)
        font.setPointSize(9)
        sep_item.setFont(0, font)
        sep_item.setForeground(0, QBrush(accent))
        sep_item.setBackground(0, QBrush(surface))

    def _reorganize_completed_section(self, force=False):
        if not hasattr(self, "tree") or getattr(self, "_closing", False):
            return
        separate = bool(self.settings.get("separate_completed_downloads", True))

        active_items = []
        completed_items = []
        existing_sep = None

        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            if self._is_separator_item(item):
                existing_sep = item
                continue
            if self._is_batch_completed(item):
                completed_items.append(item)
            else:
                active_items.append(item)

        sig = (
            separate,
            tuple(id(x) for x in active_items),
            tuple(id(x) for x in completed_items),
            existing_sep is not None,
        )
        if not force and sig == self._last_completed_layout_sig:
            if existing_sep is not None:
                self._style_separator_item(existing_sep, len(completed_items))
            return

        self.tree.blockSignals(True)
        try:
            # Remove existing separator if present
            if existing_sep is not None:
                idx = self.tree.indexOfTopLevelItem(existing_sep)
                if idx >= 0:
                    self.tree.takeTopLevelItem(idx)
                self._completed_separator_item = None

            if separate and completed_items:
                # Reorder only top-level items: active first, then divider, then completed
                desired_order = list(active_items) + list(completed_items)
                current_real = [
                    self.tree.topLevelItem(i)
                    for i in range(self.tree.topLevelItemCount())
                    if not self._is_separator_item(self.tree.topLevelItem(i))
                ]
                if current_real != desired_order:
                    expanded_state = {id(it): it.isExpanded() for it in desired_order}
                    # Take all real items out without deleting them
                    while self.tree.topLevelItemCount() > 0:
                        self.tree.takeTopLevelItem(0)
                    for it in active_items:
                        self.tree.addTopLevelItem(it)
                        it.setExpanded(expanded_state.get(id(it), True))
                    sep = QTreeWidgetItem()
                    self._style_separator_item(sep, len(completed_items))
                    self.tree.addTopLevelItem(sep)
                    self._completed_separator_item = sep
                    for it in completed_items:
                        self.tree.addTopLevelItem(it)
                        it.setExpanded(False)
                else:
                    sep = QTreeWidgetItem()
                    self._style_separator_item(sep, len(completed_items))
                    self.tree.insertTopLevelItem(len(active_items), sep)
                    self._completed_separator_item = sep
                    for it in completed_items:
                        if force:
                            it.setExpanded(False)
            self._last_completed_layout_sig = (
                separate,
                tuple(id(x) for x in active_items),
                tuple(id(x) for x in completed_items),
                self._completed_separator_item is not None,
            )
        finally:
            self.tree.blockSignals(False)
        self._apply_queue_filter()

    def toggle_autostart_selected(self):
        tasks = self.get_selected_tasks()
        if not tasks:
            return
        all_enabled = all(getattr(t, "auto_start", False) for t in tasks)
        new_val = not all_enabled
        for t in tasks:
            t.auto_start = new_val
        self.trigger_history_save()

    def _run_boot_auto_start(self):
        if getattr(self, "_closing", False):
            return
        # Reconcile existing torrent files on disk at startup and resume active seeders.
        if is_libtorrent_installed():
            eng = self._get_torrent_engine()
            reconciled_any = False
            for t in self.tasks:
                if getattr(t, "backend_type", "http") != "torrent":
                    continue
                st = getattr(t, "status", "")
                prog = float(getattr(t, "progress", 0.0) or 0.0)
                if eng is not None and hasattr(eng, "reconcile_existing_torrent_files") and (
                    prog < 100.0 or st in ("Queued", "Paused", "Pending", "Error", "Checking Files...", "Verifying...")
                ):
                    try:
                        rec = eng.reconcile_existing_torrent_files(t)
                    except Exception:
                        rec = {}
                    if rec.get("all_exact"):
                        t.seed_mode = True
                        t.progress = 100.0
                        if rec.get("total_bytes"):
                            t.downloaded_bytes = int(rec["total_bytes"])
                        t.pause_flag = False
                        t.cancel_flag = False
                        t.status = "Seeding"
                        reconciled_any = True
                    elif rec.get("found") and rec.get("total_bytes", 0) > 0:
                        m_bytes = int(rec.get("matched_bytes", 0))
                        tot_bytes = int(rec.get("total_bytes", 0))
                        if m_bytes > int(getattr(t, "downloaded_bytes", 0) or 0):
                            t.downloaded_bytes = m_bytes
                            t.progress = round(min(99.99, (m_bytes * 100.0) / tot_bytes), 2)
                            reconciled_any = True
                if getattr(t, "status", "") == "Seeding" and not getattr(t, "pause_flag", False):
                    try:
                        self.backend_registry.start_task(t)
                    except Exception as exc:
                        logging.warning("Failed to resume seeding for %s: %s", getattr(t, "filename", ""), exc)
            if reconciled_any:
                self._reorganize_completed_section(force=True)
                self.trigger_history_save()
        global_on = bool(self.settings.get("auto_start_on_boot", False))
        to_start = layout_manager.select_boot_autostart_tasks(self.tasks, global_autostart=global_on)
        if not to_start:
            return
        # Move ordered folders' tasks to the front of self.tasks so download_manager
        # launches them strictly in smallest-folder-to-largest-folder order.
        start_ids = {id(t) for t in to_start}
        remaining = [t for t in self.tasks if id(t) not in start_ids]
        self.tasks = list(to_start) + remaining
        for t in to_start:
            t.pause_flag = False
            t.cancel_flag = False
            t.status = "Pending"
        self.trigger_history_save()

    def _apply_queue_filter(self, _text=None):
        query = self.queue_search_input.text() if hasattr(self, "queue_search_input") else ""
        cat = getattr(self, "_queue_filter_category", "All")
        sep_item = None
        any_completed_visible = False
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            if self._is_separator_item(top):
                sep_item = top
                continue
            child_count = top.childCount()
            if child_count == 0:
                visible = layout_manager.matches_queue_filter(top.text(0), top.text(2), query, cat)
                top.setHidden(not visible)
                if visible and self._is_batch_completed(top):
                    any_completed_visible = True
            else:
                any_visible = False
                for j in range(child_count):
                    child = top.child(j)
                    vis = layout_manager.matches_queue_filter(child.text(0), child.text(2), query, cat)
                    child.setHidden(not vis)
                    if vis:
                        any_visible = True
                top.setHidden(not any_visible)
                if any_visible and self._is_batch_completed(top):
                    any_completed_visible = True
        if sep_item is not None:
            sep_item.setHidden(not any_completed_visible)

    def _default_queue_column_visibility(self) -> dict:
        show_bt = bool(
            self.settings.get("show_bt_columns_by_default", False)
            and is_libtorrent_installed()
        )
        return {
            key: bool(def_vis or (bt_vis and show_bt))
            for key, _lbl, _w, def_vis, bt_vis in QUEUE_COLUMNS
        }

    def _apply_queue_column_visibility(self):
        defaults = self._default_queue_column_visibility()
        saved = self.settings.get("visible_columns") or {}
        for idx, (key, _lbl, default_w, _def_vis, _bt_vis) in enumerate(QUEUE_COLUMNS):
            if idx == 0:
                visible = True
            elif key in saved:
                visible = bool(saved[key])
            else:
                visible = bool(defaults.get(key, False))
            self.tree.setColumnHidden(idx, not visible)
            if visible and self.tree.columnWidth(idx) <= 0:
                self.tree.setColumnWidth(idx, default_w)

    def _set_queue_column_visible(self, col_idx: int, visible: bool, save: bool = True):
        if col_idx == 0:
            return
        key, _lbl, default_w, _def_vis, _bt_vis = QUEUE_COLUMNS[col_idx]
        self.tree.setColumnHidden(col_idx, not bool(visible))
        if visible and self.tree.columnWidth(col_idx) <= 0:
            self.tree.setColumnWidth(col_idx, default_w)
        vis = dict(self.settings.get("visible_columns") or self._default_queue_column_visibility())
        vis[key] = bool(visible)
        self.settings["visible_columns"] = vis
        if save:
            save_settings(self.settings)

    def _reset_queue_columns_to_default(self):
        self.settings["visible_columns"] = {}
        self._apply_queue_column_visibility()
        save_settings(self.settings)

    def _get_all_batch_items(self):
        batches = []
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            if it is not None and not self._is_separator_item(it):
                batches.append(it)
        return batches

    def _get_selected_batch_items(self, fallback_item=None):
        """Resolve all unique top-level folder/batch items targeted by checkboxes (Select All)
        or row selection (mapping selected child files up to their parent folder)."""
        seen = set()
        batches = []

        def _add_batch(node):
            if node is None or self._is_separator_item(node):
                return
            parent = node.parent()
            batch = parent if parent is not None else node
            if batch is not None and not self._is_separator_item(batch):
                bid = id(batch)
                if bid not in seen:
                    seen.add(bid)
                    batches.append(batch)

        for batch in self._get_all_batch_items():
            if batch.checkState(1) == Qt.CheckState.Checked:
                _add_batch(batch)
                continue
            for j in range(batch.childCount()):
                ch = batch.child(j)
                if ch is not None and ch.checkState(1) == Qt.CheckState.Checked:
                    _add_batch(batch)
                    break

        for sel_it in self.tree.selectedItems():
            _add_batch(sel_it)

        if not batches and fallback_item is not None:
            _add_batch(fallback_item)
        return batches

    def collapse_selected(self, checked=False, fallback_item=None):
        for batch in self._get_selected_batch_items(fallback_item=fallback_item):
            if batch.childCount() > 0:
                batch.setExpanded(False)

    def expand_selected(self, checked=False, fallback_item=None):
        for batch in self._get_selected_batch_items(fallback_item=fallback_item):
            if batch.childCount() > 0:
                batch.setExpanded(True)

    def collapse_all_folders(self):
        for batch in self._get_all_batch_items():
            if batch.childCount() > 0:
                batch.setExpanded(False)

    def expand_all_folders(self):
        for batch in self._get_all_batch_items():
            if batch.childCount() > 0:
                batch.setExpanded(True)

    def _show_queue_header_menu(self, position):
        menu = QMenu(self)
        hdr = self.tree.header()
        logical_col = hdr.logicalIndexAt(position.x())
        if logical_col == 0:
            has_folders = any(b.childCount() > 0 for b in self._get_all_batch_items())
            collapse_all_act = QAction("Collapse All", menu)
            collapse_all_act.setEnabled(has_folders)
            collapse_all_act.triggered.connect(self.collapse_all_folders)
            menu.addAction(collapse_all_act)

            expand_all_act = QAction("Expand All", menu)
            expand_all_act.setEnabled(has_folders)
            expand_all_act.triggered.connect(self.expand_all_folders)
            menu.addAction(expand_all_act)
            menu.addSeparator()
        for idx, (key, label, _w, _def_vis, _bt_vis) in enumerate(QUEUE_COLUMNS):
            if idx == 7:
                menu.addSeparator()
            act = QAction(label.replace("&", "&&"), menu)
            act.setCheckable(True)
            act.setChecked(not self.tree.isColumnHidden(idx))
            if idx == 0:
                act.setEnabled(False)
            else:
                act.triggered.connect(lambda checked=False, c=idx: self._set_queue_column_visible(c, checked))
            menu.addAction(act)
        menu.addSeparator()
        reset_act = QAction("Reset Columns to Default", menu)
        reset_act.triggered.connect(self._reset_queue_columns_to_default)
        menu.addAction(reset_act)
        try:
            menu.exec(self.tree.header().mapToGlobal(position))
        finally:
            dispose_dialog(menu)

    def show_tree_context_menu(self, position):
        item = self.tree.itemAt(position)
        if self._is_separator_item(item):
            return
        if item and not any(t.tree_item and t.tree_item.checkState(1) == Qt.CheckState.Checked for t in self.tasks):
            if not item.isSelected():
                self.tree.clearSelection()
            self.tree.setCurrentItem(item)
            item.setSelected(True)

        selected_for_menu = self.get_selected_tasks()
        target_batches = self._get_selected_batch_items(fallback_item=item)
        torrent_selected = [t for t in selected_for_menu if getattr(t, "backend_type", "http") == "torrent"]

        menu = QMenu(self)
        menu.addAction("[S] Start / Resume", self.start_downloads)
        menu.addAction("[P] Pause", self.pause_selected)
        menu.addAction("[C] Cancel", self.cancel_selected)

        menu.addSeparator()
        menu.addAction("Open Folder", self.open_selected_folder)
        if torrent_selected:
            inspect_act = QAction("Open Torrent Details", menu)
            inspect_act.triggered.connect(lambda: self._open_torrent_inspector_for(torrent_selected[0]))
            menu.addAction(inspect_act)
        if any(t.is_update and t.status == "Completed" for t in selected_for_menu):
            menu.addAction("Install Update", self.install_selected_update)

        menu.addSeparator()
        files_menu = menu.addMenu("Files && Verification")
        files_menu.addAction("Extract Now", self.manual_extract_selected)
        files_menu.addAction("Verify Integrity", self.manual_verify_selected)
        if target_batches:
            files_menu.addSeparator()
            collapse_act = QAction("Collapse", files_menu)
            collapse_act.triggered.connect(lambda checked=False, it=item: self.collapse_selected(fallback_item=it))
            files_menu.addAction(collapse_act)
            expand_act = QAction("Expand", files_menu)
            expand_act.triggered.connect(lambda checked=False, it=item: self.expand_selected(fallback_item=it))
            files_menu.addAction(expand_act)
        if torrent_selected:
            files_menu.addSeparator()
            recheck_act = QAction("Force Recheck", files_menu)
            recheck_act.triggered.connect(self.force_recheck_selected_torrents)
            files_menu.addAction(recheck_act)
            set_loc_act = QAction("Set Location...", files_menu)
            set_loc_act.triggered.connect(self.set_location_selected_torrents)
            files_menu.addAction(set_loc_act)

        queue_menu = menu.addMenu("Retry && Queue")
        queue_menu.addAction("[R] Retry", self.retry_selected)
        queue_menu.addAction("[F] Force Redownload", self.force_redownload_selected)
        queue_menu.addAction("Copy Error Details", self.copy_selected_error_log)
        queue_menu.addSeparator()
        if selected_for_menu:
            autostart_act = QAction("Auto-Start on Launch", queue_menu)
            autostart_act.setCheckable(True)
            autostart_act.setChecked(all(getattr(t, "auto_start", False) for t in selected_for_menu))
            autostart_act.triggered.connect(self.toggle_autostart_selected)
            queue_menu.addAction(autostart_act)
        queue_menu.addAction("Schedule Download...", self.schedule_selected_downloads)
        queue_menu.addAction("Manage Queue Order...", self.open_queue_manager)

        if torrent_selected:
            torrent_menu = menu.addMenu("Torrent Options")
            eng = self._get_torrent_engine()
            first_det = eng.get_torrent_details(torrent_selected[0]) if eng is not None else {}

            seq_act = QAction("Sequential Download", torrent_menu)
            seq_act.setCheckable(True)
            seq_act.setChecked(bool(first_det.get("sequential", False)))
            seq_act.triggered.connect(self.toggle_sequential_selected_torrents)
            torrent_menu.addAction(seq_act)

            fl_act = QAction("Prioritize Start and End (Media Preview)", torrent_menu)
            fl_act.setCheckable(True)
            fl_act.setChecked(bool(first_det.get("first_last_piece_prio", False)))
            fl_act.triggered.connect(self.toggle_first_last_selected_torrents)
            torrent_menu.addAction(fl_act)

            reann_act = QAction("Force Reannounce", torrent_menu)
            reann_act.triggered.connect(self.force_reannounce_selected_torrents)
            torrent_menu.addAction(reann_act)

            torrent_menu.addSeparator()
            start_seed_act = QAction("Start Seeding", torrent_menu)
            start_seed_act.setEnabled(any(
                t.status in ("Completed", "Completed ✓", "Extracted", "Extract Cancelled", "Verified", "Paused")
                and float(getattr(t, "progress", 0.0) or 0.0) >= 100.0
                for t in torrent_selected
            ))
            start_seed_act.triggered.connect(self.start_seeding_selected)
            torrent_menu.addAction(start_seed_act)

            stop_seed_act = QAction("Stop Seeding", torrent_menu)
            stop_seed_act.setEnabled(any(t.status == "Seeding" for t in torrent_selected))
            stop_seed_act.triggered.connect(self.stop_seeding_selected)
            torrent_menu.addAction(stop_seed_act)

            ratio_limit_act = QAction("Set Seeding Ratio Limit...", torrent_menu)
            ratio_limit_act.triggered.connect(self.set_seed_ratio_limit_selected)
            torrent_menu.addAction(ratio_limit_act)

            torrent_menu.addSeparator()
            copy_mag_act = QAction("Copy Magnet Link", torrent_menu)
            copy_mag_act.triggered.connect(self.copy_magnet_selected)
            torrent_menu.addAction(copy_mag_act)

            copy_hash_act = QAction("Copy Info Hash", torrent_menu)
            copy_hash_act.setEnabled(any(bool((getattr(t, "info_hash", "") or "").strip()) for t in torrent_selected))
            copy_hash_act.triggered.connect(self.copy_info_hash_selected)
            torrent_menu.addAction(copy_hash_act)

        menu.addSeparator()
        if torrent_selected:
            remove_del_act = QAction("Remove && Delete Files...", menu)
            remove_del_act.triggered.connect(self.remove_and_delete_selected_torrents)
            menu.addAction(remove_del_act)
        menu.addAction("Delete", self.delete_selected)
        try:
            menu.exec(self.tree.viewport().mapToGlobal(position))
        finally:
            dispose_dialog(menu)

    def open_queue_manager(self):
        if not self.tasks:
            dlg = ThemedInfoDialog(
                title="Download Queue Manager",
                html_content="<p>Your download queue is currently empty. Add links first to arrange or auto-sort them.</p>",
                theme_spec=get_active_theme(),
                icon_path=self._resolve_dialog_icon_path(),
                parent=self,
                min_width=420,
            )
            try:
                dlg.exec()
            finally:
                dispose_dialog(dlg)
            return

        dlg = queue_manager.QueueManagerDialog(
            main_window=self,
            tasks=self.tasks,
            theme_spec=get_active_theme(),
            icon_path=self._resolve_dialog_icon_path(),
            parent=self,
        )
        try:
            if dlg.exec() == QDialog.DialogCode.Accepted:
                self.apply_queue_order(
                    dlg.result_folder_order,
                    dlg.result_files_by_folder,
                    sort_mode=dlg.result_sort_mode,
                )
        finally:
            dispose_dialog(dlg)

    def apply_queue_order(self, folder_order, files_by_folder, sort_mode="manual"):
        """Apply macro folder order and micro per-folder file order to both self.tasks and self.tree."""
        new_tasks = queue_manager.build_reordered_tasks(
            self.tasks, folder_order, files_by_folder
        )
        self.tasks[:] = new_tasks

        # Sync self.tree in-place without destroying any task.tree_item pointers
        self.tree.blockSignals(True)
        try:
            # Remove completed separator temporarily so we reorder pure batch items cleanly
            sep_item = getattr(self, "_completed_separator_item", None)
            if sep_item is not None:
                s_idx = self.tree.indexOfTopLevelItem(sep_item)
                if s_idx >= 0:
                    self.tree.takeTopLevelItem(s_idx)
                self._completed_separator_item = None

            # Map existing top-level batch items by folder name and preserve expanded state
            batch_by_name = {}
            expanded_by_name = {}
            while self.tree.topLevelItemCount() > 0:
                it = self.tree.takeTopLevelItem(0)
                if self._is_separator_item(it):
                    continue
                name = it.text(0)
                batch_by_name[name] = it
                expanded_by_name[name] = it.isExpanded()

            grouped = queue_manager.group_tasks_by_folder(self.tasks)
            placed_batches = set()
            for folder_name, ftasks in grouped:
                batch_item = batch_by_name.get(folder_name)
                if batch_item is None:
                    continue
                placed_batches.add(folder_name)

                # Reorder child tree items inside this folder (use id() because PyQt6 QTreeWidgetItem is unhashable)
                existing_children = []
                while batch_item.childCount() > 0:
                    existing_children.append(batch_item.takeChild(0))
                existing_ids = {id(ch) for ch in existing_children}
                added_ids = set()
                for t in ftasks:
                    ti = getattr(t, "tree_item", None)
                    if ti is not None and id(ti) in existing_ids and id(ti) not in added_ids:
                        batch_item.addChild(ti)
                        added_ids.add(id(ti))
                for ch in existing_children:
                    if id(ch) not in added_ids:
                        batch_item.addChild(ch)

                self.tree.addTopLevelItem(batch_item)
                batch_item.setExpanded(expanded_by_name.get(folder_name, True))

            # Append any orphan batch items (defensive)
            for name, batch_item in batch_by_name.items():
                if name not in placed_batches:
                    self.tree.addTopLevelItem(batch_item)
                    batch_item.setExpanded(expanded_by_name.get(name, True))
        finally:
            self.tree.blockSignals(False)

        # Automatically start queued/paused downloads in the newly applied order
        for t in self.tasks:
            if t.status in ("Queued", "Paused", "Pausing..."):
                t.error_message = ""
                t.cancel_flag = False
                t.pause_flag = False
                t.status = "Pending"

        self.settings["queue_sort_mode"] = sort_mode
        save_settings(self.settings)
        self._reorganize_completed_section(force=True)
        self._apply_queue_filter()
        self.trigger_history_save()

    def get_or_create_batch_item(self, folder_name):
        sep_idx = None
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            if self._is_separator_item(item):
                sep_idx = i
                continue
            if item.text(0) == folder_name:
                return item

        batch_item = QTreeWidgetItem()
        batch_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        batch_item.setText(0, folder_name)
        batch_item.setCheckState(1, Qt.CheckState.Unchecked)
        batch_item.setExpanded(True)
        if sep_idx is not None:
            self.tree.insertTopLevelItem(sep_idx, batch_item)
        else:
            self.tree.addTopLevelItem(batch_item)
        return batch_item

    def open_selected_folder(self):
        tasks = self.get_selected_tasks()
        if not tasks:
            return
            
        # Open the folder of the first selected task
        folder_path = tasks[0].save_dir
        if not os.path.exists(folder_path):
            QMessageBox.information(self, "Folder Not Found", f"The folder does not exist yet:\n{folder_path}")
            return
            
        try:
            if sys.platform == 'win32':
                os.startfile(folder_path)
            elif sys.platform == 'darwin':
                subprocess.Popen(['open', folder_path])
            else:
                subprocess.Popen(['xdg-open', folder_path])
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Could not open folder:\n{e}")

    def trigger_history_save(self):
        if not hasattr(self, '_history_save_timer'):
            self._history_save_timer = QTimer(self)
            self._history_save_timer.setSingleShot(True)
            self._history_save_timer.timeout.connect(lambda: save_history(self.tasks))
        QMetaObject.invokeMethod(self._history_save_timer, "start", Qt.ConnectionType.QueuedConnection, Q_ARG(int, 500))

    def add_task_to_ui(self, task):
        batch_item = self.get_or_create_batch_item(task.folder_name)
        
        child_item = QTreeWidgetItem(batch_item)
        child_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        
        child_item.setText(0, task.filename)

        check_state = Qt.CheckState.Checked if task.is_selected else Qt.CheckState.Unchecked
        child_item.setCheckState(1, check_state)
        
        child_item.setText(2, task.status)
        child_item.setText(3, "0%")
        child_item.setText(4, "-")
        child_item.setText(5, "-")
        child_item.setText(6, "-")
        
        task.tree_item = child_item
        
        if task not in self.tasks:
            self.tasks.append(task)
            self.trigger_history_save()

    def copy_selected_error_log(self):
        for task in self.get_selected_tasks():
            if "Error" in task.status:
                self.copy_error_log(task)
                return
        QMessageBox.information(self, "No Error Selected", "Select a failed task first, then copy its error details.")

    def copy_error_log(self, task):
        # Read the newest backup too, so a rollover right after the failure
        # doesn't hide its lines. Oldest first, matching the log's own order.
        log_paths = [p for p in (LOG_PATH + ".1", LOG_PATH) if os.path.exists(p)]
        if not log_paths:
            QMessageBox.information(self, "No Log", "No error log found.")
            return
            
        try:
            logs = []
            for log_path in log_paths:
                with open(log_path, 'r', encoding='utf-8', errors='replace') as f:
                    logs.extend(f.readlines())
                
            keywords = [task.link, task.file_id, task.filename]
            # Filter out INFO level logs, keep ERROR, WARNING, CRITICAL or exception tracebacks
            error_logs = [line for line in logs if " - INFO - " not in line]
            matching_logs = [line for line in error_logs if any(keyword and keyword in line for keyword in keywords)]
            relevant_logs = "".join(matching_logs[-20:] if matching_logs else error_logs[-20:])
            
            if not relevant_logs.strip():
                if task.error_message:
                    relevant_logs = f"Error: {task.error_message}\n"
                else:
                    QMessageBox.information(self, "Log Empty", "No error log details found for this task.")
                    return
                
            clipboard = QApplication.clipboard()
            log_label = "Matching error logs" if matching_logs else ("Error details" if task.error_message and not matching_logs and not error_logs else "Recent error logs")
            detail_text = f"Task File: {task.filename}\nTask Link: {task.link}\nStatus: {task.status}"
            if task.error_message:
                detail_text += f"\nError Detail: {task.error_message}"
            clipboard.setText(f"{detail_text}\n\n{log_label}:\n{relevant_logs}")
            QMessageBox.information(self, "Log Copied", "Relevant error logs have been copied to your clipboard.")
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Could not read log file: {e}")

    def load_tasks_from_history(self):
        loaded_tasks = load_history()
        for task in loaded_tasks:
            self.add_task_to_ui(task)
            if task.status == "Extracted":
                self.extracted_folders.add(task.folder_name)
            elif task.status == "Extracting...":
                task.status = "Completed"

        # Collapse batches that are already completed on app startup
        for i in range(self.tree.topLevelItemCount()):
            batch_item = self.tree.topLevelItem(i)
            if self._is_separator_item(batch_item):
                continue
            folder_tasks = [t for t in self.tasks if t.folder_name == batch_item.text(0)]
            if folder_tasks and all(t.status in ("Completed", "Completed ✓", "Extracted", "Extract Cancelled", "Verified") for t in folder_tasks):
                batch_item.setExpanded(False)
            else:
                batch_item.setExpanded(not bool(self.settings.get("start_folders_collapsed", True)))
        self._reorganize_completed_section(force=True)

    def import_links_from_file(self):
        file_path, _ = QFileDialog.getOpenFileName(self, "Import Links", "", "Text Files (*.txt);;All Files (*)")
        if file_path:
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    content = f.read()
                    current_text = self.text_links.toPlainText()
                    if current_text.strip():
                        self.text_links.setText(current_text + "\n" + content)
                    else:
                        self.text_links.setText(content)
            except Exception as e:
                QMessageBox.critical(self, "Error", f"Failed to read file:\n{e}")

    def open_github_link(self):
        QDesktopServices.openUrl(QUrl(f"https://github.com/{GITHUB_REPO}"))
        
    def _resolve_dialog_icon_path(self):
        png = os.path.join(self.base_dir, "BrassFork.png")
        if os.path.exists(png):
            return png
        ico = os.path.join(self.base_dir, "BrassFork.ico")
        return ico if os.path.exists(ico) else ""

    def show_contributing_dialog(self):
        html = (
            "<h3>Contributing to BrassFork</h3>"
            "<p>We welcome contributions! Please see the <b>CONTRIBUTING.md</b> file in the repository for full details.</p>"
            "<p><b>Quick Rules:</b></p>"
            "<ul>"
            "<li>Always work on the <code>dev</code> branch.</li>"
            "<li>Carefully test your changes before submitting a PR.</li>"
            "<li>Report bugs via the GitHub Issues tab.</li>"
            "</ul>"
        )
        dlg = ThemedInfoDialog(
            title="Contributing Guide",
            html_content=html,
            theme_spec=get_active_theme(),
            icon_path=self._resolve_dialog_icon_path(),
            parent=self,
            min_width=460,
        )
        try:
            dlg.exec()
        finally:
            dispose_dialog(dlg)

    def open_developer_options_dialog(self, parent=None):
        dlg = DeveloperOptionsDialog(self, parent=parent or self)
        try:
            dlg.exec()
        finally:
            dispose_dialog(dlg)

    def show_about_dialog(self):
        html = (
            f"<h3>BrassFork {CURRENT_VERSION} &nbsp;<span style='font-size:12px; font-weight:normal; opacity:0.8;'>Build #{INTERNAL_BUILD_NUMBER}</span></h3>"
            "<p>An all-in-one, all-purpose desktop download manager and BitTorrent client—combining native BitTorrent "
            "(<code>magnet:</code> &amp; <code>.torrent</code>), multi-connection direct HTTP/HTTPS downloads, and bulk file-host "
            "support (DataNodes, FileKeeper, FuckingFast, BZZHR, and more) in one customizable interface.</p>"
            f"<p><b>Credits:</b> Evolved from the <a href='https://github.com/billysams21/SilverSpoon'>SilverSpoon</a> project "
            f"({UPSTREAM_SILVERSPOON_VERSION}), originally created by <b>billysams21</b>.</p>"
            "<p>Licensed under the <b>GNU General Public License v3.0 (GNU GPLv3)</b>.</p>"
            "<hr>"
            f"<h4>What's New in BrassFork {CURRENT_VERSION}:</h4>"
            "<ul>"
            "<li><b>Torrent Details &amp; Detachable Panels:</b> Dockable bottom Torrent Details panel (General, Graph, Trackers, Peers, Content, HTTP Sources) with piece-map bar, per-file priorities, sequential download, Prioritize Start and End (Media Preview), super-seeding, per-torrent speed limits, and detachable sub-panels.</li>"
            "<li><b>Customizable Queue Columns &amp; Folder Controls:</b> Toggle 18 queue columns from the header right-click menu, start folders collapsed by default, and use Collapse / Expand in Action Controls and context menus (plus Collapse All / Expand All on the Filename / Folder header).</li>"
            "<li><b>Theme Switching &amp; Memory Improvements:</b> Folded title-bar menu QSS, lazy Torrent Details tabs, bounded wallpaper caches with direct-to-target decode, staged Theme Studio Manage operations, and tighter Appearance &amp; Layout preset cards.</li>"
            "<li><b>Tooltips &amp; Settings:</b> Added tooltips across Torrent Details, Settings, Action Controls, Queue toolbar, Ingest, and Theme Studio, plus Auto-Start Downloads on Add and opt-in Torrent Details in built-in layouts.</li>"
            "<li><b>Reliability Fixes:</b> Fixed libtorrent 2.x pause/resume/seeding state handling, interruptible Turnstile cancellation, bounded 8 MiB POSIX disk I/O, thread-safe theme caches, empty folder cleanup, and clean exit teardown.</li>"
            "<li><b>Live Telemetry Seasonal Runner (Easter Egg):</b> When downloads are idle, click the Live Telemetry speed graph and press any arrow key to launch the hidden runner inside the telemetry card (<code>Up</code> jump, <code>Down</code> duck/fast-fall, <code>Left</code>/<code>Right</code> move, <code>M</code> mute, <code>Esc</code> exit).</li>"
            "</ul>"
            "<hr>"
            "<p><i>See CHANGELOG.md for the full BrassFork &amp; upstream SilverSpoon history.</i></p>"
        )
        dlg = ThemedInfoDialog(
            title="About BrassFork",
            html_content=html,
            theme_spec=get_active_theme(),
            icon_path=self._resolve_dialog_icon_path(),
            parent=self,
            min_width=560,
            max_height=580,
        )

        def _show_about_context_menu(local_pos, source_widget):
            menu = QMenu(dlg)
            lbl = getattr(dlg, "content_label", None)
            if lbl is not None and lbl.hasSelectedText():
                copy_sel = QAction("Copy Selection", menu)
                copy_sel.triggered.connect(
                    lambda: QApplication.clipboard().setText(lbl.selectedText())
                    if QApplication.clipboard() is not None else None
                )
                menu.addAction(copy_sel)
            copy_ver = QAction("Copy Version && Build Info", menu)
            copy_ver.triggered.connect(
                lambda: QApplication.clipboard().setText(f"BrassFork {format_build_label()}")
                if QApplication.clipboard() is not None else None
            )
            menu.addAction(copy_ver)
            menu.addSeparator()
            dev_act = QAction("Developer Options...", menu)
            dev_act.triggered.connect(lambda: self.open_developer_options_dialog(parent=dlg))
            menu.addAction(dev_act)
            try:
                menu.exec(source_widget.mapToGlobal(local_pos))
            finally:
                dispose_dialog(menu)

        for _target in (
            dlg,
            getattr(dlg, "dialog_title_bar", None),
            getattr(dlg, "body_widget", None),
            getattr(getattr(dlg, "scroll_area", None), "viewport", lambda: None)(),
            getattr(dlg, "content_label", None),
        ):
            if _target is not None:
                _target.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                _target.customContextMenuRequested.connect(
                    lambda pos, w=_target: _show_about_context_menu(pos, w)
                )

        try:
            dlg.exec()
        finally:
            dispose_dialog(dlg)

    def show_warning_dialog(self):
        dialog = WarningDialog(self.settings, self)
        try:
            dialog.exec()
        finally:
            dispose_dialog(dialog)
        save_settings(self.settings)

    def show_warning_dialog_manual(self):
        dialog = WarningDialog(self.settings, self)
        try:
            dialog.dont_show_checkbox.setChecked(not self.settings.get("show_warning_dialog", True))
            dialog.exec()
        finally:
            dispose_dialog(dialog)
        save_settings(self.settings)

    def _has_active_downloads_or_browser(self) -> bool:
        active_statuses = {
            "Downloading", "Starting", "Connecting", "Resolving",
            "Extracting", "Verifying", "Solving", "Retrying",
        }
        for t in list(getattr(self, "tasks", [])):
            status = (getattr(t, "status", "") or "").strip()
            if status in active_statuses or status.startswith(
                ("Downloading", "Solving", "Resolving", "Extracting", "Verifying")
            ):
                return True
        solver = getattr(self, "_turnstile_solver", None)
        if solver is not None and getattr(solver, "_browser", None) is not None:
            return True
        return False

    def _start_chromium_update_check(self, force: bool = False):
        if getattr(self, "_chromium_updater", None) is not None and self._chromium_updater.isRunning():
            return
        app_dir = (
            os.path.dirname(os.path.abspath(sys.executable))
            if getattr(sys, "frozen", False)
            else os.path.dirname(os.path.abspath(__file__))
        )
        bundled_dir = os.path.join(app_dir, "playwright-chromium")
        from chromium_updater import ChromiumUpdaterThread
        self._chromium_updater = ChromiumUpdaterThread(
            is_busy_fn=self._has_active_downloads_or_browser,
            bundled_dir=bundled_dir,
            force=force,
            parent=self,
        )
        self._chromium_updater.update_applied.connect(
            lambda ver: logging.info("Chromium silently updated to %s.", ver)
        )
        self._chromium_updater.update_staged.connect(
            lambda ver: logging.info("Chromium %s staged silently; will apply on next boot.", ver)
        )
        self._chromium_updater.start()

    def manual_update_check(self):
        self._manual_update_requested = True
        self._start_chromium_update_check(force=True)
        from update_logic import UpdateCheckerThread
        self.manual_checker = UpdateCheckerThread(CURRENT_VERSION, GITHUB_REPO, get_settings_path(), force=True)
        self.manual_checker.update_available.connect(self.prompt_update)
        self.manual_checker.check_finished.connect(self.update_last_check_time)
        self.manual_checker.no_update_found.connect(lambda: QMessageBox.information(self, "Up to date", f"You are already using the latest version of BrassFork ({CURRENT_VERSION})!"))
        self.manual_checker.error_checking.connect(lambda err: QMessageBox.warning(self, "Update Check Failed", f"Could not check for updates:\n{err}"))
        self.manual_checker.start()
        
    def update_last_check_time(self, timestamp):
        self.settings["last_update_check"] = timestamp
        save_settings(self.settings)
        self.settings = load_settings()
        
    def prompt_update(self, version, changelog, download_url):
        """Silently download and install the latest BrassFork release in the background."""
        is_manual = bool(getattr(self, "_manual_update_requested", False))
        self._manual_update_requested = False

        if getattr(self, "_silent_update_worker", None) is not None and self._silent_update_worker.isRunning():
            if is_manual:
                QMessageBox.information(
                    self,
                    "Update in Progress",
                    f"BrassFork {version} is already downloading in the background and will install automatically once ready.",
                )
            return

        if is_manual:
            if getattr(self, "_tray_icon", None) is not None and self._tray_icon.isVisible():
                self._tray_icon.showMessage(
                    "BrassFork Update",
                    f"Downloading BrassFork {version} in the background. It will update and restart automatically.",
                    QSystemTrayIcon.MessageIcon.Information,
                    4000,
                )
            else:
                QMessageBox.information(
                    self,
                    "Updating BrassFork",
                    f"Found BrassFork {version}!\n\n"
                    "Downloading in the background now — BrassFork will update and restart automatically once finished.",
                )

        from update_logic import SilentUpdateDownloader
        self._silent_update_worker = SilentUpdateDownloader(version, download_url, parent=self)
        self._silent_update_worker.download_finished.connect(self._apply_silent_update)
        self._silent_update_worker.download_failed.connect(
            lambda ver, err, manual=is_manual: self._on_silent_update_failed(ver, err, manual)
        )
        self._silent_update_worker.start()

    def _on_silent_update_failed(self, version, error_msg, is_manual):
        logging.error("Background update to %s failed: %s", version, error_msg)
        if is_manual:
            QMessageBox.warning(
                self,
                "Update Failed",
                f"Could not download BrassFork {version}:\n{error_msg}",
            )

    def _apply_silent_update(self, version, local_path):
        """Install a silently downloaded BrassFork Setup.exe or .zip release."""
        if not local_path or not os.path.isfile(local_path):
            return

        if local_path.lower().endswith(".exe"):
            try:
                cmd = [
                    local_path,
                    "/VERYSILENT",
                    "/SUPPRESSMSGBOXES",
                    "/NORESTART",
                    "/CLOSEAPPLICATIONS",
                    "/RESTARTAPPLICATIONS",
                ]
                creationflags = 0x00000008 if sys.platform == "win32" else 0
                subprocess.Popen(cmd, creationflags=creationflags, close_fds=True)
                self.quit_application()
            except Exception as exc:
                logging.error("Failed to launch silent installer %s: %s", local_path, exc)
                QMessageBox.warning(
                    self,
                    "Update Installer Error",
                    f"BrassFork {version} was downloaded, but could not launch automatically:\n{exc}\n\n"
                    f"You can run it manually from:\n{local_path}",
                )
        elif local_path.lower().endswith(".zip"):
            self._apply_downloaded_update(local_path, version)

    def _apply_downloaded_update(self, zip_path, version=None):
        # Apply an already-downloaded release zip: extract it, then hand off to a
        # batch script that swaps the app directory and restarts (same robust
        # move -> robocopy -> marker-verify -> rollback flow as before).
        import zipfile
        self.settings.pop("pending_update", None)
        save_settings(self.settings)
        if zip_path and os.path.exists(zip_path):
            import stat as _stat
            extract_dir = tempfile.mkdtemp(prefix="brassfork_extract_")
            extract_real = os.path.realpath(extract_dir)
            
            try:
                with zipfile.ZipFile(zip_path, 'r') as zip_ref:
                    for member in zip_ref.infolist():
                        mname = member.filename
                        if not mname or mname.endswith("/"):
                            continue
                        mode = (member.external_attr >> 16) & 0xFFFF
                        if _stat.S_ISLNK(mode):
                            raise ValueError(f"Blocked symlink in update archive: {mname}")
                        if ":" in mname:
                            raise ValueError(f"Blocked unsafe colon/ADS path in update archive: {mname}")
                        norm_rel = os.path.normpath(mname)
                        if os.path.isabs(norm_rel) or norm_rel.startswith(".."):
                            raise ValueError(f"Blocked unsafe path in update archive: {mname}")
                        target = os.path.realpath(os.path.join(extract_real, norm_rel))
                        if os.path.commonpath([extract_real, target]) != extract_real:
                            raise ValueError(f"Blocked zip-slip path in update archive: {mname}")
                        os.makedirs(os.path.dirname(target), exist_ok=True)
                        with zip_ref.open(member, "r") as zsrc, open(target, "wb") as zdst:
                            shutil.copyfileobj(zsrc, zdst)
                    
                new_app_dir = None
                for root, _, files in os.walk(extract_dir):
                    if any(file.lower() in ("brassfork.exe",) for file in files):
                        new_app_dir = root
                        break

                if not new_app_dir:
                    raise Exception("Could not find BrassFork.exe inside the downloaded zip.")

                internal_dir = os.path.join(new_app_dir, "_internal")
                has_curl_metadata = os.path.isdir(internal_dir) and any(
                    entry.startswith("curl_cffi-")
                    and entry.endswith(".dist-info")
                    and os.path.isfile(os.path.join(internal_dir, entry, "METADATA"))
                    for entry in os.listdir(internal_dir)
                )
                if not has_curl_metadata:
                    raise Exception(
                        "The downloaded release is incomplete: curl_cffi metadata is missing. "
                        "Please download the complete BrassFork folder ZIP."
                    )
                    
                current_exe = sys.executable
                current_exe_name = os.path.basename(current_exe)
                current_app_dir = os.path.dirname(current_exe)
                
                if not current_exe_name.lower().startswith(("brassfork",)):
                    msg_box = QMessageBox(self)
                    msg_box.setWindowTitle("Update Downloaded (Manual Action Required)")
                    msg_box.setText(
                        f"The update has been downloaded and extracted to:\n{extract_dir}\n\n"
                        "Because you are running BrassFork from a differently named executable or script, "
                        "the automatic replacement was aborted to keep you safe."
                    )
                    
                    copy_btn = msg_box.addButton("Copy Directory Path", QMessageBox.ButtonRole.ActionRole)
                    ok_btn = msg_box.addButton(QMessageBox.StandardButton.Ok)
                    msg_box.setDefaultButton(ok_btn)
                    
                    try:
                        msg_box.exec()
                        clicked_copy = (msg_box.clickedButton() == copy_btn)
                    finally:
                        dispose_dialog(msg_box)
                    
                    if clicked_copy:
                        QApplication.clipboard().setText(extract_dir)
                        QMessageBox.information(self, "Copied", "Directory path copied to clipboard.")
                        
                    return
                
                save_history(self.tasks)
                save_settings(self.settings)

                bat_path = os.path.join(tempfile.gettempdir(), f"brassfork_update_{int(time.time())}.bat")
                backup_app_dir = current_app_dir + ".previous"
                success_marker = os.path.join(tempfile.gettempdir(), f"brassfork_update_success_{int(time.time())}.marker")
                with open(bat_path, 'w') as bat:
                    bat.write('@echo off\n')
                    bat.write('echo Updating BrassFork...\n')
                    bat.write('set PYINSTALLER_RESET_ENVIRONMENT=1\n')
                    bat.write('set _MEIPASS=\n')
                    bat.write('set _MEIPASS2=\n')
                    bat.write(f'del /f /q "{success_marker}" > nul 2>&1\n')
                    bat.write(f'if exist "{backup_app_dir}" rmdir /s /q "{backup_app_dir}"\n')
                    bat.write(':wait_for_exit\n')
                    bat.write(f'move "{current_app_dir}" "{backup_app_dir}" > nul 2>&1\n')
                    bat.write('if not errorlevel 1 goto install\n')
                    bat.write('timeout /t 1 /nobreak > nul\n')
                    bat.write('goto wait_for_exit\n')
                    bat.write(':install\n')
                    bat.write(f'robocopy "{new_app_dir}" "{current_app_dir}" /E /COPY:DAT /R:3 /W:1 > nul\n')
                    bat.write('if errorlevel 8 goto rollback\n')
                    bat.write(f'set "BRASSFORK_UPDATE_SUCCESS_MARKER={success_marker}"\n')
                    bat.write(f'start "" "{current_exe}"\n')
                    bat.write('for /l %%i in (1,1,30) do (\n')
                    bat.write(f'    if exist "{success_marker}" goto success\n')
                    bat.write('    timeout /t 1 /nobreak > nul\n')
                    bat.write(')\n')
                    bat.write(':rollback\n')
                    bat.write(f'if exist "{current_app_dir}" rmdir /s /q "{current_app_dir}"\n')
                    bat.write(f'move "{backup_app_dir}" "{current_app_dir}" > nul 2>&1\n')
                    bat.write(f'if exist "{current_exe}" start "" "{current_exe}"\n')
                    bat.write('goto cleanup\n')
                    bat.write(':success\n')
                    bat.write(f'rmdir /s /q "{backup_app_dir}" > nul 2>&1\n')
                    bat.write(':cleanup\n')
                    bat.write(f'del /f /q "{success_marker}" > nul 2>&1\n')
                    bat.write(f'rmdir /s /q "{extract_dir}" > nul 2>&1\n')
                    bat.write(f'del /q "{zip_path}" > nul 2>&1\n')
                    bat.write('del "%~f0"\n')
                
                CREATE_NO_WINDOW = 0x08000000
                subprocess.Popen(
                    ["cmd.exe", "/c", bat_path],
                    creationflags=CREATE_NO_WINDOW,
                    close_fds=True,
                    # The updater must not retain the app directory as its working directory,
                    # or Windows will prevent the batch file from renaming that directory.
                    cwd=tempfile.gettempdir(),
                )
                
                QApplication.quit()
                sys.exit(0)
                
            except Exception as e:
                QMessageBox.critical(self, "Update Failed", f"Failed to apply the update:\n{str(e)}")
        else:
            QMessageBox.warning(
                self, "Update",
                "The downloaded update file is missing. Please download it again.")

    def _make_update_task(self, version, download_url):
        # Download to the visible Save-To directory, like every other download,
        # so the user can find it (and it persists for an install-on-next-open).
        base_dir = os.path.abspath(self.dir_input.text())
        task = DownloadTask(download_url, base_dir, f"BrassFork Update {version}")
        task.is_update = True
        task.update_version = version
        task.is_selected = True
        return task

    def _check_update_task_done(self):
        """When a queued update download finishes, offer to install it. Skips a
        version already deferred to next-open so it isn't prompted twice."""
        pending_v = (self.settings.get("pending_update") or {}).get("version")
        for t in self.tasks:
            if (getattr(t, "is_update", False) and t.status == "Completed"
                    and not t.install_handled
                    and t.update_version != pending_v
                    and os.path.exists(t.filepath)):
                t.install_handled = True
                # Save now, not debounced: "Install now" quits the app.
                save_history(self.tasks)
                self._prompt_install(t)

    def install_selected_update(self):
        """Context menu: install a downloaded update the user put off earlier."""
        for t in self.get_selected_tasks():
            if t.is_update and t.status == "Completed" and os.path.exists(t.filepath):
                self._prompt_install(t)
                return
        QMessageBox.information(
            self, "No Update Selected",
            "Select a completed BrassFork update download first.")

    def _prompt_install(self, task):
        box = QMessageBox(self)
        box.setWindowTitle("Update Downloaded")
        box.setText(
            f"BrassFork {task.update_version} has finished downloading.\n\n"
            "Install it now (the app will restart), or on the next launch?")
        now_btn = box.addButton("Install now", QMessageBox.ButtonRole.AcceptRole)
        later_btn = box.addButton("Install on next open", QMessageBox.ButtonRole.ActionRole)
        box.addButton("Not yet", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(now_btn)
        try:
            box.exec()
            clicked = box.clickedButton()
        finally:
            dispose_dialog(box)
        if clicked == now_btn:
            self._apply_downloaded_update(task.filepath, task.update_version)
        elif clicked == later_btn:
            self.settings["pending_update"] = {
                "zip": task.filepath, "version": task.update_version}
            save_settings(self.settings)
            QMessageBox.information(
                self, "Update Scheduled",
                f"BrassFork {task.update_version} will be installed the next "
                "time you open the app.")

    def _check_pending_update(self):
        """On startup, offer to install an update that was deferred earlier."""
        pending = self.settings.get("pending_update")
        if not pending:
            return
        zip_path, version = pending.get("zip"), pending.get("version")
        if not zip_path or not os.path.exists(zip_path):
            self.settings.pop("pending_update", None)
            save_settings(self.settings)
            return
        reply = QMessageBox.question(
            self, "Install Update",
            f"BrassFork {version} was downloaded earlier and is ready to "
            "install.\n\nInstall it now? The app will restart.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            self._apply_downloaded_update(zip_path, version)
        # If No, keep pending_update so it asks again next open.

    def open_settings_dialog(self):
        dialog = SettingsDialog(self.settings, self)
        try:
            accepted = bool(dialog.exec())
            updated = dialog.get_updated_settings() if accepted else None
        finally:
            dispose_dialog(dialog)
        if accepted and updated is not None:
            old_inc_td = bool(self.settings.get("include_torrent_details_in_layouts", False))
            old_bt_cols = bool(self.settings.get("show_bt_columns_by_default", False))
            # Merge (not replace) so keys the dialog doesn't manage — e.g. the
            # off-peak "schedule" — are preserved.
            self.settings.update(updated)
            save_settings(self.settings)
            new_inc_td = bool(self.settings.get("include_torrent_details_in_layouts", False))
            if new_inc_td != old_inc_td and self.settings.get("layout_preset", layout_manager.DEFAULT_PRESET) != "Custom":
                self._toggle_panel_visibility("torrent_details", self._should_default_show_torrent_details())
            new_bt_cols = bool(self.settings.get("show_bt_columns_by_default", False))
            if new_bt_cols != old_bt_cols:
                show_common = bool(new_bt_cols and is_libtorrent_installed())
                vis = dict(self.settings.get("visible_columns") or self._default_queue_column_visibility())
                for k in COMMON_BT_COLUMN_KEYS:
                    vis[k] = show_common
                self.settings["visible_columns"] = vis
                self._apply_queue_column_visibility()
                save_settings(self.settings)
            self.switch_theme(self.settings.get("theme", "Dark"))
            self.max_workers = self.settings.get("max_workers", 3)
            new_timeout = self.settings.get("captcha_timeout", 10)
            if self._turnstile_solver is not None:
                self._turnstile_solver.TOKEN_TIMEOUT = new_timeout
                self._turnstile_solver.show_window = self.settings.get("show_solver_browser", False)
            default_dir = self.settings.get("default_save_dir", os.path.join(os.path.expanduser("~"), "Downloads"))
            self.dir_input.setText(default_dir)
            self.extract_checkbox.setChecked(self.settings.get("extract_after_download", False))
            self._sync_tray_behavior()
            if hasattr(self, "backend_registry"):
                self.backend_registry.apply_bandwidth_limit(self.settings.get("bandwidth_limit", 0))
                self.backend_registry.update_torrent_config(self.settings.get("torrent_settings", {}))
            self._refresh_vpn_indicator(async_probe=True)

    def _apply_vpn_indicator_state(self, state):
        """Apply computed VPN/proxy pill state to Live Telemetry header only on actual change."""
        lbl = getattr(self, "vpn_indicator_label", None)
        if lbl is None:
            return
        sig = (
            bool(state.get("visible", False)),
            str(state.get("text", "")),
            str(state.get("level", "hidden")),
            str(state.get("tooltip", "")),
        )
        if sig == getattr(self, "_vpn_last_indicator_sig", None):
            return
        self._vpn_last_indicator_sig = sig
        visible, text, level, tooltip = sig
        if not visible:
            lbl.setVisible(False)
            lbl.setText("")
            lbl.setToolTip("")
            return
        prev_level = lbl.property("vpnLevel")
        lbl.setText(text)
        lbl.setToolTip(tooltip)
        if prev_level != level:
            lbl.setProperty("vpnLevel", level)
            st = lbl.style()
            if st is not None:
                st.unpolish(lbl)
                st.polish(lbl)
        lbl.setVisible(True)

    def _refresh_vpn_indicator(self, async_probe=True):
        """Event-driven refresh of the Live Telemetry VPN/proxy pill (zero 500ms tick cost)."""
        cfg = sanitize_torrent_settings(self.settings.get("torrent_settings", {}))
        iface = (cfg.get("bind_interface") or cfg.get("network_interface") or "").strip()

        if iface:
            if self._vpn_poll_timer is None:
                self._vpn_poll_timer = QTimer(self)
                self._vpn_poll_timer.timeout.connect(lambda: self._refresh_vpn_indicator(async_probe=True))
            if not self._vpn_poll_timer.isActive():
                self._vpn_poll_timer.start(15_000)
        else:
            if self._vpn_poll_timer is not None and self._vpn_poll_timer.isActive():
                self._vpn_poll_timer.stop()

        self._vpn_refresh_gen += 1
        gen = self._vpn_refresh_gen

        if not iface:
            self._apply_vpn_indicator_state(compute_vpn_indicator_state(cfg, active_interfaces=[]))
            return

        # Show non-alarming pending state immediately if pill wasn't already visible
        if self._vpn_last_indicator_sig is None or not self._vpn_last_indicator_sig[0]:
            self._apply_vpn_indicator_state(compute_vpn_indicator_state(cfg, active_interfaces=None))

        if async_probe:
            def _probe():
                try:
                    ifaces = list_network_interfaces()
                except Exception:
                    ifaces = []
                if not getattr(self, "_closing", False):
                    self._vpn_interfaces_ready.emit(gen, ifaces)
            threading.Thread(target=_probe, daemon=True).start()

    def _on_vpn_interfaces_ready(self, gen, active_interfaces):
        if getattr(self, "_closing", False) or gen != getattr(self, "_vpn_refresh_gen", 0):
            return
        cfg = sanitize_torrent_settings(self.settings.get("torrent_settings", {}))
        self._apply_vpn_indicator_state(compute_vpn_indicator_state(cfg, active_interfaces=active_interfaces))

    # ------------------------------------------------------------------
    # Download scheduling
    # ------------------------------------------------------------------
    def open_queue_scheduler(self):
        """File menu: schedule the whole queue."""
        self._open_scheduler(targets=None, scope_label="entire queue")

    def schedule_selected_downloads(self):
        """Right-click: schedule only the selected download(s)."""
        tasks = self.get_selected_tasks()
        if not tasks:
            QMessageBox.information(self, "No Selection",
                                    "Select one or more downloads to schedule.")
            return
        uids = [t.uid for t in tasks]
        label = (f"{len(tasks)} selected download(s)" if len(tasks) != 1
                 else os.path.basename(tasks[0].filename))
        self._open_scheduler(targets=uids, scope_label=label)

    def _open_scheduler(self, targets, scope_label):
        dialog = DownloadSchedulerDialog(self.schedule, scope_label, self)
        try:
            if not dialog.exec():
                return
            self.schedule = dialog.get_schedule()
        finally:
            dispose_dialog(dialog)
        # None => whole queue; a list of task uids => only those downloads.
        self.schedule["targets"] = targets
        self.settings["schedule"] = self.schedule
        save_settings(self.settings)
        self.offpeak_controller.update(self.schedule)

        # (Un)register the Windows wake timer to match the saved settings.
        if self.schedule.get("enabled") and self.schedule.get("wake_timer"):
            executable, arguments = self._launch_command()
            ok, msg = offpeak.register_wake_task(self.schedule, executable, arguments)
            title = "Wake Timer" if ok else "Wake Timer Unavailable"
            (QMessageBox.information if ok else QMessageBox.warning)(self, title, msg)
        else:
            offpeak.unregister_wake_task()

        self._refresh_schedule_indicator()

    def _refresh_wake_task(self):
        """On startup, re-register an enabled wake task so it uses the current
        launch command (e.g. --background); older tasks were only updated when
        the schedule dialog was saved. Silent and off the UI thread (PowerShell
        is slow); Register-ScheduledTask -Force replaces the task in place."""
        if sys.platform != "win32":
            return
        if not (self.schedule.get("enabled") and self.schedule.get("wake_timer")):
            return
        sched = dict(self.schedule)
        executable, arguments = self._launch_command()

        def worker():
            ok, msg = offpeak.register_wake_task(sched, executable, arguments)
            if not ok:
                logging.error("Could not refresh the wake timer task: %s", msg)

        threading.Thread(target=worker, daemon=True).start()

    def _refresh_schedule_indicator(self):
        """Alt C: compact dot. Hidden when disabled; hover shows the full text."""
        text = offpeak.describe_schedule(self.schedule)
        try:
            window_active = bool(self.offpeak_controller._active)
        except Exception:
            window_active = False
        start = self.schedule.get("start", "") if isinstance(self.schedule, dict) else ""
        self.schedule_dot.set_state(text, window_active=window_active, start_hhmm=start)

    def _scheduled_tasks(self):
        """Tasks the active schedule targets: all, or only the chosen uids."""
        targets = self.schedule.get("targets")
        if not targets:
            return list(self.tasks)
        targets = set(targets)
        return [t for t in self.tasks if t.uid in targets]

    def _launch_command(self):
        """Executable + argument string used by the wake task to relaunch the app."""
        if getattr(sys, "frozen", False):
            return sys.executable, "--background"
        return sys.executable, f'"{os.path.abspath(__file__)}" --background'

    def _task_key(self, task):
        # Stable uid, not link: two tasks can share a link (re-added/duplicate),
        # which would collide in the session's byte/completion accounting.
        return task.uid

    def scheduler_tick(self):
        now = _dt.datetime.now()
        if self.offpeak_session is not None:
            global_speed = sum(
                t.speed for t in self.tasks if t.status == "Downloading")
            self.offpeak_session.sample_speed(global_speed)
        edge = self.offpeak_controller.poll(now)
        if edge == "open":
            self._offpeak_open(now)
        elif edge == "close":
            self._offpeak_close(now)
        # Keep the dot's green/blue tint in sync with the controller's
        # active edge without cluttering the header.
        if edge is not None:
            self._refresh_schedule_indicator()

    def _offpeak_open(self, now):
        # Probe connectivity off the GUI thread (~1.5s) so the poll timer never
        # stalls the UI. On success the probe emits _offpeak_open_ready, whose
        # GUI-thread slot (_do_offpeak_open) does the Qt/task work.
        if self._offpeak_probing:
            return
        self._offpeak_probing = True

        def probe():
            try:
                if offpeak.check_connection():
                    self._offpeak_open_ready.emit(now)
                else:
                    # No connection yet: the next tick (still inside the window)
                    # will re-fire "open" and retry.
                    self.offpeak_controller.cancel_open()
                    logging.warning("Off-peak: no internet connection at window open; will retry.")
            finally:
                self._offpeak_probing = False

        threading.Thread(target=probe, daemon=True).start()

    def _do_offpeak_open(self, now):
        if self.schedule.get("keep_awake", True):
            offpeak.prevent_sleep()

        scheduled = self._scheduled_tasks()
        session = offpeak.OffPeakSession(now)
        for task in scheduled:
            key = self._task_key(task)
            session.snapshot[key] = task.downloaded_bytes
            if task.status in ("Completed", "Completed ✓", "Extracted", "Extract Cancelled", "Verified"):
                session.completed_before.add(key)
        self.offpeak_session = session
        self.offpeak_session_uids = {t.uid for t in scheduled}

        started = 0
        for task in scheduled:
            if task.status in ("Queued", "Paused", "Cancelled", "Error",
                               "CAPTCHA Timeout"):
                task.error_message = ""
                task.cancel_flag = False
                task.pause_flag = False
                task.status = "Pending"
                started += 1
        logging.info("Download window opened; queued %d task(s).", started)

    def _offpeak_close(self, now):
        offpeak.allow_sleep()
        # Pause only the tasks this window was responsible for.
        uids = getattr(self, "offpeak_session_uids", None)
        for task in self.tasks:
            if uids is not None and task.uid not in uids:
                continue
            if (
                task.status in (
                    "Downloading", "Pending", "Starting...", "Fetching Metadata...", "Checking Files...",
                    "Seeding", "Solving CAPTCHA...",
                    "Waiting for you to solve CAPTCHA", "Resolving Container...",
                )
                or (isinstance(task.status, str) and task.status.startswith("Waiting ("))
            ):
                if hasattr(self, "backend_registry"):
                    self.backend_registry.pause_task(task)
                else:
                    task.pause_flag = True
                    task.status = "Pausing..." if task.status == "Downloading" else "Paused"

        session = self.offpeak_session
        self.offpeak_session = None
        if session is None:
            return

        scheduled = [t for t in self.tasks if uids is None or t.uid in uids]
        bytes_now = {self._task_key(t): t.downloaded_bytes for t in scheduled}
        completed_now = {self._task_key(t) for t in scheduled
                         if t.status in ("Completed", "Completed ✓", "Extracted", "Extract Cancelled", "Verified")}
        summary = offpeak.summarize(session, now, bytes_now, completed_now)
        report_path = offpeak.get_report_path()
        report_saved = offpeak.append_report(summary, report_path)
        if not report_saved:
            logging.warning("Failed to append off-peak report to %s", report_path)
        logging.info("Scheduled download window closed; %s", summary)
        self._show_offpeak_summary(summary, report_path if report_saved else None)

    def _show_offpeak_summary(self, summary, report_path):
        gb = summary["bytes_downloaded"] / (1024 ** 3)
        mins = summary["duration_seconds"] / 60
        report_line = (f"<i>Report appended to {report_path}</i>" if report_path
                       else "<i>Note: the report file could not be written.</i>")
        text = (
            f"<b>Scheduled download window finished.</b><br><br>"
            f"Files completed: <b>{summary['files_completed']}</b><br>"
            f"Downloaded: <b>{gb:.2f} GB</b><br>"
            f"Active duration: <b>{mins:.0f} min</b><br>"
            f"Average speed: <b>{summary['avg_speed_mbps']:.2f} MB/s</b><br>"
            f"Peak speed: <b>{summary['peak_speed_mbps']:.2f} MB/s</b><br><br>"
            f"{report_line}"
        )
        QMessageBox.information(self, "Download Scheduler — Summary", text)

    def browse_dir(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Save Directory", self.dir_input.text())
        if folder:
            self.dir_input.setText(os.path.abspath(folder))

    def paste_from_clipboard(self):
        clipboard = QApplication.clipboard()
        mime_data = clipboard.mimeData()
        
        text = ""
        if mime_data.hasHtml():
            # If the clipboard contains HTML, extract href links
            html = mime_data.html()
            # Simple regex to find hrefs
            import re
            links = re.findall(r'href=[\'"]?([^\'" >]+)', html)
            if links:
                # Keep http(s) and magnet links from rich HTML clipboard data
                text = "\n".join(link for link in links if link.lower().startswith(('http://', 'https://', 'magnet:?')))
        
        # Fallback to plain text if no links were found in HTML or if it's just plain text
        if not text and mime_data.hasText():
            text = mime_data.text()

        if text:
            current_text = self.text_links.toPlainText()
            if current_text.strip():
                self.text_links.setText(current_text + "\n" + text)
            else:
                self.text_links.setText(text)

    def _start_ipc_server(self):
        """Listen on authenticated loopback TCP for magnet/.torrent launches from another invocation."""
        try:
            self._ipc_sources_received.connect(self._handle_ipc_sources, Qt.ConnectionType.UniqueConnection)
            self._ipc_server = LoopbackIpcServer(
                on_sources=lambda items: self._ipc_sources_received.emit(list(items or []))
            )
            self._ipc_server.start()
        except Exception as exc:
            logging.debug("IPC server unavailable: %s", exc)
            self._ipc_server = None

    def _handle_ipc_sources(self, raw_sources):
        create_targets = []
        sources = []
        for s in (raw_sources or []):
            if not s or s == "__ACTIVATE__":
                continue
            if isinstance(s, str) and s.startswith(CREATE_TORRENT_IPC_PREFIX):
                target = s[len(CREATE_TORRENT_IPC_PREFIX):].strip()
                if target:
                    create_targets.append(target)
            else:
                sources.append(s)
        self._restore_and_activate_window()
        if sources:
            self.ingest_sources(sources, from_external=True)
        if create_targets:
            self._enqueue_create_torrent_paths(create_targets)

    def _restore_and_activate_window(self):
        if self._tray_icon is not None and self._tray_icon.isVisible():
            self._tray_icon.hide()
        was_maximized = self.isMaximized() or bool(self.windowState() & Qt.WindowState.WindowMaximized)
        was_hidden = self.isHidden()
        if was_hidden:
            if was_maximized:
                self.showMaximized()
            else:
                self.show()
            animator = getattr(self, "_window_animator", None)
            if animator is not None and self._window_animations_enabled():
                animator.animate_restore()
            elif self.windowOpacity() < 0.99:
                self.setWindowOpacity(1.0)
        if self.isMinimized():
            if was_maximized:
                self.showMaximized()
            else:
                self.showNormal()
        self.raise_()
        self.activateWindow()
        if sys.platform == "win32":
            try:
                import ctypes
                hwnd = int(self.winId())
                # Only call SW_RESTORE if minimized (IsIconic) — calling SW_RESTORE on a
                # maximized window un-maximizes it back to normal size!
                if ctypes.windll.user32.IsIconic(hwnd):
                    ctypes.windll.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                ctypes.windll.user32.SetForegroundWindow(hwnd)
            except Exception:
                pass

    def _mime_has_ingest_sources(self, mime_data) -> bool:
        if mime_data is None:
            return False
        if mime_data.hasUrls():
            for url in mime_data.urls():
                if url.isLocalFile() and url.toLocalFile().lower().endswith(".torrent"):
                    return True
                if url.scheme().lower() in ("magnet", "http", "https"):
                    return True
        if mime_data.hasText():
            for line in mime_data.text().splitlines():
                cleaned = _normalize_ingest_source(line.lstrip("- "))
                low = cleaned.lower()
                if low.startswith(("magnet:?", "http://", "https://")) or low.endswith(".torrent"):
                    return True
        return False

    def _sources_from_mime(self, mime_data) -> list:
        found = []
        if mime_data is None:
            return found
        if mime_data.hasUrls():
            for url in mime_data.urls():
                if url.isLocalFile():
                    path = url.toLocalFile()
                    if path.lower().endswith(".torrent"):
                        found.append(path)
                elif url.scheme().lower() in ("magnet", "http", "https"):
                    found.append(url.toString())
        if not found and mime_data.hasText():
            for line in mime_data.text().splitlines():
                cleaned = _normalize_ingest_source(line.lstrip("- "))
                low = cleaned.lower()
                if low.startswith(("magnet:?", "http://", "https://")) or low.endswith(".torrent"):
                    found.append(cleaned)
        return found

    def dragEnterEvent(self, event):
        if self._mime_has_ingest_sources(event.mimeData()):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event):
        sources = self._sources_from_mime(event.mimeData())
        if sources:
            event.acceptProposedAction()
            self.ingest_sources(sources, from_external=True)
        else:
            super().dropEvent(event)

    def open_torrent_file_dialog(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Open .torrent File(s)",
            self.settings.get("default_save_dir", os.path.expanduser("~")),
            "BitTorrent Files (*.torrent);;All Files (*)",
        )
        if paths:
            self.ingest_sources(paths, from_external=True)

    def _enqueue_create_torrent_paths(self, paths):
        """Coalesce rapid Explorer multi-select IPC spawns into one CreateTorrentDialog."""
        incoming = torrent_creator.normalize_source_paths(paths)
        if not incoming:
            return
        active_dlg = getattr(self, "_active_create_torrent_dialog", None)
        if active_dlg is not None:
            try:
                if active_dlg.isVisible():
                    active_dlg.add_source_paths(incoming)
                    active_dlg.raise_()
                    active_dlg.activateWindow()
                    return
            except RuntimeError:
                self._active_create_torrent_dialog = None

        if not hasattr(self, "_pending_create_torrent_paths"):
            self._pending_create_torrent_paths = []
        existing = {os.path.normcase(p) for p in self._pending_create_torrent_paths}
        for p in incoming:
            key = os.path.normcase(p)
            if key not in existing:
                existing.add(key)
                self._pending_create_torrent_paths.append(p)

        timer = getattr(self, "_create_torrent_batch_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._flush_create_torrent_batch)
            self._create_torrent_batch_timer = timer
        # 250 ms gives Windows Explorer time to finish spawning per-file IPC handoffs.
        timer.start(250)

    def _flush_create_torrent_batch(self):
        paths = list(getattr(self, "_pending_create_torrent_paths", []))
        self._pending_create_torrent_paths = []
        if paths:
            self.open_create_torrent_dialog(source_paths=paths)

    def open_create_torrent_dialog(self, source_paths=None):
        active_dlg = getattr(self, "_active_create_torrent_dialog", None)
        if active_dlg is not None:
            try:
                if active_dlg.isVisible():
                    if source_paths:
                        active_dlg.add_source_paths(source_paths)
                    active_dlg.raise_()
                    active_dlg.activateWindow()
                    return
            except RuntimeError:
                self._active_create_torrent_dialog = None

        dlg = CreateTorrentDialog(self, source_paths=source_paths, parent=self)
        self._active_create_torrent_dialog = dlg
        try:
            dlg.exec()
        finally:
            self._active_create_torrent_dialog = None
            dispose_dialog(dlg)

    def add_created_torrent_for_seeding(
        self,
        torrent_path: str,
        save_dir: str,
        total_bytes: int = 0,
        info_hash: str = "",
    ) -> bool:
        if not torrent_path or not os.path.isfile(torrent_path):
            return False
        if not self._ensure_bittorrent_ready_for_ingest():
            return False
        display_name = parse_torrent_display_name(torrent_path)
        task = DownloadTask(torrent_path, save_dir, folder_name=display_name)
        # Point directly at the existing parent directory instead of nesting another folder_name
        # subfolder, and mark seed_mode so libtorrent seeds the already-hashed files immediately.
        task.save_dir = os.path.normpath(save_dir)
        task.filepath = os.path.normpath(os.path.join(task.save_dir, task.filename))
        if info_hash:
            task.info_hash = info_hash.strip().lower()
        task.seed_mode = True
        if total_bytes > 0:
            task.total_bytes = int(total_bytes)
            task.downloaded_bytes = int(total_bytes)
            task.progress = 100.0
        eng = self._get_torrent_engine()
        if eng is not None and hasattr(eng, "cache_torrent_file"):
            eng.cache_torrent_file(torrent_path, info_hash=task.info_hash, uid=task.uid)
        task.pause_flag = False
        task.cancel_flag = False
        task.status = "Seeding"
        self.add_task_to_ui(task)
        if hasattr(self, "backend_registry"):
            self.backend_registry.start_task(task)
        self._reorganize_completed_section(force=True)
        save_history(self.tasks)
        return True

    def _ensure_bittorrent_ready_for_ingest(self) -> bool:
        if is_libtorrent_installed():
            return True
        dlg = BitTorrentSetupDialog(self)
        try:
            dlg.exec()
            dont_show = bool(dlg.dont_show_again)
            installed_ver = dlg.installed_version
            inc_td = bool(dlg.include_torrent_details_in_layouts)
            show_cols = bool(dlg.show_bt_columns_by_default)
        finally:
            dispose_dialog(dlg)
        self._apply_bittorrent_wizard_choices(installed_ver, inc_td, show_cols)
        if dont_show:
            self.settings["hide_bittorrent_prompt"] = True
            save_settings(self.settings)
        return is_libtorrent_installed()

    def _add_single_torrent_source(self, source: str, save_dir: str) -> bool:
        cleaned = _normalize_ingest_source(source)
        low = cleaned.lower()
        eng = self._get_torrent_engine()
        if low.startswith("magnet:?"):
            display_name = parse_torrent_display_name(cleaned)
            mag_ih = extract_magnet_info_hash(cleaned)
            task = DownloadTask(cleaned, save_dir, folder_name=display_name)
            if mag_ih:
                task.info_hash = mag_ih
            # If BrassFork already cached metadata for this info hash, resolve existing files
            # on disk immediately so partial or complete data recovers without fetching metadata.
            cached_tf = (
                eng.get_cached_torrent_path_for_task(cleaned)
                if (eng is not None and hasattr(eng, "get_cached_torrent_path_for_task"))
                else None
            )
            if cached_tf and os.path.isfile(cached_tf):
                try:
                    cached_info = inspect_torrent_file(cached_tf, save_dir=save_dir)
                    if cached_info.get("name"):
                        task.folder_name = cached_info["name"]
                        task.filename = cached_info["name"]
                    if cached_info.get("info_hash"):
                        task.info_hash = cached_info["info_hash"]
                    if cached_info.get("total_size"):
                        task.total_bytes = int(cached_info["total_size"])
                    resolved_dir, _all_exact, matched_bytes, _tbytes = resolve_existing_save_dir_from_info(
                        cached_info, save_dir, task.save_dir
                    )
                    if matched_bytes > 0 or _all_exact:
                        task.save_dir = resolved_dir
                        task.filepath = os.path.normpath(os.path.join(task.save_dir, task.filename))
                except Exception:
                    pass
            if self.settings.get("auto_start_on_add", True):
                task.pause_flag = False
                task.cancel_flag = False
                task.status = "Pending"
            self.add_task_to_ui(task)
            return True

        if not os.path.isfile(cleaned):
            QMessageBox.warning(self, "Torrent File Not Found", f"Could not find torrent file:\n{cleaned}")
            return False

        try:
            info = inspect_torrent_file(cleaned, save_dir=save_dir)
        except ValueError as sec_exc:
            QMessageBox.warning(
                self,
                "Blocked Unsafe Torrent",
                f"BrassFork blocked this torrent file for safety:\n\n{sec_exc}",
            )
            return False
        except Exception as exc:
            QMessageBox.warning(
                self,
                "Invalid Torrent File",
                f"Could not read torrent file:\n{cleaned}\n\n{exc}",
            )
            return False

        selected_indices = None
        if len(info.get("files") or []) >= 1:
            picker = TorrentFileSelectionDialog(info, parent=self)
            try:
                if not picker.exec():
                    return False
                selected_indices = picker.get_selected_indices()
            finally:
                dispose_dialog(picker)
            if not selected_indices:
                return False

        folder_name = info.get("name") or parse_torrent_display_name(cleaned)
        task = DownloadTask(cleaned, save_dir, folder_name=folder_name)
        task.filename = folder_name
        task.info_hash = info.get("info_hash", "")
        task.selected_files = selected_indices
        # Check whether complete or partial files already exist under save_dir (nested, direct, or parent)
        # so re-adding a .torrent recovers existing progress instead of starting a fresh download.
        resolved_dir, _all_exact, matched_bytes, _tbytes = resolve_existing_save_dir_from_info(
            info, save_dir, task.save_dir
        )
        if matched_bytes > 0 or _all_exact:
            task.save_dir = resolved_dir
            task.filepath = os.path.normpath(os.path.join(task.save_dir, task.filename))
        if eng is not None and hasattr(eng, "cache_torrent_file"):
            eng.cache_torrent_file(cleaned, info_hash=task.info_hash, uid=task.uid)
        if selected_indices is not None:
            sel_set = set(selected_indices)
            task.total_bytes = sum(
                int(f.get("size", 0)) for f in info.get("files", []) if f.get("index") in sel_set
            )
        else:
            task.total_bytes = int(info.get("total_size", 0) or 0)
        if self.settings.get("auto_start_on_add", True):
            task.pause_flag = False
            task.cancel_flag = False
            task.status = "Pending"
        self.add_task_to_ui(task)
        return True

    def ingest_sources(self, sources, from_external: bool = False) -> bool:
        """Ingest a mixed list of HTTP URLs, magnet:? links, and local .torrent files."""
        http_links = []
        torrent_sources = []
        for raw in sources or []:
            cleaned = _normalize_ingest_source(raw)
            if not cleaned:
                continue
            low = cleaned.lower()
            if detect_backend_type(cleaned) == "torrent":
                torrent_sources.append(cleaned)
            elif low.startswith(("http://", "https://")):
                http_links.append(cleaned)

        if not http_links and not torrent_sources:
            return False

        save_dir = os.path.abspath(self.dir_input.text())
        added_any = False

        if torrent_sources:
            if self._ensure_bittorrent_ready_for_ingest():
                for src_item in torrent_sources:
                    if self._add_single_torrent_source(src_item, save_dir):
                        added_any = True

        if http_links:
            first_link = http_links[0]
            first_filename = filename_from_link(first_link)
            match = re.search(r'(.*?)(\.part\d+\.rar|\.rar)$', first_filename, re.IGNORECASE)
            if match:
                suggested_folder = match.group(1).strip('._-')
            else:
                suggested_folder = first_filename.rsplit('.', 1)[0]
            suggested_folder = suggested_folder.replace('_--_fitgirl-repacks.site', '').replace('_--_', ' ').replace('_', ' ').strip()

            folder_name, ok = QInputDialog.getText(
                self,
                "Batch Folder Name",
                "Enter a folder name for these files:\n(This groups main game and optional files together)",
                QLineEdit.EchoMode.Normal,
                suggested_folder,
            )
            if ok and folder_name.strip():
                folder_name = folder_name.strip()
                auto_start = bool(self.settings.get("auto_start_on_add", True))
                for link in http_links:
                    task = DownloadTask(link, save_dir, folder_name)
                    if auto_start:
                        task.pause_flag = False
                        task.cancel_flag = False
                        task.status = "Pending"
                    self.add_task_to_ui(task)
                added_any = True

        return added_any

    def add_links(self):
        text = self.text_links.toPlainText().strip()
        if not text:
            return
        raw_sources = [line.strip().lstrip("- ") for line in text.splitlines() if line.strip()]
        if self.ingest_sources(raw_sources, from_external=False):
            self.text_links.clear()

    def toggle_select_all(self):
        all_checked = True
        total_items = 0

        for i in range(self.tree.topLevelItemCount()):
            batch_item = self.tree.topLevelItem(i)
            if self._is_separator_item(batch_item):
                continue
            if batch_item.checkState(1) != Qt.CheckState.Checked:
                all_checked = False
            for j in range(batch_item.childCount()):
                total_items += 1
                if batch_item.child(j).checkState(1) != Qt.CheckState.Checked:
                    all_checked = False
                    
        if total_items == 0:
            return
            
        self.is_all_selected = not all_checked
        state = Qt.CheckState.Checked if self.is_all_selected else Qt.CheckState.Unchecked

        for i in range(self.tree.topLevelItemCount()):
            batch_item = self.tree.topLevelItem(i)
            if self._is_separator_item(batch_item):
                continue
            batch_item.setCheckState(1, state)
            for j in range(batch_item.childCount()):
                child_item = batch_item.child(j)
                child_item.setCheckState(1, state)
                
        for task in self.tasks:
            task.is_selected = self.is_all_selected

    def handle_item_clicked(self, item, col):
        if self._is_separator_item(item):
            return
        if col == 1:
            state = item.checkState(1)

            if item.parent() is None:
                for i in range(item.childCount()):
                    child = item.child(i)
                    child.setCheckState(1, state)
                    task = next((t for t in self.tasks if t.tree_item == child), None)
                    if task:
                        task.is_selected = (state == Qt.CheckState.Checked)
            else:
                task = next((t for t in self.tasks if t.tree_item == item), None)
                if task:
                    task.is_selected = (state == Qt.CheckState.Checked)
        self._sync_torrent_inspector_selection(clicked_item=item)
                    
    def handle_item_selection_changed(self):
        for i in range(self.tree.topLevelItemCount()):
            top_item = self.tree.topLevelItem(i)
            if self._is_separator_item(top_item):
                continue
            if top_item.isSelected():
                top_item.setCheckState(1, Qt.CheckState.Checked)
            else:
                top_item.setCheckState(1, Qt.CheckState.Unchecked)

            for j in range(top_item.childCount()):
                child = top_item.child(j)
                if top_item.isSelected() or child.isSelected():
                    child.setCheckState(1, Qt.CheckState.Checked)
                    task = next((t for t in self.tasks if t.tree_item == child), None)
                    if task:
                        task.is_selected = True
                else:
                    child.setCheckState(1, Qt.CheckState.Unchecked)
                    task = next((t for t in self.tasks if t.tree_item == child), None)
                    if task:
                        task.is_selected = False
        self._sync_torrent_inspector_selection()

    def _get_torrent_engine(self):
        reg = getattr(self, "backend_registry", None)
        if reg is None:
            return None
        tb = getattr(reg, "torrent_backend", None)
        if tb is None and hasattr(reg, "get"):
            tb = reg.get("torrent")
        if tb is not None:
            return getattr(tb, "_engine", None) or getattr(tb, "engine", None)
        return None

    def _on_inspector_task_mutated(self):
        self._schedule_history_save()
        if hasattr(self, "update_ui_stats"):
            self.update_ui_stats()

    def _on_inspector_closed_by_user(self):
        self._inspector_user_closed = True
        self._toggle_panel_visibility("torrent_details", False)

    def _toggle_torrent_inspector(self, checked: bool):
        if not hasattr(self, "torrent_inspector"):
            return
        if checked:
            self._inspector_user_closed = False
            sel_torrents = [t for t in self.get_selected_tasks() if getattr(t, "backend_type", "http") == "torrent"]
            if sel_torrents:
                self.torrent_inspector.set_task(sel_torrents[0])
            else:
                any_t = next((t for t in self.tasks if getattr(t, "backend_type", "http") == "torrent"), None)
                self.torrent_inspector.set_task(any_t)
            self._toggle_panel_visibility("torrent_details", True)
            dock = self.docks.get("torrent_details")
            if dock is not None:
                dock.raise_()
        else:
            self._inspector_user_closed = True
            self._toggle_panel_visibility("torrent_details", False)

    def _open_torrent_inspector_for(self, task):
        if not hasattr(self, "torrent_inspector"):
            return
        self._inspector_user_closed = False
        self.torrent_inspector.set_task(task)
        self._toggle_panel_visibility("torrent_details", True)
        dock = self.docks.get("torrent_details")
        if dock is not None:
            dock.raise_()

    def _tasks_for_tree_item(self, item):
        if item is None or self._is_separator_item(item):
            return []
        if item.parent() is None:
            found = []
            for i in range(item.childCount()):
                ch = item.child(i)
                t = next((x for x in self.tasks if x.tree_item == ch), None)
                if t is not None:
                    found.append(t)
            return found
        t = next((x for x in self.tasks if x.tree_item == item), None)
        return [t] if t is not None else []

    def _sync_torrent_inspector_selection(self, clicked_item=None):
        if not hasattr(self, "torrent_inspector"):
            return
        candidates = []
        if clicked_item is not None:
            candidates.extend(self._tasks_for_tree_item(clicked_item))
        if not candidates and hasattr(self, "tree"):
            cur = self.tree.currentItem()
            if cur is not None:
                candidates.extend(self._tasks_for_tree_item(cur))
            for it in self.tree.selectedItems():
                for t in self._tasks_for_tree_item(it):
                    if t not in candidates:
                        candidates.append(t)
        if not candidates:
            candidates = self.get_selected_tasks()

        torrents = [t for t in candidates if getattr(t, "backend_type", "http") == "torrent"]
        if torrents:
            self.torrent_inspector.set_task(torrents[0])
        elif not any(getattr(t, "backend_type", "http") == "torrent" for t in self.tasks):
            self.torrent_inspector.set_task(None)

    def force_recheck_selected_torrents(self):
        eng = self._get_torrent_engine()
        if eng is None:
            return
        for t in self.get_selected_tasks():
            if getattr(t, "backend_type", "http") == "torrent":
                eng.force_recheck(t)
        self._on_inspector_task_mutated()

    def force_reannounce_selected_torrents(self):
        eng = self._get_torrent_engine()
        if eng is None:
            return
        for t in self.get_selected_tasks():
            if getattr(t, "backend_type", "http") == "torrent":
                eng.force_reannounce(t)
        if hasattr(self, "torrent_inspector") and self.torrent_inspector.isVisible():
            self.torrent_inspector.refresh_now()

    def copy_magnet_selected(self):
        eng = self._get_torrent_engine()
        uris = []
        for t in self.get_selected_tasks():
            if getattr(t, "backend_type", "http") == "torrent":
                u = eng.get_magnet_uri(t) if eng is not None else (getattr(t, "link", "") or "")
                if u:
                    uris.append(u)
        cb = QApplication.clipboard()
        if uris and cb is not None:
            cb.setText("\n".join(uris))

    def set_location_selected_torrents(self):
        eng = self._get_torrent_engine()
        torrents = [t for t in self.get_selected_tasks() if getattr(t, "backend_type", "http") == "torrent"]
        if eng is None or not torrents:
            return
        cur_dir = getattr(torrents[0], "save_dir", "") or getattr(torrents[0], "base_save_dir", "")
        new_dir = QFileDialog.getExistingDirectory(self, "Set Torrent Save Location", cur_dir)
        if new_dir:
            for t in torrents:
                eng.move_torrent_storage(t, new_dir)
            self._on_inspector_task_mutated()

    def toggle_sequential_selected_torrents(self, checked: bool):
        eng = self._get_torrent_engine()
        if eng is None:
            return
        for t in self.get_selected_tasks():
            if getattr(t, "backend_type", "http") == "torrent":
                eng.set_sequential_download(t, bool(checked))
        if hasattr(self, "torrent_inspector") and self.torrent_inspector.isVisible():
            self.torrent_inspector.refresh_now()

    def toggle_first_last_selected_torrents(self, checked: bool):
        eng = self._get_torrent_engine()
        if eng is None:
            return
        for t in self.get_selected_tasks():
            if getattr(t, "backend_type", "http") == "torrent":
                eng.set_first_last_piece_priority(t, bool(checked))
        if hasattr(self, "torrent_inspector") and self.torrent_inspector.isVisible():
            self.torrent_inspector.refresh_now()

    def get_selected_tasks(self):
        checked = [t for t in self.tasks if t.tree_item and t.tree_item.checkState(1) == Qt.CheckState.Checked]
        if checked:
            return checked

        selected_items = self.tree.selectedItems()
        selected_tasks = []
        for item in selected_items:
            if item.parent() is None:
                for i in range(item.childCount()):
                    child = item.child(i)
                    task = next((t for t in self.tasks if t.tree_item == child), None)
                    if task and task not in selected_tasks:
                        selected_tasks.append(task)
            else:
                task = next((t for t in self.tasks if t.tree_item == item), None)
                if task and task not in selected_tasks:
                    selected_tasks.append(task)
        return selected_tasks

    def start_downloads(self):
        for task in self.get_selected_tasks():
            if task.status in ("Queued", "Cancelled", "Error", "Paused", "Pausing...", "CAPTCHA Timeout"):
                task.error_message = ""
                task.cancel_flag = False
                task.pause_flag = False
                task.status = "Pending"

    def pause_selected(self):
        for task in self.get_selected_tasks():
            self.backend_registry.pause_task(task)

    def cancel_selected(self):
        for task in self.get_selected_tasks():
            self.backend_registry.cancel_task(task)

    def retry_selected(self):
        for task in self.get_selected_tasks():
            if "Error" in task.status or task.status == "CAPTCHA Timeout":
                task.status = "Pending"
                task.error_message = ""
                task.cancel_flag = False
                task.pause_flag = False
                task.retry_count = 0

    def force_redownload_selected(self):
        tasks_to_redownload = self.get_selected_tasks()
        if not tasks_to_redownload:
            QMessageBox.information(self, "No Selection", "Select one or more tasks to force redownload.")
            return

        active_statuses = {"Downloading", "Pending", "Starting...", "Pausing...", "Extracting..."}

        files_with_progress = []
        for task in tasks_to_redownload:
            if task.status not in active_statuses and task.progress > 0 and task.status != "Error":
                files_with_progress.append(task)
                
        if files_with_progress:
            reply = QMessageBox.warning(
                self, 'Confirm Force Redownload',
                f"You have selected {len(files_with_progress)} file(s) that already have download progress.\n\n"
                f"Forcing a redownload will PERMANENTLY DELETE the partially downloaded file(s) and start from 0%.\n\n"
                f"Are you sure you want to proceed?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        redownloaded = 0
        skipped = 0
        failed = 0

        for task in tasks_to_redownload:
            if task.status in active_statuses:
                skipped += 1
                continue

            try:
                if os.path.exists(task.filepath):
                    os.remove(task.filepath)
                if os.path.exists(segment_state_path(task.filepath)):
                    os.remove(segment_state_path(task.filepath))
            except Exception as e:
                failed += 1
                task.status = "Error"
                task.error_message = f"Could not delete existing file before redownload. {format_error_message(e)}"
                continue

            task.cancel_flag = False
            task.pause_flag = False
            task.progress = 0.0
            task.speed = 0.0
            task.downloaded_bytes = 0
            task.total_bytes = 0
            task.error_message = ""
            task.status = "Pending"
            # A fresh download of an update asks again when it completes.
            task.install_handled = False
            self.extracted_folders.discard(task.folder_name)
            redownloaded += 1

        if skipped or failed or redownloaded == 0:
            QMessageBox.information(
                self,
                "Force Redownload",
                f"Queued: {redownloaded}\nSkipped active tasks: {skipped}\nFailed: {failed}"
            )

    def delete_selected(self):
        tasks_to_delete = self.get_selected_tasks()
        if not tasks_to_delete:
            return
            
        delete_files = False
        
        if not self.settings.get("skip_delete_confirmation", False):
            dialog = QDialog(self)
            dialog.setWindowTitle("Confirm Delete")
            layout = QVBoxLayout(dialog)
            
            label = QLabel(f"Are you sure you want to delete {len(tasks_to_delete)} selected task(s)?")
            layout.addWidget(label)
            
            file_checkbox = QCheckBox("Also delete downloaded files from disk")
            layout.addWidget(file_checkbox)
            
            dont_ask_checkbox = QCheckBox("Don't ask again")
            layout.addWidget(dont_ask_checkbox)
            
            button_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Yes | QDialogButtonBox.StandardButton.No)
            button_box.accepted.connect(dialog.accept)
            button_box.rejected.connect(dialog.reject)
            layout.addWidget(button_box)
            
            try:
                if dialog.exec() == QDialog.DialogCode.Accepted:
                    delete_files = file_checkbox.isChecked()
                    if dont_ask_checkbox.isChecked():
                        self.settings["skip_delete_confirmation"] = True
                        self.skip_delete_checkbox.setChecked(True) if hasattr(self, 'skip_delete_checkbox') else None
                        save_settings(self.settings)
                else:
                    return # Cancelled
            finally:
                dispose_dialog(dialog)
                
        # Proceed with deletion
        http_cleanup_targets = []
        for task in tasks_to_delete:
            # 1. Cancel / detach from backend (and delete torrent payload via engine if requested)
            task.cancel_flag = True
            if getattr(task, "backend_type", "http") == "torrent" and hasattr(self, "backend_registry"):
                self.backend_registry.remove_task(task, delete_files=delete_files)
                task.status = "Cancelled"
            else:
                task._run_token = getattr(task, "_run_token", 0) + 1
                task.status = "Cancelled"
                if delete_files:
                    task._delete_files_on_cancel = True
                    http_cleanup_targets.append((
                        getattr(task, "filepath", "") or "",
                        getattr(task, "save_dir", "") or "",
                        getattr(task, "base_save_dir", "") or "",
                    ))

            # 3. Remove from UI tree
            if task.tree_item:
                parent = task.tree_item.parent()
                if parent:
                    parent.removeChild(task.tree_item)
                    if parent.childCount() == 0:
                        idx = self.tree.indexOfTopLevelItem(parent)
                        if idx >= 0:
                            self.tree.takeTopLevelItem(idx)
                            
            # 4. Remove from tasks list
            if task in self.tasks:
                self.tasks.remove(task)

        # 5. Delete HTTP files, segment state files, and now-empty task folders (with deferred retries
        #    for active downloads whose file handles take a moment to release on Windows)
        if delete_files and http_cleanup_targets:
            self._delete_http_task_files_with_retry(http_cleanup_targets)

        if hasattr(self, "torrent_inspector"):
            self._sync_torrent_inspector_selection()
        self.trigger_history_save()

    def _active_task_save_dirs(self):
        return {
            os.path.normcase(os.path.realpath(getattr(t, "save_dir", "") or ""))
            for t in list(getattr(self, "tasks", []) or [])
            if getattr(t, "save_dir", "") and os.path.isdir(getattr(t, "save_dir", ""))
        }

    def _cleanup_http_targets_once(self, targets):
        """Try to remove HTTP files, segment state files, and empty task folders once.

        Returns True when any target file or candidate empty folder still needs a retry.
        """
        needs_retry = False
        folder_candidates = []
        seen_folders = set()
        for fpath, sdir, bdir in targets:
            for path in (fpath, segment_state_path(fpath) if fpath else ""):
                if path and os.path.exists(path):
                    try:
                        os.remove(path)
                    except OSError:
                        needs_retry = True
            if sdir:
                key = (sdir, bdir)
                if key not in seen_folders:
                    seen_folders.add(key)
                    folder_candidates.append(key)

        remaining_dirs = self._active_task_save_dirs()
        for sdir, bdir in folder_candidates:
            if not (sdir and os.path.isdir(sdir)):
                continue
            if os.path.normcase(os.path.realpath(sdir)) in remaining_dirs:
                continue
            cleanup_empty_task_folder(sdir, bdir)
            if os.path.isdir(sdir) and bdir and os.path.isdir(bdir):
                try:
                    r_base = os.path.realpath(bdir)
                    r_save = os.path.realpath(sdir)
                    if r_save != r_base and os.path.commonpath([r_base, r_save]) == r_base:
                        needs_retry = True
                except ValueError:
                    pass
        return needs_retry

    def _delete_http_task_files_with_retry(self, targets, retry_delays=(0.25, 0.75, 1.5, 3.0, 6.0)):
        """Remove deleted HTTP task files and empty folders immediately, retrying if handles are closing."""
        if not targets:
            return
        if not self._cleanup_http_targets_once(targets):
            return

        def _deferred():
            for delay in retry_delays:
                time.sleep(delay)
                if not self._cleanup_http_targets_once(targets):
                    return

        threading.Thread(target=_deferred, daemon=True).start()

    def set_seed_ratio_limit_selected(self):
        targets = [
            t for t in self.get_selected_tasks()
            if getattr(t, "backend_type", "http") == "torrent"
        ]
        if not targets:
            return

        dlg = ThemedModalDialog(
            title="Set Seeding Ratio Limit",
            theme_spec=get_active_theme(),
            icon_path=self._resolve_dialog_icon_path(),
            parent=self,
        )
        dlg.setMinimumWidth(400)
        lay = dlg.body_layout
        lay.setContentsMargins(18, 14, 18, 16)
        lay.setSpacing(10)

        label_text = (
            f"Configure stop-seeding ratio for <b>{len(targets)} selected torrents</b>:"
            if len(targets) > 1
            else f"Configure stop-seeding ratio for <b>{targets[0].filename}</b>:"
        )
        hdr = QLabel(label_text)
        hdr.setWordWrap(True)
        lay.addWidget(hdr)

        cur_val = getattr(targets[0], "seed_ratio_limit", None)
        rb_global = QRadioButton("Use global default (File -> Settings -> BitTorrent)")
        rb_unlimited = QRadioButton("Unlimited (never stop seeding automatically)")
        rb_custom = QRadioButton("Stop seeding at custom ratio:")
        lay.addWidget(rb_global)
        lay.addWidget(rb_unlimited)

        custom_row = QHBoxLayout()
        custom_row.addWidget(rb_custom)
        spin = QDoubleSpinBox()
        spin.setRange(0.0, 100000.0)
        spin.setDecimals(2)
        spin.setSingleStep(0.25)
        spin.setSpecialValueText("0.00 (Stop immediately)")
        spin.setValue(DEFAULT_SEED_RATIO_LIMIT if (cur_val is None or cur_val < 0.0) else float(cur_val))
        custom_row.addWidget(spin)
        custom_row.addStretch()
        lay.addLayout(custom_row)

        rb_custom.toggled.connect(spin.setEnabled)
        if cur_val is None:
            rb_global.setChecked(True)
            spin.setEnabled(False)
        elif float(cur_val) < 0.0:
            rb_unlimited.setChecked(True)
            spin.setEnabled(False)
        else:
            rb_custom.setChecked(True)
            spin.setEnabled(True)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(dlg.reject)
        btn_row.addWidget(cancel_btn)
        ok_btn = QPushButton("Apply")
        ok_btn.setObjectName("primaryBtn")
        ok_btn.clicked.connect(dlg.accept)
        btn_row.addWidget(ok_btn)
        lay.addLayout(btn_row)

        try:
            if dlg.exec() == QDialog.DialogCode.Accepted:
                if rb_global.isChecked():
                    new_limit = None
                elif rb_unlimited.isChecked():
                    new_limit = -1.0
                else:
                    new_limit = round(float(spin.value()), 2)
                resumed_any = False
                eng = getattr(getattr(self, "backend_registry", None), "torrent_engine", None)
                for t in targets:
                    t.seed_ratio_limit = new_limit
                    if t.status in ("Completed", "Completed ✓", "Extracted", "Extract Cancelled", "Verified"):
                        eff = (
                            eng.get_effective_seed_ratio_limit(t)
                            if (eng is not None and hasattr(eng, "get_effective_seed_ratio_limit"))
                            else (new_limit if new_limit is not None else -1.0)
                        )
                        cur_ratio = float(getattr(t, "ratio", 0.0) or 0.0)
                        if eff < 0.0 or cur_ratio < eff:
                            t.pause_flag = False
                            t.cancel_flag = False
                            t.status = "Seeding"
                            if hasattr(self, "backend_registry"):
                                self.backend_registry.start_task(t)
                            resumed_any = True
                save_history(self.tasks)
                if resumed_any:
                    self._reorganize_completed_section(force=True)
                if getattr(self, "torrent_inspector", None) is not None:
                    self.torrent_inspector.refresh_now()
        finally:
            dispose_dialog(dlg)

    def start_seeding_selected(self):
        """Resume seeding selected completed/paused torrent task(s)."""
        if not self._ensure_bittorrent_ready_for_ingest():
            return
        changed = False
        eng = getattr(getattr(self, "backend_registry", None), "torrent_engine", None)
        for task in self.get_selected_tasks():
            if getattr(task, "backend_type", "http") != "torrent":
                continue
            if task.status == "Seeding":
                continue
            if float(getattr(task, "progress", 0.0) or 0.0) < 100.0 and task.status not in (
                "Completed", "Completed ✓", "Extracted", "Extract Cancelled", "Verified"
            ):
                continue
            # If the task is a magnet link with no cached local metadata, let the user attach its
            # .torrent file so libtorrent can seed immediately instead of hanging on Fetching Metadata.
            has_local = (
                eng.has_local_metadata(task)
                if (eng is not None and hasattr(eng, "has_local_metadata"))
                else (not (task.link or "").strip().lower().startswith("magnet:?") and os.path.isfile(task.link or ""))
            )
            if not has_local:
                picked, _ = QFileDialog.getOpenFileName(
                    self,
                    f"Select .torrent File to Seed {task.filename}",
                    getattr(task, "save_dir", "") or self.settings.get("default_save_dir", os.path.expanduser("~")),
                    "BitTorrent Files (*.torrent);;All Files (*)",
                )
                if not picked or not os.path.isfile(picked):
                    continue
                task.link = os.path.normpath(picked)
            # If the torrent already reached its ratio limit, switch it to Unlimited so it
            # doesn't stop right back out on the very next poll tick.
            eff = (
                eng.get_effective_seed_ratio_limit(task)
                if (eng is not None and hasattr(eng, "get_effective_seed_ratio_limit"))
                else -1.0
            )
            cur_ratio = float(getattr(task, "ratio", 0.0) or 0.0)
            if eff >= 0.0 and cur_ratio >= eff:
                task.seed_ratio_limit = -1.0
            task.pause_flag = False
            task.cancel_flag = False
            task.seed_mode = True
            task.status = "Seeding"
            if hasattr(self, "backend_registry"):
                self.backend_registry.start_task(task)
            changed = True
        if changed:
            self._reorganize_completed_section(force=True)
            self.trigger_history_save()
            if getattr(self, "torrent_inspector", None) is not None:
                self.torrent_inspector.refresh_now()

    def stop_seeding_selected(self):
        """Stop seeding selected torrent task(s) while keeping downloaded files on disk."""
        changed = False
        for task in self.get_selected_tasks():
            if getattr(task, "backend_type", "http") == "torrent" and task.status == "Seeding":
                if hasattr(self, "backend_registry") and self.backend_registry.stop_seeding(task):
                    changed = True
        if changed:
            self._reorganize_completed_section(force=True)
            self.trigger_history_save()

    def copy_info_hash_selected(self):
        """Copy unique non-empty BitTorrent info hash(es) for selected torrent(s) to clipboard."""
        hashes = list(dict.fromkeys(
            (getattr(t, "info_hash", "") or "").strip()
            for t in self.get_selected_tasks()
            if getattr(t, "backend_type", "http") == "torrent"
            and (getattr(t, "info_hash", "") or "").strip()
        ))
        if hashes:
            cb = QApplication.clipboard()
            if cb is not None:
                cb.setText("\n".join(hashes))

    def remove_and_delete_selected_torrents(self):
        """Remove selected torrent(s) and permanently delete their local files after mandatory confirmation."""
        selected = self.get_selected_tasks()
        torrent_tasks = [t for t in selected if getattr(t, "backend_type", "http") == "torrent"]
        if not torrent_tasks:
            return
        http_tasks = [t for t in selected if getattr(t, "backend_type", "http") != "torrent"]

        dlg = ThemedModalDialog(
            title="Delete Torrent Files?",
            theme_spec=get_active_theme(),
            icon_path=self._resolve_dialog_icon_path(),
            parent=self,
        )
        dlg.setMinimumWidth(440)
        body_layout = dlg.body_layout
        if len(torrent_tasks) == 1:
            t0 = torrent_tasks[0]
            msg = (
                f"Permanently delete downloaded files from disk and remove this torrent from the queue?\n\n"
                f"Torrent: {t0.filename}\n"
                f"Folder: {t0.save_dir}"
            )
        else:
            shown = [f"• {t.filename}" for t in torrent_tasks[:10]]
            if len(torrent_tasks) > 10:
                shown.append(f"… and {len(torrent_tasks) - 10} more")
            msg = (
                f"Permanently delete downloaded files from disk and remove {len(torrent_tasks)} torrent(s)?\n\n"
                + "\n".join(shown)
            )
        if http_tasks:
            msg += (
                f"\n\nNote: {len(http_tasks)} non-torrent task(s) in your selection will only be "
                "removed from the queue; their files will not be deleted."
            )

        info_lbl = QLabel(msg)
        info_lbl.setWordWrap(True)
        body_layout.addWidget(info_lbl)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.setDefault(True)
        cancel_btn.setAutoDefault(True)
        cancel_btn.clicked.connect(dlg.reject)
        delete_btn = QPushButton("Delete Files")
        delete_btn.setObjectName("dangerBtn")
        delete_btn.clicked.connect(dlg.accept)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(delete_btn)
        body_layout.addLayout(btn_row)
        cancel_btn.setFocus()

        try:
            accepted = dlg.exec() == QDialog.DialogCode.Accepted
        finally:
            dispose_dialog(dlg)
        if not accepted:
            return

        for task in selected:
            task.cancel_flag = True
            if getattr(task, "backend_type", "http") == "torrent":
                if hasattr(self, "backend_registry"):
                    self.backend_registry.remove_task(task, delete_files=True)
            else:
                if hasattr(self, "backend_registry"):
                    self.backend_registry.cancel_task(task)
            task.status = "Cancelled"

            if task.tree_item:
                parent = task.tree_item.parent()
                if parent:
                    parent.removeChild(task.tree_item)
                    if parent.childCount() == 0:
                        idx = self.tree.indexOfTopLevelItem(parent)
                        if idx >= 0:
                            self.tree.takeTopLevelItem(idx)
            if task in self.tasks:
                self.tasks.remove(task)

        self.trigger_history_save()

    def clear_finished(self):
        to_remove = [t for t in self.tasks if t.status in ("Completed", "Completed ✓", "Extracted", "Cancelled", "Extract Cancelled", "Verified")]
        
        if not to_remove:
            return
            
        for t in to_remove:
            if t.tree_item:
                parent = t.tree_item.parent()
                if parent:
                    parent.removeChild(t.tree_item)
                    # If parent batch is now empty, remove it too
                    if parent.childCount() == 0:
                        idx = self.tree.indexOfTopLevelItem(parent)
                        if idx >= 0:
                            self.tree.takeTopLevelItem(idx)
            self.tasks.remove(t)
            
        self.trigger_history_save()

    def format_eta(self, seconds):
        if seconds <= 0 or seconds == float('inf'):
            return "-"
        m, s = divmod(int(seconds), 60)
        h, m = divmod(m, 60)
        if h > 0:
            return f"{h}h {m}m"
        elif m > 0:
            return f"{m}m {s}s"
        else:
            return f"{s}s"

    def _tick_progress_animation(self):
        if getattr(self, "_closing", False):
            self._progress_anim_timer.stop()
            return
        if hasattr(self, "tree") and self.tree is not None and self.tree.isVisible():
            self.tree.viewport().update()

    def update_ui(self):
        if hasattr(self, "backend_registry"):
            self.backend_registry.poll_all(self.tasks)
        # Periodic gentle working-set trim (~every 45s) while downloading so transient
        # disk/network/Python buffers never accumulate in Windows Task Manager RAM.
        _now_mono = time.monotonic()
        _last_trim = getattr(self, "_last_mem_trim_ts", 0.0)
        if _now_mono - _last_trim >= 45.0:
            self._last_mem_trim_ts = _now_mono
            _trim_process_memory(clear_pixmap_cache=False)
        global_speed = 0.0
        
        # Update individual tasks
        for task in self.tasks:
            if not task.tree_item:
                continue
            extracting = task.status in ("Extracting...", "Verifying...")
            if extracting:
                prog_str = f"{task.extract_progress:.1f}%" if task.extract_progress is not None else "-"
            else:
                prog_str = f"{clamp_progress(task.progress):.1f}%" if task.status not in ("Extracted", "Extract Error") else "-"
            status_str = format_torrent_status(task)
            speed_str = format_torrent_speed(task)
            size_mb = task.total_bytes / (1024*1024)
            dl_mb = task.downloaded_bytes / (1024*1024)
            size_str = f"{dl_mb:.1f} / {size_mb:.1f} MB" if task.total_bytes > 0 else "-"
            
            eta_str = "-"
            if task.status == "Downloading" and task.speed > 0 and task.total_bytes > 0:
                remaining_bytes = task.total_bytes - task.downloaded_bytes
                eta_seconds = remaining_bytes / (task.speed * 1024 * 1024)
                eta_str = self.format_eta(eta_seconds)
            elif task.status in ("Completed", "Completed ✓", "Extracted", "Extracting...", "Verifying...", "Verified", "Seeding"):
                eta_str = "-"
            
            item = task.tree_item
            if item.text(0) != task.filename:
                item.setText(0, task.filename)
            if item.text(2) != status_str:
                item.setText(2, status_str)
            torrent_tip = format_torrent_tooltip(task)
            if torrent_tip is not None:
                if item.toolTip(2) != torrent_tip:
                    item.setToolTip(2, torrent_tip)
                if item.toolTip(4) != torrent_tip:
                    item.setToolTip(4, torrent_tip)
            else:
                # Apply word wrap to the tooltip text to avoid very long horizontal lines
                if ("Error" in task.status or task.status == "Corrupt") and task.error_message:
                    tip = "\n".join(textwrap.wrap(task.error_message, width=60))
                elif task.status in ("Completed ✓", "Verified"):
                    tip = "Archive integrity verified — file size, headers, and CRC passed with no errors."
                elif task.status == "Waiting for you to solve CAPTCHA":
                    tip = "Complete the \"Verify you are human\" check in the browser window that opened."
                else:
                    tip = ""
                if item.toolTip(2) != tip:
                    item.setToolTip(2, tip)
            if item.text(3) != prog_str:
                item.setText(3, prog_str)
            if item.text(4) != speed_str:
                item.setText(4, speed_str)
            if item.text(5) != eta_str:
                item.setText(5, eta_str)
            if item.text(6) != size_str:
                item.setText(6, size_str)
            if task.status in ("Completed", "Completed ✓", "Extracted", "Verified", "Seeding") and not getattr(task, "completed_on", 0.0):
                task.completed_on = time.time()
            is_tor = getattr(task, "backend_type", "http") == "torrent"
            if not self.tree.isColumnHidden(7):
                if is_tor:
                    sd = int(getattr(task, "seeds", 0) or 0)
                    tsd = int(getattr(task, "total_seeds", 0) or 0)
                    v = f"{sd} ({tsd})" if tsd > 0 else str(sd)
                else:
                    v = "-"
                if item.text(7) != v:
                    item.setText(7, v)
            if not self.tree.isColumnHidden(8):
                if is_tor:
                    pr = int(getattr(task, "peers", 0) or 0)
                    tpr = int(getattr(task, "total_peers", 0) or 0)
                    v = f"{pr} ({tpr})" if tpr > 0 else str(pr)
                else:
                    v = "-"
                if item.text(8) != v:
                    item.setText(8, v)
            if not self.tree.isColumnHidden(9):
                up = float(getattr(task, "upload_speed", 0.0) or 0.0)
                v = f"{up:.2f} MB/s" if (is_tor and up > 0) else ("0.00 MB/s" if is_tor else "-")
                if item.text(9) != v:
                    item.setText(9, v)
            if not self.tree.isColumnHidden(10):
                v = f"{float(getattr(task, 'ratio', 0.0) or 0.0):.2f}" if is_tor else "-"
                if item.text(10) != v:
                    item.setText(10, v)
            if not self.tree.isColumnHidden(11):
                ub = int(getattr(task, "uploaded_bytes", 0) or 0)
                v = self.format_bytes(ub) if (is_tor and ub > 0) else ("0 B" if is_tor else "-")
                if item.text(11) != v:
                    item.setText(11, v)
            if not self.tree.isColumnHidden(12):
                av = float(getattr(task, "availability", 0.0) or 0.0)
                v = f"{av:.3f}" if (is_tor and av > 0) else "-"
                if item.text(12) != v:
                    item.setText(12, v)
            if not self.tree.isColumnHidden(13):
                tr = str(getattr(task, "current_tracker", "") or "")
                if is_tor and tr:
                    try:
                        v = urllib.parse.urlparse(tr).netloc or tr
                    except Exception:
                        v = tr
                else:
                    v = "-"
                if item.text(13) != v:
                    item.setText(13, v)
            if not self.tree.isColumnHidden(14):
                v = str(getattr(task, "save_dir", "") or "-")
                if item.text(14) != v:
                    item.setText(14, v)
            if not self.tree.isColumnHidden(15):
                ts = float(getattr(task, "added_on", 0.0) or 0.0)
                v = time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts > 0 else "-"
                if item.text(15) != v:
                    item.setText(15, v)
            if not self.tree.isColumnHidden(16):
                ts = float(getattr(task, "completed_on", 0.0) or 0.0)
                v = time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts > 0 else "-"
                if item.text(16) != v:
                    item.setText(16, v)
            if not self.tree.isColumnHidden(17):
                ih = str(getattr(task, "info_hash", "") or "")
                v = ih if (is_tor and ih) else "-"
                if item.text(17) != v:
                    item.setText(17, v)
            
            if task.status == "Downloading":
                global_speed += task.speed
                
            # Store the progress and status in the item's data for the custom delegate to paint
            # (while extracting, the bar shows extraction progress instead).
            bar_value = clamp_progress((task.extract_progress or 0.0) if extracting else task.progress)
            if item.data(0, Qt.ItemDataRole.UserRole) != bar_value:
                item.setData(0, Qt.ItemDataRole.UserRole, bar_value)
            if item.data(1, Qt.ItemDataRole.UserRole) != task.status:
                item.setData(1, Qt.ItemDataRole.UserRole, task.status)
                
        # Update telemetry stat counters
        active_count = sum(1 for t in self.tasks if t.status in TORRENT_ACTIVE_STATUSES)
        seeding_count = sum(1 for t in self.tasks if t.status == "Seeding")
        queued_count = sum(1 for t in self.tasks if t.status in ("Queued", "Pending"))
        done_count = sum(1 for t in self.tasks if t.status in ("Completed", "Completed ✓", "Extracted", "Extract Cancelled", "Verified", "Seeding"))
        s_act, s_q, s_done = str(active_count), str(queued_count), str(done_count)
        if self.stat_active_val.text() != s_act:
            self.stat_active_val.setText(s_act)
        if self.stat_queued_val.text() != s_q:
            self.stat_queued_val.setText(s_q)
        if self.stat_done_val.text() != s_done:
            self.stat_done_val.setText(s_done)

        speed_txt = f"{global_speed:.2f} MB/s"
        if self.global_speed_label.text() != speed_txt:
            self.global_speed_label.setText(speed_txt)
        if getattr(self, '_tray_icon', None) is not None and self._tray_icon.isVisible():
            if active_count > 0:
                seed_suffix = f" · {seeding_count} seeding" if seeding_count > 0 else ""
                self._tray_icon.setToolTip(f"BrassFork — {active_count} active · {global_speed:.2f} MB/s{seed_suffix}")
            elif seeding_count > 0:
                self._tray_icon.setToolTip(f"BrassFork — {seeding_count} seeding")
            elif queued_count > 0:
                self._tray_icon.setToolTip(f"BrassFork — {queued_count} queued")
            else:
                self._tray_icon.setToolTip("BrassFork — Running in background")
        if hasattr(self, 'speed_graph'):
            has_active_dl = any(t.status == "Downloading" for t in self.tasks) or global_speed > 0
            self.speed_graph.set_downloads_active(has_active_dl)
            if has_active_dl or any(v > 0.0 for v in self.speed_graph.history):
                self.speed_graph.add_sample(global_speed if has_active_dl else 0.0)
            
        # Update top-level batch folders
        for i in range(self.tree.topLevelItemCount()):
            batch_item = self.tree.topLevelItem(i)
            if self._is_separator_item(batch_item):
                continue
            total_dl = 0
            total_size = 0
            total_speed = 0.0
            
            all_completed = True
            any_error = False
            any_downloading = False
            any_seeding = False
            extracting_progress = []

            child_count = batch_item.childCount()
            if child_count == 0:
                continue
                
            for j in range(child_count):
                child = batch_item.child(j)
                task = next((t for t in self.tasks if t.tree_item == child), None)
                if task:
                    # Add task.total_bytes if it's available
                    if hasattr(task, 'total_bytes') and task.total_bytes > 0:
                        total_dl += min(max(0, getattr(task, 'downloaded_bytes', 0)), task.total_bytes)
                        total_size += task.total_bytes
                    elif task.status == "Downloading" and hasattr(task, 'total_bytes'):
                        t_sz = max(0, getattr(task, 'total_bytes', 0))
                        total_dl += min(max(0, getattr(task, 'downloaded_bytes', 0)), t_sz) if t_sz > 0 else 0
                        total_size += t_sz
                    else:
                        # Estimate total size for UI based on largest known file
                        ext = os.path.splitext(task.filename)[1].lower()
                        if ext in ('.rar', '.zip'):
                            largest_known = max([getattr(x, 'total_bytes', 0) for x in self.tasks if x.folder_name == batch_item.text(0)] + [0])
                            total_size += largest_known
                            
                    total_speed += getattr(task, 'speed', 0.0)
                    
                    if task.status not in BATCH_COMPLETED_STATUSES:
                        all_completed = False
                    if task.status == "Seeding":
                        any_seeding = True
                    if task.status in ("Extracting...", "Verifying..."):
                        extracting_progress.append(task.extract_progress)
                    if "Error" in task.status or task.status == "Corrupt":
                        any_error = True
                    if task.status in BATCH_ACTIVE_STATUSES:
                        any_downloading = True
                        
            # Determine batch status
            batch_status = "Queued"
            if all_completed:
                if any(t.status == "Verifying..." for t in self.tasks if t.folder_name == batch_item.text(0)):
                    batch_status = "Verifying..."
                elif extracting_progress:
                    batch_status = "Extracting..."
                elif any_seeding:
                    batch_status = "Seeding"
                elif all(t.status in ("Completed ✓", "Verified") for t in self.tasks if t.folder_name == batch_item.text(0)):
                    batch_status = "Completed ✓"
                else:
                    batch_status = "Completed"
            elif any_error:
                batch_status = "Contains Errors"
            elif any_downloading:
                batch_status = "Active"
                
            prog = clamp_progress((total_dl / total_size * 100) if total_size > 0 else 0.0)
            prog_str = f"{prog:.1f}%"
            if batch_status in ("Extracting...", "Verifying..."):
                # The whole folder extracts together, so its tasks share one value.
                known = [p for p in extracting_progress if p is not None]
                prog = clamp_progress(sum(known) / len(known) if known else 0.0)
                prog_str = f"{prog:.1f}%" if known else "-"
            speed_str = f"{total_speed:.2f} MB/s" if total_speed > 0 else "-"
            size_mb = total_size / (1024*1024)
            dl_mb = total_dl / (1024*1024)
            size_str = f"{dl_mb:.1f} / {size_mb:.1f} MB" if total_size > 0 else "-"
            
            eta_str = "-"
            if any_downloading and total_speed > 0 and total_size > 0:
                largest_known_size = 0
                for k in range(batch_item.childCount()):
                    t = next((x for x in self.tasks if x.tree_item == batch_item.child(k)), None)
                    if t and hasattr(t, 'total_bytes') and t.total_bytes > largest_known_size:
                        largest_known_size = t.total_bytes
                
                # Calculate ETA for the entire batch using all tasks
                remaining_bytes_batch = 0
                for k in range(batch_item.childCount()):
                    t = next((x for x in self.tasks if x.tree_item == batch_item.child(k)), None)
                    if t:
                        if hasattr(t, 'total_bytes') and t.total_bytes > 0:
                            remaining_bytes_batch += (t.total_bytes - getattr(t, 'downloaded_bytes', 0))
                        else:
                            ext = os.path.splitext(t.filename)[1].lower()
                            if ext in ('.rar', '.zip'):
                                remaining_bytes_batch += largest_known_size
                        
                if remaining_bytes_batch > 0:
                    eta_seconds = remaining_bytes_batch / (total_speed * 1024 * 1024)
                    eta_str = self.format_eta(eta_seconds)
            
            batch_item.setText(2, batch_status)
            if batch_status == "Completed ✓":
                batch_item.setToolTip(2, "All files in this folder passed integrity verification (size, headers, and CRC).")
            elif batch_status != "Contains Errors":
                batch_item.setToolTip(2, "")
            batch_item.setToolTip(2, "")
            batch_item.setText(3, prog_str)
            batch_item.setText(4, speed_str)
            batch_item.setText(5, eta_str)
            batch_item.setText(6, size_str)
            if batch_item.childCount() == 1:
                only_child = batch_item.child(0)
                for c_idx in range(7, len(QUEUE_COLUMNS)):
                    if not self.tree.isColumnHidden(c_idx):
                        cv = only_child.text(c_idx)
                        if batch_item.text(c_idx) != cv:
                            batch_item.setText(c_idx, cv)
            elif batch_item.childCount() > 1:
                for c_idx in range(7, len(QUEUE_COLUMNS)):
                    if not self.tree.isColumnHidden(c_idx):
                        if c_idx == 14:
                            cv = batch_item.child(0).text(14)
                        else:
                            cv = "-"
                        if batch_item.text(c_idx) != cv:
                            batch_item.setText(c_idx, cv)
            
            # Store the progress and status in the item's data for the custom delegate to paint
            batch_item.setData(0, Qt.ItemDataRole.UserRole, prog)
            batch_item.setData(1, Qt.ItemDataRole.UserRole, batch_status)

        if hasattr(self, "_progress_anim_timer"):
            needs_anim = any(
                is_indeterminate_progress_status(t.status, t.extract_progress if t.status in ("Extracting...", "Verifying...") else t.progress)
                for t in self.tasks
            )
            if needs_anim and not self._progress_anim_timer.isActive():
                self._progress_anim_timer.start()
            elif not needs_anim and self._progress_anim_timer.isActive():
                self._progress_anim_timer.stop()

        self._reorganize_completed_section(force=False)
        self._check_update_task_done()

    def download_manager(self):
        while not getattr(self, "_closing", False):
            # Poll pull-based backends (e.g. BitTorrent) for state transitions
            if hasattr(self, "backend_registry"):
                self.backend_registry.poll_all(self.tasks)

            # CAPTCHA resolution and torrent metadata belong to the same worker
            # slot as the actual transfer so we respect max_workers uniformly.
            active = sum(
                1 for t in self.tasks
                if t.status in ACTIVE_TRANSFER_STATUSES
            )
            if active < self.max_workers:
                for task in self.tasks:
                    if task.status == "Pending" and not getattr(task, "pause_flag", False):
                        if self.backend_registry.start_task(task):
                            active += 1
                            if active >= self.max_workers:
                                break
            
            # Check for optional auto-verification after download
            if self.settings.get("auto_verify_archives", False):
                self.check_auto_verification()

            # Check for extraction
            if self.extract_checkbox.isChecked():
                self.check_extraction()
                
            time.sleep(1)
            
    def manual_verify_selected(self):
        selected_tasks = self.get_selected_tasks()
        if not selected_tasks:
            QMessageBox.information(self, "No Selection", "Select one or more completed files or folders to verify.")
            return

        verifiable_statuses = {"Completed", "Completed ✓", "Extracted", "Extract Cancelled", "Verified", "Corrupt", "Seeding"}
        targets = [t for t in selected_tasks if t.status in verifiable_statuses]
        if not targets:
            QMessageBox.information(
                self,
                "Nothing to Verify",
                "Only completed downloads can be verified. Wait for active downloads to finish first.",
            )
            return

        folders = sorted({t.folder_name for t in targets})
        label = folders[0] if len(folders) == 1 else f"{len(folders)} folders"
        threading.Thread(target=self.verify_tasks, args=(label, targets, True), daemon=True).start()

    def check_auto_verification(self):
        folders = {}
        for task in self.tasks:
            folders.setdefault(task.folder_name, []).append(task)

        for folder_name, tasks_in_folder in folders.items():
            if folder_name in self.verified_folders:
                continue
            if any(getattr(t, "is_update", False) for t in tasks_in_folder):
                continue
            if not tasks_in_folder:
                continue
            if any(t.status == "Verifying..." for t in tasks_in_folder):
                continue
            if all(t.status in ("Completed", "Extracted", "Seeding") for t in tasks_in_folder):
                if all(getattr(t, "torrent_verified", False) for t in tasks_in_folder if getattr(t, "backend_type", "http") == "torrent") and all(
                    getattr(t, "backend_type", "http") == "torrent" for t in tasks_in_folder
                ):
                    self.verified_folders.add(folder_name)
                    continue
                self.verified_folders.add(folder_name)
                threading.Thread(
                    target=self.verify_tasks,
                    args=(folder_name, list(tasks_in_folder), False),
                    daemon=True,
                ).start()

    def verify_tasks(self, label, tasks_to_verify, is_manual=True):
        import integrity
        prev_status = {t: t.status for t in tasks_to_verify}
        for t in tasks_to_verify:
            t.status = "Verifying..."
            t.extract_progress = 0.0
            t.cancel_flag = False

        def should_stop():
            return self._closing or any(t.cancel_flag for t in tasks_to_verify)

        def on_progress(pct):
            for t in tasks_to_verify:
                if t.status == "Verifying...":
                    t.extract_progress = float(pct)

        try:
            torrent_tasks = [t for t in tasks_to_verify if getattr(t, "backend_type", "http") == "torrent"]
            http_tasks = [t for t in tasks_to_verify if getattr(t, "backend_type", "http") != "torrent"]

            combined_passed = []
            combined_corrupt = []

            # 1. BitTorrent tasks: trust SHA-1/SHA-256 piece verification + confirm local payload on disk
            if torrent_tasks:
                t_report = integrity.verify_torrent_batch(
                    torrent_tasks,
                    on_progress=on_progress if not http_tasks else None,
                    should_stop=should_stop,
                )
                combined_passed.extend(t_report["passed"])
                combined_corrupt.extend(t_report["corrupt"])

                res_by_fp = {}
                for item in t_report["passed"] + t_report["corrupt"] + t_report.get("incomplete", []):
                    fp_key = os.path.normcase(os.path.abspath(item["filepath"])) if item.get("filepath") else ""
                    if fp_key:
                        res_by_fp[fp_key] = item

                for t in torrent_tasks:
                    t.extract_progress = None
                    fp = getattr(t, "filepath", "") or os.path.join(t.save_dir, t.filename)
                    norm_fp = os.path.normcase(os.path.abspath(fp)) if fp else ""
                    res = res_by_fp.get(norm_fp)
                    still_seeding = (
                        hasattr(self, "backend_registry") and self.backend_registry.is_task_seeding(t)
                    ) or prev_status.get(t) == "Seeding"
                    if res and res["status"] == "ok":
                        t.torrent_verified = True
                        t.post_process_note = ""
                        t.error_message = ""
                        t.status = resolve_post_process_status(t, is_seeding=still_seeding)
                    elif res and res["status"] == "incomplete":
                        t.status = prev_status.get(t, "Paused")
                    else:
                        reason = res["reason"] if res else "Payload not found on disk"
                        t.torrent_verified = False
                        t.post_process_note = "Corrupt"
                        t.error_message = f"Integrity check failed: {reason}"
                        if hasattr(self, "backend_registry") and still_seeding:
                            self.backend_registry.pause_task(t)
                        t.status = "Corrupt"

            # 2. HTTP tasks: preserve existing 2-stage structural + 7z/unrar CRC check 100% unchanged
            if http_tasks:
                extractor_type, base_cmd, seven_zip = self._find_extractor()
                tool_cmd = seven_zip or base_cmd
                tool_type = "7z" if seven_zip else extractor_type

                entries = [
                    {
                        "filepath": getattr(t, "filepath", "") or os.path.join(t.save_dir, t.filename),
                        "expected_size": getattr(t, "total_bytes", 0) or 0,
                    }
                    for t in http_tasks
                ]

                h_report = integrity.verify_file_batch(
                    entries,
                    tool_cmd=tool_cmd,
                    tool_type=tool_type,
                    on_progress=on_progress,
                    should_stop=should_stop,
                )
                combined_passed.extend(h_report["passed"])
                combined_corrupt.extend(h_report["corrupt"])

                corrupt_by_path = {
                    os.path.normcase(os.path.abspath(c["filepath"])): c["reason"]
                    for c in h_report["corrupt"]
                    if c.get("filepath")
                }
                corrupt_by_name = {
                    c["filename"].lower(): c["reason"]
                    for c in h_report["corrupt"]
                    if c.get("filename")
                }

                for t in http_tasks:
                    t.extract_progress = None
                    fp = getattr(t, "filepath", "") or os.path.join(t.save_dir, t.filename)
                    norm_fp = os.path.normcase(os.path.abspath(fp)) if fp else ""
                    reason = corrupt_by_path.get(norm_fp) or corrupt_by_name.get(t.filename.lower())
                    if reason:
                        t.status = "Corrupt"
                        t.error_message = f"Integrity check failed: {reason}"
                    else:
                        t.status = "Completed ✓"
                        t.error_message = ""

            report = {"passed": combined_passed, "corrupt": combined_corrupt}
            self.trigger_history_save()
            self._verify_finished.emit(label, list(tasks_to_verify), report, bool(is_manual))
        except integrity.VerificationCancelled:
            for t in tasks_to_verify:
                t.extract_progress = None
                t.cancel_flag = False
                t.status = prev_status.get(t, "Completed")
        except Exception as exc:
            logging.error("Integrity verification failed for %s: %s", label, exc)
            for t in tasks_to_verify:
                t.extract_progress = None
                t.status = prev_status.get(t, "Completed")

    def _on_verify_finished(self, label, tasks_checked, report, is_manual):
        self._last_completed_layout_sig = None
        if hasattr(self, "_reorganize_completed_section"):
            self._reorganize_completed_section(force=True)

        corrupt_items = report.get("corrupt", [])
        passed_items = report.get("passed", [])

        if not corrupt_items:
            if is_manual:
                QMessageBox.information(
                    self,
                    "Integrity Verified",
                    f"All {len(passed_items)} file(s) in '{label}' passed integrity verification with no errors.",
                )
            return

        # Build concise report of corrupt files and offer one-click re-download
        lines = []
        for item in corrupt_items[:20]:
            lines.append(f"• {item['filename']} — {item['reason']}")
        if len(corrupt_items) > 20:
            lines.append(f"...and {len(corrupt_items) - 20} more.")
        detail_text = "\n".join(lines)

        box = QMessageBox(self)
        box.setWindowTitle("Corrupt Files Detected")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(
            f"Integrity check for '{label}' found {len(corrupt_items)} corrupt file(s) "
            f"out of {len(corrupt_items) + len(passed_items)} checked."
        )
        box.setInformativeText(detail_text)
        redownload_btn = box.addButton("Re-download Corrupt Files", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Close", QMessageBox.ButtonRole.RejectRole)
        try:
            box.exec()
            clicked_redownload = (box.clickedButton() == redownload_btn)
        finally:
            dispose_dialog(box)

        if clicked_redownload:
            corrupt_tasks = [t for t in tasks_checked if t.status == "Corrupt"]
            for t in corrupt_tasks:
                if getattr(t, "backend_type", "http") == "torrent" and hasattr(self, "backend_registry"):
                    self.backend_registry.remove_task(t, delete_files=False)
                    t.torrent_verified = False
                    t.torrent_extracted = False
                    t.post_process_note = ""
                else:
                    fp = getattr(t, "filepath", "") or os.path.join(t.save_dir, t.filename)
                    try:
                        if fp and os.path.isfile(fp):
                            os.remove(fp)
                    except OSError:
                        pass
                t.downloaded_bytes = 0
                t.progress = 0.0
                t.speed = 0.0
                t.error_message = ""
                t.cancel_flag = False
                t.pause_flag = False
                t.status = "Pending"
                self.verified_folders.discard(t.folder_name)
                self.extracted_folders.discard(t.folder_name)
            self.trigger_history_save()
            self._last_completed_layout_sig = None
            if hasattr(self, "_reorganize_completed_section"):
                self._reorganize_completed_section(force=True)

    def manual_extract_selected(self):
        selected_tasks = self.get_selected_tasks()
        if not selected_tasks:
            QMessageBox.information(self, "No Selection", "Select one or more tasks to extract.")
            return
            
        # Group tasks by folder name to extract batch-by-batch
        folders = {}
        for task in selected_tasks:
            if task.folder_name not in folders:
                folders[task.folder_name] = []
            folders[task.folder_name].append(task)
            
        to_extract = {}
        for folder_name, tasks_in_folder in folders.items():
            if any(t.status == "Extracting..." for t in tasks_in_folder):
                continue
            to_extract[folder_name] = [t for t in self.tasks if t.folder_name == folder_name]

        # Re-extracting overwrites what's on disk, so confirm it first.
        already = [name for name, folder_tasks in to_extract.items() if self._already_extracted(folder_tasks)]
        if already:
            shown = "\n".join(f"  • {name}" for name in already[:10])
            if len(already) > 10:
                shown += f"\n  … and {len(already) - 10} more"
            reply = QMessageBox.question(
                self, "Already Extracted",
                f"These are already extracted:\n\n{shown}\n\n"
                "Extract them again? Existing files will be overwritten.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if reply != QMessageBox.StandardButton.Yes:
                for name in already:
                    to_extract.pop(name)

        for folder_name, all_folder_tasks in to_extract.items():
            # Remove from extracted set so it can be extracted again if needed
            self.extracted_folders.discard(folder_name)
            self.extracted_folders.add(folder_name)

            # An explicit "Extract Now" always extracts, even over existing files.
            threading.Thread(target=self.extract_folder, args=(all_folder_tasks, True), daemon=True).start()

    def check_extraction(self):
        # Group tasks by folder
        folders = {}
        for task in self.tasks:
            if task.folder_name not in folders:
                folders[task.folder_name] = []
            folders[task.folder_name].append(task)
            
        for folder_name, tasks_in_folder in folders.items():
            if folder_name in self.extracted_folders:
                continue

            # Never auto-extract an app-update download.
            if any(getattr(t, "is_update", False) for t in tasks_in_folder):
                continue

            valid_extraction_statuses = {"Completed", "Completed ✓", "Extracted", "Extracting...", "Verified", "Seeding"}
            if tasks_in_folder and all(t.status in valid_extraction_statuses for t in tasks_in_folder):
                if all(t.status == "Extracted" or getattr(t, "torrent_extracted", False) for t in tasks_in_folder):
                    self.extracted_folders.add(folder_name)
                    continue
                    
                # If ANY task in this folder is currently Extracting..., don't spawn another thread
                if any(t.status == "Extracting..." for t in tasks_in_folder):
                    continue
                    
                self.extracted_folders.add(folder_name)
                threading.Thread(target=self.extract_folder, args=(tasks_in_folder,), daemon=True).start()

    @staticmethod
    def _archive_volumes(save_dir, recursive=False):
        """First volume of each extractable archive in save_dir (recursive for nested torrents)."""
        from extraction import discover_archive_volumes
        return discover_archive_volumes(save_dir, recursive=recursive, max_depth=3)

    @staticmethod
    def _find_extractor():
        """(extractor_type, command, seven_zip) for this platform; extractor_type
        is None if nothing is installed. seven_zip reads archive listings, also
        when WinRAR does the extracting, and is None if no 7-Zip is available."""
        extractor_type = None
        base_cmd = None
        bundled_7z = None
        if sys.platform == 'win32':
            # Windows: prefer installed 7-Zip > WinRAR > bundled 7z.exe
            if hasattr(sys, '_MEIPASS'):
                bundled_7z = os.path.join(sys._MEIPASS, '7z.exe')
            else:
                bundled_7z = os.path.join(os.path.dirname(os.path.abspath(__file__)), '7z.exe')
            installed_7z = r"C:\Program Files\7-Zip\7z.exe"
            installed_winrar = r"C:\Program Files\WinRAR\WinRAR.exe"
            if os.path.exists(installed_7z):
                extractor_type = '7z'
                base_cmd = installed_7z
            elif os.path.exists(installed_winrar):
                extractor_type = 'winrar'
                base_cmd = installed_winrar
            elif os.path.exists(bundled_7z):
                extractor_type = '7z'
                base_cmd = bundled_7z
        else:
            # 7z (p7zip, or Ubuntu's 7zip package); Debian 12's 7zip only has 7zz.
            seven_zip_cmd = next((n for n in ('7z', '7zz', '7za') if shutil.which(n)), None)
            if seven_zip_cmd:
                extractor_type = '7z'
                base_cmd = seven_zip_cmd
            elif shutil.which('unrar'):
                extractor_type = 'unrar'
                base_cmd = 'unrar'

        if extractor_type == '7z':
            seven_zip = base_cmd
        elif bundled_7z and os.path.exists(bundled_7z):
            seven_zip = bundled_7z
        else:
            seven_zip = next((shutil.which(n) for n in ('7z', '7zz', '7za') if shutil.which(n)), None)
        return extractor_type, base_cmd, seven_zip

    def _already_extracted(self, tasks_in_folder):
        """True if the folder is marked Extracted, or every file in its
        archives is already on disk with the right size."""
        from extraction import list_archive, is_extracted
        if all(t.status == "Extracted" or getattr(t, "torrent_extracted", False) for t in tasks_in_folder):
            return True
        save_dir = tasks_in_folder[0].save_dir
        is_torrent_folder = any(getattr(t, "backend_type", "http") == "torrent" for t in tasks_in_folder)
        try:
            vols = self._archive_volumes(save_dir, recursive=is_torrent_folder)
        except OSError:
            return False
        seven_zip = self._find_extractor()[2]
        if not vols or not seven_zip:
            return False
        for vol in vols:
            dest_dir = os.path.dirname(vol) or save_dir
            entries = list_archive(seven_zip, vol)
            if not (entries and is_extracted(entries, dest_dir)):
                return False
        return True

    def extract_folder(self, tasks_in_folder, force=False):
        from extraction import list_archive, is_extracted, run_with_progress, ExtractionCancelled, validate_entry_paths
        save_dir = tasks_in_folder[0].save_dir
        folder_name = tasks_in_folder[0].folder_name
        is_torrent_folder = any(getattr(t, "backend_type", "http") == "torrent" for t in tasks_in_folder)
        prev_status = {t: t.status for t in tasks_in_folder}

        def _is_seeding_now(task):
            if getattr(task, "backend_type", "http") != "torrent":
                return False
            if hasattr(self, "backend_registry") and self.backend_registry.is_task_seeding(task):
                return True
            return prev_status.get(task) == "Seeding"

        # Discover extractable archives BEFORE changing task statuses so non-archive
        # torrents never flash "Extracting..." or fail with false Extract Errors.
        try:
            vols_to_extract = self._archive_volumes(save_dir, recursive=is_torrent_folder)
        except OSError:
            vols_to_extract = []

        if not vols_to_extract:
            if is_torrent_folder:
                # Most torrents are unpacked folders, ISOs, or media — skip silently without error.
                self.extracted_folders.add(folder_name)
                return
            for t in tasks_in_folder:
                t.status = "Extract Error (No File)"
                t.error_message = f"No archive file was found in {save_dir}."
            if folder_name in self.extracted_folders:
                self.extracted_folders.remove(folder_name)
            return

        for t in tasks_in_folder:
            t.status = "Extracting..."
            t.extract_progress = None
            t.cancel_flag = False

        # Cancel (or Delete) on any task of the folder stops its extraction.
        def should_stop():
            return self._closing or any(t.cancel_flag for t in tasks_in_folder)

        try:
            extractor_type, base_cmd, seven_zip = self._find_extractor()
            if not extractor_type:
                for t in tasks_in_folder:
                    t.status = "Extract Error (No extractor found)"
                    t.error_message = "No supported extractor was found. Install 7-Zip or WinRAR, then retry extraction."
                if folder_name in self.extracted_folders:
                    self.extracted_folders.remove(folder_name)
                return

            listings = [list_archive(seven_zip, vol) if seven_zip else None for vol in vols_to_extract]

            # Auto-extract skips archives whose files are already all on disk
            # with matching sizes (e.g. extracted earlier, outside the app or
            # before the history was reset).
            if not force and all(
                entries and is_extracted(entries, os.path.dirname(vol) or save_dir)
                for vol, entries in zip(vols_to_extract, listings)
            ):
                for t in tasks_in_folder:
                    t.error_message = ""
                    t.extract_progress = None
                    if getattr(t, "backend_type", "http") == "torrent":
                        t.torrent_extracted = True
                        t.post_process_note = ""
                        t.status = resolve_post_process_status(t, is_seeding=_is_seeding_now(t))
                    else:
                        t.status = "Extracted"
                self.trigger_history_save()
                return

            # Zip Slip / path traversal guard on archive listings before extracting
            for vol, entries in zip(vols_to_extract, listings):
                if entries:
                    dest_dir = os.path.dirname(vol) or save_dir
                    unsafe = validate_entry_paths(entries, dest_dir)
                    if unsafe:
                        raise ValueError(f"Blocked unsafe archive path in {os.path.basename(vol)}: {unsafe[0]}")

            # Weight each archive by its unpacked size so the bar moves evenly
            # across a folder with several archives.
            weights = [sum(size for _, size in entries) if entries else 0 for entries in listings]
            if not all(weights):
                weights = [1] * len(vols_to_extract)
            total_weight = sum(weights)
            done_weight = 0

            # Extract each base volume into its own directory (preserves seeded files)
            any_seeding = any(_is_seeding_now(t) for t in tasks_in_folder)
            for vol, weight in zip(vols_to_extract, weights):
                if should_stop():
                    raise ExtractionCancelled()
                dest_dir = os.path.dirname(vol) or save_dir
                if extractor_type == '7z':
                    # For seeding torrents, -aos skips overwriting existing seeded files
                    overwrite_flag = '-aos' if (any_seeding and not force) else '-y'
                    cmd = [base_cmd, 'x', vol, f'-o{dest_dir}', overwrite_flag, '-bsp1', '-bso0']
                elif extractor_type == 'winrar':
                    cmd = [base_cmd, 'x', '-y', vol, f'{dest_dir}\\']
                elif extractor_type == 'unrar':
                    cmd = [base_cmd, 'x', vol, f'{dest_dir}/', '-y']

                def report(percent, base=done_weight, weight=weight):
                    value = (base + weight * percent / 100) / total_weight * 100
                    for t in tasks_in_folder:
                        t.extract_progress = value

                returncode, output = run_with_progress(cmd, report, should_stop)
                if returncode != 0:
                    raise subprocess.CalledProcessError(returncode, cmd, output=output)
                done_weight += weight

            for t in tasks_in_folder:
                t.error_message = ""
                t.extract_progress = None
                if getattr(t, "backend_type", "http") == "torrent":
                    t.torrent_extracted = True
                    t.post_process_note = ""
                    t.status = resolve_post_process_status(t, is_seeding=_is_seeding_now(t))
                else:
                    t.status = "Extracted"
            self.trigger_history_save()

        except ExtractionCancelled:
            # Partly extracted files stay on disk; "Extract Now" redoes it. The
            # folder stays in extracted_folders and the status isn't one
            # check_extraction picks up, so auto-extract won't restart it.
            for t in tasks_in_folder:
                if t.status == "Extracting...":  # a deleted task is already "Cancelled"
                    if getattr(t, "backend_type", "http") == "torrent":
                        t.post_process_note = "Extract Cancelled"
                        t.status = resolve_post_process_status(t, is_seeding=_is_seeding_now(t))
                    else:
                        t.status = "Extract Cancelled"
                t.extract_progress = None
                t.cancel_flag = False
            self.trigger_history_save()
        except subprocess.CalledProcessError as e:
            logging.error(f"Extraction error (subprocess): {e}\n{(e.output or '')[-500:]}", exc_info=True)
            for t in tasks_in_folder:
                t.status = "Extract Error (Corrupt?)"
                t.error_message = f"Extractor failed with exit code {e.returncode}. The archive may be corrupt, incomplete, or password-protected."
            if folder_name in self.extracted_folders:
                self.extracted_folders.remove(folder_name)
            self.trigger_history_save()
        except Exception as e:
            logging.error(f"Extraction error: {e}", exc_info=True)
            for t in tasks_in_folder:
                t.status = f"Extract Error"
                t.error_message = f"Extraction failed: {format_error_message(e)}"
            if folder_name in self.extracted_folders:
                self.extracted_folders.remove(folder_name)
            self.trigger_history_save()

    def get_direct_link(self, task, should_stop=None):
        stop_fn = should_stop or (lambda: bool(task.pause_flag or task.cancel_flag))
        if stop_fn():
            task.error_message = ""
            return None
        try:
            task.status = "Solving CAPTCHA..."

            def notify(waiting):
                if stop_fn():
                    return
                # The solver shows its window when a check needs a human click.
                task.status = "Waiting for you to solve CAPTCHA" if waiting else "Solving CAPTCHA..."

            result = self.turnstile_solver.get_direct_link(
                task.link, notify=notify, should_stop=stop_fn
            )
            if stop_fn():
                task.error_message = ""
                return None
            direct_link = result.get("direct_url")
            if direct_link:
                # Stash cookies/UA on the task for the download transport
                task._dl_cookies = result.get("cookies", {})
                task._dl_user_agent = result.get("user_agent", "")
                return direct_link
            task.status = "CAPTCHA Timeout"
            task.error_message = "The file host did not return a direct download link. The link may be expired or unavailable."
        except Exception as e:
            if type(e).__name__ == "SolverAborted" or stop_fn():
                logging.info("Direct link resolution aborted for paused/cancelled task: %s", task.link)
                task.error_message = ""
                return None
            logging.error(f"Error getting direct link for {task.link}: {e}", exc_info=True)
            if "after " in str(e) and " seconds" in str(e):
                task.status = "CAPTCHA Timeout"
            else:
                task.status = "Error"
            task.error_message = f"Could not get the direct download link. {format_error_message(e)}"
            return None
        if stop_fn():
            task.error_message = ""
            return None
        if not task.error_message:
            task.status = "Error"
            task.error_message = "Could not get the direct download link. The link may be expired or blocked."
        return None

    def _download_direct_file(self, task, url=None):
        """Download a plain, direct URL via urllib (stdlib), with resume,
        pause/cancel and progress. Used for app updates, form hosts (url is
        then the resolved link) and any non-resolver host. Kept off the shared
        curl_cffi session, which hangs (curl 28) for a manager-spawned worker
        that skips the get_direct_link/nodriver path."""
        import urllib.request, urllib.error, urllib.parse
        try:
            os.makedirs(task.save_dir, exist_ok=True)
        except Exception as e:
            task.status = "Error"
            task.error_message = (
                f"Failed to create download folder '{task.save_dir}'. "
                f"{format_error_message(e)}")
            self.trigger_history_save()
            return

        url = url or task.link
        headers = {"User-Agent": f"BrassFork/{CURRENT_VERSION}"}
        self._adopt_server_filename(task, url, headers)
        if self._download_segmented(task, url, headers):
            return

        initial_size = os.path.getsize(task.filepath) if os.path.exists(task.filepath) else 0
        req = urllib.request.Request(url, headers=headers)
        if initial_size > 0:
            req.add_header("Range", f"bytes={initial_size}-")

        task.status = "Downloading"
        task.error_message = ""
        try:
            with contextlib.closing(urllib.request.urlopen(req, timeout=30)) as r:
                status = getattr(r, "status", 200) or 200
                content_range = r.headers.get("Content-Range")
                content_length = r.headers.get("Content-Length")
                if status == 206 and content_range:
                    m = re.search(r'/([0-9]+)$', content_range)
                    task.total_bytes = int(m.group(1)) if m else 0
                    mode = "ab"
                else:
                    # Server ignored Range (or none asked) -> full body, restart.
                    task.total_bytes = int(content_length) if content_length else 0
                    initial_size = 0
                    mode = "wb"
                task.downloaded_bytes = initial_size

                now = time.time()
                samples = deque([(now, task.downloaded_bytes)])
                if _stopped():
                    _finalize_stopped()
                    return
                with open(task.filepath, mode) as f:
                    while True:
                        if task.pause_flag:
                            task.status = "Paused"; task.speed = 0; return
                        if task.cancel_flag:
                            task.status = "Cancelled"; task.speed = 0; return
                        chunk = r.read(65536)
                        if not chunk:
                            break
                        f.write(chunk)
                        task.downloaded_bytes += len(chunk)
                        now = time.time()
                        samples.append((now, task.downloaded_bytes))
                        while len(samples) > 1 and now - samples[0][0] > 3:
                            samples.popleft()
                        w0t, w0b = samples[0]
                        dur = now - w0t
                        if dur > 0:
                            task.speed = ((task.downloaded_bytes - w0b) / dur) / (1024 * 1024)
                        if task.total_bytes > 0:
                            task.progress = clamp_progress((task.downloaded_bytes / task.total_bytes) * 100)

            task.progress = 100
            task.speed = 0
            task.status = "Completed"
            task.error_message = ""
            self.trigger_history_save()
        except urllib.error.HTTPError as he:
            if he.code == 416 and initial_size > 0:
                # Range not satisfiable -> the file is already fully downloaded.
                task.total_bytes = initial_size
                task.downloaded_bytes = initial_size
                task.progress = 100
                task.speed = 0
                task.status = "Completed"
                task.error_message = ""
                self.trigger_history_save()
                return
            self._update_download_failed(task, he)
        except Exception as e:
            self._update_download_failed(task, e)

    def _adopt_server_filename(self, task, url, headers):
        """Links like bzzhr.to/<id> carry no file name, so the task would be
        named after the id with no extension. Before anything is written, take
        the name the server sends (Content-Disposition) instead."""
        import urllib.request, urllib.error, urllib.parse
        if os.path.splitext(task.filename)[1] or os.path.exists(task.filepath) \
                or os.path.exists(segment_state_path(task.filepath)):
            return
        try:
            req = urllib.request.Request(url, headers={**headers, "Range": "bytes=0-0"})
            with contextlib.closing(urllib.request.urlopen(req, timeout=30)) as r:
                name = filename_from_content_disposition(r.headers.get("Content-Disposition"))
        except Exception as e:
            logging.warning("Could not read the server file name for %s: %s", task.link, e)
            return
        if name and name != task.filename:
            task.filename = name
            task.filepath = os.path.normpath(os.path.join(task.save_dir, name))
            self.trigger_history_save()

    def _download_segmented(self, task, url, headers):
        """Download over several connections when the server supports ranges.
        Returns True when it handled the task (finished, paused, cancelled or
        failed) and False to fall back to the single-connection path."""
        connections = max(1, int(self.settings.get("max_connections", 4)))
        state = segment_state_path(task.filepath)
        resuming = os.path.exists(state)
        if connections <= 1 and not resuming:
            return False
        try:
            total, ranges = probe_ranges(url, headers)
        except Exception as e:
            if not resuming:
                return False  # let the single-connection path report it
            self._update_download_failed(task, e)
            return True
        if not ranges or total <= 0:
            if resuming:
                # A half-done segmented file can't be continued without ranges;
                # its size isn't the downloaded byte count, so start over.
                for p in (state, task.filepath):
                    if os.path.exists(p):
                        os.remove(p)
            return False
        if total < 2 * MIN_SEGMENT and not resuming:
            return False  # too small to be worth splitting

        task.status = "Downloading"
        task.error_message = ""
        task.total_bytes = total
        samples = deque()

        def on_progress(done):
            now = time.time()
            task.downloaded_bytes = done
            task.progress = clamp_progress(done / total * 100)
            samples.append((now, done))
            while len(samples) > 1 and now - samples[0][0] > 3:
                samples.popleft()
            dur = now - samples[0][0]
            if dur > 0:
                task.speed = ((done - samples[0][1]) / dur) / (1024 * 1024)

        # Same per-download share of the global limit as the curl transport.
        limit_mb_s = self.settings.get("bandwidth_limit", 0)
        max_workers = self.settings.get("max_workers", 3)
        bytes_per_second = (limit_mb_s * 1024 * 1024) / max_workers if limit_mb_s > 0 and max_workers > 0 else 0

        try:
            finished = SegmentedDownload(
                url, task.filepath, total, connections=connections, headers=headers,
                should_stop=lambda: task.pause_flag or task.cancel_flag,
                on_progress=on_progress, bytes_per_second=bytes_per_second,
            ).run()
        except Exception as e:
            task.speed = 0
            self._update_download_failed(task, e)
            return True
        task.speed = 0
        if not finished:
            # Progress is saved beside the file; Start/Resume continues it.
            task.status = "Cancelled" if task.cancel_flag else "Paused"
            return True
        task.downloaded_bytes = total
        task.progress = 100
        task.status = "Completed"
        task.error_message = ""
        self.trigger_history_save()
        return True

    def _update_download_failed(self, task, exc):
        logging.error("Direct download error for %s: %s", task.link, exc, exc_info=True)
        if task.cancel_flag or task.pause_flag:
            return
        if self.settings.get("auto_retry_errors", False) and task.retry_count < 3:
            task.retry_count += 1
            task.status = "Pending"
            task.error_message = ""
        else:
            task.status = "Error"
            what = "Update download" if getattr(task, "is_update", False) else "Download"
            task.error_message = f"{what} failed. {format_error_message(exc)}"
        self.trigger_history_save()

    def _resolve_form_link(self, task):
        """Direct URL for a form host (FileKeeper) link, or None if it failed
        or the task was paused/cancelled during the countdown. Resolved afresh
        on every start/resume, so an expired signed link never sticks."""
        def wait(seconds):
            end = time.time() + seconds
            while time.time() < end and not (task.cancel_flag or task.pause_flag):
                time.sleep(0.25)

        try:
            url = resolve_form_link(task.link, sleep=wait)
        except Exception as e:
            logging.error("Form host resolution error for %s: %s", task.link, e, exc_info=True)
            if task.cancel_flag or task.pause_flag:
                return None
            if self.settings.get("auto_retry_errors", False) and task.retry_count < 3:
                task.retry_count += 1
                task.status = "Pending"
                task.error_message = ""
            else:
                task.status = "Error"
                detail = str(e) if isinstance(e, ResolveError) else format_error_message(e)
                task.error_message = f"Could not get the direct download link. {detail}"
            self.trigger_history_save()
            return None
        if task.cancel_flag or task.pause_flag:
            return None  # cancel_selected/pause_selected already set the status
        return url

    def download_worker(self, task):
        my_token = getattr(task, "_run_token", 0)
        task._http_worker_active = True
        try:
            self._download_worker_body(task, my_token)
        finally:
            if getattr(task, "_run_token", 0) == my_token:
                task._http_worker_active = False
            if getattr(task, "_delete_files_on_cancel", False):
                self._cleanup_http_targets_once([(
                    getattr(task, "filepath", "") or "",
                    getattr(task, "save_dir", "") or "",
                    getattr(task, "base_save_dir", "") or "",
                )])

    def _download_worker_body(self, task, my_token):
        def _stopped():
            return bool(
                task.pause_flag
                or task.cancel_flag
                or getattr(task, "_run_token", 0) != my_token
            )

        def _finalize_stopped():
            if getattr(task, "_run_token", 0) != my_token:
                return
            task.speed = 0.0
            task.error_message = ""
            if task.cancel_flag:
                task.status = "Cancelled"
            elif task.pause_flag:
                task.status = "Paused"

        if _stopped():
            _finalize_stopped()
            return

        # App updates and any non-resolver (general direct) URL download straight
        # over HTTP via urllib; form hosts (FileKeeper) first trade the page for
        # a direct link over plain HTTP. Only FuckingFast/DataNodes-style links
        # go through the Turnstile/CAPTCHA solver + curl transport.
        if getattr(task, "is_update", False) or not needs_resolution(task.link):
            url = None
            if not getattr(task, "is_update", False) and needs_form_resolution(task.link):
                url = self._resolve_form_link(task)
                if not url or _stopped():
                    if _stopped():
                        _finalize_stopped()
                    return
            if _stopped():
                _finalize_stopped()
                return
            self._download_direct_file(task, url)
            return

        dl_url = self.get_direct_link(task, should_stop=_stopped)
        if _stopped():
            _finalize_stopped()
            return
        if not dl_url:
            if not task.cancel_flag and not task.pause_flag:
                # Don't auto-retry a CAPTCHA timeout: re-solving immediately just
                # respawns the browser and rarely succeeds.
                if (self.settings.get("auto_retry_errors", False)
                        and task.retry_count < 3
                        and task.status != "CAPTCHA Timeout"):
                    task.retry_count += 1
                    task.status = "Pending"
                    task.error_message = ""
                    logging.info(f"Auto-retrying {task.filename} (attempt {task.retry_count}/3) after missing direct link")
                else:
                    if task.status != "CAPTCHA Timeout":
                        task.status = "Error"
                    if not task.error_message:
                        task.error_message = "Could not get the direct download link."
            return
            
        if _stopped():
            _finalize_stopped()
            return

        if download_resolved_directly(task.link):
            # bzzhr.to: the resolved link needs no browser cookies, so use the
            # direct downloader (resume, multiple connections, server file name).
            self._download_direct_file(task, dl_url)
            return

        if _stopped():
            _finalize_stopped()
            return

        task.status = "Downloading"
        task.error_message = ""
        
        try:
            if _stopped():
                _finalize_stopped()
                return
            if not os.path.exists(task.save_dir):
                try:
                    os.makedirs(task.save_dir, exist_ok=True)
                except Exception as e:
                    if self.settings.get("auto_retry_errors", False) and task.retry_count < 3:
                        task.retry_count += 1
                        task.status = "Pending"
                        task.error_message = ""
                        logging.info(f"Auto-retrying {task.filename} (attempt {task.retry_count}/3) after directory error")
                    else:
                        task.status = "Error"
                        task.error_message = f"Failed to create save directory '{task.save_dir}'. {format_error_message(e)}"
                    self.trigger_history_save()
                    return
                
            initial_size = 0
            if os.path.exists(task.filepath):
                initial_size = os.path.getsize(task.filepath)
                
            headers = {}
            if getattr(task, '_dl_user_agent', None):
                headers['User-Agent'] = task._dl_user_agent
                
            head_req = self.dl_session.head(dl_url, cookies=getattr(task, '_dl_cookies', {}), headers=headers, allow_redirects=True)
            # Some hosts reject HEAD while accepting the actual ranged GET. Only
            # trust Content-Length when the HEAD request itself succeeded.
            total_size = 0
            if 200 <= head_req.status_code < 300:
                try:
                    total_size = int(head_req.headers.get('content-length', 0))
                except (TypeError, ValueError):
                    total_size = 0
            # Never clobber a previously known total_bytes with 0 (failed HEAD) or
            # a bogus tiny length smaller than what is already on disk when resuming.
            if total_size > 0 and (initial_size == 0 or total_size >= initial_size):
                task.total_bytes = total_size
            elif total_size > 0 and getattr(task, "total_bytes", 0) <= 0:
                task.total_bytes = max(total_size, initial_size)
            
            if initial_size > 0 and initial_size == total_size:
                task.downloaded_bytes = total_size
                task.progress = 100
                task.status = "Completed"
                task.error_message = ""
                return
                
            resume_header = headers.copy()
            mode = 'wb'
            if initial_size > 0:
                resume_header['Range'] = f'bytes={initial_size}-'
                mode = 'ab'
                
            with contextlib.closing(self.dl_session.get(dl_url, stream=True, headers=resume_header, cookies=getattr(task, '_dl_cookies', {}))) as r:
                if r.status_code == 416 and initial_size > 0:
                    content_range = r.headers.get('content-range', '')
                    match = re.search(r'/([0-9]+)$', content_range)
                    if match and initial_size == int(match.group(1)):
                        task.total_bytes = initial_size
                        task.downloaded_bytes = initial_size
                        task.progress = 100
                        task.speed = 0
                        task.status = "Completed"
                        task.error_message = ""
                        self.trigger_history_save()
                        return
                if r.status_code not in (200, 206):
                    if r.status_code in (403, 503):
                        preview = r.text[:500] if hasattr(r, 'text') else "No text body"
                        logging.error(f"Download 403/503 for {dl_url}. Body preview: {preview}")
                    
                    if self.settings.get("auto_retry_errors", False) and task.retry_count < 3:
                        task.retry_count += 1
                        task.status = "Pending"
                        task.error_message = ""
                        logging.info(f"Auto-retrying {task.filename} (attempt {task.retry_count}/3) after HTTP {r.status_code}")
                    else:
                        task.status = "Error"
                        task.error_message = f"Download request failed. Server returned HTTP {r.status_code}."
                    return
                    
                if r.status_code == 200 and initial_size > 0:
                    # server ignores range header, restart from beginning
                    mode = 'wb'
                    initial_size = 0
                    
                task.downloaded_bytes = initial_size
                if total_size == 0:
                    content_range = r.headers.get('content-range', '')
                    match = re.search(r'/([0-9]+)$', content_range)
                    if match:
                        task.total_bytes = int(match.group(1))
                    else:
                        try:
                            task.total_bytes = int(r.headers.get('content-length', 0)) + initial_size
                        except (TypeError, ValueError):
                            task.total_bytes = 0
                    
                start_time = time.time()
                last_time = start_time
                bytes_since_last = 0
                # Keep a short history instead of reporting only the latest
                # half-second burst of socket data.
                speed_samples = deque([(start_time, task.downloaded_bytes)])
                
                with open(task.filepath, mode) as f:
                    limit_mb_s = self.settings.get("bandwidth_limit", 0)
                    max_workers = self.settings.get("max_workers", 3)
                    
                    limit_bytes_s = 0
                    if limit_mb_s > 0 and max_workers > 0:
                        limit_bytes_s = (limit_mb_s * 1024 * 1024) / max_workers
                    
                    for chunk in r.iter_content(chunk_size=8192*8):
                        if task.pause_flag:
                            task.status = "Paused"
                            task.speed = 0
                            return
                        if task.cancel_flag:
                            task.status = "Cancelled"
                            task.speed = 0
                            return
                            
                        if chunk:
                            f.write(chunk)
                            size = len(chunk)
                            task.downloaded_bytes += size
                            bytes_since_last += size
                            
                            now = time.time()
                            
                            # Simple Token Bucket / Sleep for Bandwidth Limiting
                            if limit_bytes_s > 0:
                                expected_time = bytes_since_last / limit_bytes_s
                                actual_time = now - last_time
                                if expected_time > actual_time:
                                    time.sleep(expected_time - actual_time)
                                    now = time.time()
                            
                            speed_samples.append((now, task.downloaded_bytes))
                            while len(speed_samples) > 1 and now - speed_samples[0][0] > 3:
                                speed_samples.popleft()
                            window_start, window_bytes = speed_samples[0]
                            window_duration = now - window_start
                            if window_duration > 0:
                                task.speed = (
                                    (task.downloaded_bytes - window_bytes) / window_duration
                                ) / (1024 * 1024)
                            if task.total_bytes > 0:
                                task.progress = clamp_progress((task.downloaded_bytes / task.total_bytes) * 100)

                            if now - last_time > 0.5:
                                last_time = now
                                bytes_since_last = 0
                
                task.progress = 100
                task.speed = 0
                task.status = "Completed"
                task.error_message = ""
                self.trigger_history_save()
                
        except Exception as e:
            logging.error(f"Download worker error for task {task.link}: {e}", exc_info=True)
            if not task.cancel_flag and not task.pause_flag:
                if self.settings.get("auto_retry_errors", False) and task.retry_count < 3:
                    task.retry_count += 1
                    task.status = "Pending"
                    task.error_message = ""
                    logging.info(f"Auto-retrying {task.filename} (attempt {task.retry_count}/3)")
                else:
                    task.status = "Error"
                    task.error_message = f"Download failed. {format_error_message(e)}"
                self.trigger_history_save()

if __name__ == "__main__":
    app = QApplication(sys.argv)
    QPixmapCache.setCacheLimit(2048)  # 2 MB cap instead of Qt's 10-30 MB default

    # Single-instance guard: prevent two copies from corrupting shared state
    _background_launch = "--background" in sys.argv
    _cli_create_torrent = _extract_cli_create_torrent_path(sys.argv[1:])
    _cli_sources = _extract_cli_sources(sys.argv[1:])
    # Lives next to the settings/history files it protects, so it is per-user
    # (a shared /tmp would let one user's instance block another's).
    _lock_path = os.path.expanduser("~/.silverspoon.lock")
    # If something else created a directory at our lock path, use a fallback so
    # QLockFile's LockFailedError cannot be confused with a real running instance.
    if os.path.isdir(_lock_path):
        _lock_path = os.path.expanduser("~/.silverspoon2.lock")
    _lock = QLockFile(_lock_path)
    _lock.setStaleLockTime(30 * 1000)  # treat locks older than 30 s (after a crash) as stale
    if not _lock.tryLock(0):
        if _lock.error() == QLockFile.LockError.LockFailedError:
            # Forward magnet/.torrent CLI arguments (or window activation) to the running instance.
            _ipc_payload = list(_cli_sources)
            if _cli_create_torrent:
                _ipc_payload.append(f"{CREATE_TORRENT_IPC_PREFIX}{_cli_create_torrent}")
            if send_ipc_sources(_ipc_payload or ["__ACTIVATE__"]):
                sys.exit(0)
            if not _background_launch:
                from PyQt6.QtWidgets import QMessageBox
                msg = QMessageBox()
                msg.setWindowTitle("BrassFork")
                msg.setText("BrassFork is already running.\nPlease use the existing instance.")
                msg.setIcon(QMessageBox.Icon.Warning)
                msg.exec()
            sys.exit(1)
        # Permission / unknown error — can't create the lock file but no other instance
        # is confirmed running, so allow the app to start in degraded (unprotected) mode.

    # Load settings to apply initial theme
    initial_settings = load_settings()
    apply_theme(app, initial_settings.get("theme", "Dark"))
    
    # Create and show MainWindow immediately (zero splash screen, zero artificial delay)
    try:
        window = MainWindow(initial_settings=initial_settings)
    except Exception:
        _log_unhandled_exception(*sys.exc_info(), context="Startup crash", show_dialog=True)
        sys.exit(1)
    update_success_marker = os.environ.get("BRASSFORK_UPDATE_SUCCESS_MARKER")
    if update_success_marker:
        try:
            with open(update_success_marker, "w", encoding="utf-8") as marker:
                marker.write("BrassFork started successfully.\n")
        except OSError:
            pass

    if _background_launch and initial_settings.get("close_to_tray", False):
        window._setup_tray_icon()
        window._sync_tray_behavior()
        window._start_ipc_server()
        if window._tray_icon is not None:
            window._tray_icon.show()
        else:
            window.show()
            app.processEvents()
    else:
        window.show()
        app.processEvents()
    if _cli_sources:
        QTimer.singleShot(80, lambda: window.ingest_sources(_cli_sources, from_external=True))
    if _cli_create_torrent:
        QTimer.singleShot(140, lambda: window._enqueue_create_torrent_paths([_cli_create_torrent]))
    
    sys.exit(app.exec())
