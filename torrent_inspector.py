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


try:
    from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QRectF
    from PyQt6.QtGui import QAction, QColor, QPainter, QPainterPath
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
        QSpinBox,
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

    class PieceProgressBar(QWidget):
        """Compact custom-painted piece completion bar (like qBittorrent's Pieces bar)."""

        def __init__(self, parent=None):
            super().__init__(parent)
            self._bins: List[float] = []
            self._fallback_pct: float = 0.0
            self._accent = QColor("#d4a24c")
            self.setFixedHeight(14)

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


    class TorrentInspectorPanel(QFrame):
        """Fluid bottom drawer for inspecting and managing the selected BitTorrent task."""

        closed_by_user = pyqtSignal()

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
            self.title_lbl = QLabel("TORRENT INSPECTOR")
            self.title_lbl.setObjectName("sectionTitle")
            hdr.addWidget(self.title_lbl)

            self.name_lbl = QLabel("Select a torrent in the queue to inspect")
            self.name_lbl.setStyleSheet("font-weight: 600; background: transparent;")
            hdr.addWidget(self.name_lbl, stretch=1)

            self.state_badge = QLabel("")
            self.state_badge.setStyleSheet("font-size: 11px; opacity: 0.85; background: transparent;")
            hdr.addWidget(self.state_badge)

            self.btn_reannounce = QPushButton("Reannounce")
            self.btn_reannounce.setToolTip("Force tracker & DHT reannounce now")
            self.btn_reannounce.clicked.connect(self._on_force_reannounce)
            hdr.addWidget(self.btn_reannounce)

            self.btn_recheck = QPushButton("Recheck")
            self.btn_recheck.setToolTip("Force full libtorrent piece-hash recheck")
            self.btn_recheck.clicked.connect(self._on_force_recheck)
            hdr.addWidget(self.btn_recheck)

            self.btn_copy_magnet = QPushButton("Copy Magnet")
            self.btn_copy_magnet.setToolTip("Copy magnet URI to clipboard")
            self.btn_copy_magnet.clicked.connect(self._on_copy_magnet)
            hdr.addWidget(self.btn_copy_magnet)

            self.btn_close = QPushButton("×")
            self.btn_close.setFixedWidth(26)
            self.btn_close.setToolTip("Hide Torrent Inspector")
            self.btn_close.clicked.connect(self._on_close_clicked)
            hdr.addWidget(self.btn_close)

            root.addLayout(hdr)

            # --- 5-Tab Inspector ---
            self.tabs = QTabWidget(self)
            root.addWidget(self.tabs, stretch=1)

            self._build_general_tab()
            self._build_trackers_tab()
            self._build_peers_tab()
            self._build_content_tab()
            self._build_webseeds_tab()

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
            self.chk_sequential.toggled.connect(self._on_toggle_sequential)
            ctrl_row.addWidget(self.chk_sequential)

            self.chk_first_last = QCheckBox("First & Last Pieces First")
            self.chk_first_last.toggled.connect(self._on_toggle_first_last)
            ctrl_row.addWidget(self.chk_first_last)

            self.chk_super_seed = QCheckBox("Super-Seeding")
            self.chk_super_seed.toggled.connect(self._on_toggle_super_seeding)
            ctrl_row.addWidget(self.chk_super_seed)

            ctrl_row.addStretch(1)

            ctrl_row.addWidget(QLabel("Down Limit:"))
            self.spin_dl_limit = QSpinBox()
            self.spin_dl_limit.setRange(0, 1_000_000)
            self.spin_dl_limit.setSuffix(" KB/s")
            self.spin_dl_limit.setSpecialValueText("Unlimited")
            self.spin_dl_limit.setFixedWidth(105)
            ctrl_row.addWidget(self.spin_dl_limit)

            ctrl_row.addWidget(QLabel("Up Limit:"))
            self.spin_ul_limit = QSpinBox()
            self.spin_ul_limit.setRange(0, 1_000_000)
            self.spin_ul_limit.setSuffix(" KB/s")
            self.spin_ul_limit.setSpecialValueText("Unlimited")
            self.spin_ul_limit.setFixedWidth(105)
            ctrl_row.addWidget(self.spin_ul_limit)

            self.btn_apply_limits = QPushButton("Apply")
            self.btn_apply_limits.clicked.connect(self._on_apply_limits)
            ctrl_row.addWidget(self.btn_apply_limits)

            self.btn_set_loc = QPushButton("Set Location…")
            self.btn_set_loc.clicked.connect(self._on_set_location)
            ctrl_row.addWidget(self.btn_set_loc)

            lay.addLayout(ctrl_row)
            lay.addStretch(1)
            scroll.setWidget(wrap)
            self.tabs.addTab(scroll, "General")

        def _build_trackers_tab(self):
            tab = QWidget()
            lay = QVBoxLayout(tab)
            lay.setContentsMargins(4, 4, 4, 4)
            lay.setSpacing(4)

            bar = QHBoxLayout()
            btn_add = QPushButton("Add Trackers…")
            btn_add.clicked.connect(self._on_add_trackers)
            bar.addWidget(btn_add)

            btn_rem = QPushButton("Remove Selected")
            btn_rem.clicked.connect(self._on_remove_trackers)
            bar.addWidget(btn_rem)

            btn_reann = QPushButton("Force Reannounce")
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

            self.tabs.addTab(tab, "Trackers")

        def _build_peers_tab(self):
            tab = QWidget()
            lay = QVBoxLayout(tab)
            lay.setContentsMargins(4, 4, 4, 4)
            lay.setSpacing(4)

            bar = QHBoxLayout()
            btn_add = QPushButton("Add Peer…")
            btn_add.clicked.connect(self._on_add_peer)
            bar.addWidget(btn_add)

            btn_ban = QPushButton("Ban Selected IP")
            btn_ban.clicked.connect(self._on_ban_selected_peer)
            bar.addWidget(btn_ban)

            btn_copy = QPushButton("Copy IP:Port")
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

            self.tabs.addTab(tab, "Peers")

        def _build_content_tab(self):
            tab = QWidget()
            lay = QVBoxLayout(tab)
            lay.setContentsMargins(4, 4, 4, 4)
            lay.setSpacing(4)

            bar = QHBoxLayout()
            bar.addWidget(QLabel("Set Selected Priority:"))
            for lbl, prio in (("Do Not Download", 0), ("Low", 1), ("Normal", 4), ("High", 6), ("Maximum", 7)):
                b = QPushButton(lbl)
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

            self.tabs.addTab(tab, "Content")

        def _build_webseeds_tab(self):
            tab = QWidget()
            lay = QVBoxLayout(tab)
            lay.setContentsMargins(4, 4, 4, 4)
            lay.setSpacing(4)

            bar = QHBoxLayout()
            btn_add = QPushButton("Add HTTP Source…")
            btn_add.clicked.connect(self._on_add_webseed)
            bar.addWidget(btn_add)

            btn_rem = QPushButton("Remove Selected")
            btn_rem.clicked.connect(self._on_remove_webseed)
            bar.addWidget(btn_rem)
            bar.addStretch(1)
            lay.addLayout(bar)

            self.webseeds_tree = QTreeWidget()
            self.webseeds_tree.setColumnCount(1)
            self.webseeds_tree.setHeaderLabels(["HTTP Source / Web Seed URL"])
            self.webseeds_tree.setRootIsDecorated(False)
            self.webseeds_tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
            lay.addWidget(self.webseeds_tree, stretch=1)

            self.tabs.addTab(tab, "HTTP Sources")

        # ------------------------------------------------------------------
        # Lifecycle & Live Refresh
        # ------------------------------------------------------------------
        def set_task(self, task: Any) -> None:
            self._task = task
            if task is None:
                self._last_task_uid = ""
                self.name_lbl.setText("Select a torrent in the queue to inspect")
                self.state_badge.setText("")
                self._refresh_timer.stop()
                return
            self.refresh_now()
            if self.isVisible() and not self._refresh_timer.isActive():
                self._refresh_timer.start()

        def showEvent(self, event):
            super().showEvent(event)
            if self._task is not None:
                self.refresh_now()
                if not self._refresh_timer.isActive():
                    self._refresh_timer.start()

        def hideEvent(self, event):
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
            active_tag = "" if d.get("active") else " (inactive handle — start torrent for live swarm)"
            self.state_badge.setText(f"{d.get('state_str', '')} · {d.get('progress', 0.0):.1f}%{active_tag}")

            # General tab
            self.piece_bar.set_bins(d.get("piece_bins", []), d.get("progress", 0.0), self._get_accent())
            if d.get("num_pieces", 0) > 0:
                self.piece_summary_lbl.setText(
                    f"{d['pieces_done']} / {d['num_pieces']} ({format_bytes_human(d['piece_length'])} each)"
                )
            else:
                self.piece_summary_lbl.setText(f"{d.get('progress', 0.0):.1f}%")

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
            self._gen_vals["seeds"].setText(f"{d['seeds']} ({d['total_seeds']} in swarm)")
            self._gen_vals["peers"].setText(f"{d['peers']} ({d['total_peers']} in swarm)")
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
            finally:
                self._syncing_controls = False

            # Tab titles with live counts
            trackers = d.get("trackers", [])
            peers_list = d.get("peers_list", [])
            files = d.get("files", [])
            web_seeds = d.get("web_seeds", [])
            self.tabs.setTabText(1, f"Trackers ({len(trackers)})")
            self.tabs.setTabText(2, f"Peers ({len(peers_list)})")
            self.tabs.setTabText(3, f"Content ({len(files)})")
            self.tabs.setTabText(4, f"HTTP Sources ({len(web_seeds)})")

            # Refresh only the currently active secondary tab (plus on task switch) to save CPU
            cur_tab = self.tabs.currentIndex()
            if task_switched or cur_tab == 1:
                self._populate_trackers(trackers)
            if task_switched or cur_tab == 2:
                self._populate_peers(peers_list)
            if task_switched or cur_tab == 3:
                self._populate_files(files)
            if task_switched or cur_tab == 4:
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

        def _on_apply_limits(self):
            eng = self._get_engine()
            if eng and self._task:
                eng.set_torrent_download_limit(self._task, self.spin_dl_limit.value())
                eng.set_torrent_upload_limit(self._task, self.spin_ul_limit.value())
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
