"""Download Queue Manager for BrassFork.

Provides pure-Python macro (folder/branch) and micro (individual file/part)
queue ordering, smart default / natural / size-based auto-sorting, and a
themed modal drag-and-drop QueueManagerDialog.
"""

from __future__ import annotations

import re
from typing import Dict, List, Sequence, Tuple

import layout_manager

try:
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import (
        QAbstractItemView,
        QComboBox,
        QHBoxLayout,
        QHeaderView,
        QLabel,
        QPushButton,
        QTreeWidget,
        QTreeWidgetItem,
    )
    from title_bar import ThemedModalDialog
    _HAS_PYQT6 = True
except ImportError:
    _HAS_PYQT6 = False


DEFAULT_AUTOSORT_KEY = "smart_default"

AUTO_SORT_MODES: List[Tuple[str, str]] = [
    ("smart_default", "Default (Active + Smallest First)"),
    ("smallest_first", "Smallest Folder & File First"),
    ("largest_first", "Largest Folder & File First"),
    ("natural", "Natural Name (A → Z)"),
]

_TASK_STATUS_TIER = {
    "Downloading": 0,
    "Starting...": 0,
    "Solving CAPTCHA...": 0,
    "Waiting for you to solve CAPTCHA": 0,
    "Pending": 1,
    "Queued": 2,
    "Paused": 3,
    "Pausing...": 3,
    "Extracting...": 4,
    "Verifying...": 4,
}


def natural_sort_key(text: str):
    """Split strings into lowercase text and integer chunks for natural ordering (part2 < part10)."""
    parts = re.split(r"(\d+)", (text or "").lower())
    return [int(p) if p.isdigit() else p for p in parts]


def task_identity(task) -> str:
    """Stable unique key for a DownloadTask across reordering operations."""
    uid = getattr(task, "uid", None)
    if uid:
        return f"uid:{uid}"
    fp = getattr(task, "filepath", None)
    if fp:
        return f"fp:{fp}"
    return f"obj:{id(task)}"


def group_tasks_by_folder(tasks: Sequence) -> List[Tuple[str, List]]:
    """Group tasks into [(folder_name, [task, ...])] preserving current order."""
    grouped: Dict[str, List] = {}
    order: List[str] = []
    for t in tasks:
        fn = getattr(t, "folder_name", "") or "Downloads"
        if fn not in grouped:
            grouped[fn] = []
            order.append(fn)
        grouped[fn].append(t)
    return [(fn, grouped[fn]) for fn in order]


def build_reordered_tasks(
    tasks: Sequence,
    folder_order: Sequence[str],
    files_order_by_folder: Dict[str, Sequence[str]],
) -> List:
    """Rebuild the flat task list from macro folder order and micro per-folder task keys.

    Any task not listed (e.g., added while the manager was open) is preserved cleanly
    at the end of its folder or queue so no download is ever dropped.
    """
    by_folder: Dict[str, List] = {}
    orig_folders: List[str] = []
    for t in tasks:
        fn = getattr(t, "folder_name", "") or "Downloads"
        if fn not in by_folder:
            by_folder[fn] = []
            orig_folders.append(fn)
        by_folder[fn].append(t)

    seen_folders = set()
    final_folders: List[str] = []
    for fn in folder_order:
        if fn in by_folder and fn not in seen_folders:
            final_folders.append(fn)
            seen_folders.add(fn)
    for fn in orig_folders:
        if fn not in seen_folders:
            final_folders.append(fn)
            seen_folders.add(fn)

    result: List = []
    for fn in final_folders:
        ftasks = by_folder[fn]
        key_to_task = {task_identity(t): t for t in ftasks}
        desired_keys = files_order_by_folder.get(fn) or []
        used = set()
        for k in desired_keys:
            if k in key_to_task and k not in used:
                result.append(key_to_task[k])
                used.add(k)
        for t in ftasks:
            k = task_identity(t)
            if k not in used:
                result.append(t)
                used.add(k)
    return result


def _task_status_rank(task) -> int:
    completed = set(layout_manager.COMPLETED_STATUSES)
    st = getattr(task, "status", "") or ""
    if st in completed:
        return 10
    if st in _TASK_STATUS_TIER:
        return _TASK_STATUS_TIER[st]
    if "Error" in st or st in ("Corrupt", "CAPTCHA Timeout", "Cancelled"):
        return 6
    return 7


