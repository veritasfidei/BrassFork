"""Custom theme discovery, color-token stylesheet generation, and background support.

Kept Qt-free (pure Python) so it can be unit-tested headlessly alongside
`ui_style.py`. Built-in "Dark" and "Light" themes preserve the exact upstream
stylesheets from `theme_styles.py`, while custom JSON themes in `themes/` or
`~/.silverspoon_themes/` can customize colors, fonts, custom-painted widgets,
optional QSS overrides, and a background image with a readability scrim.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import threading
import sys
from typing import Any, Dict, List, Optional, Tuple

from theme_styles import (
    DARK_THEME_QSS,
    LIGHT_THEME_QSS,
    _CHECK_GREY,
    _CHECK_GREY_DARK,
    _CHECK_WHITE,
    _DOT_GREY,
    _DOT_GREY_DARK,
    _DOT_WHITE,
)

BUILTIN_THEMES = ("Dark", "Light")

_DEFAULT_FONT_FAMILY = (
    '-apple-system, BlinkMacSystemFont, "Segoe UI", "Inter", '
    '"Roboto", "Helvetica Neue", sans-serif'
)

# Default token palettes used as inheritance bases for custom themes.
BASE_TOKENS: Dict[str, Dict[str, Any]] = {
    "Dark": {
        "base": "Dark",
        "font_family": _DEFAULT_FONT_FAMILY,
        "font_size": 13,
        "background": {
            "image": "",
            "opacity": 0.45,
            "scrim_color": "#0d0f12",
            "scrim_opacity": 0.55,
            "fit": "cover",
        },
        "colors": {
            "window_bg": "#0d0f12",
            "palette_window": "#0f1115",
            "palette_base": "#0d0f14",
            "palette_alt_base": "#161922",
            "surface": "#14171d",
            "surface_hover": "#191d25",
            "surface_solid": "#14171d",
            "input_bg": "#0a0c0f",
            "input_focus_bg": "#0d1015",
            "tree_bg": "#101318",
            "tree_hover": "#171b22",
            "tree_selected": "#1c222d",
            "tree_selected_text": "#ffffff",
            "header_bg": "#14171d",
            "menubar_bg": "#0d0f12",
            "menubar_border": "#1c2128",
            "menubar_hover": "#1c2128",
            "menu_bg": "#14171d",
            "border": "#222731",
            "border_hover": "#2d3442",
            "input_hover_border": "#323a48",
            "text": "#e6edf3",
            "text_secondary": "#c9d1d9",
            "text_muted": "#8b949e",
            "section_title": "#6e7681",
            "header_text": "#7d8590",
            "text_disabled": "#484f58",
            "accent": "#58a6ff",
            "accent_bg": "#1f6feb",
            "accent_hover": "#388bfd",
            "accent_pressed": "#1158c7",
            "accent_text": "#ffffff",
            "speed": "#3fb950",
            "success_bg": "#238636",
            "success_border": "#2ea043",
            "success_hover": "#2ea043",
            "success_hover_border": "#3fb950",
            "success_pressed": "#196c2e",
            "warning_bg": "#9e6a03",
            "warning_border": "#bb8009",
            "warning_hover": "#bb8009",
            "warning_hover_border": "#d29922",
            "danger_bg": "#da3633",
            "danger_border": "#f85149",
            "danger_hover": "#f85149",
            "danger_hover_border": "#ff7b72",
            "purple_bg": "#8957e5",
            "purple_border": "#a371f7",
            "purple_hover": "#a371f7",
            "dark_red_bg": "#4d1212",
            "dark_red_border": "#731b1b",
            "dark_red_hover": "#6b1818",
            "dark_red_hover_border": "#942222",
            "btn_bg": "#1c2128",
            "btn_border": "#2d333b",
            "btn_hover_bg": "#282f38",
            "btn_hover_border": "#444c56",
            "btn_pressed_bg": "#14181f",
            "btn_disabled_bg": "#12151a",
            "btn_disabled_border": "#1c2128",
            "indicator_border": "#303746",
            "indicator_disabled_bg": "#161b22",
            "indicator_disabled_border": "#21262d",
            "groupbox_bg": "#101318",
            "groupbox_title_bg": "#0d0f12",
            "scrollbar_handle": "#262c38",
            "scrollbar_hover": "#3b4455",
            "tooltip_bg": "#161b22",
            "tooltip_text": "#f0f6fc",
            "tooltip_border": "#30363d",
            "bright_text": "#ff7b72",
        },
        "widgets": {
            "speed_graph_bg": "rgba(10, 12, 16, 0.63)",
            "speed_graph_border": "rgba(34, 39, 49, 0.55)",
            "speed_graph_line": "#3fb950",
            "progress_trough": "rgba(28, 34, 44, 0.55)",
            "progress_trough_border": "rgba(45, 55, 70, 0.47)",
            "progress_download_start": "#38bdf8",
            "progress_download_end": "#1d4ed8",
            "progress_done_start": "#22c55e",
            "progress_done_end": "#15803d",
            "progress_extract_start": "#a78bfa",
            "progress_extract_end": "#6d28d9",
            "progress_error_start": "#64748b",
            "progress_error_end": "#475569",
            "clock_active": "#3fb950",
            "clock_idle": "#58a6ff",
            "clock_face": "#0d1117",
            "clock_tick": "rgba(139, 148, 158, 0.78)",
            "clock_hand": "#f0f6fc",
            "status_active": "#0ea5e9",
            "status_active_text": "#7dd3fc",
            "status_done": "#22c55e",
            "status_done_text": "#86efac",
            "status_paused": "#eab308",
            "status_paused_text": "#fde047",
            "status_error": "#ef4444",
            "status_error_text": "#fca5a5",
            "status_idle": "#64748b",
            "status_idle_text": "#cbd5e1",
        },
        "qss_extra": "",
    },
    "Light": {
        "base": "Light",
        "font_family": _DEFAULT_FONT_FAMILY,
        "font_size": 13,
        "background": {
            "image": "",
            "opacity": 0.35,
            "scrim_color": "#f6f8fa",
            "scrim_opacity": 0.65,
            "fit": "cover",
        },
        "colors": {
            "window_bg": "#f6f8fa",
            "palette_window": "#f6f8fa",
            "palette_base": "#ffffff",
            "palette_alt_base": "#f6f8fa",
            "surface": "#ffffff",
            "surface_hover": "#ffffff",
            "surface_solid": "#ffffff",
            "input_bg": "#ffffff",
            "input_focus_bg": "#ffffff",
            "tree_bg": "#ffffff",
            "tree_hover": "#f3f4f6",
            "tree_selected": "#e8f0fe",
            "tree_selected_text": "#0969da",
            "header_bg": "#f6f8fa",
            "menubar_bg": "#f6f8fa",
            "menubar_border": "#d0d7de",
            "menubar_hover": "#eaeef2",
            "menu_bg": "#ffffff",
            "border": "#d0d7de",
            "border_hover": "#afb8c1",
            "input_hover_border": "#8c959f",
            "text": "#1f2328",
            "text_secondary": "#24292f",
            "text_muted": "#57606a",
            "section_title": "#656d76",
            "header_text": "#57606a",
            "text_disabled": "#8c959f",
            "accent": "#0969da",
            "accent_bg": "#0969da",
            "accent_hover": "#085fc5",
            "accent_pressed": "#074794",
            "accent_text": "#ffffff",
            "speed": "#1a7f37",
            "success_bg": "#1f883d",
            "success_border": "#1a7f37",
            "success_hover": "#1a7f37",
            "success_hover_border": "#1a7f37",
            "success_pressed": "#15682c",
            "warning_bg": "#9a6700",
            "warning_border": "#825600",
            "warning_hover": "#825600",
            "warning_hover_border": "#825600",
            "danger_bg": "#d1242f",
            "danger_border": "#b62324",
            "danger_hover": "#b62324",
            "danger_hover_border": "#b62324",
            "purple_bg": "#8250df",
            "purple_border": "#6e40c9",
            "purple_hover": "#6e40c9",
            "dark_red_bg": "#6e0c1f",
            "dark_red_border": "#570918",
            "dark_red_hover": "#570918",
            "dark_red_hover_border": "#570918",
            "btn_bg": "#f6f8fa",
            "btn_border": "#d0d7de",
            "btn_hover_bg": "#eaeef2",
            "btn_hover_border": "#8c959f",
            "btn_pressed_bg": "#e1e4e8",
            "btn_disabled_bg": "#f6f8fa",
            "btn_disabled_border": "#e1e4e8",
            "indicator_border": "#d0d7de",
            "indicator_disabled_bg": "#f6f8fa",
            "indicator_disabled_border": "#e1e4e8",
            "groupbox_bg": "#ffffff",
            "groupbox_title_bg": "#f6f8fa",
            "scrollbar_handle": "#d0d7de",
            "scrollbar_hover": "#afb8c1",
            "tooltip_bg": "#24292f",
            "tooltip_text": "#ffffff",
            "tooltip_border": "#1f2328",
            "bright_text": "#cf222e",
        },
        "widgets": {
            "speed_graph_bg": "rgba(241, 245, 249, 0.63)",
            "speed_graph_border": "rgba(203, 213, 225, 0.55)",
            "speed_graph_line": "#1a7f37",
            "progress_trough": "#e2e8f0",
            "progress_trough_border": "#cbd5e1",
            "progress_download_start": "#0284c7",
            "progress_download_end": "#0369a1",
            "progress_done_start": "#16a34a",
            "progress_done_end": "#15803d",
            "progress_extract_start": "#7c3aed",
            "progress_extract_end": "#5b21b6",
            "progress_error_start": "#94a3b8",
            "progress_error_end": "#64748b",
            "clock_active": "#1a7f37",
            "clock_idle": "#0969da",
            "clock_face": "#ffffff",
            "clock_tick": "rgba(101, 109, 118, 0.75)",
            "clock_hand": "#1f2328",
            "status_active": "#38bdf8",
            "status_active_text": "#075985",
            "status_done": "#4ade80",
            "status_done_text": "#166534",
            "status_paused": "#facc15",
            "status_paused_text": "#854d0e",
            "status_error": "#f87171",
            "status_error_text": "#991b1b",
            "status_idle": "#cbd5e1",
            "status_idle_text": "#334155",
        },
        "qss_extra": "",
    },
}


# Active theme state shared across custom-painted widgets in the process.
_ACTIVE_THEME: Dict[str, Any] = {}


def set_active_theme(theme_spec: Dict[str, Any]) -> None:
    """Record the currently applied resolved theme specification."""
    global _ACTIVE_THEME
    _ACTIVE_THEME = theme_spec


def get_active_theme() -> Dict[str, Any]:
    """Return the currently applied resolved theme (defaults to Dark)."""
    if not _ACTIVE_THEME:
        return resolve_theme("Dark")
    return _ACTIVE_THEME


def get_bundled_themes_dir() -> str:
    """Return the bundled `themes/` directory (dev or PyInstaller frozen)."""
    if getattr(sys, "_MEIPASS", None):
        return os.path.join(sys._MEIPASS, "themes")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "themes")


def get_user_themes_dir() -> str:
    """Return the per-user custom themes directory (`~/.silverspoon_themes`)."""
    return os.path.expanduser("~/.silverspoon_themes")


def get_theme_search_dirs(extra_dirs: Optional[List[str]] = None) -> List[str]:
    """Return directories scanned for custom themes in ascending priority order."""
    dirs = [get_bundled_themes_dir(), get_user_themes_dir()]
    if extra_dirs:
        dirs.extend(extra_dirs)
    return dirs


def parse_color_rgba(value: str, default: Tuple[int, int, int, int] = (255, 255, 255, 255)) -> Tuple[int, int, int, int]:
    """Parse `#rgb`, `#rrggbb`, `#rrggbbaa`, or `rgba(r, g, b, a)` into `(r, g, b, a)` 0..255."""
    if not isinstance(value, str):
        return default
    s = value.strip()
    if s.startswith("#"):
        h = s[1:]
        try:
            if len(h) == 3:
                return (int(h[0] * 2, 16), int(h[1] * 2, 16), int(h[2] * 2, 16), 255)
            if len(h) == 6:
                return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255)
            if len(h) == 8:
                return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16))
        except ValueError:
            return default
    if s.lower().startswith("rgba(") and s.endswith(")"):
        parts = [p.strip() for p in s[5:-1].split(",")]
        if len(parts) == 4:
            try:
                r, g, b = int(float(parts[0])), int(float(parts[1])), int(float(parts[2]))
                a_raw = float(parts[3])
                a = int(round(a_raw * 255)) if a_raw <= 1.0 else int(round(a_raw))
                return (
                    max(0, min(255, r)),
                    max(0, min(255, g)),
                    max(0, min(255, b)),
                    max(0, min(255, a)),
                )
            except ValueError:
                return default
    if s.lower().startswith("rgb(") and s.endswith(")"):
        parts = [p.strip() for p in s[4:-1].split(",")]
        if len(parts) == 3:
            try:
                r, g, b = int(float(parts[0])), int(float(parts[1])), int(float(parts[2]))
                return (max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b)), 255)
            except ValueError:
                return default
    return default


def _discover_json_files(directory: str) -> List[str]:
    """Find theme JSON files in `directory` (both `*.json` and `*/theme.json`)."""
    found: List[str] = []
    if not directory or not os.path.isdir(directory):
        return found
    try:
        entries = sorted(os.listdir(directory))
    except OSError:
        return found
    for entry in entries:
        full = os.path.join(directory, entry)
        if os.path.isfile(full) and entry.lower().endswith(".json"):
            found.append(full)
        elif os.path.isdir(full):
            candidate = os.path.join(full, "theme.json")
            if os.path.isfile(candidate):
                found.append(candidate)
    return found


def discover_custom_themes(extra_dirs: Optional[List[str]] = None) -> Dict[str, str]:
    """Return `{theme_name: json_path}` for all valid custom themes discovered."""
    themes: Dict[str, str] = {}
    for directory in get_theme_search_dirs(extra_dirs):
        for json_path in _discover_json_files(directory):
            try:
                with open(json_path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                if not isinstance(data, dict):
                    continue
                name = str(data.get("name") or "").strip()
                if not name:
                    stem = os.path.basename(os.path.dirname(json_path)) if os.path.basename(json_path).lower() == "theme.json" else os.path.splitext(os.path.basename(json_path))[0]
                    name = stem.replace("_", " ").replace("-", " ").title()
                if name in BUILTIN_THEMES:
                    continue
                themes[name] = json_path
            except Exception as exc:
                logging.warning("Skipping invalid theme file %s: %s", json_path, exc)
    return themes


def list_theme_names(extra_dirs: Optional[List[str]] = None) -> List[str]:
    """Return ordered list of all available themes: built-ins followed by custom themes."""
    custom = sorted(discover_custom_themes(extra_dirs).keys(), key=str.lower)
    return list(BUILTIN_THEMES) + custom


def has_custom_background_paint(theme_spec: Dict[str, Any]) -> bool:
    """Return True if the main window should paint a custom composited background
    (either a wallpaper image or a visible tinted scrim over window_bg)."""
    if not isinstance(theme_spec, dict):
        return False
    bg = theme_spec.get("background") or {}
    if bg.get("resolved_image"):
        return True
    try:
        scrim_op = float(bg.get("scrim_opacity", 0.0))
    except (TypeError, ValueError):
        scrim_op = 0.0
    if scrim_op <= 0.005:
        return False
    scrim_color = bg.get("scrim_color")
    if not scrim_color:
        return False
    win_bg = (theme_spec.get("colors") or {}).get("window_bg", "")
    sc_rgba = parse_color_rgba(str(scrim_color), (0, 0, 0, 255))
    wb_rgba = parse_color_rgba(str(win_bg), (0, 0, 0, 255))
    return sc_rgba[:3] != wb_rgba[:3]


def _scan_dir_themes(directory: str) -> Dict[str, str]:
    """Return {theme_name: json_path} discovered inside a single directory."""
    result: Dict[str, str] = {}
    for json_path in _discover_json_files(directory):
        try:
            with open(json_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                continue
            name = str(data.get("name") or "").strip()
            if not name:
                parent = os.path.basename(os.path.dirname(json_path))
                stem = os.path.splitext(os.path.basename(json_path))[0]
                name = parent if stem.lower() == "theme" else stem
            if name and name not in BUILTIN_THEMES:
                result[name] = json_path
        except Exception:
            continue
    return result


def get_protected_theme_names() -> set:
    """Return names of built-in and app-bundled themes that cannot be deleted."""
    protected = set(BUILTIN_THEMES)
    protected.update(_scan_dir_themes(get_bundled_themes_dir()).keys())
    return protected


def get_theme_catalog(extra_dirs: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """Return structured metadata for all available themes for the Theme Studio manager."""
    catalog: List[Dict[str, Any]] = []
    for name in BUILTIN_THEMES:
        catalog.append({
            "name": name,
            "kind": "builtin",
            "is_protected": True,
            "source_dir": "",
            "json_path": "",
            "description": f"Built-in {name} theme.",
            "has_wallpaper": False,
        })

    bundled_map = _scan_dir_themes(get_bundled_themes_dir())
    user_map = _scan_dir_themes(get_user_themes_dir())
    extra_map: Dict[str, str] = {}
    if extra_dirs:
        for d in extra_dirs:
            extra_map.update(_scan_dir_themes(d))

    bundled_names = sorted(bundled_map.keys(), key=str.lower)
    user_only_names = sorted(
        (set(user_map.keys()) | set(extra_map.keys())) - set(bundled_map.keys()),
        key=str.lower,
    )
    all_custom_names = bundled_names + user_only_names
    for name in all_custom_names:
        is_bundled = name in bundled_map
        # Priority mirrors get_theme_search_dirs: extra > user > bundled
        json_path = extra_map.get(name) or user_map.get(name) or bundled_map.get(name) or ""
        kind = "bundled" if is_bundled else "user"
        desc = ""
        has_wp = False
        if json_path and os.path.isfile(json_path):
            try:
                with open(json_path, "r", encoding="utf-8") as fh:
                    raw = json.load(fh)
                if isinstance(raw, dict):
                    desc = str(raw.get("description") or "").strip()
                    bg = raw.get("background") or {}
                    img = str(bg.get("image") or "").strip()
                    if img:
                        resolved = img if os.path.isabs(img) else os.path.normpath(os.path.join(os.path.dirname(json_path), img))
                        has_wp = os.path.isfile(resolved)
            except Exception:
                pass
        catalog.append({
            "name": name,
            "kind": kind,
            "is_protected": is_bundled,
            "source_dir": os.path.dirname(json_path) if json_path else "",
            "json_path": json_path,
            "description": desc,
            "has_wallpaper": has_wp,
        })
    return catalog


VALID_BUTTON_STYLES = ("flat", "soft_gradient", "jewel_gradient", "glass_outline")


def _shade_rgba_css(color_str: str, delta: float) -> str:
    """Shift an RGB(A) color lighter (delta > 0) or darker (delta < 0) while preserving alpha."""
    r, g, b, a = parse_color_rgba(color_str, (30, 40, 55, 255))
    if delta >= 0:
        nr = int(round(r + (255 - r) * delta))
        ng = int(round(g + (255 - g) * delta))
        nb = int(round(b + (255 - b) * delta))
    else:
        f = max(0.0, 1.0 + delta)
        nr = int(round(r * f))
        ng = int(round(g * f))
        nb = int(round(b * f))
    nr, ng, nb = max(0, min(255, nr)), max(0, min(255, ng)), max(0, min(255, nb))
    if a >= 255:
        return f"#{nr:02x}{ng:02x}{nb:02x}"
    return f"rgba({nr}, {ng}, {nb}, {a / 255.0:.2f})"


def _grad_css(color_str: str, top_delta: float, bot_delta: float) -> str:
    top = _shade_rgba_css(color_str, top_delta)
    bot = _shade_rgba_css(color_str, bot_delta)
    return f"qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {top}, stop:1 {bot})"


def _build_button_style_qss(c: Dict[str, str], button_style: str) -> str:
    """Generate optional QSS button style rules (soft_gradient, jewel_gradient, glass_outline)
    derived purely from the theme's color tokens."""
    style = str(button_style or "flat").strip().lower()
    if style not in VALID_BUTTON_STYLES or style == "flat":
        return ""

    if style == "glass_outline":
        br, bg_, bb, _ = parse_color_rgba(c.get("btn_bg", "#1c2430"), (28, 36, 48, 255))
        ar, ag, ab, _ = parse_color_rgba(c.get("accent", "#5eead4"), (94, 234, 212, 255))
        return f"""
/* Button Style: Glass Outline */
QPushButton {{
    background-color: rgba({br}, {bg_}, {bb}, 0.42);
    border: 1px solid rgba({ar}, {ag}, {ab}, 0.45);
    border-radius: 6px;
}}
QPushButton:hover {{
    background-color: rgba({ar}, {ag}, {ab}, 0.18);
    border: 1px solid {c['accent']};
}}
QPushButton:pressed {{
    background-color: rgba({ar}, {ag}, {ab}, 0.28);
}}
QPushButton#primaryBtn {{
    background-color: rgba({ar}, {ag}, {ab}, 0.28);
    border: 1px solid {c['accent']};
    color: {c['text']};
}}
QPushButton#primaryBtn:hover {{
    background-color: rgba({ar}, {ag}, {ab}, 0.42);
}}
"""

    # soft_gradient or jewel_gradient
    if style == "jewel_gradient":
        top_d, bot_d = 0.20, -0.24
        htop_d, hbot_d = 0.28, -0.14
        radius = "5px"
    else:  # soft_gradient
        top_d, bot_d = 0.11, -0.10
        htop_d, hbot_d = 0.16, -0.05
        radius = "5px"

    return f"""
/* Button Style: {style} */
QPushButton {{
    background-color: {_grad_css(c['btn_bg'], top_d, bot_d)};
    border-radius: {radius};
}}
QPushButton:hover {{
    background-color: {_grad_css(c['btn_hover_bg'], htop_d, hbot_d)};
}}
QPushButton#primaryBtn {{
    background-color: {_grad_css(c['accent_bg'], top_d, bot_d)};
    border: 1px solid {c['accent']};
}}
QPushButton#primaryBtn:hover {{
    background-color: {_grad_css(c['accent_hover'], htop_d, hbot_d)};
}}
QPushButton#successBtn {{
    background-color: {_grad_css(c['success_bg'], top_d, bot_d)};
}}
QPushButton#successBtn:hover {{
    background-color: {_grad_css(c['success_hover'], htop_d, hbot_d)};
}}
QPushButton#warningBtn {{
    background-color: {_grad_css(c['warning_bg'], top_d, bot_d)};
}}
QPushButton#warningBtn:hover {{
    background-color: {_grad_css(c['warning_hover'], htop_d, hbot_d)};
}}
QPushButton#dangerBtn {{
    background-color: {_grad_css(c['danger_bg'], top_d, bot_d)};
}}
QPushButton#dangerBtn:hover {{
    background-color: {_grad_css(c['danger_hover'], htop_d, hbot_d)};
}}
QPushButton#purpleBtn {{
    background-color: {_grad_css(c['purple_bg'], top_d, bot_d)};
}}
QPushButton#purpleBtn:hover {{
    background-color: {_grad_css(c['purple_hover'], htop_d, hbot_d)};
}}
QPushButton#darkRedBtn {{
    background-color: {_grad_css(c['dark_red_bg'], top_d, bot_d)};
}}
QPushButton#darkRedBtn:hover {{
    background-color: {_grad_css(c['dark_red_hover'], htop_d, hbot_d)};
}}
"""


