"""Modular layout presets and dock persistence helpers for BrassFork.

Kept Qt-free (pure Python) so layout definitions, preset validation, and state
serialization are unit-testable headlessly.
"""

from __future__ import annotations

from typing import Dict, List, Tuple

TORRENT_SUBPANEL_IDS: Tuple[str, ...] = (
    "torrent_pieces",
    "torrent_general",
    "torrent_graph",
    "torrent_trackers",
    "torrent_peers",
    "torrent_content",
    "torrent_webseeds",
)

CORE_PANEL_IDS: Tuple[str, ...] = ("ingest", "telemetry", "controls", "torrent_details")

PANEL_IDS: Tuple[str, ...] = CORE_PANEL_IDS + TORRENT_SUBPANEL_IDS

PANEL_META: Dict[str, Dict[str, str]] = {
    "ingest": {
        "title": "Ingest & Links",
        "handle": "⋮⋮  DOWNLOAD QUEUE INGEST",
        "object_name": "dockIngest",
    },
    "telemetry": {
        "title": "Live Telemetry",
        "handle": "⋮⋮  LIVE TELEMETRY",
        "object_name": "dockTelemetry",
    },
    "controls": {
        "title": "Action Controls",
        "handle": "⋮⋮  ACTION CONTROLS",
        "object_name": "dockControls",
    },
    "torrent_details": {
        "title": "Torrent Details",
        "handle": "⋮⋮  TORRENT DETAILS",
        "object_name": "dockTorrentDetails",
    },
    "torrent_pieces": {
        "title": "Pieces Bar",
        "handle": "⋮⋮  PIECES BAR",
        "object_name": "dockTorrentPieces",
    },
    "torrent_general": {
        "title": "Torrent General",
        "handle": "⋮⋮  TORRENT GENERAL",
        "object_name": "dockTorrentGeneral",
    },
    "torrent_graph": {
        "title": "Torrent Graph",
        "handle": "⋮⋮  TORRENT GRAPH",
        "object_name": "dockTorrentGraph",
    },
    "torrent_trackers": {
        "title": "Torrent Trackers",
        "handle": "⋮⋮  TORRENT TRACKERS",
        "object_name": "dockTorrentTrackers",
    },
    "torrent_peers": {
        "title": "Torrent Peers",
        "handle": "⋮⋮  TORRENT PEERS",
        "object_name": "dockTorrentPeers",
    },
    "torrent_content": {
        "title": "Torrent Content",
        "handle": "⋮⋮  TORRENT CONTENT",
        "object_name": "dockTorrentContent",
    },
    "torrent_webseeds": {
        "title": "Torrent HTTP Sources",
        "handle": "⋮⋮  TORRENT HTTP SOURCES",
        "object_name": "dockTorrentWebseeds",
    },
}

DEFAULT_PRESET = "Modern Sidebar"

