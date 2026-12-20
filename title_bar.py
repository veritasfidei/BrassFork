"""Custom frameless integrated title bar for BrassFork.

Replaces the native Windows title bar with a sleek GitHub Desktop-style unified
bar combining the BrassFork icon, integrated QMenuBar, draggable empty space,
and custom vector Minimize / Maximize / Close controls painted over a soft
theme-matched gradient.
"""

import gc
import math
import weakref

from theme_manager import parse_color_rgba

try:
    from PyQt6.QtCore import (
        QEasingCurve,
        QEvent,
        QObject,
        QParallelAnimationGroup,
        QPoint,
        QPropertyAnimation,
        QRect,
        QTimer,
        Qt,
        pyqtProperty,
    )
    from PyQt6.QtGui import QColor, QCursor, QLinearGradient, QPainter, QPen, QPixmap
    from PyQt6.QtWidgets import (
        QApplication,
        QDialog,
        QHBoxLayout,
        QLabel,
        QMenuBar,
        QDialogButtonBox,
        QPushButton,
        QScrollArea,
        QSizePolicy,
        QVBoxLayout,
        QWidget,
    )
    _HAS_PYQT6 = True
except ImportError:
    _HAS_PYQT6 = False


TITLEBAR_HEIGHT = 34
RESIZE_MARGIN = 6
MODAL_FADE_IN_MS = 200
MODAL_FADE_OUT_MS = 420
MODAL_BACKDROP_ALPHA = 145
MENU_TARGET_OPACITY = 0.92
MENU_FADE_IN_MS = 160
MENU_BACKDROP_ALPHA = 85
MENU_DIM_FADE_OUT_MS = 220


def compute_resized_geometry(
    start_rect,
    dx: int,
    dy: int,
    left_edge: bool,
    right_edge: bool,
    top_edge: bool,
    bottom_edge: bool,
    min_w: int = 160,
    min_h: int = 60,
):
    """Pure-Python 8-direction resize rectangle calculation respecting minimum size."""
    sx, sy, sw, sh = (int(v) for v in start_rect)
    l, t, r, b = sx, sy, sx + sw, sy + sh
    mw = max(1, int(min_w))
    mh = max(1, int(min_h))

    if left_edge:
        l = min(r - mw, l + int(dx))
    elif right_edge:
        r = max(l + mw, r + int(dx))

    if top_edge:
        t = min(b - mh, t + int(dy))
    elif bottom_edge:
        b = max(t + mh, b + int(dy))

    return (l, t, r - l, b - t)


def _blend_rgba(c1, c2, ratio: float):
    """Linearly interpolate two (r, g, b, a) tuples."""
    t = max(0.0, min(1.0, float(ratio)))
    return tuple(int(round(a + (b - a) * t)) for a, b in zip(c1, c2))


def _rgb_to_hex(rgba) -> str:
    return f"#{rgba[0]:02x}{rgba[1]:02x}{rgba[2]:02x}"


def _luminance_rgba(rgba) -> float:
    return (0.2126 * rgba[0] + 0.7152 * rgba[1] + 0.0722 * rgba[2]) / 255.0


def compute_titlebar_colors(spec: dict) -> dict:
    """Pure-Python derivation of soft gradient and control colors from any theme spec."""
    colors = (spec or {}).get("colors", {})
    menubar_bg = parse_color_rgba(colors.get("menubar_bg"), (13, 17, 23, 255))
    window_bg = parse_color_rgba(colors.get("window_bg"), (13, 17, 23, 255))
    surface_solid = parse_color_rgba(colors.get("surface_solid"), (22, 27, 34, 255))
    accent = parse_color_rgba(colors.get("accent"), (88, 166, 255, 255))
    menubar_border = parse_color_rgba(colors.get("menubar_border"), (33, 38, 45, 255))
    menubar_hover = parse_color_rgba(colors.get("menubar_hover"), (31, 38, 51, 255))
    text = parse_color_rgba(colors.get("text"), (240, 246, 252, 255))
    text_secondary = parse_color_rgba(colors.get("text_secondary"), (201, 209, 217, 255))
    window_border = parse_color_rgba(
        colors.get("border_hover", colors.get("menubar_border")), (48, 54, 61, 255)
    )

    is_light = _luminance_rgba(menubar_bg) > 0.55

    custom_start = colors.get("titlebar_grad_start")
    custom_end = colors.get("titlebar_grad_end")
    if custom_start and custom_end:
        grad_start = parse_color_rgba(custom_start, menubar_bg)
        grad_end = parse_color_rgba(custom_end, window_bg)
        grad_mid = _blend_rgba(grad_start, grad_end, 0.5)
    elif is_light:
        grad_start = _blend_rgba(menubar_bg, accent, 0.08)
        grad_mid = _blend_rgba(menubar_bg, surface_solid, 0.25)
        grad_end = _blend_rgba(menubar_bg, window_bg, 0.35)
    else:
        # Soft horizontal gradient: gentle accent warmth on the left fading
        # smoothly through the theme surface into the deeper window edge.
        grad_start = _blend_rgba(menubar_bg, accent, 0.14)
        grad_mid = _blend_rgba(menubar_bg, surface_solid, 0.22)
        grad_end = _blend_rgba(menubar_bg, window_bg, 0.30)

    if is_light:
        btn_hover = (0, 0, 0, 18)
        btn_pressed = (0, 0, 0, 34)
        menu_hover_rgba = f"rgba({menubar_hover[0]}, {menubar_hover[1]}, {menubar_hover[2]}, 210)"
    else:
        btn_hover = (255, 255, 255, 24)
        btn_pressed = (255, 255, 255, 42)
        menu_hover_rgba = f"rgba({menubar_hover[0]}, {menubar_hover[1]}, {menubar_hover[2]}, 220)"

    return {
        "is_light": is_light,
        "grad_start": grad_start,
        "grad_mid": grad_mid,
        "grad_end": grad_end,
        "grad_start_hex": _rgb_to_hex(grad_start),
        "grad_mid_hex": _rgb_to_hex(grad_mid),
        "grad_end_hex": _rgb_to_hex(grad_end),
        "border": menubar_border,
        "window_border": window_border,
        "icon_color": text_secondary,
        "icon_hover_color": text,
        "btn_hover": btn_hover,
        "btn_pressed": btn_pressed,
        "close_hover": (232, 17, 35, 255),
        "close_pressed": (197, 15, 31, 255),
        "menu_text": _rgb_to_hex(text_secondary),
        "menu_hover_text": _rgb_to_hex(text),
        "menu_hover_bg": menu_hover_rgba,
    }



_DIALOG_ICON_CACHE = (None, None)
_GC_RECLAIM_PENDING = False


def _run_deferred_gc():
    global _GC_RECLAIM_PENDING
    _GC_RECLAIM_PENDING = False
    try:
        gc.collect(0)
    except Exception:
        pass


def dispose_dialog(dialog, *, reclaim_memory: bool = True) -> None:
    """Detach and schedule immediate C++ destruction of a finished modal dialog or menu.

    Prevents closed parent-owned QDialog/QMenu instances and their backing stores
    from accumulating in parent.children() across repeated open/close cycles.
    """
    global _GC_RECLAIM_PENDING
    if dialog is None:
        return
    try:
        if hasattr(dialog, "_release_resources"):
            dialog._release_resources()
    except Exception:
        pass
    try:
        dialog.hide()
    except Exception:
        pass
    try:
        dialog.setParent(None)
    except Exception:
        pass
    try:
        dialog.deleteLater()
    except Exception:
        pass
    if reclaim_memory and not _GC_RECLAIM_PENDING:
        _GC_RECLAIM_PENDING = True
        if _HAS_PYQT6:
            try:
                QTimer.singleShot(0, _run_deferred_gc)
                return
            except Exception:
                pass
        _run_deferred_gc()