def build_qss_from_tokens(theme_spec: Dict[str, Any]) -> str:
    """Compile a custom theme specification into a full PyQt6 QSS stylesheet."""
    c = theme_spec["colors"]
    is_dark = theme_spec.get("base", "Dark") != "Light"
    has_bg_image = has_custom_background_paint(theme_spec)
    font_family = theme_spec.get("font_family", _DEFAULT_FONT_FAMILY)
    font_size = int(theme_spec.get("font_size", 13))

    check_disabled = _CHECK_GREY_DARK if is_dark else _CHECK_GREY
    dot_disabled = _DOT_GREY_DARK if is_dark else _DOT_GREY
    vpn_ok_bg = "rgba(63, 185, 80, 0.16)" if is_dark else "rgba(26, 127, 55, 0.12)"
    vpn_ok_fg = "#3fb950" if is_dark else "#1a7f37"
    vpn_ok_bd = "rgba(63, 185, 80, 0.45)" if is_dark else "rgba(26, 127, 55, 0.35)"
    vpn_warn_bg = "rgba(248, 81, 73, 0.18)" if is_dark else "rgba(207, 34, 46, 0.12)"
    vpn_warn_fg = "#f85149" if is_dark else "#cf222e"
    vpn_warn_bd = "rgba(248, 81, 73, 0.50)" if is_dark else "rgba(207, 34, 46, 0.40)"
    vpn_info_bg = "rgba(88, 166, 255, 0.15)" if is_dark else "rgba(9, 105, 218, 0.11)"
    vpn_info_fg = "#58a6ff" if is_dark else "#0969da"
    vpn_info_bd = "rgba(88, 166, 255, 0.42)" if is_dark else "rgba(9, 105, 218, 0.32)"

    central_rule = (
        "QWidget#centralCanvas {\n    background-color: transparent;\n}\n"
        if has_bg_image
        else f"QWidget#centralCanvas {{\n    background-color: {c['window_bg']};\n}}\n"
    )

    qss = f"""
QMainWindow {{
    background-color: {c['window_bg']};
    color: {c['text']};
}}

{central_rule}

QDialog {{
    background-color: {c['surface_solid']};
    color: {c['text']};
}}

QWidget {{
    font-family: {font_family};
    font-size: {font_size}px;
    color: {c['text_secondary']};
}}

/* Bento Cards / Containers */
QFrame#bentoCard {{
    background-color: {c['surface']};
    border: 1px solid {c['border']};
    border-radius: 4px;
}}

QFrame#bentoCard:hover {{
    border: 1px solid {c['border_hover']};
}}

QFrame#statusCard {{
    background-color: {c['surface']};
    border: 1px solid {c['border']};
    border-radius: 4px;
}}

/* Headers & Labels */
QLabel {{
    background-color: transparent;
}}

QLabel#sectionTitle {{
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 1px;
    text-transform: uppercase;
    color: {c['section_title']};
}}

QLabel#statValue {{
    font-size: 18px;
    font-weight: 700;
    color: {c['accent']};
}}

QLabel#statLabel {{
    font-size: 11px;
    font-weight: 600;
    color: {c['text_muted']};
}}

QLabel#speedDisplay {{
    font-size: 20px;
    font-weight: 800;
    color: {c['speed']};
    letter-spacing: -0.5px;
}}

QLabel#vpnIndicator {{
    font-size: 10px;
    font-weight: 700;
    padding: 2px 7px;
    border-radius: 9px;
    border: 1px solid {vpn_info_bd};
    background-color: {vpn_info_bg};
    color: {vpn_info_fg};
}}

QLabel#vpnIndicator[vpnLevel="ok"] {{
    background-color: {vpn_ok_bg};
    border: 1px solid {vpn_ok_bd};
    color: {vpn_ok_fg};
}}

QLabel#vpnIndicator[vpnLevel="warn"] {{
    background-color: {vpn_warn_bg};
    border: 1px solid {vpn_warn_bd};
    color: {vpn_warn_fg};
}}

QLabel#vpnIndicator[vpnLevel="info"] {{
    background-color: {vpn_info_bg};
    border: 1px solid {vpn_info_bd};
    color: {vpn_info_fg};
}}

/* Input Fields */
QLineEdit, QTextEdit, QSpinBox, QComboBox {{
    background-color: {c['input_bg']};
    border: 1px solid {c['border']};
    border-radius: 3px;
    padding: 6px 8px;
    color: {c['text']};
    selection-background-color: {c['accent_bg']};
    selection-color: {c['accent_text']};
}}

QLineEdit:focus, QTextEdit:focus, QSpinBox:focus, QComboBox:focus {{
    border: 1px solid {c['accent']};
    background-color: {c['input_focus_bg']};
}}

QLineEdit:hover, QTextEdit:hover, QSpinBox:hover, QComboBox:hover {{
    border: 1px solid {c['input_hover_border']};
}}

/* ComboBox Dropdown */
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 24px;
    border-left-width: 0px;
    border-radius: 0px;
}}

QComboBox QAbstractItemView {{
    background-color: {c['menu_bg']};
    border: 1px solid {c['border_hover']};
    selection-background-color: {c['accent_bg']};
    selection-color: {c['accent_text']};
    padding: 2px;
    outline: none;
    border-radius: 3px;
}}

/* Push Buttons */
QPushButton {{
    background-color: {c['btn_bg']};
    border: 1px solid {c['btn_border']};
    border-radius: 3px;
    color: {c['text_secondary']};
    font-weight: 600;
    padding: 6px 12px;
}}

QPushButton:hover {{
    background-color: {c['btn_hover_bg']};
    border-color: {c['btn_hover_border']};
    color: {c['text']};
}}

QPushButton:pressed {{
    background-color: {c['btn_pressed_bg']};
    border-color: {c['accent']};
}}

QPushButton:disabled {{
    background-color: {c['btn_disabled_bg']};
    border-color: {c['btn_disabled_border']};
    color: {c['text_disabled']};
}}

/* Semantic Button Styles */
QPushButton#primaryBtn {{
    background-color: {c['accent_bg']};
    border: 1px solid {c['accent_hover']};
    color: {c['accent_text']};
}}

QPushButton#primaryBtn:hover {{
    background-color: {c['accent_hover']};
    border-color: {c['accent']};
}}

QPushButton#primaryBtn:pressed {{
    background-color: {c['accent_pressed']};
}}

QPushButton#successBtn {{
    background-color: {c['success_bg']};
    border: 1px solid {c['success_border']};
    color: #ffffff;
}}

QPushButton#successBtn:hover {{
    background-color: {c['success_hover']};
    border-color: {c['success_hover_border']};
}}

QPushButton#successBtn:pressed {{
    background-color: {c['success_pressed']};
}}

QPushButton#warningBtn {{
    background-color: {c['warning_bg']};
    border: 1px solid {c['warning_border']};
    color: #ffffff;
}}

QPushButton#warningBtn:hover {{
    background-color: {c['warning_hover']};
    border-color: {c['warning_hover_border']};
}}

QPushButton#dangerBtn {{
    background-color: {c['danger_bg']};
    border: 1px solid {c['danger_border']};
    color: #ffffff;
}}

QPushButton#dangerBtn:hover {{
    background-color: {c['danger_hover']};
    border-color: {c['danger_hover_border']};
}}

QPushButton#purpleBtn {{
    background-color: {c['purple_bg']};
    border: 1px solid {c['purple_border']};
    color: #ffffff;
}}

QPushButton#purpleBtn:hover {{
    background-color: {c['purple_hover']};
}}

QPushButton#darkRedBtn {{
    background-color: {c['dark_red_bg']};
    border: 1px solid {c['dark_red_border']};
    color: {c['text']};
}}

QPushButton#darkRedBtn:hover {{
    background-color: {c['dark_red_hover']};
    border-color: {c['dark_red_hover_border']};
}}

/* Tree Widget / Task List */
QTreeWidget {{
    background-color: {c['tree_bg']};
    border: 1px solid {c['border']};
    border-radius: 4px;
    padding: 2px;
    color: {c['text']};
    outline: none;
}}

QTreeWidget::item {{
    height: 28px;
    border-radius: 2px;
    padding: 1px 3px;
    margin: 1px 0px;
}}

QTreeWidget::item:hover {{
    background-color: {c['tree_hover']};
}}

QTreeWidget::item:selected {{
    background-color: {c['tree_selected']};
    color: {c['tree_selected_text']};
}}

QHeaderView::section {{
    background-color: {c['header_bg']};
    color: {c['header_text']};
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.5px;
    text-transform: uppercase;
    padding: 5px 8px;
    border: none;
    border-bottom: 1px solid {c['border']};
}}

/* CheckBox */
QCheckBox {{
    color: {c['text_secondary']};
    font-weight: 500;
    spacing: 6px;
    background-color: transparent;
}}

QCheckBox:disabled {{
    color: {c['text_disabled']};
}}

QCheckBox::indicator {{
    width: 14px;
    height: 14px;
    border-radius: 2px;
    border: 1px solid {c['indicator_border']};
    background-color: {c['input_bg']};
}}

QCheckBox::indicator:hover {{
    border: 1px solid {c['accent']};
}}

QCheckBox::indicator:checked {{
    background-color: {c['accent_bg']};
    border: 1px solid {c['accent']};
    image: url("{_CHECK_WHITE}");
}}

QCheckBox::indicator:disabled {{
    border: 1px solid {c['indicator_disabled_border']};
    background-color: {c['indicator_disabled_bg']};
}}

QCheckBox::indicator:checked:disabled {{
    background-color: {c['indicator_disabled_border']};
    border: 1px solid {c['indicator_border']};
    image: url("{check_disabled}");
}}

/* RadioButton */
QRadioButton {{
    color: {c['text_secondary']};
    font-weight: 500;
    spacing: 6px;
    background-color: transparent;
}}

QRadioButton:disabled {{
    color: {c['text_disabled']};
}}

QRadioButton::indicator {{
    width: 14px;
    height: 14px;
    border-radius: 7px;
    border: 1px solid {c['indicator_border']};
    background-color: {c['input_bg']};
}}

QRadioButton::indicator:hover {{
    border: 1px solid {c['accent']};
}}

QRadioButton::indicator:checked {{
    background-color: {c['accent_bg']};
    border: 1px solid {c['accent']};
    image: url("{_DOT_WHITE}");
}}

QRadioButton::indicator:disabled {{
    border: 1px solid {c['indicator_disabled_border']};
    background-color: {c['indicator_disabled_bg']};
}}

QRadioButton::indicator:checked:disabled {{
    background-color: {c['indicator_disabled_border']};
    border: 1px solid {c['indicator_border']};
    image: url("{dot_disabled}");
}}

/* GroupBox & DateEdit */
QGroupBox {{
    font-weight: 700;
    font-size: 11px;
    color: {c['text_muted']};
    border: 1px solid {c['border']};
    border-radius: 4px;
    margin-top: 14px;
    padding-top: 14px;
    background-color: {c['groupbox_bg']};
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 8px;
    padding: 0 4px;
    background-color: {c['groupbox_title_bg']};
}}

QDateEdit {{
    background-color: {c['input_bg']};
    border: 1px solid {c['border']};
    border-radius: 2px;
    padding: 4px 6px;
    color: {c['text']};
}}

QDateEdit:focus {{
    border: 1px solid {c['accent']};
}}

QDateEdit:disabled {{
    background-color: {c['indicator_disabled_bg']};
    border-color: {c['indicator_disabled_border']};
    color: {c['text_disabled']};
}}

/* Menu & MenuBar */
QMenuBar {{
    background-color: {c['menubar_bg']};
    color: {c['text_secondary']};
    border-bottom: 1px solid {c['menubar_border']};
    padding: 0px 4px;
}}

QMenuBar::item {{
    padding: 2px 6px;
    border-radius: 2px;
}}

QMenuBar::item:selected {{
    background-color: {c['menubar_hover']};
    color: {c['text']};
}}

QMenu {{
    background-color: {c['menu_bg']};
    border: 1px solid {c['border_hover']};
    border-radius: 4px;
    padding: 4px;
    color: {c['text_secondary']};
}}

QMenu::item {{
    padding: 5px 20px 5px 10px;
    border-radius: 2px;
}}

QMenu::item:selected {{
    background-color: {c['accent_bg']};
    color: {c['accent_text']};
}}

QMenu::separator {{
    height: 1px;
    background-color: {c['border']};
    margin: 3px 4px;
}}

/* ScrollBar */
QScrollBar:vertical {{
    background-color: transparent;
    width: 8px;
    margin: 0px;
}}

QScrollBar::handle:vertical {{
    background-color: {c['scrollbar_handle']};
    min-height: 20px;
    border-radius: 2px;
    margin: 1px;
}}

QScrollBar::handle:vertical:hover {{
    background-color: {c['scrollbar_hover']};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QScrollBar:horizontal {{
    background-color: transparent;
    height: 8px;
    margin: 0px;
}}

QScrollBar::handle:horizontal {{
    background-color: {c['scrollbar_handle']};
    min-width: 20px;
    border-radius: 2px;
    margin: 1px;
}}

QScrollBar::handle:horizontal:hover {{
    background-color: {c['scrollbar_hover']};
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

/* ToolTip */
QToolTip {{
    background-color: {c['tooltip_bg']};
    color: {c['tooltip_text']};
    border: 1px solid {c['tooltip_border']};
    border-radius: 3px;
    padding: 5px 8px;
}}

/* Modular Docks, Drag Handles & Modern Queue Toolbar */
QDockWidget {{
    background-color: transparent;
    border: none;
    color: {c['text_secondary']};
}}

QMainWindow::separator {{
    background-color: transparent;
    width: 6px;
    height: 6px;
}}

QMainWindow::separator:hover {{
    background-color: {c['accent_bg']};
}}

QFrame#dockDragHandle {{
    background-color: {c['menubar_bg']};
    border: 1px dashed {c['accent']};
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
}}

QLabel#dockDragTitle {{
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1.1px;
    color: {c['accent']};
    background-color: transparent;
}}

QPushButton#dockPopoutBtn {{
    background-color: transparent;
    color: {c['text_secondary']};
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 1px 7px;
    font-size: 10px;
    font-weight: 600;
    min-height: 18px;
}}

QPushButton#dockPopoutBtn:hover {{
    background-color: {c['surface']};
    color: {c['text']};
    border-color: {c['accent']};
}}

QFrame#customizeBanner {{
    background-color: {c['surface']};
    border: 1px solid {c['accent']};
    border-radius: 6px;
}}

QLabel#customizeBannerText {{
    color: {c['text']};
    font-weight: 600;
    font-size: 12px;
    background-color: transparent;
}}

QFrame#queueToolbar {{
    background-color: {c['surface']};
    border: 1px solid {c['border']};
    border-radius: 6px;
}}

QPushButton#filterPill {{
    background-color: transparent;
    border: 1px solid {c['border']};
    border-radius: 12px;
    color: {c['text_muted']};
    font-size: 11px;
    font-weight: 600;
    padding: 3px 11px;
}}

QPushButton#filterPill:hover {{
    border-color: {c['accent']};
    color: {c['text']};
}}

QPushButton#filterPill:checked {{
    background-color: {c['accent_bg']};
    border-color: {c['accent']};
    color: {c['accent_text']};
}}

QTabBar::tab {{
    background-color: {c['surface']};
    border: 1px solid {c['border']};
    border-bottom: none;
    border-top-left-radius: 5px;
    border-top-right-radius: 5px;
    padding: 5px 12px;
    color: {c['text_muted']};
    font-size: 11px;
    font-weight: 600;
    margin-right: 2px;
}}

QTabBar::tab:selected {{
    background-color: {c['surface_hover']};
    border-color: {c['accent']};
    color: {c['text']};
}}

QPushButton#setupCard {{
    background-color: {c['surface']};
    border: 1px solid {c['border']};
    border-radius: 7px;
    padding: 8px 10px;
    text-align: left;
    color: {c['text']};
}}

QPushButton#setupCard:hover {{
    border-color: {c['accent']};
    background-color: {c['surface_hover']};
}}

QPushButton#setupCard:checked {{
    background-color: {c['surface_hover']};
    border: 2px solid {c['accent']};
    color: {c['text']};
}}
"""

    btn_qss = _build_button_style_qss(c, theme_spec.get("button_style", "flat"))
    if btn_qss:
        qss = f"{qss}\n{btn_qss}\n"

    extra_qss = theme_spec.get("qss_extra") or ""
    if extra_qss.strip():
        qss = f"{qss}\n/* Custom QSS overrides */\n{extra_qss}\n"

    return qss