# Each preset declares dock areas ("left", "right", "top", "bottom"),
# optional vertical/horizontal split pairs, optional tabification pairs,
# and initial panel visibility.
LAYOUT_PRESETS: Dict[str, Dict] = {
    "Modern Sidebar": {
        "description": "Sleek left sidebar with Ingest & Live Telemetry, full-height Queue hero, and Action Controls.",
        "description_with_torrent_details": "Sleek left sidebar with Ingest & Live Telemetry, full-height Queue hero, Action Controls, and bottom Torrent Details.",
        "areas": {
            "ingest": "left",
            "telemetry": "left",
            "controls": "bottom",
            "torrent_details": "bottom",
            "torrent_pieces": "bottom",
            "torrent_general": "bottom",
            "torrent_graph": "bottom",
            "torrent_trackers": "bottom",
            "torrent_peers": "bottom",
            "torrent_content": "bottom",
            "torrent_webseeds": "bottom",
        },
        "splits": [
            ("ingest", "telemetry", "vertical"),
            ("controls", "torrent_details", "vertical"),
        ],
        "tabify": [],
        "sizes": {
            "left_width": 340,
            "telemetry_height": 175,
            "torrent_details_height": 225,
        },
        "visible": {
            "ingest": True,
            "telemetry": True,
            "controls": True,
            "torrent_details": False,
            "torrent_pieces": False,
            "torrent_general": False,
            "torrent_graph": False,
            "torrent_trackers": False,
            "torrent_peers": False,
            "torrent_content": False,
            "torrent_webseeds": False,
            "search_bar": True,
        },
    },
    "Classic Bento": {
        "description": "Original horizontal top Bento header (Ingest left, Telemetry right) over the Queue and Action Controls.",
        "description_with_torrent_details": "Original horizontal top Bento header (Ingest left, Telemetry right) over the Queue, Action Controls, and bottom Torrent Details.",
        "areas": {
            "ingest": "top",
            "telemetry": "top",
            "controls": "bottom",
            "torrent_details": "bottom",
            "torrent_pieces": "bottom",
            "torrent_general": "bottom",
            "torrent_graph": "bottom",
            "torrent_trackers": "bottom",
            "torrent_peers": "bottom",
            "torrent_content": "bottom",
            "torrent_webseeds": "bottom",
        },
        "splits": [
            ("ingest", "telemetry", "horizontal"),
            ("controls", "torrent_details", "vertical"),
        ],
        "tabify": [],
        "sizes": {
            "top_height": 175,
            "ingest_ratio": 0.65,
            "torrent_details_height": 225,
        },
        "visible": {
            "ingest": True,
            "telemetry": True,
            "controls": True,
            "torrent_details": False,
            "torrent_pieces": False,
            "torrent_general": False,
            "torrent_graph": False,
            "torrent_trackers": False,
            "torrent_peers": False,
            "torrent_content": False,
            "torrent_webseeds": False,
            "search_bar": True,
        },
    },
    "Command Center": {
        "description": "Widescreen 3-column workstation: Ingest left, Queue center, Live Telemetry right, and Action Controls bottom.",
        "description_with_torrent_details": "Widescreen 3-column workstation: Ingest left, Queue center, Live Telemetry right, Action Controls, and bottom Torrent Details.",
        "areas": {
            "ingest": "left",
            "telemetry": "right",
            "controls": "bottom",
            "torrent_details": "bottom",
            "torrent_pieces": "bottom",
            "torrent_general": "bottom",
            "torrent_graph": "bottom",
            "torrent_trackers": "bottom",
            "torrent_peers": "bottom",
            "torrent_content": "bottom",
            "torrent_webseeds": "bottom",
        },
        "splits": [
            ("controls", "torrent_details", "vertical"),
        ],
        "tabify": [],
        "sizes": {
            "left_width": 320,
            "right_width": 270,
            "torrent_details_height": 225,
        },
        "visible": {
            "ingest": True,
            "telemetry": True,
            "controls": True,
            "torrent_details": False,
            "torrent_pieces": False,
            "torrent_general": False,
            "torrent_graph": False,
            "torrent_trackers": False,
            "torrent_peers": False,
            "torrent_content": False,
            "torrent_webseeds": False,
            "search_bar": True,
        },
    },
    "Compact Focus": {
        "description": "Queue-first minimal layout: Ingest & Telemetry tabbed on the right, with Action Controls on the bottom.",
        "description_with_torrent_details": "Queue-first minimal layout: Ingest & Telemetry tabbed on the right, with Action Controls and bottom Torrent Details.",
        "areas": {
            "ingest": "right",
            "telemetry": "right",
            "controls": "bottom",
            "torrent_details": "bottom",
            "torrent_pieces": "bottom",
            "torrent_general": "bottom",
            "torrent_graph": "bottom",
            "torrent_trackers": "bottom",
            "torrent_peers": "bottom",
            "torrent_content": "bottom",
            "torrent_webseeds": "bottom",
        },
        "splits": [
            ("controls", "torrent_details", "vertical"),
        ],
        "tabify": [
            ("ingest", "telemetry"),
        ],
        "sizes": {
            "right_width": 310,
            "torrent_details_height": 225,
        },
        "visible": {
            "ingest": True,
            "telemetry": True,
            "controls": True,
            "torrent_details": False,
            "torrent_pieces": False,
            "torrent_general": False,
            "torrent_graph": False,
            "torrent_trackers": False,
            "torrent_peers": False,
            "torrent_content": False,
            "torrent_webseeds": False,
            "search_bar": True,
        },
    },
}


