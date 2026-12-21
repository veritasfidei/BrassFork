"""Fluid, theme-native qBittorrent-grade Torrent Inspector drawer for BrassFork.

Provides live General (with piece progress bar + per-torrent limits & flags),
Trackers, Peers, Content (live file priority control), and HTTP Sources (web seeds)
management directly inside the main window's queue splitter.
"""

from typing import Any, Callable, Dict, List, Optional


def format_bytes_human(num_bytes: float) -> str:
    val = max(0.0, float(num_bytes or 0.0))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024.0 or unit == "TB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return "0 B"


def format_speed_human(bps: float) -> str:
    val = max(0.0, float(bps or 0.0))
    if val <= 0.0:
        return "0 B/s"
    return f"{format_bytes_human(val)}/s"


def format_duration_human(seconds: int) -> str:
    sec = max(0, int(seconds or 0))
    if sec < 60:
        return f"{sec}s"
    mins, s = divmod(sec, 60)
    if mins < 60:
        return f"{mins}m {s}s"
    hrs, m = divmod(mins, 60)
    if hrs < 24:
        return f"{hrs}h {m}m"
    days, h = divmod(hrs, 24)
    return f"{days}d {h}h"


PRIORITY_LABELS = {
    0: "Do Not Download",
    1: "Low",
    2: "Low",
    3: "Low",
    4: "Normal",
    5: "Normal",
    6: "High",
    7: "Maximum",
}


def priority_to_label(prio: int) -> str:
    return PRIORITY_LABELS.get(int(prio), "Normal")

class SwarmHistoryBuffer:
    """Rolling per-torrent time-series buffer for Speed (DL/UL MB/s) and Swarm (Seeds/Peers)."""

    def __init__(self, max_points: int = 90):
        self.max_points = max(10, int(max_points))
        self._series: Dict[str, List[Dict[str, float]]] = {}

    def record(self, uid: str, dl_bps: float, ul_bps: float, seeds: int, peers: int) -> None:
        if not uid:
            return
        buf = self._series.setdefault(uid, [])
        buf.append({
            "dl_mb": max(0.0, float(dl_bps or 0.0)) / (1024.0 * 1024.0),
            "ul_mb": max(0.0, float(ul_bps or 0.0)) / (1024.0 * 1024.0),
            "seeds": float(max(0, int(seeds or 0))),
            "peers": float(max(0, int(peers or 0))),
        })
        if len(buf) > self.max_points:
            del buf[:-self.max_points]

    def get_samples(self, uid: str) -> List[Dict[str, float]]:
        return list(self._series.get(uid, ()))

    def clear(self, uid: Optional[str] = None) -> None:
        if uid is None:
            self._series.clear()
        else:
            self._series.pop(uid, None)



try:
    from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QRectF
    from PyQt6.QtGui import QAction, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
    from PyQt6.QtWidgets import (
        QAbstractItemView,
        QApplication,
        QCheckBox,
        QFileDialog,
        QFrame,
        QGridLayout,
        QHBoxLayout,
        QHeaderView,
        QInputDialog,
        QLabel,
        QMenu,
        QMessageBox,
        QPushButton,
        QScrollArea,
        QComboBox,
        QDoubleSpinBox,
        QSpinBox,
        QTabBar,
        QTabWidget,
        QTreeWidget,
        QTreeWidgetItem,
        QVBoxLayout,
        QWidget,
    )
    from title_bar import dispose_dialog

    _HAS_PYQT6 = True
except Exception:
    _HAS_PYQT6 = False