def _merge_theme_dict(base_name: str, raw: Dict[str, Any], theme_dir: str) -> Dict[str, Any]:
    """Merge a custom theme JSON dict onto its Dark/Light base template."""
    base_key = "Light" if str(base_name).strip().lower() == "light" else "Dark"
    merged = copy.deepcopy(BASE_TOKENS[base_key])
    merged["name"] = str(raw.get("name") or "Custom").strip()
    merged["author"] = str(raw.get("author") or "")
    merged["description"] = str(raw.get("description") or "")
    merged["is_builtin"] = False
    merged["source_dir"] = theme_dir
    raw_btn_style = str(raw.get("button_style") or "").strip().lower()
    merged["button_style"] = raw_btn_style if raw_btn_style in VALID_BUTTON_STYLES else "flat"

    if raw.get("font_family"):
        merged["font_family"] = str(raw["font_family"])
    if raw.get("font_size"):
        try:
            merged["font_size"] = max(9, min(22, int(raw["font_size"])))
        except (TypeError, ValueError):
            pass

    if isinstance(raw.get("colors"), dict):
        merged["colors"].update({k: str(v) for k, v in raw["colors"].items() if v is not None})

    if isinstance(raw.get("widgets"), dict):
        merged["widgets"].update({k: str(v) for k, v in raw["widgets"].items() if v is not None})

    bg_raw = raw.get("background")
    if isinstance(bg_raw, dict):
        bg = merged["background"]
        if "image" in bg_raw and bg_raw["image"]:
            img_ref = str(bg_raw["image"]).strip()
            bg["image"] = img_ref
            if os.path.isabs(img_ref):
                resolved = img_ref
            else:
                resolved = os.path.normpath(os.path.join(theme_dir, img_ref))
            bg["resolved_image"] = resolved if os.path.isfile(resolved) else ""
        else:
            bg["resolved_image"] = ""

        for float_key in ("opacity", "scrim_opacity"):
            if float_key in bg_raw:
                try:
                    bg[float_key] = max(0.0, min(1.0, float(bg_raw[float_key])))
                except (TypeError, ValueError):
                    pass
        if bg_raw.get("scrim_color"):
            bg["scrim_color"] = str(bg_raw["scrim_color"])
        if bg_raw.get("fit") in ("cover", "contain", "stretch"):
            bg["fit"] = bg_raw["fit"]
    else:
        merged["background"]["resolved_image"] = ""

    extra_parts: List[str] = []
    qss_file = raw.get("qss_file")
    if qss_file and isinstance(qss_file, str):
        qss_path = qss_file if os.path.isabs(qss_file) else os.path.normpath(os.path.join(theme_dir, qss_file))
        if os.path.isfile(qss_path):
            try:
                with open(qss_path, "r", encoding="utf-8") as fh:
                    extra_parts.append(fh.read())
            except OSError as exc:
                logging.warning("Could not read qss_file %s: %s", qss_path, exc)
    if isinstance(raw.get("qss_extra"), str) and raw["qss_extra"].strip():
        extra_parts.append(raw["qss_extra"])

    merged["qss_extra"] = "\n".join(extra_parts)
    merged["qss"] = build_qss_from_tokens(merged)
    return merged