def list_preset_names() -> List[str]:
    """Return ordered list of built-in layout preset names."""
    return list(LAYOUT_PRESETS.keys())


def resolve_preset(name: str) -> Tuple[str, Dict]:
    """Resolve a layout preset name, falling back cleanly to DEFAULT_PRESET."""
    if name in LAYOUT_PRESETS:
        return name, LAYOUT_PRESETS[name]
    return DEFAULT_PRESET, LAYOUT_PRESETS[DEFAULT_PRESET]


def matches_queue_filter(filename: str, status: str, query: str, category: str) -> bool:
    """Pure filter predicate for the modern Queue Search & Status Pill bar."""
    cat = (category or "All").strip().lower()
    st = (status or "").strip()
    if cat == "active":
        if st not in (
            "Downloading",
            "Active",
            "Starting...",
            "Extracting...", "Verifying...",
            "Solving CAPTCHA...",
            "Waiting for you to solve CAPTCHA",
            "Queued",
            "Pending",
            "Paused",
        ):
            return False
    elif cat == "done":
        if st not in ("Completed", "Completed ✓", "Extracted", "Verified"):
            return False
    elif cat == "errors":
        if not ("Error" in st or st in ("Contains Errors", "CAPTCHA Timeout", "Cancelled", "Extract Cancelled", "Corrupt")):
            return False

    q = (query or "").strip().lower()
    if q:
        haystack = f"{filename or ''} {st}".lower()
        return q in haystack
    return True


COMPLETED_STATUSES = ("Completed", "Completed ✓", "Extracted", "Extract Cancelled", "Verified")
AUTOSTART_ELIGIBLE_STATUSES = ("Queued", "Paused", "Pending")


def estimate_folder_total_bytes(folder_tasks) -> int:
    """Estimate total size of a download folder (in bytes) for smallest-folder-first ordering.

    Uses known task.total_bytes, estimating unknown .rar/.zip parts from the folder's
    largest known part (matching BrassFork's batch size calculation).
    """
    largest_known = 0
    for t in folder_tasks:
        tb = getattr(t, "total_bytes", 0) or 0
        if tb > largest_known:
            largest_known = tb

    total = 0
    for t in folder_tasks:
        tb = getattr(t, "total_bytes", 0) or 0
        if tb > 0:
            total += tb
        else:
            fname = (getattr(t, "filename", "") or "").lower()
            if largest_known > 0 and (fname.endswith(".rar") or fname.endswith(".zip")):
                total += largest_known
    return total


def select_boot_autostart_tasks(all_tasks, global_autostart: bool):
    """Return ordered list of tasks to auto-start on boot.

    - Includes unfinished tasks explicitly marked `task.auto_start == True`.
    - If `global_autostart` is True, also includes all unfinished Queued/Paused/Pending tasks.
    - Orders folders strictly from smallest total folder size to largest total folder size
      (explicitly marked folders first, then remaining folders), while preserving the
      natural file order inside each folder.
    """
    folders_all = {}
    folder_order = []
    for t in all_tasks:
        fn = getattr(t, "folder_name", "") or ""
        if fn not in folders_all:
            folders_all[fn] = []
            folder_order.append(fn)
        folders_all[fn].append(t)

    eligible_by_folder = {}
    folder_has_explicit = {}
    for fn in folder_order:
        ftasks = folders_all[fn]
        picked = []
        explicit = False
        for t in ftasks:
            st = getattr(t, "status", "")
            if st not in AUTOSTART_ELIGIBLE_STATUSES:
                continue
            is_exp = bool(getattr(t, "auto_start", False))
            if is_exp:
                explicit = True
            if is_exp or global_autostart:
                picked.append(t)
        if picked:
            eligible_by_folder[fn] = picked
            folder_has_explicit[fn] = explicit

    def _folder_sort_key(fn):
        est = estimate_folder_total_bytes(folders_all[fn])
        # Explicitly right-click marked folders first; then known-size folders smallest->largest;
        # folders with completely unknown size last, ordered by fewest parts first.
        explicit_rank = 0 if folder_has_explicit.get(fn) else 1
        unknown_rank = 0 if est > 0 else 1
        size_metric = est if est > 0 else len(folders_all[fn])
        return (explicit_rank, unknown_rank, size_metric, folder_order.index(fn))

    ordered_folders = sorted(eligible_by_folder.keys(), key=_folder_sort_key)
    ordered_tasks = []
    for fn in ordered_folders:
        ordered_tasks.extend(eligible_by_folder[fn])
    return ordered_tasks