if _HAS_PYQT6:

    TORRENT_TAB_SPECS = (
        ("torrent_general", "General"),
        ("torrent_graph", "Graph"),
        ("torrent_trackers", "Trackers"),
        ("torrent_peers", "Peers"),
        ("torrent_content", "Content"),
        ("torrent_webseeds", "HTTP Sources"),
    )

    class DetachableTabBar(QTabBar):
        """TabBar supporting right-click pop-out and drag-to-detach in Customize Layout mode."""

        tab_popout_requested = pyqtSignal(int, object)

        def __init__(self, parent=None):
            super().__init__(parent)
            self._drag_start_pos = None
            self._drag_tab_index = -1
            self._customize_mode = False
            self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.customContextMenuRequested.connect(self._on_context_menu)

        def set_customize_mode(self, enabled: bool) -> None:
            self._customize_mode = bool(enabled)

        def _on_context_menu(self, pos):
            idx = self.tabAt(pos)
            if idx < 0:
                return
            tab_name = self.tabText(idx)
            gpos = self.mapToGlobal(pos)
            menu = QMenu(self)
            act = QAction(f"Pop Out '{tab_name}' to Separate Panel", menu)
            act.triggered.connect(lambda _c=False, i=idx, gp=gpos: self.tab_popout_requested.emit(i, gp))
            menu.addAction(act)
            try:
                menu.exec(gpos)
            finally:
                dispose_dialog(menu)

        def mousePressEvent(self, event):
            if event.button() == Qt.MouseButton.LeftButton:
                self._drag_start_pos = event.position().toPoint()
                self._drag_tab_index = self.tabAt(self._drag_start_pos)
            super().mousePressEvent(event)

        def mouseMoveEvent(self, event):
            if (
                self._drag_start_pos is not None
                and self._drag_tab_index >= 0
                and (event.buttons() & Qt.MouseButton.LeftButton)
            ):
                cur = event.position().toPoint()
                dy = abs(cur.y() - self._drag_start_pos.y())
                dx = abs(cur.x() - self._drag_start_pos.x())
                threshold = 18 if self._customize_mode else 34
                if dy >= threshold or (self._customize_mode and dx >= 42 and dy >= 10):
                    idx = self._drag_tab_index
                    self._drag_start_pos = None
                    self._drag_tab_index = -1
                    self.tab_popout_requested.emit(idx, event.globalPosition().toPoint())
                    return
            super().mouseMoveEvent(event)

        def mouseReleaseEvent(self, event):
            self._drag_start_pos = None
            self._drag_tab_index = -1
            super().mouseReleaseEvent(event)

    class PieceProgressBar(QWidget):
        """Compact custom-painted piece completion bar (like qBittorrent's Pieces bar)."""

        popout_requested = pyqtSignal()

        def __init__(self, parent=None, expandable: bool = False):
            super().__init__(parent)
            self._bins: List[float] = []
            self._fallback_pct: float = 0.0
            self._accent = QColor("#d4a24c")
            self._expandable = bool(expandable)
            if self._expandable:
                self.setMinimumHeight(24)
            else:
                self.setFixedHeight(14)
                self.setCursor(Qt.CursorShape.PointingHandCursor)
                self.setToolTip("Double-click or right-click to pop out the Pieces Bar into its own window.")
                self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                self.customContextMenuRequested.connect(self._on_context_menu)

        def _on_context_menu(self, pos):
            menu = QMenu(self)
            act = QAction("Pop Out Pieces Bar to Separate Window", menu)
            act.triggered.connect(lambda: self.popout_requested.emit())
            menu.addAction(act)
            try:
                menu.exec(self.mapToGlobal(pos))
            finally:
                dispose_dialog(menu)

        def mouseDoubleClickEvent(self, event):
            if not self._expandable and event.button() == Qt.MouseButton.LeftButton:
                self.popout_requested.emit()
                event.accept()
                return
            super().mouseDoubleClickEvent(event)

        def set_bins(self, bins: List[float], fallback_pct: float = 0.0, accent_hex: str = "") -> None:
            self._bins = list(bins or [])
            self._fallback_pct = max(0.0, min(100.0, float(fallback_pct or 0.0)))
            if accent_hex:
                c = QColor(accent_hex)
                if c.isValid():
                    self._accent = c
            self.update()

        def paintEvent(self, event):
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            rect = QRectF(0.5, 0.5, max(1.0, self.width() - 1.0), max(1.0, self.height() - 1.0))
            clip = QPainterPath()
            clip.addRoundedRect(rect, 4.0, 4.0)
            p.setClipPath(clip)

            # Track background
            p.fillRect(rect, QColor(128, 128, 128, 38))

            if self._bins:
                n = len(self._bins)
                bw = rect.width() / float(n)
                for idx, frac in enumerate(self._bins):
                    if frac <= 0.0:
                        continue
                    c = QColor(self._accent)
                    c.setAlpha(int(75 + 180 * min(1.0, max(0.0, frac))))
                    x = rect.left() + idx * bw
                    p.fillRect(QRectF(x, rect.top(), bw + 0.6, rect.height()), c)
            elif self._fallback_pct > 0.0:
                fill_w = rect.width() * (self._fallback_pct / 100.0)
                p.fillRect(QRectF(rect.left(), rect.top(), fill_w, rect.height()), self._accent)

            p.setClipping(False)
            p.setPen(QColor(160, 160, 160, 70))
            p.drawRoundedRect(rect, 4.0, 4.0)
            p.end()

    class SwarmActivityGraph(QWidget):
        """Dual-band live graph plotting Download/Upload Speed (top) and Seeders/Peers (bottom)."""

        def __init__(self, parent=None):
            super().__init__(parent)
            self._samples: List[Dict[str, float]] = []
            self._accent = QColor("#d4a24c")
            self.setMinimumHeight(130)

        def set_samples(self, samples: List[Dict[str, float]], accent_hex: str = "") -> None:
            self._samples = list(samples or [])
            if accent_hex:
                c = QColor(accent_hex)
                if c.isValid():
                    self._accent = c
            self.update()

        def _draw_series(self, p: QPainter, rect: QRectF, values: List[float], max_val: float, color: QColor, fill: bool = False):
            if not values:
                return
            n = len(values)
            span = max(1, n - 1)
            path = QPainterPath()
            for i, v in enumerate(values):
                x = rect.left() + (rect.width() * i / float(span)) if n > 1 else rect.right()
                y = rect.bottom() - (rect.height() * min(1.0, max(0.0, v / max_val)))
                if i == 0:
                    path.moveTo(x, y)
                else:
                    path.lineTo(x, y)
            if fill and n > 1:
                fill_path = QPainterPath(path)
                fill_path.lineTo(rect.right(), rect.bottom())
                fill_path.lineTo(rect.left(), rect.bottom())
                fill_path.closeSubpath()
                grad = QLinearGradient(rect.left(), rect.top(), rect.left(), rect.bottom())
                top_c = QColor(color)
                top_c.setAlpha(68)
                bot_c = QColor(color)
                bot_c.setAlpha(6)
                grad.setColorAt(0.0, top_c)
                grad.setColorAt(1.0, bot_c)
                p.fillPath(fill_path, grad)
            pen = QPen(color, 1.8)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.drawPath(path)

        def paintEvent(self, event):
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            w = float(self.width())
            h = float(self.height())
            if w < 40 or h < 40:
                p.end()
                return

            pad_l, pad_r, pad_t, pad_b, gap = 8.0, 8.0, 6.0, 6.0, 10.0
            band_h = max(28.0, (h - pad_t - pad_b - gap) / 2.0)
            speed_rect = QRectF(pad_l, pad_t, w - pad_l - pad_r, band_h)
            swarm_rect = QRectF(pad_l, pad_t + band_h + gap, w - pad_l - pad_r, band_h)

            font = QFont(self.font())
            font.setPointSize(8)
            p.setFont(font)

            for r in (speed_rect, swarm_rect):
                p.setPen(QColor(150, 150, 150, 55))
                p.setBrush(QColor(128, 128, 128, 22))
                p.drawRoundedRect(r, 6.0, 6.0)
                # Subtle horizontal midline
                mid_y = r.top() + r.height() * 0.5
                grid_pen = QPen(QColor(150, 150, 150, 35), 1.0, Qt.PenStyle.DashLine)
                p.setPen(grid_pen)
                p.drawLine(int(r.left() + 4), int(mid_y), int(r.right() - 4), int(mid_y))

            dl_vals = [s["dl_mb"] for s in self._samples]
            ul_vals = [s["ul_mb"] for s in self._samples]
            sd_vals = [s["seeds"] for s in self._samples]
            pr_vals = [s["peers"] for s in self._samples]

            max_spd = max(0.5, max(dl_vals or [0.0]), max(ul_vals or [0.0]))
            max_swm = max(5.0, max(sd_vals or [0.0]), max(pr_vals or [0.0]))

            inner_spd = speed_rect.adjusted(4, 16, -4, -4)
            inner_swm = swarm_rect.adjusted(4, 16, -4, -4)

            c_dl = QColor("#38bdf8")   # Sky blue: Download
            c_ul = QColor("#a78bfa")   # Violet: Upload
            c_sd = QColor("#4ade80")   # Emerald: Seeders
            c_pr = QColor(self._accent)  # Theme accent: Peers

            self._draw_series(p, inner_spd, dl_vals, max_spd, c_dl, fill=True)
            self._draw_series(p, inner_spd, ul_vals, max_spd, c_ul, fill=False)
            self._draw_series(p, inner_swm, pr_vals, max_swm, c_pr, fill=True)
            self._draw_series(p, inner_swm, sd_vals, max_swm, c_sd, fill=False)

            cur_dl = dl_vals[-1] if dl_vals else 0.0
            cur_ul = ul_vals[-1] if ul_vals else 0.0
            cur_sd = int(sd_vals[-1]) if sd_vals else 0
            cur_pr = int(pr_vals[-1]) if pr_vals else 0

            p.setPen(c_dl)
            p.drawText(int(speed_rect.left() + 8), int(speed_rect.top() + 12), f"↓ DL {cur_dl:.2f} MB/s")
            p.setPen(c_ul)
            p.drawText(int(speed_rect.left() + 125), int(speed_rect.top() + 12), f"↑ UL {cur_ul:.2f} MB/s")
            p.setPen(QColor(175, 175, 175, 190))
            p.drawText(int(speed_rect.right() - 88), int(speed_rect.top() + 12), f"Peak {max_spd:.1f} MB/s")

            p.setPen(c_sd)
            p.drawText(int(swarm_rect.left() + 8), int(swarm_rect.top() + 12), f"● Seeds {cur_sd}")
            p.setPen(c_pr)
            p.drawText(int(swarm_rect.left() + 100), int(swarm_rect.top() + 12), f"● Peers {cur_pr}")
            p.setPen(QColor(175, 175, 175, 190))
            p.drawText(int(swarm_rect.right() - 88), int(swarm_rect.top() + 12), f"Max {int(max_swm)} peers")

            if not self._samples:
                p.setPen(QColor(160, 160, 160, 150))
                p.drawText(speed_rect, Qt.AlignmentFlag.AlignCenter, "Select an active torrent to plot speed & peers")

            p.end()



    class StandalonePieceMapPanel(QFrame):
        """Standalone dockable / pop-out Pieces Bar panel fed live by TorrentInspectorPanel."""

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setObjectName("bentoCard")
            lay = QVBoxLayout(self)
            lay.setContentsMargins(10, 8, 10, 8)
            lay.setSpacing(6)
            top = QHBoxLayout()
            top.setSpacing(8)
            self.name_lbl = QLabel("Select a torrent in the queue")
            self.name_lbl.setStyleSheet("font-weight: 600; background: transparent;")
            top.addWidget(self.name_lbl, stretch=1)
            self.summary_lbl = QLabel("0.0%")
            self.summary_lbl.setStyleSheet("font-size: 11px; opacity: 0.85; background: transparent;")
            top.addWidget(self.summary_lbl)
            lay.addLayout(top)
            self.piece_bar = PieceProgressBar(self, expandable=True)
            lay.addWidget(self.piece_bar, stretch=1)

        def update_pieces(self, name: str, bins: List[float], pct: float, summary: str, accent_hex: str) -> None:
            self.name_lbl.setText(name or "Torrent")
            self.summary_lbl.setText(summary or f"{pct:.1f}%")
            self.piece_bar.set_bins(bins, pct, accent_hex)

    class TorrentInspectorPanel(QFrame):
        """Fluid bottom drawer for inspecting and managing the selected BitTorrent task."""

        closed_by_user = pyqtSignal()
        pieces_popout_requested = pyqtSignal()
        tab_popout_requested = pyqtSignal(str, object)

        def __init__(
            self,
            get_engine_cb: Callable[[], Any],
            get_accent_cb: Optional[Callable[[], str]] = None,
            on_task_mutated_cb: Optional[Callable[[], None]] = None,
            parent=None,
        ):
            super().__init__(parent)
            self.setObjectName("bentoCard")
            self._get_engine = get_engine_cb
            self._get_accent = get_accent_cb or (lambda: "#d4a24c")
            self._on_task_mutated = on_task_mutated_cb
            self._task: Any = None
            self._last_task_uid: str = ""
            self._syncing_controls = False

            root = QVBoxLayout(self)
            root.setContentsMargins(10, 8, 10, 8)
            root.setSpacing(6)

            # --- Compact Header Bar ---
            hdr = QHBoxLayout()
            hdr.setSpacing(8)
            self._history = SwarmHistoryBuffer(max_points=90)
            self.title_lbl = QLabel("TORRENT DETAILS")
            self.title_lbl.setObjectName("sectionTitle")
            hdr.addWidget(self.title_lbl)

            self.name_lbl = QLabel("Select a torrent in the queue to inspect")
            self.name_lbl.setStyleSheet("font-weight: 600; background: transparent;")
            hdr.addWidget(self.name_lbl, stretch=1)

            self.state_badge = QLabel("")
            self.state_badge.setStyleSheet("font-size: 11px; opacity: 0.85; background: transparent;")
            hdr.addWidget(self.state_badge)

            self.btn_reannounce = QPushButton("Reannounce")
            self.btn_reannounce.setToolTip("Ask all trackers and DHT for fresh peers right now.")
            self.btn_reannounce.clicked.connect(self._on_force_reannounce)
            hdr.addWidget(self.btn_reannounce)

            self.btn_recheck = QPushButton("Recheck")
            self.btn_recheck.setToolTip("Verify all downloaded files on disk to check for missing or damaged data.")
            self.btn_recheck.clicked.connect(self._on_force_recheck)
            hdr.addWidget(self.btn_recheck)

            self.btn_copy_magnet = QPushButton("Copy Magnet")
            self.btn_copy_magnet.setToolTip("Copy this torrent's magnet link to the clipboard.")
            self.btn_copy_magnet.clicked.connect(self._on_copy_magnet)
            hdr.addWidget(self.btn_copy_magnet)

            self.btn_close = QPushButton("×")
            self.btn_close.setFixedWidth(26)
            self.btn_close.setToolTip("Hide Torrent Details Panel")
            self.btn_close.clicked.connect(self._on_close_clicked)
            self.btn_close.setVisible(False)
            hdr.addWidget(self.btn_close)

            root.addLayout(hdr)

            # --- 6-Tab Inspector (with detachable tabs) ---
            self._tab_widgets: Dict[str, QWidget] = {}
            self._tab_titles: Dict[str, str] = {pid: title for pid, title in TORRENT_TAB_SPECS}
            self._detached_tab_ids: set = set()
            self._external_pieces_panel = None
            self._external_visible_cb = None

            self.tabs = QTabWidget(self)
            self._tab_bar = DetachableTabBar(self.tabs)
            self._tab_bar.tab_popout_requested.connect(self._on_tab_bar_popout)
            self.tabs.setTabBar(self._tab_bar)
            root.addWidget(self.tabs, stretch=1)

            self._tab_built: set = set()
            self._tab_builders = {
                "torrent_graph": self._populate_swarm_graph_tab_ui,
                "torrent_trackers": self._populate_trackers_tab_ui,
                "torrent_peers": self._populate_peers_tab_ui,
                "torrent_content": self._populate_content_tab_ui,
                "torrent_webseeds": self._populate_webseeds_tab_ui,
            }
            self._build_general_tab()
            self._tab_built.add("torrent_general")
            for _sub_pid, _sub_title in (
                ("torrent_graph", "Graph"),
                ("torrent_trackers", "Trackers"),
                ("torrent_peers", "Peers"),
                ("torrent_content", "Content"),
                ("torrent_webseeds", "HTTP Sources"),
            ):
                _placeholder = QWidget()
                if _sub_pid == "torrent_graph":
                    _placeholder.setStyleSheet("background: transparent;")
                self._tab_widgets[_sub_pid] = _placeholder
                self.tabs.addTab(_placeholder, _sub_title)
            self.piece_bar.popout_requested.connect(self.pieces_popout_requested.emit)
            self.tabs.currentChanged.connect(self._on_tab_changed)

            # Live 1-second refresh timer (only runs while visible and bound to a torrent)
            self._refresh_timer = QTimer(self)
            self._refresh_timer.setInterval(1000)
            self._refresh_timer.timeout.connect(self.refresh_now)

        # ------------------------------------------------------------------
        # Tab Builders
        # ------------------------------------------------------------------
        def _build_general_tab(self):
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            wrap = QWidget()
            wrap.setStyleSheet("background: transparent;")
            lay = QVBoxLayout(wrap)
            lay.setContentsMargins(6, 6, 6, 6)
            lay.setSpacing(8)

            # Piece progress bar row
            p_row = QHBoxLayout()
            p_lbl = QLabel("Pieces:")
            p_lbl.setStyleSheet("font-weight: 600; background: transparent;")
            p_row.addWidget(p_lbl)
            self.piece_bar = PieceProgressBar()
            p_row.addWidget(self.piece_bar, stretch=1)
            self.piece_summary_lbl = QLabel("—")
            self.piece_summary_lbl.setStyleSheet("font-size: 11px; background: transparent;")
            p_row.addWidget(self.piece_summary_lbl)
            lay.addLayout(p_row)

            # Transfer & Info Grid
            grid = QGridLayout()
            grid.setHorizontalSpacing(14)
            grid.setVerticalSpacing(4)
            self._gen_vals: Dict[str, QLabel] = {}
            fields = [
                ("downloaded", "Downloaded:"), ("uploaded", "Uploaded:"),
                ("down_speed", "Down Speed:"), ("up_speed", "Up Speed:"),
                ("ratio", "Share Ratio:"), ("availability", "Availability:"),
                ("seeds", "Seeds:"), ("peers", "Peers:"),
                ("active_time", "Time Active:"), ("wasted", "Wasted:"),
                ("info_hash", "Info Hash:"), ("save_path", "Save Path:"),
                ("creator", "Created By:"), ("comment", "Comment:"),
            ]
            for idx, (key, title) in enumerate(fields):
                r = idx // 2
                c = (idx % 2) * 2
                k_lbl = QLabel(title)
                k_lbl.setStyleSheet("font-weight: 600; opacity: 0.85; background: transparent;")
                v_lbl = QLabel("—")
                v_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                v_lbl.setStyleSheet("background: transparent;")
                grid.addWidget(k_lbl, r, c)
                grid.addWidget(v_lbl, r, c + 1)
                self._gen_vals[key] = v_lbl
            grid.setColumnStretch(1, 1)
            grid.setColumnStretch(3, 1)
            lay.addLayout(grid)

            # Per-torrent flags & rate limits bar
            ctrl_row = QHBoxLayout()
            ctrl_row.setSpacing(10)

            self.chk_sequential = QCheckBox("Sequential Download")
            self.chk_sequential.setToolTip("Download pieces in order from start to finish so media files can be played while downloading.")
            self.chk_sequential.toggled.connect(self._on_toggle_sequential)
            ctrl_row.addWidget(self.chk_sequential)

            self.chk_first_last = QCheckBox("Prioritize Start and End (Media Preview)")
            self.chk_first_last.setToolTip(
                "Download the beginning and end of each file first so video or audio files can be previewed while still downloading."
            )
            self.chk_first_last.toggled.connect(self._on_toggle_first_last)
            ctrl_row.addWidget(self.chk_first_last)

            self.chk_super_seed = QCheckBox("Super-Seeding")
            self.chk_super_seed.setToolTip("Initial-seeding mode that sends each piece once to different peers to distribute new torrents faster when you are the only seed.")
            self.chk_super_seed.toggled.connect(self._on_toggle_super_seeding)
            ctrl_row.addWidget(self.chk_super_seed)

            ctrl_row.addStretch(1)

            ctrl_row.addWidget(QLabel("Down Limit:"))
            self.spin_dl_limit = QSpinBox()
            self.spin_dl_limit.setRange(0, 1_000_000)
            self.spin_dl_limit.setSuffix(" KB/s")
            self.spin_dl_limit.setSpecialValueText("Unlimited")
            self.spin_dl_limit.setToolTip("Limit download speed for this torrent in KB/s. Set to 0 for unlimited, then click Apply.")
            self.spin_dl_limit.setFixedWidth(105)
            ctrl_row.addWidget(self.spin_dl_limit)

            ctrl_row.addWidget(QLabel("Up Limit:"))
            self.spin_ul_limit = QSpinBox()
            self.spin_ul_limit.setRange(0, 1_000_000)
            self.spin_ul_limit.setSuffix(" KB/s")
            self.spin_ul_limit.setSpecialValueText("Unlimited")
            self.spin_ul_limit.setToolTip("Limit upload speed for this torrent in KB/s. Set to 0 for unlimited, then click Apply.")
            self.spin_ul_limit.setFixedWidth(105)
            ctrl_row.addWidget(self.spin_ul_limit)

            ctrl_row.addWidget(QLabel("Seed Ratio:"))
            self.combo_ratio_mode = QComboBox()
            self.combo_ratio_mode.addItem("Global", "global")
            self.combo_ratio_mode.addItem("Unlimited", "unlimited")
            self.combo_ratio_mode.addItem("Custom", "custom")
            self.combo_ratio_mode.setToolTip(
                "Choose whether this torrent follows the global seeding ratio limit, seeds indefinitely, or stops at a custom ratio."
            )
            self.combo_ratio_mode.currentIndexChanged.connect(self._on_ratio_mode_changed)
            ctrl_row.addWidget(self.combo_ratio_mode)

            self.spin_ratio_limit = QDoubleSpinBox()
            self.spin_ratio_limit.setRange(0.0, 100000.0)
            self.spin_ratio_limit.setDecimals(2)
            self.spin_ratio_limit.setSingleStep(0.25)
            self.spin_ratio_limit.setFixedWidth(92)
            self.spin_ratio_limit.setEnabled(False)
            self.spin_ratio_limit.setToolTip(
                "Custom stop-seeding ratio for this torrent (0.00 = stop immediately). Click Apply to save."
            )
            ctrl_row.addWidget(self.spin_ratio_limit)

            self.btn_apply_limits = QPushButton("Apply")
            self.btn_apply_limits.setToolTip("Apply the speed limits and seeding ratio above to this torrent.")
            self.btn_apply_limits.clicked.connect(self._on_apply_limits)
            ctrl_row.addWidget(self.btn_apply_limits)

            self.btn_set_loc = QPushButton("Set Location…")
            self.btn_set_loc.setToolTip("Move this torrent's files to a different folder on disk.")
            self.btn_set_loc.clicked.connect(self._on_set_location)
            ctrl_row.addWidget(self.btn_set_loc)

            lay.addLayout(ctrl_row)
            lay.addStretch(1)
            scroll.setWidget(wrap)
            self._tab_widgets["torrent_general"] = scroll
            self.tabs.addTab(scroll, "General")

        def _ensure_tab_built(self, panel_id: str) -> None:
            if panel_id in self._tab_built:
                return
            builder = self._tab_builders.get(panel_id)
            tab = self._tab_widgets.get(panel_id)
            if builder is not None and tab is not None:
                builder(tab)
            self._tab_built.add(panel_id)

        def _panel_id_for_widget(self, w) -> Optional[str]:
            for pid, tw in self._tab_widgets.items():
                if tw is w:
                    return pid
            return None

        def _on_tab_changed(self, idx: int) -> None:
            w = self.tabs.widget(idx)
            pid = self._panel_id_for_widget(w)
            if pid:
                self._ensure_tab_built(pid)
            self.refresh_now()

        def _populate_swarm_graph_tab_ui(self, tab: QWidget):
            lay = QVBoxLayout(tab)
            lay.setContentsMargins(6, 6, 6, 6)
            lay.setSpacing(6)

            top_row = QHBoxLayout()
            top_row.setSpacing(14)
            self.graph_stat_dl = QLabel("DL: 0 B/s")
            self.graph_stat_ul = QLabel("UL: 0 B/s")
            self.graph_stat_seeds = QLabel("Seeds: 0 (0)")
            self.graph_stat_peers = QLabel("Peers: 0 (0)")
            self.graph_stat_avail = QLabel("Availability: 0.00")
            for lbl in (
                self.graph_stat_dl,
                self.graph_stat_ul,
                self.graph_stat_seeds,
                self.graph_stat_peers,
                self.graph_stat_avail,
            ):
                lbl.setStyleSheet("font-size: 11px; font-weight: 600; background: transparent;")
                top_row.addWidget(lbl)
            top_row.addStretch()
            btn_clear = QPushButton("Reset Graph")
            btn_clear.setToolTip("Clear the speed and peer history graph for the currently selected torrent.")
            btn_clear.clicked.connect(self._on_clear_graph)
            top_row.addWidget(btn_clear)
            lay.addLayout(top_row)

            self.swarm_graph = SwarmActivityGraph(tab)
            lay.addWidget(self.swarm_graph, stretch=1)

            return tab

        def _on_clear_graph(self):
            if self._task is not None:
                uid = getattr(self._task, "uid", "")
                self._history.clear(uid)
                if "torrent_graph" in self._tab_built and hasattr(self, "swarm_graph"):
                    self.swarm_graph.set_samples([], accent_hex=self._get_accent())

        def _populate_trackers_tab_ui(self, tab: QWidget):
            lay = QVBoxLayout(tab)
            lay.setContentsMargins(4, 4, 4, 4)
            lay.setSpacing(4)

            bar = QHBoxLayout()
            btn_add = QPushButton("Add Trackers…")
            btn_add.setToolTip("Add one or more tracker URLs to find additional peers for this torrent.")
            btn_add.clicked.connect(self._on_add_trackers)
            bar.addWidget(btn_add)

            btn_rem = QPushButton("Remove Selected")
            btn_rem.setToolTip("Remove the selected tracker(s) from this torrent.")
            btn_rem.clicked.connect(self._on_remove_trackers)
            bar.addWidget(btn_rem)

            btn_reann = QPushButton("Force Reannounce")
            btn_reann.setToolTip("Ask all trackers and DHT for fresh peers right now.")
            btn_reann.clicked.connect(self._on_force_reannounce)
            bar.addWidget(btn_reann)
            bar.addStretch(1)
            lay.addLayout(bar)

            self.trackers_tree = QTreeWidget()
            self.trackers_tree.setColumnCount(7)
            self.trackers_tree.setHeaderLabels(["Tier", "URL", "Status", "Seeds", "Peers", "Downloaded", "Message"])
            self.trackers_tree.setRootIsDecorated(False)
            self.trackers_tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
            self.trackers_tree.setSortingEnabled(True)
            self.trackers_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            self.trackers_tree.setColumnWidth(0, 44)
            self.trackers_tree.setColumnWidth(2, 105)
            self.trackers_tree.setColumnWidth(3, 55)
            self.trackers_tree.setColumnWidth(4, 55)
            self.trackers_tree.setColumnWidth(5, 80)
            self.trackers_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.trackers_tree.customContextMenuRequested.connect(self._show_trackers_menu)
            lay.addWidget(self.trackers_tree, stretch=1)

            return tab

        def _populate_peers_tab_ui(self, tab: QWidget):
            lay = QVBoxLayout(tab)
            lay.setContentsMargins(4, 4, 4, 4)
            lay.setSpacing(4)

            bar = QHBoxLayout()
            btn_add = QPushButton("Add Peer…")
            btn_add.setToolTip("Manually connect to a peer using its IP address and port (for example, 203.0.113.10:51413).")
            btn_add.clicked.connect(self._on_add_peer)
            bar.addWidget(btn_add)

            btn_ban = QPushButton("Ban Selected IP")
            btn_ban.setToolTip("Block the selected peer IP address(es) for the rest of this session.")
            btn_ban.clicked.connect(self._on_ban_selected_peer)
            bar.addWidget(btn_ban)

            btn_copy = QPushButton("Copy IP:Port")
            btn_copy.setToolTip("Copy the selected peer IP:Port address(es) to the clipboard.")
            btn_copy.clicked.connect(self._on_copy_selected_peer)
            bar.addWidget(btn_copy)
            bar.addStretch(1)
            lay.addLayout(bar)

            self.peers_tree = QTreeWidget()
            self.peers_tree.setColumnCount(9)
            self.peers_tree.setHeaderLabels(["IP:Port", "Client", "Flags", "Progress", "Down Speed", "Up Speed", "Downloaded", "Uploaded", "Conn"])
            self.peers_tree.setRootIsDecorated(False)
            self.peers_tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
            self.peers_tree.setSortingEnabled(True)
            self.peers_tree.setColumnWidth(0, 145)
            self.peers_tree.setColumnWidth(1, 150)
            self.peers_tree.setColumnWidth(2, 70)
            self.peers_tree.setColumnWidth(3, 68)
            self.peers_tree.setColumnWidth(4, 88)
            self.peers_tree.setColumnWidth(5, 88)
            self.peers_tree.setColumnWidth(6, 85)
            self.peers_tree.setColumnWidth(7, 85)
            self.peers_tree.setColumnWidth(8, 60)
            self.peers_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.peers_tree.customContextMenuRequested.connect(self._show_peers_menu)
            lay.addWidget(self.peers_tree, stretch=1)

            return tab

        def _populate_content_tab_ui(self, tab: QWidget):
            lay = QVBoxLayout(tab)
            lay.setContentsMargins(4, 4, 4, 4)
            lay.setSpacing(4)

            bar = QHBoxLayout()
            bar.addWidget(QLabel("Set Selected Priority:"))
            _prio_tips = {
                0: "Skip the selected file(s) and do not download them.",
                1: "Download the selected file(s) at low priority.",
                4: "Download the selected file(s) at normal priority.",
                6: "Prioritize the selected file(s) ahead of normal files.",
                7: "Download the selected file(s) before all other files.",
            }
            for lbl, prio in (("Do Not Download", 0), ("Low", 1), ("Normal", 4), ("High", 6), ("Maximum", 7)):
                b = QPushButton(lbl)
                b.setToolTip(_prio_tips[prio])
                b.clicked.connect(lambda checked=False, p=prio: self._on_set_selected_files_priority(p))
                bar.addWidget(b)
            bar.addStretch(1)
            lay.addLayout(bar)

            self.files_tree = QTreeWidget()
            self.files_tree.setColumnCount(4)
            self.files_tree.setHeaderLabels(["File", "Size", "Progress", "Priority"])
            self.files_tree.setRootIsDecorated(False)
            self.files_tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
            self.files_tree.setSortingEnabled(True)
            self.files_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            self.files_tree.setColumnWidth(1, 95)
            self.files_tree.setColumnWidth(2, 80)
            self.files_tree.setColumnWidth(3, 120)
            self.files_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.files_tree.customContextMenuRequested.connect(self._show_files_menu)
            lay.addWidget(self.files_tree, stretch=1)

            return tab

        def _populate_webseeds_tab_ui(self, tab: QWidget):
            lay = QVBoxLayout(tab)
            lay.setContentsMargins(4, 4, 4, 4)
            lay.setSpacing(4)

            bar = QHBoxLayout()
            btn_add = QPushButton("Add HTTP Source…")
            btn_add.setToolTip("Add a direct HTTP/HTTPS web seed URL to supplement peer downloads.")
            btn_add.clicked.connect(self._on_add_webseed)
            bar.addWidget(btn_add)

            btn_rem = QPushButton("Remove Selected")
            btn_rem.setToolTip("Remove the selected HTTP source URL(s) from this torrent.")
            btn_rem.clicked.connect(self._on_remove_webseed)
            bar.addWidget(btn_rem)
            bar.addStretch(1)
            lay.addLayout(bar)

            self.webseeds_tree = QTreeWidget()
            self.webseeds_tree.setColumnCount(1)
            self.webseeds_tree.setHeaderLabels(["HTTP Source URL"])
            self.webseeds_tree.setRootIsDecorated(False)
            self.webseeds_tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
            lay.addWidget(self.webseeds_tree, stretch=1)

            return tab

        # ------------------------------------------------------------------
        # Lifecycle & Live Refresh
        # ------------------------------------------------------------------
        def register_external_pieces_panel(self, panel) -> None:
            self._external_pieces_panel = panel

        def set_external_visibility_cb(self, cb) -> None:
            self._external_visible_cb = cb

        def set_customize_mode(self, enabled: bool) -> None:
            if hasattr(self, "_tab_bar"):
                self._tab_bar.set_customize_mode(bool(enabled))

        def _any_panel_visible(self) -> bool:
            if self.isVisible():
                return True
            if callable(self._external_visible_cb):
                try:
                    return bool(self._external_visible_cb())
                except Exception:
                    pass
            return False

        def ensure_live_refresh(self) -> None:
            if self._task is not None and self._any_panel_visible():
                self.refresh_now()
                if not self._refresh_timer.isActive():
                    self._refresh_timer.start()
            elif not self._any_panel_visible():
                self._refresh_timer.stop()

        def _on_tab_bar_popout(self, tab_idx: int, global_pos) -> None:
            w = self.tabs.widget(tab_idx)
            if w is None:
                return
            for pid, tw in self._tab_widgets.items():
                if tw is w:
                    self.tab_popout_requested.emit(pid, global_pos)
                    return

        def detach_tab_widget(self, panel_id: str):
            self._ensure_tab_built(panel_id)
            w = self._tab_widgets.get(panel_id)
            if w is None:
                return None
            idx = self.tabs.indexOf(w)
            if idx >= 0:
                self.tabs.removeTab(idx)
            self._detached_tab_ids.add(panel_id)
            w.show()
            self.ensure_live_refresh()
            return w

        def reattach_tab_widget(self, panel_id: str) -> None:
            w = self._tab_widgets.get(panel_id)
            if w is None:
                return
            self._detached_tab_ids.discard(panel_id)
            if self.tabs.indexOf(w) < 0:
                # Insert at canonical position relative to currently attached tabs
                canonical_order = [p for p, _t in TORRENT_TAB_SPECS]
                target_rank = canonical_order.index(panel_id) if panel_id in canonical_order else len(canonical_order)
                insert_at = 0
                for i in range(self.tabs.count()):
                    existing_w = self.tabs.widget(i)
                    existing_pid = next((p for p, tw in self._tab_widgets.items() if tw is existing_w), None)
                    existing_rank = canonical_order.index(existing_pid) if existing_pid in canonical_order else len(canonical_order)
                    if existing_rank < target_rank:
                        insert_at = i + 1
                title = self._tab_titles.get(panel_id, panel_id)
                self.tabs.insertTab(insert_at, w, title)
            self.ensure_live_refresh()

        def set_task(self, task: Any) -> None:
            self._task = task
            if task is None:
                self._last_task_uid = ""
                self.name_lbl.setText("Select a torrent in the queue to inspect")
                self.state_badge.setText("")
                if self._external_pieces_panel is not None:
                    self._external_pieces_panel.update_pieces("Select a torrent in the queue", [], 0.0, "0.0%", self._get_accent())
                self._refresh_timer.stop()
                return
            self.refresh_now()
            if self._any_panel_visible() and not self._refresh_timer.isActive():
                self._refresh_timer.start()

        def showEvent(self, event):
            super().showEvent(event)
            self.ensure_live_refresh()

        def hideEvent(self, event):
            if not self._any_panel_visible():
                self._refresh_timer.stop()
            super().hideEvent(event)

        def _on_close_clicked(self):
            self._refresh_timer.stop()
            self.setVisible(False)
            self.closed_by_user.emit()

        def refresh_now(self) -> None:
            task = self._task
            if task is None:
                return
            engine = self._get_engine()
            if engine is None or not hasattr(engine, "get_torrent_details"):
                return
            d = engine.get_torrent_details(task)
            uid = d.get("uid", "")
            task_switched = (uid != self._last_task_uid)
            self._last_task_uid = uid

            self.name_lbl.setText(d.get("name", "Torrent"))
            active_tag = "" if d.get("active") else " (inactive — start torrent for live stats)"
            self.state_badge.setText(f"{d.get('state_str', '')} · {d.get('progress', 0.0):.1f}%{active_tag}")

            # General tab & standalone Pieces Bar panel
            accent_now = self._get_accent()
            self.piece_bar.set_bins(d.get("piece_bins", []), d.get("progress", 0.0), accent_now)
            if d.get("num_pieces", 0) > 0:
                piece_summary = f"{d['pieces_done']} / {d['num_pieces']} ({format_bytes_human(d['piece_length'])} each)"
            else:
                piece_summary = f"{d.get('progress', 0.0):.1f}%"
            self.piece_summary_lbl.setText(piece_summary)
            if self._external_pieces_panel is not None:
                self._external_pieces_panel.update_pieces(
                    d.get("name", "Torrent"),
                    d.get("piece_bins", []),
                    d.get("progress", 0.0),
                    piece_summary,
                    accent_now,
                )

            self._gen_vals["downloaded"].setText(
                f"{format_bytes_human(d['downloaded'])} ({format_bytes_human(d['session_download'])} this session)"
            )
            self._gen_vals["uploaded"].setText(
                f"{format_bytes_human(d['uploaded'])} ({format_bytes_human(d['session_upload'])} this session)"
            )
            self._gen_vals["down_speed"].setText(format_speed_human(d["download_rate"]))
            self._gen_vals["up_speed"].setText(format_speed_human(d["upload_rate"]))
            self._gen_vals["ratio"].setText(f"{d['ratio']:.2f}")
            self._gen_vals["availability"].setText(f"{d['availability']:.2f}")
            self._gen_vals["seeds"].setText(f"{d['seeds']} ({d['total_seeds']} total)")
            self._gen_vals["peers"].setText(f"{d['peers']} ({d['total_peers']} total)")
            self._gen_vals["active_time"].setText(
                f"{format_duration_human(d['active_time'])} (seeded {format_duration_human(d['seeding_time'])})"
            )
            self._gen_vals["wasted"].setText(format_bytes_human(d["wasted"]))
            ih_txt = d.get("info_hash") or "Pending metadata…"
            if d.get("info_hash_v2"):
                ih_txt += f"  (v2: {d['info_hash_v2'][:16]}…)"
            self._gen_vals["info_hash"].setText(ih_txt)
            self._gen_vals["save_path"].setText(d.get("save_path") or "—")
            self._gen_vals["creator"].setText(d.get("creator") or ("Private" if d.get("private") else "—"))
            self._gen_vals["comment"].setText(d.get("comment") or "—")

            self._syncing_controls = True
            try:
                self.chk_sequential.setChecked(bool(d.get("sequential", False)))
                self.chk_first_last.setChecked(bool(d.get("first_last_piece_prio", False)))
                self.chk_super_seed.setChecked(bool(d.get("super_seeding", False)))
                if task_switched:
                    self.spin_dl_limit.setValue(int(d.get("download_limit", 0) // 1024))
                    self.spin_ul_limit.setValue(int(d.get("upload_limit", 0) // 1024))
                    t_ratio = getattr(self._task, "seed_ratio_limit", None)
                    if t_ratio is None:
                        self.combo_ratio_mode.setCurrentIndex(0)
                        self.spin_ratio_limit.setEnabled(False)
                    elif float(t_ratio) < 0.0:
                        self.combo_ratio_mode.setCurrentIndex(1)
                        self.spin_ratio_limit.setEnabled(False)
                    else:
                        self.combo_ratio_mode.setCurrentIndex(2)
                        self.spin_ratio_limit.setEnabled(True)
                        self.spin_ratio_limit.setValue(float(t_ratio))
            finally:
                self._syncing_controls = False

            # Record live speed & peer sample for the Speed & Peers Graph
            uid_now = getattr(self._task, "uid", "")
            self._history.record(
                uid_now,
                d.get("download_rate", 0.0),
                d.get("upload_rate", 0.0),
                d.get("seeds", 0),
                d.get("peers", 0),
            )
            cur_pid = self._panel_id_for_widget(self.tabs.currentWidget())
            if "torrent_graph" in self._tab_built and (
                task_switched or cur_pid == "torrent_graph" or "torrent_graph" in self._detached_tab_ids
            ):
                self.graph_stat_dl.setText(f"DL: {format_speed_human(d.get('download_rate', 0.0))}")
                self.graph_stat_ul.setText(f"UL: {format_speed_human(d.get('upload_rate', 0.0))}")
                self.graph_stat_seeds.setText(f"Seeds: {d.get('seeds', 0)} ({d.get('total_seeds', 0)})")
                self.graph_stat_peers.setText(f"Peers: {d.get('peers', 0)} ({d.get('total_peers', 0)})")
                self.graph_stat_avail.setText(f"Availability: {d.get('availability', 0.0):.2f}")
                self.swarm_graph.set_samples(self._history.get_samples(uid_now), accent_hex=self._get_accent())

            # Tab titles with live counts
            trackers = d.get("trackers", [])
            peers_list = d.get("peers_list", [])
            files = d.get("files", [])
            web_seeds = d.get("web_seeds", [])
            for _pid, _txt in (
                ("torrent_trackers", f"Trackers ({len(trackers)})"),
                ("torrent_peers", f"Peers ({len(peers_list)})"),
                ("torrent_content", f"Content ({len(files)})"),
                ("torrent_webseeds", f"HTTP Sources ({len(web_seeds)})"),
            ):
                self._tab_titles[_pid] = _txt
                _w = self._tab_widgets.get(_pid)
                if _w is not None:
                    _idx = self.tabs.indexOf(_w)
                    if _idx >= 0:
                        self.tabs.setTabText(_idx, _txt)

            # Refresh only built & active/detached secondary tabs to save CPU and keep widget tree lean
            if "torrent_trackers" in self._tab_built and (
                task_switched or cur_pid == "torrent_trackers" or "torrent_trackers" in self._detached_tab_ids
            ):
                self._populate_trackers(trackers)
            if "torrent_peers" in self._tab_built and (
                task_switched or cur_pid == "torrent_peers" or "torrent_peers" in self._detached_tab_ids
            ):
                self._populate_peers(peers_list)
            if "torrent_content" in self._tab_built and (
                task_switched or cur_pid == "torrent_content" or "torrent_content" in self._detached_tab_ids
            ):
                self._populate_files(files)
            if "torrent_webseeds" in self._tab_built and (
                task_switched or cur_pid == "torrent_webseeds" or "torrent_webseeds" in self._detached_tab_ids
            ):
                self._populate_webseeds(web_seeds)

        def _populate_trackers(self, trackers: List[Dict[str, Any]]) -> None:
            sel_urls = {it.text(1) for it in self.trackers_tree.selectedItems()}
            self.trackers_tree.setSortingEnabled(False)
            self.trackers_tree.clear()
            for tr in trackers:
                it = QTreeWidgetItem([
                    str(tr["tier"]),
                    tr["url"],
                    tr["status"],
                    str(tr["seeds"]) if tr["seeds"] >= 0 else "—",
                    str(tr["peers"]) if tr["peers"] >= 0 else "—",
                    str(tr["downloaded"]) if tr["downloaded"] >= 0 else "—",
                    tr.get("message", ""),
                ])
                self.trackers_tree.addTopLevelItem(it)
                if tr["url"] in sel_urls:
                    it.setSelected(True)
            self.trackers_tree.setSortingEnabled(True)

        def _populate_peers(self, peers: List[Dict[str, Any]]) -> None:
            sel_eps = {it.text(0) for it in self.peers_tree.selectedItems()}
            self.peers_tree.setSortingEnabled(False)
            self.peers_tree.clear()
            for pr in peers:
                ep = f"{pr['ip']}:{pr['port']}"
                it = QTreeWidgetItem([
                    ep,
                    pr["client"],
                    pr["flags"],
                    f"{pr['progress']:.1f}%",
                    format_speed_human(pr["down_speed"]),
                    format_speed_human(pr["up_speed"]),
                    format_bytes_human(pr["downloaded"]),
                    format_bytes_human(pr["uploaded"]),
                    pr["connection"],
                ])
                it.setData(0, Qt.ItemDataRole.UserRole, pr["ip"])
                self.peers_tree.addTopLevelItem(it)
                if ep in sel_eps:
                    it.setSelected(True)
            self.peers_tree.setSortingEnabled(True)

        def _populate_files(self, files: List[Dict[str, Any]]) -> None:
            sel_idx = {it.data(0, Qt.ItemDataRole.UserRole) for it in self.files_tree.selectedItems()}
            self.files_tree.setSortingEnabled(False)
            self.files_tree.clear()
            for f in files:
                it = QTreeWidgetItem([
                    f["path"],
                    format_bytes_human(f["size"]),
                    f"{f['progress']:.1f}%",
                    priority_to_label(f["priority"]),
                ])
                it.setData(0, Qt.ItemDataRole.UserRole, f["index"])
                self.files_tree.addTopLevelItem(it)
                if f["index"] in sel_idx:
                    it.setSelected(True)
            self.files_tree.setSortingEnabled(True)

        def _populate_webseeds(self, web_seeds: List[str]) -> None:
            sel_urls = {it.text(0) for it in self.webseeds_tree.selectedItems()}
            self.webseeds_tree.clear()
            for u in web_seeds:
                it = QTreeWidgetItem([u])
                self.webseeds_tree.addTopLevelItem(it)
                if u in sel_urls:
                    it.setSelected(True)

        # ------------------------------------------------------------------
        # Actions
        # ------------------------------------------------------------------
        def _notify_mutated(self):
            if self._on_task_mutated:
                try:
                    self._on_task_mutated()
                except Exception:
                    pass
            self.refresh_now()

        def _on_force_reannounce(self):
            eng = self._get_engine()
            if eng and self._task:
                eng.force_reannounce(self._task)
                self.refresh_now()

        def _on_force_recheck(self):
            eng = self._get_engine()
            if eng and self._task:
                eng.force_recheck(self._task)
                self._notify_mutated()

        def _on_copy_magnet(self):
            eng = self._get_engine()
            if not eng or not self._task:
                return
            uri = eng.get_magnet_uri(self._task)
            cb = QApplication.clipboard()
            if uri and cb is not None:
                cb.setText(uri)

        def _on_toggle_sequential(self, checked: bool):
            if self._syncing_controls:
                return
            eng = self._get_engine()
            if eng and self._task:
                eng.set_sequential_download(self._task, checked)

        def _on_toggle_first_last(self, checked: bool):
            if self._syncing_controls:
                return
            eng = self._get_engine()
            if eng and self._task:
                eng.set_first_last_piece_priority(self._task, checked)

        def _on_toggle_super_seeding(self, checked: bool):
            if self._syncing_controls:
                return
            eng = self._get_engine()
            if eng and self._task:
                eng.set_super_seeding(self._task, checked)

        def _on_ratio_mode_changed(self, _idx=0):
            if hasattr(self, "spin_ratio_limit") and hasattr(self, "combo_ratio_mode"):
                is_custom = self.combo_ratio_mode.currentData() == "custom"
                self.spin_ratio_limit.setEnabled(is_custom)

        def _on_apply_limits(self):
            eng = self._get_engine()
            if self._task:
                if eng:
                    eng.set_torrent_download_limit(self._task, self.spin_dl_limit.value())
                    eng.set_torrent_upload_limit(self._task, self.spin_ul_limit.value())
                mode = self.combo_ratio_mode.currentData() if hasattr(self, "combo_ratio_mode") else "global"
                old_status = getattr(self._task, "status", "")
                if mode == "global":
                    self._task.seed_ratio_limit = None
                elif mode == "unlimited":
                    self._task.seed_ratio_limit = -1.0
                else:
                    self._task.seed_ratio_limit = round(float(self.spin_ratio_limit.value()), 2)
                # If this torrent had already stopped at its old ratio limit and the new limit
                # allows more uploading, resume seeding immediately.
                if eng and old_status in ("Completed", "Completed ✓", "Extracted", "Extract Cancelled", "Verified"):
                    eff = eng.get_effective_seed_ratio_limit(self._task) if hasattr(eng, "get_effective_seed_ratio_limit") else -1.0
                    cur_ratio = float(getattr(self._task, "ratio", 0.0) or 0.0)
                    if eff < 0.0 or cur_ratio < eff:
                        self._task.pause_flag = False
                        self._task.cancel_flag = False
                        self._task.status = "Seeding"
                        eng.start_task(self._task)
                self._notify_mutated()
                self.refresh_now()

        def _on_set_location(self):
            eng = self._get_engine()
            if not eng or not self._task:
                return
            cur_dir = getattr(self._task, "save_dir", "") or getattr(self._task, "base_save_dir", "")
            new_dir = QFileDialog.getExistingDirectory(self, "Set Torrent Save Location", cur_dir)
            if new_dir:
                eng.move_torrent_storage(self._task, new_dir)
                self._notify_mutated()

        def _on_add_trackers(self):
            eng = self._get_engine()
            if not eng or not self._task:
                return
            text, ok = QInputDialog.getMultiLineText(
                self,
                "Add Trackers",
                "Enter tracker URLs (one per line — http://, https://, or udp://):",
            )
            if ok and text.strip():
                urls = [line.strip() for line in text.splitlines() if line.strip()]
                eng.add_trackers(self._task, urls)
                self.refresh_now()

        def _on_remove_trackers(self):
            eng = self._get_engine()
            if not eng or not self._task:
                return
            urls = [it.text(1) for it in self.trackers_tree.selectedItems()]
            if urls:
                eng.remove_trackers(self._task, urls)
                self.refresh_now()

        def _show_trackers_menu(self, pos):
            menu = QMenu(self)
            a_add = QAction("Add Trackers…", menu)
            a_add.triggered.connect(self._on_add_trackers)
            menu.addAction(a_add)
            sel = self.trackers_tree.selectedItems()
            if sel:
                a_copy = QAction("Copy Tracker URL", menu)
                a_copy.triggered.connect(
                    lambda: QApplication.clipboard().setText("\n".join(it.text(1) for it in sel))
                    if QApplication.clipboard() is not None else None
                )
                menu.addAction(a_copy)
                a_rem = QAction("Remove Selected Tracker(s)", menu)
                a_rem.triggered.connect(self._on_remove_trackers)
                menu.addAction(a_rem)
            menu.addSeparator()
            a_reann = QAction("Force Reannounce", menu)
            a_reann.triggered.connect(self._on_force_reannounce)
            menu.addAction(a_reann)
            try:
                menu.exec(self.trackers_tree.viewport().mapToGlobal(pos))
            finally:
                dispose_dialog(menu)

        def _on_add_peer(self):
            eng = self._get_engine()
            if not eng or not self._task:
                return
            text, ok = QInputDialog.getMultiLineText(
                self,
                "Add Peers",
                "Enter peer endpoints (one per line, e.g. 203.0.113.10:51413):",
            )
            if ok and text.strip():
                eps = [line.strip() for line in text.splitlines() if line.strip()]
                eng.add_peers(self._task, eps)
                self.refresh_now()

        def _on_copy_selected_peer(self):
            sel = self.peers_tree.selectedItems()
            cb = QApplication.clipboard()
            if sel and cb is not None:
                cb.setText("\n".join(it.text(0) for it in sel))

        def _on_ban_selected_peer(self):
            eng = self._get_engine()
            sel = self.peers_tree.selectedItems()
            if not eng or not sel:
                return
            ips = sorted({str(it.data(0, Qt.ItemDataRole.UserRole) or "").strip() for it in sel if it.data(0, Qt.ItemDataRole.UserRole)})
            if not ips:
                return
            reply = QMessageBox.question(
                self,
                "Ban Peer IP",
                f"Ban {len(ips)} peer IP(s) for this session?\n\n" + "\n".join(ips[:10]),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                for ip in ips:
                    eng.ban_peer(ip)
                self.refresh_now()

        def _show_peers_menu(self, pos):
            menu = QMenu(self)
            a_add = QAction("Add Peer…", menu)
            a_add.triggered.connect(self._on_add_peer)
            menu.addAction(a_add)
            if self.peers_tree.selectedItems():
                a_copy = QAction("Copy IP:Port", menu)
                a_copy.triggered.connect(self._on_copy_selected_peer)
                menu.addAction(a_copy)
                a_ban = QAction("Ban Peer IP…", menu)
                a_ban.triggered.connect(self._on_ban_selected_peer)
                menu.addAction(a_ban)
            try:
                menu.exec(self.peers_tree.viewport().mapToGlobal(pos))
            finally:
                dispose_dialog(menu)

        def _on_set_selected_files_priority(self, prio: int):
            eng = self._get_engine()
            sel = self.files_tree.selectedItems()
            if not eng or not self._task or not sel:
                return
            mapping = {}
            for it in sel:
                idx = it.data(0, Qt.ItemDataRole.UserRole)
                if idx is not None:
                    mapping[int(idx)] = int(prio)
            if mapping:
                eng.set_file_priorities(self._task, mapping)
                self._notify_mutated()

        def _show_files_menu(self, pos):
            if not self.files_tree.selectedItems():
                return
            menu = QMenu(self)
            for lbl, prio in (
                ("Do Not Download (Skip)", 0),
                ("Low Priority", 1),
                ("Normal Priority", 4),
                ("High Priority", 6),
                ("Maximum Priority", 7),
            ):
                act = QAction(lbl, menu)
                act.triggered.connect(lambda checked=False, p=prio: self._on_set_selected_files_priority(p))
                menu.addAction(act)
            try:
                menu.exec(self.files_tree.viewport().mapToGlobal(pos))
            finally:
                dispose_dialog(menu)

        def _on_add_webseed(self):
            eng = self._get_engine()
            if not eng or not self._task:
                return
            url, ok = QInputDialog.getText(self, "Add HTTP Source / Web Seed", "Enter HTTP/HTTPS URL:")
            if ok and url.strip():
                eng.add_web_seed(self._task, url.strip())
                self.refresh_now()

        def _on_remove_webseed(self):
            eng = self._get_engine()
            if not eng or not self._task:
                return
            for it in self.webseeds_tree.selectedItems():
                eng.remove_web_seed(self._task, it.text(0))
            self.refresh_now()
