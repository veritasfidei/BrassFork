"""Custom frameless integrated title bar for BrassFork.

Replaces the native Windows title bar with a sleek GitHub Desktop-style unified
bar combining the BrassFork icon, integrated QMenuBar, draggable empty space,
and custom vector Minimize / Maximize / Close controls painted over a soft
theme-matched gradient.
"""

from theme_manager import parse_color_rgba

try:
    from PyQt6.QtCore import QEvent, QObject, QPoint, Qt
    from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QPen, QPixmap
    from PyQt6.QtWidgets import (
        QHBoxLayout,
        QLabel,
        QMenuBar,
        QPushButton,
        QSizePolicy,
        QWidget,
    )
    _HAS_PYQT6 = True
except ImportError:
    _HAS_PYQT6 = False


TITLEBAR_HEIGHT = 34
RESIZE_MARGIN = 6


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

            self.setFixedSize(46, TITLEBAR_HEIGHT)
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.setFlat(True)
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

            layout.addWidget(self.min_btn)
            layout.addWidget(self.max_btn)
            layout.addWidget(self.close_btn)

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

        def apply_theme_spec(self, spec: dict):
            self._palette = compute_titlebar_palette(spec)
            self.min_btn.set_palette_data(self._palette)
            self.max_btn.set_palette_data(self._palette)
            self.close_btn.set_palette_data(self._palette)

            self.menu_bar.setStyleSheet(
                f"""
                QMenuBar#integratedMenuBar {{
                    background: transparent;
                    border: none;
                    color: {self._palette['menu_text']};
                    padding: 0px 2px;
                    spacing: 2px;
                }}
                QMenuBar#integratedMenuBar::item {{
                    background: transparent;
                    padding: 6px 10px;
                    margin: 2px 0px;
                    border-radius: 4px;
                    color: {self._palette['menu_text']};
                }}
                QMenuBar#integratedMenuBar::item:selected,
                QMenuBar#integratedMenuBar::item:pressed {{
                    background-color: {self._palette['menu_hover_bg']};
                    color: {self._palette['menu_hover_text']};
                }}
                """
            )
            self.update()

        def sync_maximized_state(self, is_maximized: bool):
            self.max_btn.set_maximized(is_maximized)

        def _on_minimize(self):
            if self._window is not None:
                self._window.showMinimized()

        def _on_toggle_maximize(self):
            if self._window is None:
                return
            if self._window.isMaximized():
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

    class FramelessResizeHelper(QObject):
        """Provides smooth 8-direction edge/corner resizing for a frameless window."""

        def __init__(self, window, margin: int = RESIZE_MARGIN):
            super().__init__(window)
            self._window = window
            self._margin = margin
            self._cursor_overridden = False

        def _edges_at(self, local_pos: QPoint):
            if self._window.isMaximized() or self._window.isFullScreen():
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
            if self._window is None or not self._window.isVisible():
                return False
            etype = event.type()
            if etype not in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress, QEvent.Type.HoverMove):
                return False

            if not isinstance(obj, QWidget) or obj.window() is not self._window:
                return False

            # Never hijack clicks/hovers on the Minimize / Maximize / Close buttons
            if isinstance(obj, _WindowControlButton):
                if self._cursor_overridden:
                    self._window.unsetCursor()
                    self._cursor_overridden = False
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
                elif self._cursor_overridden:
                    self._window.unsetCursor()
                    self._cursor_overridden = False
                return False

            if etype == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                if edges != Qt.Edge(0):
                    handle = self._window.windowHandle()
                    if handle is not None and handle.startSystemResize(edges):
                        return True
            return False