def _folder_status_rank(ftasks: Sequence) -> int:
    completed = set(layout_manager.COMPLETED_STATUSES)
    if ftasks and all(getattr(t, "status", "") in completed for t in ftasks):
        return 10
    best = 9
    for t in ftasks:
        r = _task_status_rank(t)
        if r < best:
            best = r
    return best


def _sort_files_in_folder(ftasks: Sequence, mode: str) -> List:
    """Sort individual files/parts within a folder according to the selected auto-sort mode."""
    if mode == "smart_default":
        # Active/Pending first -> Queued/Paused -> Completed; within each tier, smallest known file first, then natural name
        def _key(t):
            tb = getattr(t, "total_bytes", 0) or 0
            return (
                _task_status_rank(t),
                0 if tb > 0 else 1,
                tb,
                natural_sort_key(getattr(t, "filename", "")),
            )
        return sorted(ftasks, key=_key)

    if mode == "smallest_first":
        def _key(t):
            tb = getattr(t, "total_bytes", 0) or 0
            return (
                0 if tb > 0 else 1,
                tb,
                natural_sort_key(getattr(t, "filename", "")),
            )
        return sorted(ftasks, key=_key)

    if mode == "largest_first":
        def _key(t):
            tb = getattr(t, "total_bytes", 0) or 0
            return (
                -tb,
                natural_sort_key(getattr(t, "filename", "")),
            )
        return sorted(ftasks, key=_key)

    # natural
    return sorted(ftasks, key=lambda t: natural_sort_key(getattr(t, "filename", "")))


def auto_sort_queue(tasks: Sequence, mode: str = DEFAULT_AUTOSORT_KEY) -> List:
    """Automatically sort folders (macro) and files within each folder (micro)."""
    groups = group_tasks_by_folder(tasks)

    sorted_groups: List[Tuple[str, List]] = [
        (fn, _sort_files_in_folder(ftasks, mode))
        for fn, ftasks in groups
    ]

    if mode == "smart_default":
        # Matches BrassFork's queue priority: active/unfinished folders first, smallest folder first
        def _folder_key(g):
            fn, ftasks = g
            est = layout_manager.estimate_folder_total_bytes(ftasks)
            return (
                _folder_status_rank(ftasks),
                0 if est > 0 else 1,
                est if est > 0 else len(ftasks),
                natural_sort_key(fn),
            )
        sorted_groups.sort(key=_folder_key)
    elif mode == "smallest_first":
        sorted_groups.sort(
            key=lambda g: (
                0 if layout_manager.estimate_folder_total_bytes(g[1]) > 0 else 1,
                layout_manager.estimate_folder_total_bytes(g[1]) or len(g[1]),
                natural_sort_key(g[0]),
            )
        )
    elif mode == "largest_first":
        sorted_groups.sort(
            key=lambda g: (
                -layout_manager.estimate_folder_total_bytes(g[1]),
                natural_sort_key(g[0]),
            )
        )
    else:
        # natural alphabetical folder order
        sorted_groups.sort(key=lambda g: natural_sort_key(g[0]))

    ordered: List = []
    for _, ftasks in sorted_groups:
        ordered.extend(ftasks)
    return ordered


def move_item_in_list(items: Sequence, index: int, direction: str) -> Tuple[List, int]:
    """Move an element at `index` within a list ('up', 'down', 'top', 'bottom')."""
    out = list(items)
    n = len(out)
    if n <= 1 or index < 0 or index >= n:
        return out, index

    if direction == "up" and index > 0:
        out[index - 1], out[index] = out[index], out[index - 1]
        return out, index - 1
    if direction == "down" and index < n - 1:
        out[index + 1], out[index] = out[index], out[index + 1]
        return out, index + 1
    if direction == "top" and index > 0:
        item = out.pop(index)
        out.insert(0, item)
        return out, 0
    if direction == "bottom" and index < n - 1:
        item = out.pop(index)
        out.append(item)
        return out, n - 1
    return out, index


def _format_size_mb(total_bytes: int) -> str:
    if total_bytes <= 0:
        return "—"
    gb = total_bytes / (1024 ** 3)
    if gb >= 1.0:
        return f"{gb:.2f} GB"
    mb = total_bytes / (1024 ** 2)
    return f"{mb:.1f} MB"