def build_titlebar_menubar_qss(spec: dict) -> str:
    """Return compact QSS for QMenuBar#integratedMenuBar so it can be folded into
    the single application-level stylesheet (eliminating a 2nd full repolish on theme switch)."""
    raw = compute_titlebar_colors(spec or {})
    return (
        f"QMenuBar#integratedMenuBar{{background:transparent;border:none;"
        f"color:{raw['menu_text']};padding:0px 2px;spacing:2px;}}"
        f"QMenuBar#integratedMenuBar::item{{background:transparent;"
        f"padding:6px 10px;margin:2px 0px;border-radius:4px;color:{raw['menu_text']};}}"
        f"QMenuBar#integratedMenuBar::item:selected,QMenuBar#integratedMenuBar::item:pressed{{"
        f"background-color:{raw['menu_hover_bg']};color:{raw['menu_hover_text']};}}"
    )


if _HAS_PYQT6:
    def _to_qcolor(rgba) -> QColor:
        return QColor(rgba[0], rgba[1], rgba[2], rgba[3])

    def compute_titlebar_palette(spec: dict) -> dict:
        raw = compute_titlebar_colors(spec)
        return {
            "is_light": raw["is_light"],
            "grad_start": _to_qcolor(raw["grad_start"]),
            "grad_mid": _to_qcolor(raw["grad_mid"]),
            "grad_end": _to_qcolor(raw["grad_end"]),
            "border": _to_qcolor(raw["border"]),
            "window_border": _to_qcolor(raw["window_border"]),
            "icon_color": _to_qcolor(raw["icon_color"]),
            "icon_hover_color": _to_qcolor(raw["icon_hover_color"]),
            "btn_hover": _to_qcolor(raw["btn_hover"]),
            "btn_pressed": _to_qcolor(raw["btn_pressed"]),
            "close_hover": _to_qcolor(raw["close_hover"]),
            "close_pressed": _to_qcolor(raw["close_pressed"]),
            "menu_text": raw["menu_text"],
            "menu_hover_text": raw["menu_hover_text"],
            "menu_hover_bg": raw["menu_hover_bg"],
        }

    class _WindowControlButton(QPushButton):
        """Crisp vector-painted Windows 11-style Minimize / Maximize / Close button."""

        def __init__(self, kind: str, parent=None):
            super().__init__(parent)
            self.kind = kind  # "minimize" | "maximize" | "close"
            self._hovered = False
            self._pressed = False
            self._is_maximized = False
            self._palette = compute_titlebar_palette({})

            self.setFixedSize(46, TITLEBAR_HEIGHT - 1)
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.setFlat(True)
            self.setStyleSheet("QPushButton { background: transparent; border: none; padding: 0; margin: 0; }")
            self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
            self.setCursor(Qt.CursorShape.ArrowCursor)

            if kind == "minimize":
                self.setToolTip("Minimize")
                self.setObjectName("titleBarMinBtn")
            elif kind == "maximize":
                self.setToolTip("Maximize")
                self.setObjectName("titleBarMaxBtn")
            else:
                self.setToolTip("Close")
                self.setObjectName("titleBarCloseBtn")

        def set_palette_data(self, palette_data: dict):
            self._palette = palette_data
            self.update()

        def set_maximized(self, is_maximized: bool):
            is_maximized = bool(is_maximized)
            if self._is_maximized != is_maximized:
                self._is_maximized = is_maximized
                if self.kind == "maximize":
                    self.setToolTip("Restore" if is_maximized else "Maximize")
                self.update()

        def enterEvent(self, event):
            self._hovered = True
            self.update()
            super().enterEvent(event)

        def leaveEvent(self, event):
            self._hovered = False
            self._pressed = False
            self.update()
            super().leaveEvent(event)

        def mousePressEvent(self, event):
            if event.button() == Qt.MouseButton.LeftButton:
                self._pressed = True
                self.update()
            super().mousePressEvent(event)

        def mouseReleaseEvent(self, event):
            self._pressed = False
            self.update()
            super().mouseReleaseEvent(event)

        def paintEvent(self, event):
            painter = QPainter(self)
            rect = self.rect()

            # Background fill on hover/press
            if self.kind == "close":
                if self._pressed:
                    painter.fillRect(rect, self._palette["close_pressed"])
                elif self._hovered:
                    painter.fillRect(rect, self._palette["close_hover"])
            else:
                if self._pressed:
                    painter.fillRect(rect, self._palette["btn_pressed"])
                elif self._hovered:
                    painter.fillRect(rect, self._palette["btn_hover"])

            # Glyph color
            if self.kind == "close" and (self._hovered or self._pressed):
                fg = QColor("#ffffff")
            elif self._hovered or self._pressed:
                fg = self._palette["icon_hover_color"]
            else:
                fg = self._palette["icon_color"]

            cx = rect.width() // 2
            cy = rect.height() // 2

            if self.kind == "minimize":
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
                painter.setPen(QPen(fg, 1))
                painter.drawLine(cx - 5, cy, cx + 5, cy)

            elif self.kind == "maximize":
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
                painter.setPen(QPen(fg, 1))
                if self._is_maximized:
                    # Overlapping restore squares
                    painter.drawRect(cx - 5, cy - 3, 7, 7)
                    painter.drawLine(cx - 3, cy - 5, cx + 4, cy - 5)
                    painter.drawLine(cx + 4, cy - 5, cx + 4, cy + 2)
                    painter.drawLine(cx + 3, cy + 2, cx + 4, cy + 2)
                    painter.drawLine(cx - 3, cy - 5, cx - 3, cy - 4)
                else:
                    painter.drawRect(cx - 5, cy - 5, 9, 9)

            elif self.kind == "close":
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                pen = QPen(fg, 1.25)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                painter.drawLine(cx - 4, cy - 4, cx + 4, cy + 4)
                painter.drawLine(cx + 4, cy - 4, cx - 4, cy + 4)

    class CustomTitleBar(QWidget):
        """GitHub Desktop-style unified title bar with integrated menu bar."""

        def __init__(self, window, icon_path: str = "", parent=None):
            super().__init__(parent or window)
            self._window = window
            self._palette = compute_titlebar_palette({})
            self._drag_pos = None

            self.setObjectName("customTitleBar")
            self.setFixedHeight(TITLEBAR_HEIGHT)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

            layout = QHBoxLayout(self)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(0)

            # Left app icon
            self.icon_label = QLabel(self)
            self.icon_label.setObjectName("titleBarIcon")
            self.icon_label.setFixedSize(34, TITLEBAR_HEIGHT)
            self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.icon_label.setStyleSheet("background: transparent; border: none;")
            self._load_icon(icon_path)
            layout.addWidget(self.icon_label)

            # Integrated QMenuBar
            self.menu_bar = QMenuBar(self)
            self.menu_bar.setObjectName("integratedMenuBar")
            self.menu_bar.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Expanding)
            self.menu_bar.setNativeMenuBar(False)
            layout.addWidget(self.menu_bar, 0, Qt.AlignmentFlag.AlignVCenter)

            # Draggable empty stretch
            layout.addStretch(1)

            # Right window controls
            self.min_btn = _WindowControlButton("minimize", self)
            self.max_btn = _WindowControlButton("maximize", self)
            self.close_btn = _WindowControlButton("close", self)

            self.min_btn.clicked.connect(self._on_minimize)
            self.max_btn.clicked.connect(self._on_toggle_maximize)
            self.close_btn.clicked.connect(self._on_close)

            layout.addWidget(self.min_btn, 0, Qt.AlignmentFlag.AlignTop)
            layout.addWidget(self.max_btn, 0, Qt.AlignmentFlag.AlignTop)
            layout.addWidget(self.close_btn, 0, Qt.AlignmentFlag.AlignTop)

        def _load_icon(self, icon_path: str):
            pm = QPixmap()
            if icon_path:
                pm = QPixmap(icon_path)
            if pm.isNull() and self._window is not None:
                icon = self._window.windowIcon()
                if not icon.isNull():
                    pm = icon.pixmap(18, 18)
            if not pm.isNull():
                scaled = pm.scaled(
                    18,
                    18,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self.icon_label.setPixmap(scaled)

        def apply_theme_spec(self, spec: dict, apply_menubar_qss: bool = False):
            self._palette = compute_titlebar_palette(spec)
            self.min_btn.set_palette_data(self._palette)
            self.max_btn.set_palette_data(self._palette)
            self.close_btn.set_palette_data(self._palette)

            # Integrated menubar rules are folded into the single app-level QSS to avoid
            # triggering a second full CSS parse + subtree repolish on every theme switch.
            if apply_menubar_qss:
                new_menu_qss = build_titlebar_menubar_qss(spec)
                if getattr(self, "_last_menu_qss", None) != new_menu_qss:
                    self.menu_bar.setStyleSheet(new_menu_qss)
                    self._last_menu_qss = new_menu_qss
            elif getattr(self, "_last_menu_qss", None):
                self.menu_bar.setStyleSheet("")
                self._last_menu_qss = ""
            self.update()

        def sync_maximized_state(self, is_maximized: bool):
            self.max_btn.set_maximized(is_maximized)

        def _on_minimize(self):
            if self._window is None:
                return
            if hasattr(self._window, "animate_minimize"):
                self._window.animate_minimize()
            else:
                self._window.showMinimized()

        def _on_toggle_maximize(self):
            if self._window is None:
                return
            if hasattr(self._window, "animate_toggle_maximize"):
                self._window.animate_toggle_maximize()
            elif self._window.isMaximized():
                self._window.showNormal()
            else:
                self._window.showMaximized()

        def _on_close(self):
            if self._window is not None:
                self._window.close()

        def _is_interactive_child(self, pos: QPoint) -> bool:
            child = self.childAt(pos)
            if child is None or child is self.icon_label:
                return False
            if isinstance(child, (QPushButton, QMenuBar)):
                return True
            return False

        def mouseDoubleClickEvent(self, event):
            if event.button() == Qt.MouseButton.LeftButton and not self._is_interactive_child(event.position().toPoint()):
                self._on_toggle_maximize()
                event.accept()
                return
            super().mouseDoubleClickEvent(event)

        def mousePressEvent(self, event):
            if event.button() == Qt.MouseButton.LeftButton and not self._is_interactive_child(event.position().toPoint()):
                if self._window is not None:
                    handle = self._window.windowHandle()
                    if handle is not None and handle.startSystemMove():
                        event.accept()
                        return
                    self._drag_pos = event.globalPosition().toPoint() - self._window.frameGeometry().topLeft()
                    event.accept()
                    return
            super().mousePressEvent(event)

        def mouseMoveEvent(self, event):
            if self._drag_pos is not None and (event.buttons() & Qt.MouseButton.LeftButton):
                if self._window is not None:
                    if self._window.isMaximized():
                        self._window.showNormal()
                    self._window.move(event.globalPosition().toPoint() - self._drag_pos)
                    event.accept()
                    return
            super().mouseMoveEvent(event)

        def mouseReleaseEvent(self, event):
            self._drag_pos = None
            super().mouseReleaseEvent(event)

        def paintEvent(self, event):
            painter = QPainter(self)
            rect = self.rect()

            # Soft theme-matched horizontal gradient across the title bar
            grad = QLinearGradient(0, 0, max(1, rect.width()), 0)
            grad.setColorAt(0.0, self._palette["grad_start"])
            grad.setColorAt(0.45, self._palette["grad_mid"])
            grad.setColorAt(1.0, self._palette["grad_end"])
            painter.fillRect(rect, grad)

            # Subtle top sheen for depth
            sheen = QLinearGradient(0, 0, 0, rect.height())
            if self._palette["is_light"]:
                sheen.setColorAt(0.0, QColor(255, 255, 255, 40))
                sheen.setColorAt(1.0, QColor(0, 0, 0, 8))
            else:
                sheen.setColorAt(0.0, QColor(255, 255, 255, 10))
                sheen.setColorAt(1.0, QColor(0, 0, 0, 18))
            painter.fillRect(rect, sheen)

            # Crisp 1px bottom hairline border
            painter.setPen(QPen(self._palette["border"], 1))
            painter.drawLine(0, rect.height() - 1, rect.width(), rect.height() - 1)

    class FloatingResizeModeOverlay(QWidget):
        """Visual border, corner grips, and hint pill shown during interactive Resize Window mode."""

        def __init__(self, window):
            super().__init__(window)
            self._window = window
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
            self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
            self.setGeometry(window.rect())

        def paintEvent(self, event):
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            r = self.rect()
            accent = QColor(212, 162, 76, 235)
            pen = QPen(accent, 2, Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawRect(1, 1, max(1, r.width() - 3), max(1, r.height() - 3))

            # Crisp corner grip markers
            grip = 10
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(accent)
            for gx, gy in (
                (0, 0),
                (r.width() - grip, 0),
                (0, r.height() - grip),
                (r.width() - grip, r.height() - grip),
            ):
                painter.drawRect(gx, gy, grip, grip)

            # Bottom hint pill
            hint = "Move mouse to resize  •  Click / Enter to finish  •  Esc to cancel"
            fm = painter.fontMetrics()
            tw = fm.horizontalAdvance(hint) + 22
            th = fm.height() + 10
            px = max(8, (r.width() - tw) // 2)
            py = max(8, r.height() - th - 12)
            pill = QRect(px, py, min(tw, max(40, r.width() - 16)), th)
            painter.setBrush(QColor(13, 17, 23, 225))
            painter.setPen(QPen(accent, 1))
            painter.drawRoundedRect(pill, 6, 6)
            painter.setPen(QColor(240, 246, 252, 255))
            painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, hint)

    class FramelessResizeHelper(QObject):
        """Provides smooth 8-direction edge/corner resizing for frameless windows and floating docks."""

        def __init__(self, window, margin: int = RESIZE_MARGIN, only_when_floating: bool = False):
            super().__init__(window)
            self._window = window
            self._margin = margin
            self._only_when_floating = bool(only_when_floating)
            self._cursor_overridden = False
            self._manual_edges = Qt.Edge(0)
            self._manual_start_pos = None
            self._manual_start_geom = None
            self._interactive_active = False
            self._interactive_orig_geom = None
            self._interactive_start_pos = None
            self._interactive_overlay = None

        def start_interactive_resize(self):
            """Enter immediate mouse-follow resize mode (triggered via right-click -> Resize Window)."""
            if not self._is_active():
                return
            self._interactive_active = True
            self._interactive_orig_geom = self._window.geometry()
            self._interactive_start_pos = QCursor.pos()
            if self._interactive_overlay is None:
                self._interactive_overlay = FloatingResizeModeOverlay(self._window)
            self._interactive_overlay.setGeometry(self._window.rect())
            self._interactive_overlay.show()
            self._interactive_overlay.raise_()
            self._window.setCursor(Qt.CursorShape.SizeFDiagCursor)
            self._cursor_overridden = True
            self._window.activateWindow()

        def finish_interactive_resize(self, cancel: bool = False):
            if not self._interactive_active:
                return
            self._interactive_active = False
            if cancel and self._interactive_orig_geom is not None:
                self._window.setGeometry(self._interactive_orig_geom)
            self._interactive_orig_geom = None
            self._interactive_start_pos = None
            if self._interactive_overlay is not None:
                self._interactive_overlay.hide()
                self._interactive_overlay.deleteLater()
                self._interactive_overlay = None
            self._clear_cursor()

        def _is_active(self) -> bool:
            if self._window is None or not self._window.isVisible():
                return False
            if self._only_when_floating:
                if not hasattr(self._window, "isFloating") or not self._window.isFloating():
                    return False
            if self._window.isMaximized() or self._window.isFullScreen():
                return False
            return True

        def _clear_cursor(self):
            if self._cursor_overridden and self._window is not None:
                self._window.unsetCursor()
                self._cursor_overridden = False

        def _edges_at(self, local_pos: QPoint):
            if not self._is_active():
                return Qt.Edge(0)
            r = self._window.rect()
            x, y = local_pos.x(), local_pos.y()
            m = self._margin
            edges = Qt.Edge(0)
            if x <= m:
                edges |= Qt.Edge.LeftEdge
            elif x >= r.width() - m:
                edges |= Qt.Edge.RightEdge
            if y <= m:
                edges |= Qt.Edge.TopEdge
            elif y >= r.height() - m:
                edges |= Qt.Edge.BottomEdge
            return edges

        @staticmethod
        def _cursor_for_edges(edges):
            left = bool(edges & Qt.Edge.LeftEdge)
            right = bool(edges & Qt.Edge.RightEdge)
            top = bool(edges & Qt.Edge.TopEdge)
            bottom = bool(edges & Qt.Edge.BottomEdge)
            if (left and top) or (right and bottom):
                return Qt.CursorShape.SizeFDiagCursor
            if (right and top) or (left and bottom):
                return Qt.CursorShape.SizeBDiagCursor
            if left or right:
                return Qt.CursorShape.SizeHorCursor
            if top or bottom:
                return Qt.CursorShape.SizeVerCursor
            return None

        def eventFilter(self, obj, event):
            if not self._is_active():
                if self._manual_edges != Qt.Edge(0):
                    self._manual_edges = Qt.Edge(0)
                self._clear_cursor()
                return False

            etype = event.type()

            # Interactive Resize Mode (Right-Click -> Resize Window)
            if self._interactive_active:
                if etype == QEvent.Type.KeyPress:
                    key = event.key()
                    if key == Qt.Key.Key_Escape:
                        self.finish_interactive_resize(cancel=True)
                        return True
                    if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
                        self.finish_interactive_resize(cancel=False)
                        return True
                elif etype == QEvent.Type.MouseButtonPress:
                    cancel = (event.button() == Qt.MouseButton.RightButton)
                    self.finish_interactive_resize(cancel=cancel)
                    return True
                elif etype in (QEvent.Type.MouseMove, QEvent.Type.HoverMove):
                    gpos = QCursor.pos()
                    dx = gpos.x() - self._interactive_start_pos.x()
                    dy = gpos.y() - self._interactive_start_pos.y()
                    g = self._interactive_orig_geom
                    min_w = max(160, self._window.minimumWidth())
                    min_h = max(60, self._window.minimumHeight())
                    nx, ny, nw, nh = compute_resized_geometry(
                        (g.x(), g.y(), g.width(), g.height()),
                        dx,
                        dy,
                        False,
                        True,
                        False,
                        True,
                        min_w=min_w,
                        min_h=min_h,
                    )
                    self._window.setGeometry(nx, ny, nw, nh)
                    if self._interactive_overlay is not None:
                        self._interactive_overlay.setGeometry(self._window.rect())
                        self._interactive_overlay.raise_()
                    return True
                return False

            if etype not in (
                QEvent.Type.MouseMove,
                QEvent.Type.MouseButtonPress,
                QEvent.Type.MouseButtonRelease,
                QEvent.Type.HoverMove,
            ):
                return False

            # Handle active manual drag-resize regardless of child widget under cursor
            if self._manual_edges != Qt.Edge(0):
                if etype == QEvent.Type.MouseButtonRelease:
                    self._manual_edges = Qt.Edge(0)
                    self._manual_start_pos = None
                    self._manual_start_geom = None
                    self._clear_cursor()
                    return True
                if etype == QEvent.Type.MouseMove:
                    if not (event.buttons() & Qt.MouseButton.LeftButton):
                        self._manual_edges = Qt.Edge(0)
                        self._clear_cursor()
                        return False
                    try:
                        gpos = event.globalPosition().toPoint()
                    except Exception:
                        return False
                    dx = gpos.x() - self._manual_start_pos.x()
                    dy = gpos.y() - self._manual_start_pos.y()
                    g = self._manual_start_geom
                    min_w = max(160, self._window.minimumWidth())
                    min_h = max(60, self._window.minimumHeight())
                    nx, ny, nw, nh = compute_resized_geometry(
                        (g.x(), g.y(), g.width(), g.height()),
                        dx,
                        dy,
                        bool(self._manual_edges & Qt.Edge.LeftEdge),
                        bool(self._manual_edges & Qt.Edge.RightEdge),
                        bool(self._manual_edges & Qt.Edge.TopEdge),
                        bool(self._manual_edges & Qt.Edge.BottomEdge),
                        min_w=min_w,
                        min_h=min_h,
                    )
                    self._window.setGeometry(nx, ny, nw, nh)
                    return True

            if not isinstance(obj, QWidget) or obj.window() is not self._window:
                return False

            # Never hijack clicks/hovers on the Minimize / Maximize / Close buttons
            if isinstance(obj, _WindowControlButton):
                self._clear_cursor()
                return False

            try:
                global_pos = event.globalPosition().toPoint()
            except Exception:
                return False

            local_pos = self._window.mapFromGlobal(global_pos)
            edges = self._edges_at(local_pos)

            if etype in (QEvent.Type.MouseMove, QEvent.Type.HoverMove):
                cursor = self._cursor_for_edges(edges)
                if cursor is not None:
                    self._window.setCursor(cursor)
                    self._cursor_overridden = True
                else:
                    self._clear_cursor()
                return False

            if etype == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                if edges != Qt.Edge(0):
                    if not self._only_when_floating:
                        handle = self._window.windowHandle()
                        if handle is not None and handle.startSystemResize(edges):
                            return True
                    # Reliable manual drag-resize (always used for floating QDockWidgets and as fallback)
                    self._manual_edges = edges
                    self._manual_start_pos = global_pos
                    self._manual_start_geom = self._window.geometry()
                    return True
            return False

    class DialogTitleBar(QWidget):
        """Themed frameless title bar for standalone modal dialogs matching CustomTitleBar."""

        def __init__(self, dialog, title: str = "", icon_path: str = "", parent=None):
            super().__init__(parent or dialog)
            self._dialog = dialog
            self._palette = compute_titlebar_palette({})
            self._drag_pos = None

            self.setObjectName("dialogTitleBar")
            self.setFixedHeight(TITLEBAR_HEIGHT)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

            layout = QHBoxLayout(self)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(0)

            self.icon_label = QLabel(self)
            self.icon_label.setObjectName("dialogTitleBarIcon")
            self.icon_label.setFixedSize(34, TITLEBAR_HEIGHT)
            self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.icon_label.setStyleSheet("background: transparent; border: none;")
            self._load_icon(icon_path)
            layout.addWidget(self.icon_label)

            self.title_label = QLabel(title, self)
            self.title_label.setObjectName("dialogTitleBarText")
            self.title_label.setStyleSheet(
                "background: transparent; border: none; font-size: 12px; font-weight: 600;"
            )
            layout.addWidget(self.title_label, 0, Qt.AlignmentFlag.AlignVCenter)

            layout.addStretch(1)

            self.close_btn = _WindowControlButton("close", self)
            self.close_btn.clicked.connect(self._on_close)
            layout.addWidget(self.close_btn, 0, Qt.AlignmentFlag.AlignTop)

        def _load_icon(self, icon_path: str):
            global _DIALOG_ICON_CACHE
            if icon_path and _DIALOG_ICON_CACHE[0] == icon_path and _DIALOG_ICON_CACHE[1] is not None:
                self.icon_label.setPixmap(_DIALOG_ICON_CACHE[1])
                return
            pm = QPixmap()
            if icon_path:
                pm = QPixmap(icon_path)
            if pm.isNull() and self._dialog is not None:
                icon = self._dialog.windowIcon()
                if not icon.isNull():
                    pm = icon.pixmap(18, 18)
            if not pm.isNull():
                scaled = pm.scaled(
                    18,
                    18,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                if icon_path:
                    _DIALOG_ICON_CACHE = (icon_path, scaled)
                self.icon_label.setPixmap(scaled)

        def set_title_text(self, title: str):
            self.title_label.setText(title)

        def apply_theme_spec(self, spec: dict):
            self._palette = compute_titlebar_palette(spec)
            self.close_btn.set_palette_data(self._palette)
            new_qss = (
                f"background: transparent; border: none; font-size: 12px; font-weight: 600; "
                f"color: {self._palette['menu_hover_text']};"
            )
            if getattr(self, "_last_title_qss", None) != new_qss:
                self._last_title_qss = new_qss
                self.title_label.setStyleSheet(new_qss)
            self.update()

        def _on_close(self):
            if self._dialog is not None:
                self._dialog.reject()

        def mousePressEvent(self, event):
            if event.button() == Qt.MouseButton.LeftButton:
                child = self.childAt(event.position().toPoint())
                if not isinstance(child, QPushButton) and self._dialog is not None:
                    handle = self._dialog.windowHandle()
                    if handle is not None and handle.startSystemMove():
                        event.accept()
                        return
                    self._drag_pos = event.globalPosition().toPoint() - self._dialog.frameGeometry().topLeft()
                    event.accept()
                    return
            super().mousePressEvent(event)

        def mouseMoveEvent(self, event):
            if self._drag_pos is not None and (event.buttons() & Qt.MouseButton.LeftButton):
                if self._dialog is not None:
                    self._dialog.move(event.globalPosition().toPoint() - self._drag_pos)
                    event.accept()
                    return
            super().mouseMoveEvent(event)

        def mouseReleaseEvent(self, event):
            self._drag_pos = None
            super().mouseReleaseEvent(event)

        def paintEvent(self, event):
            painter = QPainter(self)
            rect = self.rect()

            grad = QLinearGradient(0, 0, max(1, rect.width()), 0)
            grad.setColorAt(0.0, self._palette["grad_start"])
            grad.setColorAt(0.45, self._palette["grad_mid"])
            grad.setColorAt(1.0, self._palette["grad_end"])
            painter.fillRect(rect, grad)

            sheen = QLinearGradient(0, 0, 0, rect.height())
            if self._palette["is_light"]:
                sheen.setColorAt(0.0, QColor(255, 255, 255, 40))
                sheen.setColorAt(1.0, QColor(0, 0, 0, 8))
            else:
                sheen.setColorAt(0.0, QColor(255, 255, 255, 10))
                sheen.setColorAt(1.0, QColor(0, 0, 0, 18))
            painter.fillRect(rect, sheen)

            painter.setPen(QPen(self._palette["border"], 1))
            painter.drawLine(0, rect.height() - 1, rect.width(), rect.height() - 1)

    class ModalBackdropOverlay(QWidget):
        """Animated semi-transparent black scrim painted over the parent window behind a modal."""

        def __init__(
            self,
            target_window,
            max_alpha: int = MODAL_BACKDROP_ALPHA,
            top_offset: int = 0,
            mouse_passthrough: bool = False,
        ):
            super().__init__(target_window)
            self._target = target_window
            self._max_alpha = max(0, min(255, int(max_alpha)))
            self._top_offset = max(0, int(top_offset))
            self._opacity = 0.0
            self._anim = None
            self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
            self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
            if mouse_passthrough:
                self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self._sync_geometry()
            target_window.installEventFilter(self)

        def _sync_geometry(self):
            r = self._target.rect()
            y = min(self._top_offset, r.height())
            self.setGeometry(QRect(0, y, r.width(), max(0, r.height() - y)))

        def _get_opacity(self) -> float:
            return self._opacity

        def _set_opacity(self, value: float):
            self._opacity = max(0.0, min(1.0, float(value)))
            self.update()

        opacity = pyqtProperty(float, fget=_get_opacity, fset=_set_opacity)

        def eventFilter(self, obj, event):
            if obj is self._target and event.type() == QEvent.Type.Resize:
                self._sync_geometry()
            return super().eventFilter(obj, event)

        def paintEvent(self, event):
            alpha = int(round(self._max_alpha * self._opacity))
            if alpha <= 0:
                return
            painter = QPainter(self)
            painter.fillRect(self.rect(), QColor(0, 0, 0, alpha))

        def fade_in(self, duration_ms: int = MODAL_FADE_IN_MS):
            self._sync_geometry()
            self.show()
            self.raise_()
            if self._anim is not None:
                self._anim.stop()
            anim = QPropertyAnimation(self, b"opacity", self)
            anim.setDuration(max(1, int(duration_ms)))
            anim.setStartValue(self._opacity)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._anim = anim
            anim.start()

        def fade_out(self, duration_ms: int = MODAL_FADE_OUT_MS, on_finished=None):
            if self._anim is not None:
                self._anim.stop()
            anim = QPropertyAnimation(self, b"opacity", self)
            anim.setDuration(max(1, int(duration_ms)))
            anim.setStartValue(self._opacity)
            anim.setEndValue(0.0)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            if on_finished is not None:
                anim.finished.connect(on_finished)
            self._anim = anim
            anim.start()

        def cleanup(self):
            try:
                if self._anim is not None:
                    self._anim.stop()
                    self._anim.deleteLater()
            except Exception:
                pass
            self._anim = None
            try:
                if self._target is not None:
                    self._target.removeEventFilter(self)
            except Exception:
                pass
            self._target = None
            self.hide()
            self.setParent(None)
            self.deleteLater()

    class _DialogBorderOverlay(QWidget):
        """Mouse-transparent top overlay that draws an unbroken 1px outer border over all children."""

        def __init__(self, dialog):
            super().__init__(dialog)
            self._dialog = dialog
            self._border_color = QColor(48, 54, 61, 255)
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
            self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
            self.setGeometry(dialog.rect())

        def set_border_color(self, color: QColor):
            self._border_color = color
            self.update()

        def paintEvent(self, event):
            painter = QPainter(self)
            painter.setPen(QPen(self._border_color, 1))
            painter.drawRect(0, 0, self.width() - 1, self.height() - 1)

    class ThemedModalDialog(QDialog):
        """Frameless modal dialog with BrassFork themed title bar, dim backdrop, and slow fade-out."""

        def __init__(self, title: str, theme_spec: dict, icon_path: str = "", parent=None):
            super().__init__(parent)
            self._backdrop_parent = parent.window() if parent is not None else None
            self._backdrop = None
            self._theme_spec = theme_spec or {}
            self._closing_anim = False
            self._pending_result = None
            self._fade_anim = None
            self._has_shown = False

            self.setWindowFlags(
                Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint
            )
            self.setWindowTitle(title)
            self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

            self._root_layout = QVBoxLayout(self)
            self._root_layout.setContentsMargins(1, 1, 1, 1)
            self._root_layout.setSpacing(0)

            self.dialog_title_bar = DialogTitleBar(self, title=title, icon_path=icon_path, parent=self)
            self._root_layout.addWidget(self.dialog_title_bar)

            self.body_widget = QWidget(self)
            self.body_widget.setObjectName("themedModalBody")
            self.body_widget.setStyleSheet("QWidget#themedModalBody { background: transparent; }")
            self.body_layout = QVBoxLayout(self.body_widget)
            self.body_layout.setContentsMargins(18, 14, 18, 16)
            self.body_layout.setSpacing(10)
            self._root_layout.addWidget(self.body_widget, stretch=1)

            self._resize_helper = FramelessResizeHelper(self, margin=RESIZE_MARGIN)
            app = QApplication.instance()
            if app is not None:
                app.installEventFilter(self._resize_helper)
                _helper_ref = weakref.ref(self._resize_helper)
                self.destroyed.connect(
                    lambda _=None, href=_helper_ref, a=app: (
                        a.removeEventFilter(href()) if href() is not None else None
                    )
                )

            self._border_overlay = _DialogBorderOverlay(self)
            self._border_overlay.raise_()

            self.apply_dialog_theme(self._theme_spec)

        def apply_dialog_theme(self, spec: dict):
            self._theme_spec = spec or {}
            self.dialog_title_bar.apply_theme_spec(self._theme_spec)
            colors = self._theme_spec.get("colors", {})
            border_rgba = parse_color_rgba(
                colors.get("border_hover", colors.get("menubar_border")), (48, 54, 61, 255)
            )
            if getattr(self, "_border_overlay", None) is not None:
                self._border_overlay.set_border_color(_to_qcolor(border_rgba))
                self._border_overlay.raise_()
            self.update()

        def resizeEvent(self, event):
            super().resizeEvent(event)
            if getattr(self, "_border_overlay", None) is not None:
                self._border_overlay.setGeometry(self.rect())
                self._border_overlay.raise_()

        def paintEvent(self, event):
            painter = QPainter(self)
            colors = (self._theme_spec or {}).get("colors", {})
            bg_rgba = parse_color_rgba(colors.get("window_bg"), (13, 17, 23, 255))
            painter.fillRect(self.rect(), _to_qcolor(bg_rgba))

        def _attach_backdrop(self):
            if self._closing_anim or self._backdrop is not None or not self.isVisible():
                return
            if self._backdrop_parent is not None and self._backdrop_parent.isVisible():
                try:
                    self._backdrop_parent.removeEventFilter(self)
                except Exception:
                    pass
                self._backdrop = ModalBackdropOverlay(self._backdrop_parent, max_alpha=MODAL_BACKDROP_ALPHA)
                self._backdrop.setGeometry(self._backdrop_parent.rect())
                self._backdrop.raise_()
                self._backdrop.fade_in(MODAL_FADE_IN_MS)

        def eventFilter(self, obj, event):
            if obj is self._backdrop_parent and event.type() == QEvent.Type.Show:
                QTimer.singleShot(0, self._attach_backdrop)
            return super().eventFilter(obj, event)

        def showEvent(self, event):
            super().showEvent(event)
            if getattr(self, "_border_overlay", None) is not None:
                self._border_overlay.setGeometry(self.rect())
                self._border_overlay.raise_()
            if not self._has_shown:
                self._has_shown = True
                self._attach_backdrop()
                if self._backdrop is None and self._backdrop_parent is not None:
                    self._backdrop_parent.installEventFilter(self)
                    QTimer.singleShot(50, self._attach_backdrop)
                    QTimer.singleShot(180, self._attach_backdrop)
                self.setWindowOpacity(0.0)
                anim = QPropertyAnimation(self, b"windowOpacity", self)
                anim.setDuration(MODAL_FADE_IN_MS)
                anim.setStartValue(0.0)
                anim.setEndValue(1.0)
                anim.setEasingCurve(QEasingCurve.Type.OutCubic)
                self._fade_anim = anim
                anim.start()

        def done(self, result_code: int):
            if self._closing_anim:
                return
            self._closing_anim = True
            self._pending_result = result_code
            self.setEnabled(False)

            if self._fade_anim is not None:
                try:
                    self._fade_anim.stop()
                except Exception:
                    pass

            if self._backdrop is not None:
                self._backdrop.fade_out(MODAL_FADE_OUT_MS)

            anim = QPropertyAnimation(self, b"windowOpacity", self)
            anim.setDuration(MODAL_FADE_OUT_MS)
            anim.setStartValue(self.windowOpacity())
            anim.setEndValue(0.0)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            anim.finished.connect(self._finish_close_animation)
            self._fade_anim = anim
            anim.start()

        def _detach_resize_helper(self):
            helper = getattr(self, "_resize_helper", None)
            if helper is not None:
                app = QApplication.instance()
                if app is not None:
                    try:
                        app.removeEventFilter(helper)
                    except Exception:
                        pass
                try:
                    helper._window = None
                except Exception:
                    pass
                self._resize_helper = None

        def _release_resources(self):
            """Deterministically break animation/overlay/eventFilter references on close."""
            self._detach_resize_helper()
            anim = getattr(self, "_fade_anim", None)
            if anim is not None:
                try:
                    anim.stop()
                    anim.deleteLater()
                except Exception:
                    pass
                self._fade_anim = None
            bp = getattr(self, "_backdrop_parent", None)
            if bp is not None:
                try:
                    bp.removeEventFilter(self)
                except Exception:
                    pass
                self._backdrop_parent = None
            if self._backdrop is not None:
                try:
                    self._backdrop.cleanup()
                except Exception:
                    pass
                self._backdrop = None
            self._theme_spec = {}

        def _finish_close_animation(self):
            self._release_resources()
            super().done(self._pending_result if self._pending_result is not None else 0)

    class ThemedInfoDialog(ThemedModalDialog):
        """Frameless themed rich-text info dialog (About, Contributing, etc.) with dim backdrop & slow fade-out."""

        def __init__(
            self,
            title: str,
            html_content: str,
            theme_spec: dict,
            icon_path: str = "",
            parent=None,
            min_width: int = 480,
            max_height: int = 560,
        ):
            super().__init__(title=title, theme_spec=theme_spec, icon_path=icon_path, parent=parent)
            self.setMinimumWidth(min_width)

            scroll = QScrollArea(self)
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

            content_lbl = QLabel(html_content, self)
            content_lbl.setTextFormat(Qt.TextFormat.RichText)
            content_lbl.setWordWrap(True)
            content_lbl.setOpenExternalLinks(True)
            content_lbl.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextBrowserInteraction
                | Qt.TextInteractionFlag.TextSelectableByMouse
            )
            content_lbl.setStyleSheet("background: transparent; padding: 2px 4px;")
            scroll.setWidget(content_lbl)
            self.scroll_area = scroll
            self.content_label = content_lbl

            self.body_layout.addWidget(scroll, stretch=1)

            btn_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok, self)
            btn_box.accepted.connect(self.accept)
            self.body_layout.addWidget(btn_box)

            self.adjustSize()
            if self.height() > max_height:
                self.resize(max(min_width, self.width()), max_height)

    class TopMenuBackdropCoordinator(QObject):
        """Coordinates a lighter dim overlay below the title bar while any top menu is open."""

        def __init__(
            self,
            main_window,
            max_alpha: int = MENU_BACKDROP_ALPHA,
            fade_in_ms: int = MENU_FADE_IN_MS,
            fade_out_ms: int = MENU_DIM_FADE_OUT_MS,
        ):
            super().__init__(main_window)
            self._window = main_window
            self._max_alpha = max_alpha
            self._fade_in_ms = fade_in_ms
            self._fade_out_ms = fade_out_ms
            self._open_menus = set()
            self._overlay = None
            self._hide_timer = QTimer(self)
            self._hide_timer.setSingleShot(True)
            self._hide_timer.setInterval(35)
            self._hide_timer.timeout.connect(self._do_fade_out)

        def on_menu_shown(self, menu):
            self._hide_timer.stop()
            was_empty = len(self._open_menus) == 0
            self._open_menus.add(menu)
            if self._window is None or not self._window.isVisible():
                return
            if self._overlay is None:
                self._overlay = ModalBackdropOverlay(
                    self._window,
                    max_alpha=self._max_alpha,
                    top_offset=TITLEBAR_HEIGHT,
                    mouse_passthrough=True,
                )
            if was_empty or not self._overlay.isVisible() or self._overlay.opacity < 0.99:
                self._overlay.fade_in(self._fade_in_ms)

        def on_menu_hidden(self, menu):
            self._open_menus.discard(menu)
            if not self._open_menus:
                self._hide_timer.start()

        def _do_fade_out(self):
            if self._open_menus or self._overlay is None:
                return
            overlay = self._overlay
            overlay.fade_out(
                self._fade_out_ms,
                on_finished=lambda ov=overlay: self._hide_if_idle(ov),
            )

        def _hide_if_idle(self, overlay):
            if not self._open_menus and overlay is self._overlay:
                overlay.hide()

    class MenuFadeController(QObject):
        """Applies subtle translucency, fade-in, and optional window dimming whenever a QMenu opens."""

        def __init__(
            self,
            menu,
            target_opacity: float = MENU_TARGET_OPACITY,
            duration_ms: int = MENU_FADE_IN_MS,
            backdrop_coordinator=None,
        ):
            super().__init__(menu)
            self._menu = menu
            self._target_opacity = max(0.3, min(1.0, float(target_opacity)))
            self._duration_ms = max(1, int(duration_ms))
            self._backdrop = backdrop_coordinator
            self._anim = None
            menu.aboutToShow.connect(self._on_about_to_show)
            menu.aboutToHide.connect(self._on_about_to_hide)

        def _on_about_to_show(self):
            if self._backdrop is not None:
                self._backdrop.on_menu_shown(self._menu)
            if self._anim is not None:
                try:
                    self._anim.stop()
                except Exception:
                    pass
            self._menu.setWindowOpacity(0.0)
            anim = QPropertyAnimation(self._menu, b"windowOpacity", self)
            anim.setDuration(self._duration_ms)
            anim.setStartValue(0.0)
            anim.setEndValue(self._target_opacity)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._anim = anim
            anim.start()

        def _on_about_to_hide(self):
            if self._anim is not None:
                try:
                    self._anim.stop()
                except Exception:
                    pass
            if self._backdrop is not None:
                self._backdrop.on_menu_hidden(self._menu)

    def install_menu_fade(
        menu,
        target_opacity: float = MENU_TARGET_OPACITY,
        duration_ms: int = MENU_FADE_IN_MS,
        backdrop_coordinator=None,
    ):
        """Attach translucent fade-in (and optional window dim) to a QMenu (idempotent)."""
        if menu is None:
            return None
        if getattr(menu, "_brassfork_fade_ctrl", None) is None:
            menu._brassfork_fade_ctrl = MenuFadeController(
                menu,
                target_opacity=target_opacity,
                duration_ms=duration_ms,
                backdrop_coordinator=backdrop_coordinator,
            )
        return menu._brassfork_fade_ctrl

if _HAS_PYQT6:
    class _MorphOverlay(QWidget):
        """Zero-stretch frosted crossfade-morph overlay for silky maximize/restore transitions.

        Renders the before and after window snapshots at 1:1 native scale (never rubber-stretching
        text or buttons) over a subtle downscaled frosted-blur backdrop so the final frame is
        pixel-identical to the real window with zero pop and zero background bleed-through.
        """

        def __init__(self, before_pm: QPixmap, start_rect: QRect):
            super().__init__(
                None,
                Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.Tool
                | Qt.WindowType.WindowStaysOnTopHint
                | Qt.WindowType.WindowTransparentForInput,
            )
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
            self._before_pm = before_pm
            self._after_pm = None
            self._blur_pm = None
            self._start_rect = QRect(start_rect)
            self._end_rect = QRect(start_rect)
            self._progress = 0.0
            self.setGeometry(start_rect)

        def set_target(self, after_pm: QPixmap, end_rect: QRect):
            self._after_pm = after_pm
            self._end_rect = QRect(end_rect)
            # Precompute a tiny 1/6-scale frosted-blur pixmap once (~2 ms) for zero-cost motion blur
            bw = max(16, after_pm.width() // 6)
            bh = max(16, after_pm.height() // 6)
            self._blur_pm = after_pm.scaled(
                bw,
                bh,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )

        def _get_progress(self) -> float:
            return self._progress

        def _set_progress(self, value: float):
            t = max(0.0, min(1.0, float(value)))
            self._progress = t
            sr = self._start_rect
            er = self._end_rect
            cur = QRect(
                round(sr.x() + (er.x() - sr.x()) * t),
                round(sr.y() + (er.y() - sr.y()) * t),
                round(sr.width() + (er.width() - sr.width()) * t),
                round(sr.height() + (er.height() - sr.height()) * t),
            )
            self.setGeometry(cur)
            self.update()

        progress = pyqtProperty(float, _get_progress, _set_progress)

        def paintEvent(self, _event):
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            rect = self.rect()
            t = self._progress

            # 1. Frosted motion backdrop guarantees zero empty corners while resizing
            if self._blur_pm is not None and not self._blur_pm.isNull():
                painter.drawPixmap(rect, self._blur_pm)
            elif self._before_pm is not None and not self._before_pm.isNull():
                painter.drawPixmap(rect, self._before_pm)

            # 2. Before snapshot fades out at 1:1 native scale (no rubber-sheet stretch)
            if self._before_pm is not None and not self._before_pm.isNull() and t < 0.7:
                alpha_before = max(0.0, 1.0 - (t / 0.7))
                painter.setOpacity(alpha_before)
                painter.drawPixmap(0, 0, self._before_pm)

            # 3. After snapshot fades in at crisp 1:1 native scale -> pixel-identical at t=1.0
            if self._after_pm is not None and not self._after_pm.isNull():
                alpha_after = min(1.0, t * 1.15)
                painter.setOpacity(alpha_after)
                painter.drawPixmap(0, 0, self._after_pm)

            # 4. Subtle frosted motion-blur veil peaking mid-flight (0.0 at t=0 and t=1)
            if self._blur_pm is not None and not self._blur_pm.isNull():
                veil = math.sin(math.pi * t) * 0.26
                if veil > 0.01:
                    painter.setOpacity(veil)
                    painter.drawPixmap(rect, self._blur_pm)

            painter.end()

    class WindowAnimator(QObject):
        """Pure-Qt silky window animations (zero Win32 hooks, zero per-frame relayouts).

        - Cold boot: snappy frame-0-visible fade-in.
        - Minimize & restore: keeps windowOpacity at 0.0 while minimized/hidden so Windows DWM
          never flashes the window at full opacity for 1 frame before the restore glide plays.
        - Maximize & restore: 1:1 frosted crossfade-morph between before/after snapshots so
          there is zero text stretching, zero layout pop, and zero background bleed-through.
        - Close & close-to-tray: smooth fade + downward glide.
        """

        def __init__(self, window):
            super().__init__(window)
            self._window = window
            self._active_anim = None
            self._zoom_overlay = None
            self._closing_done = False
            self._closing_running = False
            self._hide_running = False
            self._normal_geom = None
            self._restored_pos = None
            self.is_suppressing_state_change = False

        def _cleanup_overlay(self):
            if self._zoom_overlay is not None:
                try:
                    self._zoom_overlay.hide()
                    self._zoom_overlay.close()
                    self._zoom_overlay.deleteLater()
                except Exception:
                    pass
                self._zoom_overlay = None

        def _stop_active(self):
            if self._active_anim is not None:
                try:
                    self._active_anim.stop()
                except Exception:
                    pass
                self._active_anim = None
            self._cleanup_overlay()

        def _run_fade_slide(
            self,
            start_opacity: float,
            end_opacity: float,
            duration_ms: int,
            easing,
            dy: int = 0,
            target_pos=None,
            on_finished=None,
        ):
            self._stop_active()
            win = self._window
            win.setWindowOpacity(start_opacity)

            fade = QPropertyAnimation(win, b"windowOpacity", self)
            fade.setDuration(duration_ms)
            fade.setStartValue(start_opacity)
            fade.setEndValue(end_opacity)
            fade.setEasingCurve(easing)

            if dy != 0 and not win.isMaximized():
                base_pos = QPoint(target_pos) if target_pos is not None else QPoint(win.pos())
                slide = QPropertyAnimation(win, b"pos", self)
                slide.setDuration(duration_ms)
                if start_opacity < end_opacity:
                    start_pt = QPoint(base_pos.x(), base_pos.y() + dy)
                    win.move(start_pt)
                    slide.setStartValue(start_pt)
                    slide.setEndValue(base_pos)
                else:
                    slide.setStartValue(base_pos)
                    slide.setEndValue(QPoint(base_pos.x(), base_pos.y() + dy))
                slide.setEasingCurve(easing)

                group = QParallelAnimationGroup(self)
                group.addAnimation(fade)
                group.addAnimation(slide)
                anim = group
            else:
                base_pos = None
                anim = fade

            if on_finished is not None:
                anim.finished.connect(lambda: on_finished(base_pos))
            self._active_anim = anim
            anim.start()

        def animate_open(self, duration_ms: int = 90):
            """Snappy frame-0-visible fade-in for cold boot."""
            self._run_fade_slide(0.35, 1.0, duration_ms, QEasingCurve.Type.OutQuint, dy=0)

        def animate_restore(self, duration_ms: int = 165):
            """Zero-flash, silky OutQuart fade + subtle upward glide when restoring."""
            target_pos = self._restored_pos
            self._restored_pos = None
            self._run_fade_slide(
                0.0,
                1.0,
                duration_ms,
                QEasingCurve.Type.OutQuart,
                dy=12,
                target_pos=target_pos,
            )

        def animate_minimize(self, duration_ms: int = 150):
            """Smooth fade + downward glide; leaves opacity at 0.0 so restore never flashes."""
            if self._window.isMinimized():
                return
            self._restored_pos = None if self._window.isMaximized() else QPoint(self._window.pos())

            def _finish(_base_pos):
                self._window.showMinimized()

            self._run_fade_slide(
                self._window.windowOpacity(),
                0.0,
                duration_ms,
                QEasingCurve.Type.InQuart,
                dy=14,
                on_finished=_finish,
            )

        def animate_toggle_maximize(self, duration_ms: int = 160):
            """Zero-stretch frosted crossfade-morph for maximize and restore."""
            self._stop_active()
            win = self._window
            screen = win.screen() or QApplication.primaryScreen()
            if screen is None:
                win.showNormal() if win.isMaximized() else win.showMaximized()
                return

            avail = screen.availableGeometry()
            was_max = win.isMaximized()
            start_rect = QRect(win.geometry())
            if was_max:
                end_rect = (
                    QRect(self._normal_geom)
                    if (self._normal_geom is not None and self._normal_geom.isValid())
                    else QRect(
                        avail.x() + max(0, (avail.width() - 1000) // 2),
                        avail.y() + max(0, (avail.height() - 650) // 2),
                        min(1000, avail.width()),
                        min(650, avail.height()),
                    )
                )
            else:
                self._normal_geom = QRect(start_rect)
                end_rect = QRect(avail)

            # 1. Capture before-snapshot and paint overlay immediately (zero background gap)
            before_pm = win.grab()
            overlay = _MorphOverlay(before_pm, start_rect)
            self._zoom_overlay = overlay
            overlay.show()
            overlay.repaint()
            QApplication.processEvents()

            # 2. Resize real window once invisibly underneath and capture crisp after-snapshot
            self.is_suppressing_state_change = True
            try:
                win.setWindowOpacity(0.0)
                if was_max:
                    win.showNormal()
                    win.setGeometry(end_rect)
                else:
                    win.showMaximized()
                QApplication.processEvents()
                actual_end = QRect(win.geometry())
                after_pm = win.grab()
            finally:
                self.is_suppressing_state_change = False

            overlay.set_target(after_pm, actual_end)

            # 3. Animate frosted 1:1 crossfade-morph from start_rect -> actual_end
            anim = QPropertyAnimation(overlay, b"progress", self)
            anim.setDuration(duration_ms)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.Type.OutQuart)

            def _finish_morph():
                # Reveal pixel-identical resized window underneath, then remove overlay 1 frame later
                win.setWindowOpacity(1.0)
                win.update()
                QTimer.singleShot(16, self._cleanup_overlay)

            anim.finished.connect(_finish_morph)
            self._active_anim = anim
            anim.start()

        def animate_hide_to_tray(self, on_hidden, duration_ms: int = 145):
            """Smooth fade + glide to tray; keeps opacity at 0.0 so tray restore never flashes."""
            if self._hide_running:
                return
            self._hide_running = True
            self._restored_pos = None if self._window.isMaximized() else QPoint(self._window.pos())

            def _finish(_base_pos):
                self._hide_running = False
                if on_hidden is not None:
                    on_hidden()

            self._run_fade_slide(
                self._window.windowOpacity(),
                0.0,
                duration_ms,
                QEasingCurve.Type.InQuart,
                dy=12,
                on_finished=_finish,
            )

        def intercept_close(self, duration_ms: int = 150) -> bool:
            """Return True if close should pause for a smooth fade-out, False to close immediately."""
            if self._closing_done:
                return False
            if self._closing_running:
                return True
            self._closing_running = True

            def _finish_close(_base_pos):
                self._closing_done = True
                self._closing_running = False
                self._window.close()

            self._run_fade_slide(
                self._window.windowOpacity(),
                0.0,
                duration_ms,
                QEasingCurve.Type.InQuart,
                dy=12,
                on_finished=_finish_close,
            )
            return True
else:
    WindowAnimator = None