PANEL_MIN_SIZES: Dict[str, Tuple[int, int]] = {
    "ingest": (300, 240),
    "telemetry": (260, 175),
    "controls": (520, 68),
    "torrent_details": (360, 175),
    "torrent_pieces": (320, 74),
    "torrent_general": (340, 175),
    "torrent_graph": (340, 175),
    "torrent_trackers": (340, 175),
    "torrent_peers": (340, 175),
    "torrent_content": (340, 175),
    "torrent_webseeds": (340, 175),
}

CONTROLS_VERTICAL_MIN_SIZE: Tuple[int, int] = (190, 320)


def get_panel_min_size(panel_id: str, is_vertical: bool = False) -> Tuple[int, int]:
    """Return sensible (min_width, min_height) for a popped-out panel window."""
    if panel_id == "controls" and is_vertical:
        return CONTROLS_VERTICAL_MIN_SIZE
    return PANEL_MIN_SIZES.get(panel_id, (280, 180))


def compute_popout_geometry(
    panel_id: str,
    current_rect: Tuple[int, int, int, int],
    saved_geom: Dict | None = None,
    screen_rect: Tuple[int, int, int, int] | None = None,
) -> Tuple[int, int, int, int]:
    """Compute (x, y, width, height) for popping out a dock panel into a standalone window.

    Preserves the panel's current docked size (or reuses valid saved floating dimensions),
    enforces per-panel minimums so controls never clip, offsets slightly from the docked
    position for clear visual separation, and clamps inside the available screen bounds.
    """
    cx, cy, cw, ch = (int(v) for v in current_rect)
    is_vertical = (panel_id == "controls" and ch > cw)
    min_w, min_h = get_panel_min_size(panel_id, is_vertical=is_vertical)

    if isinstance(saved_geom, dict) and all(k in saved_geom for k in ("x", "y", "w", "h")):
        try:
            sw_saved = int(saved_geom["w"])
            sh_saved = int(saved_geom["h"])
            sx_saved = int(saved_geom["x"])
            sy_saved = int(saved_geom["y"])
            saved_vertical = (panel_id == "controls" and sh_saved > sw_saved)
            smin_w, smin_h = get_panel_min_size(panel_id, is_vertical=saved_vertical)
            w = max(sw_saved, smin_w)
            h = max(sh_saved, smin_h)
            x, y = sx_saved, sy_saved
        except (TypeError, ValueError):
            w = max(cw, min_w)
            h = max(ch, min_h)
            x, y = cx + 24, cy + 24
    else:
        w = max(cw, min_w)
        h = max(ch, min_h)
        x, y = cx + 24, cy + 24

    if screen_rect is not None:
        sx, sy, sw, sh = (int(v) for v in screen_rect)
        max_w = max(min_w, sw - 40)
        max_h = max(min_h, sh - 40)
        w = min(w, max_w)
        h = min(h, max_h)
        x = max(sx + 10, min(x, sx + sw - w - 10))
        y = max(sy + 10, min(y, sy + sh - h - 10))

    return (x, y, w, h)


def get_first_boot_dialog_sequence(settings: Dict) -> List[str]:
    """Return the ordered list of first-boot dialogs to present sequentially.

    On a fresh launch, always shows 'welcome' first, followed by 'appearance_setup'
    immediately after the user dismisses the Welcome dialog.
    """
    seq: List[str] = []
    if settings.get("show_warning_dialog", True):
        seq.append("welcome")
    if not settings.get("first_launch_setup_done", False):
        seq.append("appearance_setup")
    return seq


def get_preset_description(preset_name: str, include_torrent_details: bool = False) -> str:
    """Return the layout preset description matching whether Torrent Details is enabled in built-in layouts."""
    spec = LAYOUT_PRESETS.get(preset_name) or LAYOUT_PRESETS[DEFAULT_PRESET]
    if include_torrent_details:
        return spec.get("description_with_torrent_details") or spec.get("description", "")
    return spec.get("description", "")