_THEME_SPEC_CACHE: Dict[Any, Dict[str, Any]] = {}
_THEME_SPEC_CACHE_LOCK = threading.Lock()


def invalidate_theme_cache() -> None:
    """Clear cached resolved theme specs (call when Reload Themes is triggered)."""
    with _THEME_SPEC_CACHE_LOCK:
        _THEME_SPEC_CACHE.clear()


def resolve_theme(theme_name: str, extra_dirs: Optional[List[str]] = None) -> Dict[str, Any]:
    """Load and resolve a theme by name with in-memory caching, falling back cleanly to Dark."""
    cache_key = (theme_name, tuple(os.path.abspath(d) for d in extra_dirs) if extra_dirs else None)
    with _THEME_SPEC_CACHE_LOCK:
        cached = _THEME_SPEC_CACHE.get(cache_key)
    if cached is not None:
        return cached

    if theme_name == "Dark":
        spec = copy.deepcopy(BASE_TOKENS["Dark"])
        spec["name"] = "Dark"
        spec["is_builtin"] = True
        spec["background"]["resolved_image"] = ""
        spec["qss"] = DARK_THEME_QSS
        with _THEME_SPEC_CACHE_LOCK:
            _THEME_SPEC_CACHE[cache_key] = spec
        return spec

    if theme_name == "Light":
        spec = copy.deepcopy(BASE_TOKENS["Light"])
        spec["name"] = "Light"
        spec["is_builtin"] = True
        spec["background"]["resolved_image"] = ""
        spec["qss"] = LIGHT_THEME_QSS
        with _THEME_SPEC_CACHE_LOCK:
            _THEME_SPEC_CACHE[cache_key] = spec
        return spec

    discovered = discover_custom_themes(extra_dirs)
    json_path = discovered.get(theme_name)
    if json_path and os.path.isfile(json_path):
        try:
            with open(json_path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            if isinstance(raw, dict):
                raw.setdefault("name", theme_name)
                spec = _merge_theme_dict(raw.get("base", "Dark"), raw, os.path.dirname(json_path))
                with _THEME_SPEC_CACHE_LOCK:
                    _THEME_SPEC_CACHE[cache_key] = spec
                return spec
        except Exception as exc:
            logging.error("Failed to load custom theme %r from %s: %s", theme_name, json_path, exc)

    # Graceful fallback if a custom theme was removed or corrupted
    return resolve_theme("Dark")