if _HAS_PYQT6:
    _ROLE_KIND = Qt.ItemDataRole.UserRole + 10
    _ROLE_KEY = Qt.ItemDataRole.UserRole + 11

    class _DraggableQueueTree(QTreeWidget):
        """Tree supporting strict macro (folder-only) and micro (same-folder file-only) drag & drop.

        Uses CopyAction + IgnoreAction on drop so Qt's QAbstractItemView::startDrag
        NEVER deletes the moved QTreeWidgetItem after our custom dropEvent re-inserts it.
        """

        def __init__(self, on_reordered, parent=None):
            super().__init__(parent)
            self._on_reordered = on_reordered
            self._dragged_item = None
            self.setColumnCount(3)
            self.setHeaderLabels(["Priority / Archive & Files", "Status", "Parts / Size"])
            self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            self.setDragEnabled(True)
            self.setAcceptDrops(True)
            self.setDropIndicatorShown(True)
            self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
            self.setDefaultDropAction(Qt.DropAction.CopyAction)
            self.setAlternatingRowColors(False)
            self.setUniformRowHeights(True)

            hdr = self.header()
            hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
            hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
            hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
            hdr.setStretchLastSection(True)
            self.setColumnWidth(0, 440)
            self.setColumnWidth(1, 130)
            self.setColumnWidth(2, 160)

        def startDrag(self, supportedActions):
            self._dragged_item = self.currentItem()
            super().startDrag(Qt.DropAction.CopyAction)
            self._dragged_item = None

        def dragMoveEvent(self, event):
            dragged = self._dragged_item or self.currentItem()
            if dragged is None:
                event.ignore()
                return
            drag_kind = dragged.data(0, _ROLE_KIND)
            target = self.itemAt(event.position().toPoint())

            if drag_kind == "folder":
                event.setDropAction(Qt.DropAction.CopyAction)
                event.accept()
                return

            if drag_kind == "file":
                parent_folder = dragged.parent()
                if parent_folder is not None and target is not None and target.parent() is parent_folder:
                    event.setDropAction(Qt.DropAction.CopyAction)
                    event.accept()
                    return

            event.ignore()

        def dropEvent(self, event):
            dragged = self._dragged_item or self.currentItem()
            if dragged is None:
                event.ignore()
                return

            drag_kind = dragged.data(0, _ROLE_KIND)
            target = self.itemAt(event.position().toPoint())
            pos = self.dropIndicatorPosition()

            # MACRO: Top-level folder dragged among top-level folders
            if drag_kind == "folder":
                src_idx = self.indexOfTopLevelItem(dragged)
                if src_idx < 0:
                    event.ignore()
                    return

                if target is None:
                    dest_idx = self.topLevelItemCount()
                else:
                    top_target = target if target.parent() is None else target.parent()
                    if top_target is dragged:
                        event.setDropAction(Qt.DropAction.IgnoreAction)
                        event.accept()
                        return
                    dest_idx = self.indexOfTopLevelItem(top_target)
                    if pos == QAbstractItemView.DropIndicatorPosition.BelowItem or (
                        pos == QAbstractItemView.DropIndicatorPosition.OnItem and src_idx < dest_idx
                    ):
                        dest_idx += 1

                was_expanded = dragged.isExpanded()
                taken = self.takeTopLevelItem(src_idx)
                if dest_idx > src_idx:
                    dest_idx -= 1
                dest_idx = max(0, min(dest_idx, self.topLevelItemCount()))
                self.insertTopLevelItem(dest_idx, taken)
                taken.setExpanded(was_expanded)
                self.setCurrentItem(taken)
                # CRITICAL: IgnoreAction prevents QAbstractItemView::startDrag from deleting the moved row
                event.setDropAction(Qt.DropAction.IgnoreAction)
                event.accept()
                self._on_reordered()
                return

            # MICRO: Child file dragged strictly among sibling files in its own folder
            if drag_kind == "file":
                parent_folder = dragged.parent()
                if parent_folder is None or target is None or target.parent() is not parent_folder:
                    event.ignore()
                    return
                if target is dragged:
                    event.setDropAction(Qt.DropAction.IgnoreAction)
                    event.accept()
                    return

                src_idx = parent_folder.indexOfChild(dragged)
                dest_idx = parent_folder.indexOfChild(target)
                if src_idx < 0 or dest_idx < 0:
                    event.ignore()
                    return
                if pos == QAbstractItemView.DropIndicatorPosition.BelowItem or (
                    pos == QAbstractItemView.DropIndicatorPosition.OnItem and src_idx < dest_idx
                ):
                    dest_idx += 1

                taken = parent_folder.takeChild(src_idx)
                if dest_idx > src_idx:
                    dest_idx -= 1
                dest_idx = max(0, min(dest_idx, parent_folder.childCount()))
                parent_folder.insertChild(dest_idx, taken)
                self.setCurrentItem(taken)
                event.setDropAction(Qt.DropAction.IgnoreAction)
                event.accept()
                self._on_reordered()
                return

            event.ignore()

    class QueueManagerDialog(ThemedModalDialog):
        """Themed modal Download Queue Manager for macro/micro drag-and-drop & auto-sorting."""

        def __init__(self, main_window, tasks, theme_spec, icon_path="", parent=None):
            super().__init__(
                title="Download Queue Manager",
                theme_spec=theme_spec,
                icon_path=icon_path,
                parent=parent or main_window,
            )
            self.main_window = main_window
            self._original_tasks = list(tasks)
            self._working_tasks = list(tasks)
            self.sort_mode = main_window.settings.get("queue_sort_mode", f"auto:{DEFAULT_AUTOSORT_KEY}")
            self._initial_sort_mode = self.sort_mode
            self.result_folder_order: List[str] = []
            self.result_files_by_folder: Dict[str, List[str]] = {}
            self.result_sort_mode: str = self.sort_mode

            self.setMinimumSize(700, 520)
            self.resize(780, 580)

            outer = self.body_layout
            outer.setContentsMargins(18, 14, 18, 16)
            outer.setSpacing(10)

            # Header row
            hdr_row = QHBoxLayout()
            hdr_row.setSpacing(10)
            subtitle = QLabel(
                "Drag folders to change batch priority, or expand a folder to drag individual parts into order."
            )
            subtitle.setObjectName("statLabel")
            subtitle.setWordWrap(True)
            hdr_row.addWidget(subtitle, stretch=1)

            self.mode_badge = QLabel()
            self.mode_badge.setStyleSheet(
                "padding: 3px 9px; border-radius: 10px; font-size: 11px; font-weight: 700;"
            )
            hdr_row.addWidget(self.mode_badge)
            outer.addLayout(hdr_row)

            # Toolbar row: Up / Down / Top / Bottom + Auto-Sort selector
            tools = QHBoxLayout()
            tools.setSpacing(6)

            for label, direction in (("⤒ Top", "top"), ("▲ Up", "up"), ("▼ Down", "down"), ("⤓ Bottom", "bottom")):
                btn = QPushButton(label)
                btn.clicked.connect(lambda _=False, d=direction: self._move_selected(d))
                tools.addWidget(btn)

            tools.addSpacing(8)

            self.autosort_combo = QComboBox()
            for key, text in AUTO_SORT_MODES:
                self.autosort_combo.addItem(text, key)
            if self.sort_mode.startswith("auto:"):
                cur_key = self.sort_mode.split(":", 1)[1]
                idx = self.autosort_combo.findData(cur_key)
                if idx >= 0:
                    self.autosort_combo.setCurrentIndex(idx)
            # Changing the Auto-Sort dropdown immediately applies that sort preview
            self.autosort_combo.activated.connect(lambda _idx: self._apply_auto_sort())
            tools.addWidget(self.autosort_combo)

            auto_btn = QPushButton("Auto-Sort")
            auto_btn.setToolTip("Automatically sort folders and files using the selected rule")
            auto_btn.clicked.connect(self._apply_auto_sort)
            tools.addWidget(auto_btn)

            tools.addStretch(1)

            expand_btn = QPushButton("Expand All")
            expand_btn.clicked.connect(lambda: self.tree.expandAll())
            tools.addWidget(expand_btn)

            collapse_btn = QPushButton("Collapse All")
            collapse_btn.clicked.connect(lambda: self.tree.collapseAll())
            tools.addWidget(collapse_btn)

            outer.addLayout(tools)

            # Draggable macro/micro tree
            self.tree = _DraggableQueueTree(on_reordered=self._on_manual_reorder, parent=self)
            outer.addWidget(self.tree, stretch=1)

            # Footer buttons
            footer = QHBoxLayout()
            footer.setSpacing(8)

            revert_btn = QPushButton("Revert Changes")
            revert_btn.setToolTip("Undo all changes made since opening the Queue Manager")
            revert_btn.clicked.connect(self._revert_changes)
            footer.addWidget(revert_btn)

            reset_auto_btn = QPushButton("Reset to Auto-Sort")
            reset_auto_btn.setToolTip("Discard manual ordering and return to BrassFork's default Active + Smallest First auto-sort")
            reset_auto_btn.clicked.connect(self._reset_to_default_autosort)
            footer.addWidget(reset_auto_btn)

            footer.addStretch(1)

            cancel_btn = QPushButton("Cancel")
            cancel_btn.clicked.connect(self.reject)
            footer.addWidget(cancel_btn)

            apply_btn = QPushButton("Apply Order")
            apply_btn.setObjectName("primaryBtn")
            apply_btn.clicked.connect(self._accept_order)
            footer.addWidget(apply_btn)

            outer.addLayout(footer)

            self._populate_tree(self._working_tasks)
            self._refresh_mode_badge()

        def _refresh_mode_badge(self):
            if self.sort_mode == "manual":
                self.mode_badge.setText("Manual Order")
                self.mode_badge.setStyleSheet(
                    "padding: 3px 9px; border-radius: 10px; font-size: 11px; font-weight: 700; "
                    "background-color: rgba(212, 162, 76, 0.22); color: #e2b969; border: 1px solid #d4a24c;"
                )
            else:
                mode_key = self.sort_mode.split(":", 1)[1] if ":" in self.sort_mode else DEFAULT_AUTOSORT_KEY
                label = dict(AUTO_SORT_MODES).get(mode_key, "Default (Active + Smallest First)")
                self.mode_badge.setText(f"Auto-Sort: {label}")
                self.mode_badge.setStyleSheet(
                    "padding: 3px 9px; border-radius: 10px; font-size: 11px; font-weight: 700; "
                    "background-color: rgba(63, 185, 80, 0.18); color: #3fb950; border: 1px solid #2ea043;"
                )

        def _populate_tree(self, tasks):
            expanded_folders = set()
            for i in range(self.tree.topLevelItemCount()):
                it = self.tree.topLevelItem(i)
                if it.isExpanded():
                    expanded_folders.add(it.data(0, _ROLE_KEY))

            self.tree.clear()
            groups = group_tasks_by_folder(tasks)
            completed_set = set(layout_manager.COMPLETED_STATUSES)

            for f_idx, (folder_name, ftasks) in enumerate(groups, start=1):
                est_bytes = layout_manager.estimate_folder_total_bytes(ftasks)
                all_done = bool(ftasks) and all(getattr(t, "status", "") in completed_set for t in ftasks)
                active_cnt = sum(1 for t in ftasks if getattr(t, "status", "") in ("Downloading", "Starting..."))
                if all_done:
                    f_status = "Completed"
                elif active_cnt > 0:
                    f_status = f"Downloading ({active_cnt})"
                else:
                    f_status = ftasks[0].status if ftasks else "Queued"

                f_item = QTreeWidgetItem(self.tree)
                f_item.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsDragEnabled
                    | Qt.ItemFlag.ItemIsDropEnabled
                )
                f_item.setData(0, _ROLE_KIND, "folder")
                f_item.setData(0, _ROLE_KEY, folder_name)
                f_item.setText(0, f"#{f_idx}  {folder_name}")
                f_item.setToolTip(0, folder_name)
                f_item.setText(1, f_status)
                f_item.setText(2, f"{len(ftasks)} part(s) • {_format_size_mb(est_bytes)}")

                for t_idx, t in enumerate(ftasks, start=1):
                    c_item = QTreeWidgetItem(f_item)
                    c_item.setFlags(
                        Qt.ItemFlag.ItemIsEnabled
                        | Qt.ItemFlag.ItemIsSelectable
                        | Qt.ItemFlag.ItemIsDragEnabled
                        | Qt.ItemFlag.ItemIsDropEnabled
                    )
                    c_item.setData(0, _ROLE_KIND, "file")
                    c_item.setData(0, _ROLE_KEY, task_identity(t))
                    c_item.setText(0, f"{t_idx}.  {getattr(t, 'filename', '')}")
                    c_item.setToolTip(0, getattr(t, 'filename', ''))
                    c_item.setText(1, getattr(t, "status", ""))
                    c_item.setText(2, _format_size_mb(getattr(t, "total_bytes", 0) or 0))

                f_item.setExpanded(folder_name in expanded_folders)

        def _renumber_tree(self):
            for i in range(self.tree.topLevelItemCount()):
                f_item = self.tree.topLevelItem(i)
                folder_name = f_item.data(0, _ROLE_KEY)
                f_item.setText(0, f"#{i + 1}  {folder_name}")
                for j in range(f_item.childCount()):
                    c_item = f_item.child(j)
                    raw = c_item.text(0)
                    if ".  " in raw:
                        fname = raw.split(".  ", 1)[1]
                    else:
                        fname = raw
                    c_item.setText(0, f"{j + 1}.  {fname}")

        def _on_manual_reorder(self):
            self.sort_mode = "manual"
            self._renumber_tree()
            self._refresh_mode_badge()

        def _move_selected(self, direction: str):
            cur = self.tree.currentItem()
            if cur is None:
                return
            kind = cur.data(0, _ROLE_KIND)
            if kind == "folder":
                idx = self.tree.indexOfTopLevelItem(cur)
                n = self.tree.topLevelItemCount()
                if idx < 0 or n <= 1:
                    return
                items = [self.tree.topLevelItem(i) for i in range(n)]
                _, new_idx = move_item_in_list(items, idx, direction)
                if new_idx == idx:
                    return
                was_expanded = cur.isExpanded()
                taken = self.tree.takeTopLevelItem(idx)
                self.tree.insertTopLevelItem(new_idx, taken)
                taken.setExpanded(was_expanded)
                self.tree.setCurrentItem(taken)
                self._on_manual_reorder()
            elif kind == "file":
                parent = cur.parent()
                if parent is None:
                    return
                idx = parent.indexOfChild(cur)
                n = parent.childCount()
                if idx < 0 or n <= 1:
                    return
                items = [parent.child(i) for i in range(n)]
                _, new_idx = move_item_in_list(items, idx, direction)
                if new_idx == idx:
                    return
                taken = parent.takeChild(idx)
                parent.insertChild(new_idx, taken)
                self.tree.setCurrentItem(taken)
                self._on_manual_reorder()

        def _extract_order_from_tree(self) -> Tuple[List[str], Dict[str, List[str]]]:
            folder_order: List[str] = []
            files_by_folder: Dict[str, List[str]] = {}
            for i in range(self.tree.topLevelItemCount()):
                f_item = self.tree.topLevelItem(i)
                fn = f_item.data(0, _ROLE_KEY)
                folder_order.append(fn)
                files_by_folder[fn] = [
                    f_item.child(j).data(0, _ROLE_KEY) for j in range(f_item.childCount())
                ]
            return folder_order, files_by_folder

        def _apply_auto_sort(self):
            mode_key = self.autosort_combo.currentData() or DEFAULT_AUTOSORT_KEY
            # Always derive from current tree state's full task set so nothing is ever lost
            folder_order, files_by_folder = self._extract_order_from_tree()
            current_tasks = build_reordered_tasks(self._original_tasks, folder_order, files_by_folder)
            self._working_tasks = auto_sort_queue(current_tasks, mode=mode_key)
            self.sort_mode = f"auto:{mode_key}"
            self._populate_tree(self._working_tasks)
            self._refresh_mode_badge()

        def _reset_to_default_autosort(self):
            idx = self.autosort_combo.findData(DEFAULT_AUTOSORT_KEY)
            if idx >= 0:
                self.autosort_combo.setCurrentIndex(idx)
            self._working_tasks = auto_sort_queue(self._original_tasks, mode=DEFAULT_AUTOSORT_KEY)
            self.sort_mode = f"auto:{DEFAULT_AUTOSORT_KEY}"
            self._populate_tree(self._working_tasks)
            self._refresh_mode_badge()

        def _revert_changes(self):
            self._working_tasks = list(self._original_tasks)
            self.sort_mode = self._initial_sort_mode
            self._populate_tree(self._working_tasks)
            self._refresh_mode_badge()

        def _accept_order(self):
            self.result_folder_order, self.result_files_by_folder = self._extract_order_from_tree()
            self.result_sort_mode = self.sort_mode
            self.accept()
