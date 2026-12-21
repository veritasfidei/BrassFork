"""On-the-fly Theme Studio for BrassFork.

Provides:
  - Pure-Python 3-color intuitive palette generator (`derive_palette_from_seeds`)
    with automatic WCAG-aware text contrast and glass surface alpha derivation.
  - Self-contained theme persistence & management (`save_custom_theme_spec`,
    `duplicate_theme`, `rename_custom_theme`, `delete_custom_theme`) into
    BrassFork's user themes directory with strict protection for built-in and
    bundled themes.
  - PyQt6 `ThemeStudioDialog` with Basic, Advanced, and Manage Themes tabs,
    debounced live preview, and safe cancel/revert.
"""

import colorsys
import copy
import json
import os
import re
import shutil
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from theme_manager import (
    BASE_TOKENS,
    BUILTIN_THEMES,
    build_qss_from_tokens,
    get_active_theme,
    get_bundled_themes_dir,
    get_protected_theme_names,
    get_theme_catalog,
    get_user_themes_dir,
    invalidate_theme_cache,
    list_theme_names,
    parse_color_rgba,
    resolve_theme,
)

try:
    from PyQt6.QtCore import Qt, QTimer, QUrl, QRectF
    from PyQt6.QtGui import QColor, QDesktopServices, QFont, QPainter, QPen
    from PyQt6.QtWidgets import (
        QAbstractItemView,
        QCheckBox,
        QColorDialog,
        QComboBox,
        QFileDialog,
        QFrame,
        QGridLayout,
        QHBoxLayout,
        QInputDialog,
        QLabel,
        QLineEdit,
        QListWidget,
        QListWidgetItem,
        QMessageBox,
        QPushButton,
        QScrollArea,
        QSlider,
        QTabWidget,
        QVBoxLayout,
        QWidget,
    )
    from title_bar import ThemedModalDialog
    _HAS_PYQT6 = True
except ImportError:
    _HAS_PYQT6 = False


# ---------------------------------------------------------------------------
# Color math & intuitive 3-seed palette generator (pure Python, unit-tested)
# ---------------------------------------------------------------------------

def _clamp(v: float, lo: float = 0.0, hi: float = 255.0) -> int:
    return int(round(max(lo, min(hi, v))))


def rgba_to_css(r: int, g: int, b: int, a: int = 255) -> str:
    r, g, b, a = _clamp(r), _clamp(g), _clamp(b), _clamp(a)
    if a >= 255:
        return f"#{r:02x}{g:02x}{b:02x}"
    return f"rgba({r}, {g}, {b}, {a / 255.0:.2f})"


def _mix(c1: Tuple[int, int, int], c2: Tuple[int, int, int], weight_c2: float) -> Tuple[int, int, int]:
    w = max(0.0, min(1.0, float(weight_c2)))
    return (
        _clamp(c1[0] * (1.0 - w) + c2[0] * w),
        _clamp(c1[1] * (1.0 - w) + c2[1] * w),
        _clamp(c1[2] * (1.0 - w) + c2[2] * w),
    )


def _luminance(rgb: Tuple[int, int, int]) -> float:
    def _lin(ch: int) -> float:
        s = ch / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4
    return 0.2126 * _lin(rgb[0]) + 0.7152 * _lin(rgb[1]) + 0.0722 * _lin(rgb[2])


def derive_palette_from_seeds(
    base_color: str,
    accent_color: str,
    surface_tint: str,
    card_opacity: float = 0.86,
    existing_colors: Optional[Dict[str, str]] = None,
) -> Dict[str, str]:
    """Derive a full BrassFork color token dictionary from 3 intuitive seeds:
    Base Background, Primary Accent, and Surface/Card Tint."""
    br, bg_, bb, _ = parse_color_rgba(base_color, (13, 17, 23, 255))
    ar, ag, ab, _ = parse_color_rgba(accent_color, (212, 162, 76, 255))
    sr, sg, sb, _ = parse_color_rgba(surface_tint, (22, 27, 34, 255))

    base_rgb = (br, bg_, bb)
    accent_rgb = (ar, ag, ab)
    surf_rgb = (sr, sg, sb)

    is_light = _luminance(base_rgb) > 0.42
    template_key = "Light" if is_light else "Dark"
    colors = copy.deepcopy(BASE_TOKENS[template_key]["colors"])
    if existing_colors:
        for keep_key in (
            "success_bg", "success_border", "success_hover", "success_hover_border", "success_pressed",
            "warning_bg", "warning_border", "warning_hover", "warning_hover_border",
            "danger_bg", "danger_border", "danger_hover", "danger_hover_border",
            "dark_red_bg", "dark_red_border", "dark_red_hover", "dark_red_hover_border",
            "purple_bg", "purple_border", "purple_hover",
        ):
            if keep_key in existing_colors:
                colors[keep_key] = existing_colors[keep_key]

    card_alpha = _clamp(max(0.45, min(1.0, float(card_opacity))) * 255)
    white = (255, 255, 255)
    black = (0, 0, 0)

    if is_light:
        text_primary = (28, 33, 40)
        text_secondary = _mix(text_primary, base_rgb, 0.22)
        text_muted = _mix(text_primary, base_rgb, 0.48)
        text_disabled = _mix(text_primary, base_rgb, 0.65)
        surf_hover = _mix(surf_rgb, black, 0.04)
        input_rgb = _mix(surf_rgb, white, 0.35)
        input_focus = white
        tree_rgb = _mix(surf_rgb, white, 0.25)
        border_rgb = _mix(surf_rgb, black, 0.20)
        border_hover_rgb = _mix(accent_rgb, border_rgb, 0.30)
        btn_rgb = _mix(surf_rgb, black, 0.05)
        btn_hover_rgb = _mix(surf_rgb, accent_rgb, 0.14)
        btn_pressed_rgb = _mix(surf_rgb, accent_rgb, 0.22)
        menubar_rgb = _mix(base_rgb, surf_rgb, 0.55)
        header_rgb = _mix(surf_rgb, black, 0.04)
        section_title_rgb = _mix(accent_rgb, black, 0.28)
        accent_bg_rgb = accent_rgb
        accent_hover_rgb = _mix(accent_rgb, black, 0.14)
        accent_pressed_rgb = _mix(accent_rgb, black, 0.26)
        tree_hover_css = rgba_to_css(*accent_rgb, 28)
        tree_sel_css = rgba_to_css(*accent_rgb, 48)
        tree_sel_text = rgba_to_css(*_mix(accent_rgb, black, 0.42))
    else:
        text_primary = (242, 245, 250)
        text_secondary = _mix(text_primary, surf_rgb, 0.18)
        text_muted = _mix(text_primary, surf_rgb, 0.42)
        text_disabled = _mix(text_primary, surf_rgb, 0.65)
        surf_hover = _mix(surf_rgb, white, 0.07)
        input_rgb = _mix(base_rgb, surf_rgb, 0.42)
        input_focus = _mix(base_rgb, surf_rgb, 0.65)
        tree_rgb = _mix(base_rgb, surf_rgb, 0.55)
        border_rgb = _mix(surf_rgb, accent_rgb, 0.28)
        border_hover_rgb = _mix(accent_rgb, white, 0.15)
        btn_rgb = _mix(surf_rgb, white, 0.08)
        btn_hover_rgb = _mix(surf_rgb, accent_rgb, 0.24)
        btn_pressed_rgb = _mix(base_rgb, surf_rgb, 0.50)
        menubar_rgb = _mix(base_rgb, surf_rgb, 0.38)
        header_rgb = _mix(base_rgb, surf_rgb, 0.72)
        section_title_rgb = _mix(accent_rgb, white, 0.22)
        accent_bg_rgb = _mix(accent_rgb, black, 0.18)
        accent_hover_rgb = _mix(accent_rgb, white, 0.12)
        accent_pressed_rgb = _mix(accent_rgb, black, 0.32)
        tree_hover_css = rgba_to_css(*accent_rgb, 36)
        tree_sel_css = rgba_to_css(*accent_rgb, 66)
        tree_sel_text = "#ffffff"

    accent_text = "#11161d" if _luminance(accent_bg_rgb) > 0.55 else "#ffffff"

    colors.update({
        "window_bg": rgba_to_css(*base_rgb),
        "palette_window": rgba_to_css(*base_rgb),
        "palette_base": rgba_to_css(*_mix(base_rgb, surf_rgb, 0.45)),
        "palette_alt_base": rgba_to_css(*surf_rgb),
        "surface": rgba_to_css(*surf_rgb, card_alpha),
        "surface_hover": rgba_to_css(*surf_hover, min(255, card_alpha + 14)),
        "surface_solid": rgba_to_css(*surf_rgb),
        "input_bg": rgba_to_css(*input_rgb, min(255, card_alpha + 18)),
        "input_focus_bg": rgba_to_css(*input_focus, min(255, card_alpha + 28)),
        "tree_bg": rgba_to_css(*tree_rgb, min(255, card_alpha + 8)),
        "tree_hover": tree_hover_css,
        "tree_selected": tree_sel_css,
        "tree_selected_text": tree_sel_text,
        "header_bg": rgba_to_css(*header_rgb, min(255, card_alpha + 24)),
        "menubar_bg": rgba_to_css(*menubar_rgb, min(255, card_alpha + 24)),
        "menubar_border": rgba_to_css(*border_rgb, 145),
        "menubar_hover": rgba_to_css(*btn_hover_rgb, 225),
        "menu_bg": rgba_to_css(*surf_rgb),
        "border": rgba_to_css(*border_rgb, 150),
        "border_hover": rgba_to_css(*border_hover_rgb, 220),
        "input_hover_border": rgba_to_css(*border_hover_rgb, 195),
        "text": rgba_to_css(*text_primary),
        "text_secondary": rgba_to_css(*text_secondary),
        "text_muted": rgba_to_css(*text_muted),
        "section_title": rgba_to_css(*section_title_rgb),
        "header_text": rgba_to_css(*_mix(text_secondary, section_title_rgb, 0.35)),
        "text_disabled": rgba_to_css(*text_disabled),
        "accent": rgba_to_css(*accent_rgb),
        "accent_bg": rgba_to_css(*accent_bg_rgb),
        "accent_hover": rgba_to_css(*accent_hover_rgb),
        "accent_pressed": rgba_to_css(*accent_pressed_rgb),
        "accent_text": accent_text,
        "speed": rgba_to_css(*accent_rgb),
        "btn_bg": rgba_to_css(*btn_rgb, min(255, card_alpha + 16)),
        "btn_border": rgba_to_css(*border_rgb, 165),
        "btn_hover_bg": rgba_to_css(*btn_hover_rgb, min(255, card_alpha + 26)),
        "btn_hover_border": rgba_to_css(*border_hover_rgb, 235),
        "btn_pressed_bg": rgba_to_css(*btn_pressed_rgb, 245),
        "btn_disabled_bg": rgba_to_css(*surf_rgb, 155),
        "btn_disabled_border": rgba_to_css(*border_rgb, 90),
        "indicator_border": rgba_to_css(*border_hover_rgb, 190),
        "indicator_disabled_bg": rgba_to_css(*surf_rgb),
        "indicator_disabled_border": rgba_to_css(*border_rgb),
        "groupbox_bg": rgba_to_css(*surf_rgb, card_alpha),
        "groupbox_title_bg": rgba_to_css(*menubar_rgb),
        "scrollbar_handle": rgba_to_css(*accent_rgb, 95),
        "scrollbar_hover": rgba_to_css(*accent_rgb, 185),
        "tooltip_bg": rgba_to_css(*surf_rgb),
        "tooltip_text": rgba_to_css(*text_primary),
        "tooltip_border": rgba_to_css(*accent_rgb),
    })
    return colors


def _hls_to_hex(h: float, l: float, s: float) -> str:
    r, g, b = colorsys.hls_to_rgb(h % 1.0, max(0.0, min(1.0, l)), max(0.0, min(1.0, s)))
    return rgba_to_css(int(round(r * 255)), int(round(g * 255)), int(round(b * 255)), 255)


def derive_seeds_from_accent(accent_color: str, is_light: bool = False) -> Tuple[str, str, str, str]:
    """Derive a cohesive (base_bg, accent, surface_tint, scrim_tint) quartet from a
    single Primary Accent color, tuned for either Dark or Light mode."""
    ar, ag, ab, _ = parse_color_rgba(accent_color, (212, 162, 76, 255))
    h, l, s = colorsys.rgb_to_hls(ar / 255.0, ag / 255.0, ab / 255.0)
    # Keep neutral greys neutral (don't invent hue saturation if user picked grey)
    eff_s = s if s > 0.08 else 0.0
    if is_light:
        base_hex = _hls_to_hex(h, 0.96, min(0.28, eff_s * 0.45))
        surf_hex = _hls_to_hex(h, 0.99, min(0.18, eff_s * 0.28))
        scrim_hex = _hls_to_hex(h, 0.89, min(0.36, eff_s * 0.52))
        # Ensure accent stays readable on light surfaces
        acc_hex = _hls_to_hex(h, min(l, 0.44), max(eff_s, 0.45 if eff_s > 0 else 0.0)) if l > 0.52 else rgba_to_css(ar, ag, ab)
    else:
        base_hex = _hls_to_hex(h, 0.065, min(0.28, eff_s * 0.40))
        surf_hex = _hls_to_hex(h, 0.115, min(0.30, eff_s * 0.42))
        scrim_hex = _hls_to_hex(h, 0.095, min(0.42, eff_s * 0.55))
        # Ensure accent stays legible on dark surfaces
        acc_hex = _hls_to_hex(h, max(l, 0.58), max(eff_s, 0.45 if eff_s > 0 else 0.0)) if l < 0.38 else rgba_to_css(ar, ag, ab)
    return base_hex, acc_hex, surf_hex, scrim_hex


BUTTON_STYLE_OPTIONS: List[Tuple[str, str]] = [
    ("flat", "Flat"),
    ("soft_gradient", "Soft Gradient"),
    ("jewel_gradient", "Jewel Gradient"),
    ("glass_outline", "Glass Outline"),
]


def detect_button_style(spec: Dict[str, Any]) -> str:
    """Smart-detect the best matching button style from a theme specification."""
    explicit = str(spec.get("button_style") or "").strip().lower()
    valid_keys = {k for k, _ in BUTTON_STYLE_OPTIONS}
    if explicit in valid_keys and explicit != "flat":
        return explicit
    qss_extra = str(spec.get("qss_extra") or "")
    if "QPushButton" in qss_extra and "qlineargradient" in qss_extra:
        return "jewel_gradient"
    return explicit if explicit in valid_keys else "flat"


def get_wallpapers_dir() -> str:
    """Return the bundled neutral wallpapers directory (falling back to user themes dir)."""
    wp_dir = os.path.join(get_bundled_themes_dir(), "wallpapers")
    if os.path.isdir(wp_dir):
        return wp_dir
    return get_user_themes_dir()


# Curated Dark-mode 3-color mood seeds (name, base_bg, accent, surface_tint, scrim_tint)
DARK_MOOD_SEEDS: List[Tuple[str, str, str, str, str]] = [
    ("Obsidian Gold", "#0c1017", "#e0b354", "#151c27", "#1a1408"),
    ("Emerald Glass", "#071418", "#34d399", "#0f242c", "#06201a"),
    ("Crimson Ember", "#140b0e", "#f43f5e", "#241319", "#240a12"),
    ("Arctic Slate", "#0d131f", "#38bdf8", "#162033", "#0a1a2c"),
    ("Lavender Dusk", "#110f1f", "#a78bfa", "#1c1833", "#1b1230"),
    ("Warm Graphite", "#141311", "#d4a24c", "#1f1d1a", "#1c1812"),
]

# Curated Light-mode 3-color mood seeds (light, airy palettes that never clash with Light themes)
LIGHT_MOOD_SEEDS: List[Tuple[str, str, str, str, str]] = [
    ("Sunlit Gold", "#f8f5ee", "#b47814", "#ffffff", "#efe4cc"),
    ("Mint Mist", "#f1f8f5", "#0f8a5f", "#ffffff", "#d6efe5"),
    ("Rose Quartz", "#faf3f4", "#c82d4d", "#ffffff", "#f2d8de"),
    ("Ice Blue", "#f2f7fb", "#0275b8", "#ffffff", "#d8e8f5"),
    ("Soft Lavender", "#f5f3fa", "#6d48c7", "#ffffff", "#e2dcf5"),
    ("Warm Parchment", "#f4efe6", "#b45309", "#fbf8f3", "#e6d8c3"),
]

MOOD_SEEDS = DARK_MOOD_SEEDS

# Organized Advanced tab token groups
ADVANCED_TOKEN_GROUPS: List[Tuple[str, List[Tuple[str, str]]]] = [
    ("Window &amp; Surfaces", [
        ("window_bg", "Window Base"),
        ("surface", "Card Surface"),
        ("surface_solid", "Dialog / Solid Surface"),
        ("surface_hover", "Card Hover"),
        ("groupbox_bg", "Group Box Fill"),
        ("tree_bg", "Queue List Background"),
        ("input_bg", "Input Field Fill"),
        ("menu_bg", "Popup Menu Fill"),
        ("menubar_bg", "Menu Bar / Title Fill"),
        ("tooltip_bg", "Tooltip Fill"),
    ]),
    ("Borders &amp; Dividers", [
        ("border", "Card / Panel Border"),
        ("border_hover", "Hover / Focus Border"),
        ("menubar_border", "Menu Bar Divider"),
        ("btn_border", "Button Border"),
        ("btn_hover_border", "Button Hover Border"),
        ("input_hover_border", "Input Hover Border"),
        ("tooltip_border", "Tooltip Border"),
        ("indicator_border", "Checkbox Border"),
    ]),
    ("Text &amp; Readability", [
        ("text", "Primary Text"),
        ("text_secondary", "Secondary Text"),
        ("text_muted", "Muted / Caption Text"),
        ("section_title", "Section Headings"),
        ("header_text", "Table Header Text"),
        ("tooltip_text", "Tooltip Text"),
        ("speed", "Speed Readout"),
    ]),
    ("Accents, Buttons &amp; Selection", [
        ("accent", "Primary Accent"),
        ("accent_bg", "Primary Button Fill"),
        ("accent_hover", "Primary Button Hover"),
        ("accent_pressed", "Primary Button Pressed"),
        ("accent_text", "Primary Button Text"),
        ("btn_bg", "Standard Button Fill"),
        ("btn_hover_bg", "Standard Button Hover"),
        ("tree_selected", "Queue Row Selected"),
        ("tree_selected_text", "Queue Selected Text"),
        ("scrollbar_handle", "Scrollbar Thumb"),
    ]),
    ("Status Indicators", [
        ("success_bg", "Success Fill"),
        ("success_border", "Success Border"),
        ("warning_bg", "Warning Fill"),
        ("warning_border", "Warning Border"),
        ("danger_bg", "Danger Fill"),
        ("danger_border", "Danger Border"),
    ]),
]


def slugify_theme_name(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", name.strip().lower()).strip("_")
    return slug or "custom_theme"


def _ensure_within_dir(target_path: str, parent_dir: str) -> None:
    real_parent = os.path.realpath(parent_dir)
    real_target = os.path.realpath(target_path)
    if os.path.commonpath([real_parent, real_target]) != real_parent or real_target == real_parent:
        raise PermissionError("Refusing to modify files outside the user themes directory.")


def _find_user_theme_json(theme_name: str, user_dir: str) -> Optional[str]:
    """Locate a user theme's JSON file strictly inside `user_dir`."""
    if not os.path.isdir(user_dir):
        return None
    for entry in sorted(os.listdir(user_dir)):
        full = os.path.join(user_dir, entry)
        candidates: List[str] = []
        if os.path.isfile(full) and entry.lower().endswith(".json"):
            candidates.append(full)
        elif os.path.isdir(full):
            tj = os.path.join(full, "theme.json")
            if os.path.isfile(tj):
                candidates.append(tj)
        for cand in candidates:
            try:
                with open(cand, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                if isinstance(data, dict):
                    nm = str(data.get("name") or "").strip()
                    if not nm:
                        stem = os.path.splitext(os.path.basename(cand))[0]
                        nm = os.path.basename(os.path.dirname(cand)) if stem.lower() == "theme" else stem
                    if nm == theme_name:
                        return cand
            except Exception:
                continue
    return None


def save_custom_theme_spec(
    name: str,
    working_spec: Dict[str, Any],
    user_dir: Optional[str] = None,
) -> str:
    """Persist a Theme Studio spec as a self-contained theme folder inside the
    user themes directory (copying any referenced wallpaper image alongside
    `theme.json` so the user never has to re-upload assets)."""
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Theme name cannot be empty.")
    if clean_name in get_protected_theme_names():
        raise ValueError(
            f"'{clean_name}' is a built-in theme name. "
            "Choose a different name so built-in themes remain intact."
        )

    target_root = user_dir or get_user_themes_dir()
    os.makedirs(target_root, exist_ok=True)

    # Reuse existing user folder if updating an existing custom theme by the same name
    existing_json = _find_user_theme_json(clean_name, target_root)
    if existing_json and os.path.basename(existing_json).lower() == "theme.json":
        theme_folder = os.path.dirname(existing_json)
    else:
        theme_folder = os.path.join(target_root, slugify_theme_name(clean_name))
    os.makedirs(theme_folder, exist_ok=True)

    bg_src = working_spec.get("background") or {}
    resolved_img = str(bg_src.get("resolved_image") or "").strip()
    saved_img_name = ""
    if resolved_img and os.path.isfile(resolved_img):
        img_basename = os.path.basename(resolved_img)
        dest_img = os.path.join(theme_folder, img_basename)
        if os.path.abspath(resolved_img) != os.path.abspath(dest_img):
            shutil.copy2(resolved_img, dest_img)
        saved_img_name = img_basename

    br, bg_, bb, _ = parse_color_rgba(
        working_spec.get("colors", {}).get("window_bg", "#0d1117"), (13, 17, 23, 255)
    )
    base_mode = "Light" if _luminance((br, bg_, bb)) > 0.42 else "Dark"

    payload: Dict[str, Any] = {
        "name": clean_name,
        "author": working_spec.get("author") or "Theme Studio",
        "description": working_spec.get("description") or "Created with BrassFork Theme Studio.",
        "base": base_mode,
        "button_style": detect_button_style(working_spec),
        "font_size": int(working_spec.get("font_size", 13)),
        "background": {
            "image": saved_img_name,
            "opacity": round(float(bg_src.get("opacity", 0.50)), 3),
            "scrim_color": str(bg_src.get("scrim_color", working_spec["colors"]["window_bg"])),
            "scrim_opacity": round(float(bg_src.get("scrim_opacity", 0.45)), 3),
            "fit": bg_src.get("fit", "cover"),
        },
        "colors": dict(working_spec.get("colors") or {}),
        "widgets": dict(working_spec.get("widgets") or {}),
    }

    json_path = os.path.join(theme_folder, "theme.json")
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)

    invalidate_theme_cache()
    return json_path


def duplicate_theme(
    source_name: str,
    new_name: str,
    user_dir: Optional[str] = None,
    extra_dirs: Optional[List[str]] = None,
) -> str:
    """Clone any theme (built-in, bundled, or user custom) into a new editable
    custom theme in the user themes directory."""
    clean_new = new_name.strip()
    if not clean_new:
        raise ValueError("New theme name cannot be empty.")
    if clean_new in get_protected_theme_names():
        raise ValueError(f"'{clean_new}' is reserved for a built-in theme.")

    target_root = user_dir or get_user_themes_dir()
    if _find_user_theme_json(clean_new, target_root) is not None:
        raise FileExistsError(f"A custom theme named '{clean_new}' already exists.")

    spec = copy.deepcopy(resolve_theme(source_name, extra_dirs=extra_dirs))
    spec["name"] = clean_new
    spec["author"] = "Theme Studio"
    spec["description"] = f"Duplicated from {source_name}."
    spec["button_style"] = detect_button_style(spec)
    spec["qss_extra"] = ""
    spec.pop("qss_file", None)
    return save_custom_theme_spec(clean_new, spec, user_dir=target_root)


def rename_custom_theme(
    old_name: str,
    new_name: str,
    user_dir: Optional[str] = None,
) -> str:
    """Rename an existing custom user theme. Refuses built-in themes."""
    if old_name in get_protected_theme_names():
        raise PermissionError(f"Built-in theme '{old_name}' cannot be renamed.")

    clean_new = new_name.strip()
    if not clean_new:
        raise ValueError("New theme name cannot be empty.")
    if clean_new in get_protected_theme_names():
        raise ValueError(f"'{clean_new}' is reserved for a built-in theme.")

    target_root = user_dir or get_user_themes_dir()
    old_json = _find_user_theme_json(old_name, target_root)
    if not old_json:
        raise FileNotFoundError(f"Custom theme '{old_name}' was not found in the user themes folder.")
    if clean_new != old_name and _find_user_theme_json(clean_new, target_root) is not None:
        raise FileExistsError(f"A custom theme named '{clean_new}' already exists.")

    _ensure_within_dir(old_json, target_root)
    with open(old_json, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    data["name"] = clean_new
    with open(old_json, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)

    new_slug = slugify_theme_name(clean_new)
    if os.path.basename(old_json).lower() == "theme.json":
        old_folder = os.path.dirname(old_json)
        _ensure_within_dir(old_folder, target_root)
        new_folder = os.path.join(target_root, new_slug)
        if os.path.abspath(old_folder) != os.path.abspath(new_folder) and not os.path.exists(new_folder):
            os.rename(old_folder, new_folder)
            old_json = os.path.join(new_folder, "theme.json")
    else:
        new_path = os.path.join(target_root, f"{new_slug}.json")
        if os.path.abspath(old_json) != os.path.abspath(new_path) and not os.path.exists(new_path):
            os.rename(old_json, new_path)
            old_json = new_path

    invalidate_theme_cache()
    return old_json


def delete_custom_theme(
    theme_name: str,
    user_dir: Optional[str] = None,
) -> bool:
    """Delete a custom user theme from the user themes directory.
    Strictly refuses built-in themes."""
    if theme_name in get_protected_theme_names():
        raise PermissionError(f"Built-in theme '{theme_name}' cannot be deleted.")

    target_root = user_dir or get_user_themes_dir()
    json_path = _find_user_theme_json(theme_name, target_root)
    if not json_path:
        return False

    _ensure_within_dir(json_path, target_root)
    if os.path.basename(json_path).lower() == "theme.json":
        folder = os.path.dirname(json_path)
        _ensure_within_dir(folder, target_root)
        shutil.rmtree(folder)
    else:
        os.remove(json_path)

    invalidate_theme_cache()
    return True


# ---------------------------------------------------------------------------
# Staged Manage-Themes & Design Change Helpers (Headless / Unit-Testable)
# ---------------------------------------------------------------------------

def theme_spec_fingerprint(spec: Dict[str, Any]) -> str:
    """Return a canonical JSON fingerprint of the user-editable design fields of a theme spec."""
    if not isinstance(spec, dict):
        return "{}"
    bg = spec.get("background") or {}
    payload = {
        "base": str(spec.get("base", "Dark")),
        "button_style": str(spec.get("button_style") or detect_button_style(spec)),
        "colors": {str(k): str(v) for k, v in sorted((spec.get("colors") or {}).items())},
        "background": {
            "image": str(bg.get("image", "")),
            "resolved_image": str(bg.get("resolved_image", "")),
            "fit": str(bg.get("fit", "cover")),
            "opacity": round(float(bg.get("opacity", 0.50)), 4),
            "scrim_color": str(bg.get("scrim_color", "")),
            "scrim_opacity": round(float(bg.get("scrim_opacity", 0.45)), 4),
        },
        "qss_extra": str(spec.get("qss_extra", "")),
        "qss_file": str(spec.get("qss_file", "")),
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def apply_staged_manage_ops_to_catalog(
    catalog: List[Dict[str, Any]],
    ops: List[Tuple[str, ...]],
) -> List[Dict[str, Any]]:
    """Replay staged Manage Themes operations in memory without mutating disk.

    Supported ops:
      - ("duplicate", src_name, dst_name)
      - ("rename", old_name, new_name)
      - ("delete", target_name)
    """
    entries: List[Dict[str, Any]] = [copy.deepcopy(e) for e in catalog]
    for op in ops:
        if not op:
            continue
        kind = op[0]
        if kind == "duplicate" and len(op) >= 3:
            src_name, dst_name = op[1], op[2]
            src_entry = next((e for e in entries if e["name"] == src_name), None)
            if src_entry is None or any(e["name"] == dst_name for e in entries):
                continue
            dup = copy.deepcopy(src_entry)
            dup["name"] = dst_name
            dup["is_protected"] = False
            dup["kind"] = "user"
            dup["staged"] = "duplicated"
            entries.append(dup)
        elif kind == "rename" and len(op) >= 3:
            old_name, new_name = op[1], op[2]
            if any(e["name"] == new_name for e in entries):
                continue
            for e in entries:
                if e["name"] == old_name and not e.get("is_protected", False):
                    e["name"] = new_name
                    e["staged"] = "renamed"
                    break
        elif kind == "delete" and len(op) >= 2:
            target_name = op[1]
            entries = [
                e for e in entries
                if not (e["name"] == target_name and not e.get("is_protected", False))
            ]

    protected = [e for e in entries if e.get("is_protected", False)]
    custom = sorted(
        [e for e in entries if not e.get("is_protected", False)],
        key=lambda e: e["name"].lower(),
    )
    return protected + custom


def resolve_staged_theme_name(
    name: str,
    ops: List[Tuple[str, ...]],
) -> Optional[str]:
    """Return what `name` becomes after replaying `ops` (or None if deleted)."""
    current: Optional[str] = name
    for op in ops:
        if not op or current is None:
            continue
        kind = op[0]
        if kind == "rename" and len(op) >= 3 and op[1] == current:
            current = op[2]
        elif kind == "delete" and len(op) >= 2 and op[1] == current:
            current = None
    return current


def resolve_source_theme_on_disk(
    name: str,
    ops: List[Tuple[str, ...]],
) -> str:
    """Trace a staged theme name backwards through `ops` to find its backing on-disk theme."""
    current = name
    for op in reversed(ops):
        if not op:
            continue
        kind = op[0]
        if kind == "rename" and len(op) >= 3 and op[2] == current:
            current = op[1]
        elif kind == "duplicate" and len(op) >= 3 and op[2] == current:
            current = op[1]
    return current


def commit_staged_manage_ops(
    ops: List[Tuple[str, ...]],
    active_theme_name: str,
    user_dir: Optional[str] = None,
) -> Tuple[Optional[str], List[str]]:
    """Commit staged Manage Themes operations to disk in order.

    Returns `(active_override, errors)` where `active_override` is the new theme name
    if the active theme was renamed or deleted (falling back to "Dark"), or None if unchanged.
    """
    current_active = active_theme_name
    active_changed = False
    errors: List[str] = []

    for op in ops:
        if not op:
            continue
        kind = op[0]
        try:
            if kind == "duplicate" and len(op) >= 3:
                duplicate_theme(op[1], op[2], user_dir=user_dir)
            elif kind == "rename" and len(op) >= 3:
                rename_custom_theme(op[1], op[2], user_dir=user_dir)
                if current_active == op[1]:
                    current_active = op[2]
                    active_changed = True
            elif kind == "delete" and len(op) >= 2:
                if delete_custom_theme(op[1], user_dir=user_dir):
                    if current_active == op[1]:
                        current_active = "Dark"
                        active_changed = True
        except Exception as exc:
            label = op[1] if len(op) >= 2 else kind
            errors.append(f"{label}: {exc}")

    return (current_active if active_changed else None), errors


# ---------------------------------------------------------------------------
# PyQt6 Interactive Theme Studio Dialog
# ---------------------------------------------------------------------------

if _HAS_PYQT6:
    class _ColorPreviewChip(QLabel):
        """Zero-QSS custom-painted palette chip (avoids Qt stylesheet cache churn)."""

        def __init__(self, text: str, parent=None):
            super().__init__(text, parent)
            self._bg = QColor(22, 27, 34)
            self._fg = QColor(244, 246, 250)
            self._chip_font = QFont("Segoe UI")
            self._chip_font.setPixelSize(10)
            self._chip_font.setWeight(QFont.Weight.DemiBold)
            self.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.setFixedHeight(22)
            self.setMinimumWidth(68)

        def set_chip_color(self, color_str: str):
            r, g, b, _ = parse_color_rgba(color_str, (22, 27, 34, 255))
            new_bg = QColor(r, g, b)
            if new_bg == self._bg:
                return
            self._bg = new_bg
            self._fg = QColor(17, 22, 29) if _luminance((r, g, b)) > 0.48 else QColor(244, 246, 250)
            self.update()

        def paintEvent(self, event):
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
            p.setBrush(self._bg)
            p.setPen(QPen(QColor(255, 255, 255, 56), 1.0))
            p.drawRoundedRect(rect, 4.0, 4.0)
            p.setFont(self._chip_font)
            p.setPen(self._fg)
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.text())

    class _ColorSwatchButton(QPushButton):
        """Zero-QSS custom-painted color chip button showing a live preview swatch + CSS value."""

        def __init__(self, color_str: str = "#161b22", allow_alpha: bool = False, parent=None):
            super().__init__(parent)
            self._color_str = color_str
            self._allow_alpha = allow_alpha
            self._bg_qcolor = QColor(22, 27, 34)
            self._fg_qcolor = QColor(244, 246, 250)
            self._label_text = ""
            self._hovered = False
            self._swatch_font = QFont("Consolas")
            self._swatch_font.setPixelSize(11)
            self._swatch_font.setWeight(QFont.Weight.DemiBold)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setMinimumHeight(28)
            self.setMinimumWidth(148)
            self.set_color(color_str)

        def color_str(self) -> str:
            return self._color_str

        def set_color(self, color_str: str):
            new_val = str(color_str)
            if new_val == self._color_str and self._label_text:
                return
            self._color_str = new_val
            r, g, b, a = parse_color_rgba(self._color_str, (22, 27, 34, 255))
            self._bg_qcolor = QColor(r, g, b)
            self._fg_qcolor = QColor(17, 22, 29) if _luminance((r, g, b)) > 0.48 else QColor(244, 246, 250)
            self._label_text = (
                f"#{r:02x}{g:02x}{b:02x}" if a >= 255
                else f"#{r:02x}{g:02x}{b:02x} ({int(round(a * 100 / 255))}%)"
            )
            self.update()

        def enterEvent(self, event):
            self._hovered = True
            self.update()
            super().enterEvent(event)

        def leaveEvent(self, event):
            self._hovered = False
            self.update()
            super().leaveEvent(event)

        def paintEvent(self, event):
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
            p.setBrush(self._bg_qcolor)
            border = QColor(255, 255, 255, 255) if self._hovered else QColor(255, 255, 255, 72)
            p.setPen(QPen(border, 1.0))
            p.drawRoundedRect(rect, 5.0, 5.0)
            p.setFont(self._swatch_font)
            p.setPen(self._fg_qcolor)
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._label_text)

        def pick_color(
            self,
            title: str = "Select Color",
            on_live_change: Optional[Callable[[str, bool], None]] = None,
        ) -> Optional[str]:
            orig_str = self._color_str
            r, g, b, a = parse_color_rgba(orig_str, (22, 27, 34, 255))
            initial = QColor(r, g, b, a)

            dlg = QColorDialog(initial, self.window())
            dlg.setWindowTitle(title)
            dlg.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog, True)
            if self._allow_alpha:
                dlg.setOption(QColorDialog.ColorDialogOption.ShowAlphaChannel, True)

            _on_live_ref = None
            if on_live_change is not None:
                def _on_live(qcol: QColor):
                    if not qcol.isValid():
                        return
                    live_str = rgba_to_css(
                        qcol.red(), qcol.green(), qcol.blue(),
                        qcol.alpha() if self._allow_alpha else 255,
                    )
                    if live_str != self._color_str:
                        self.set_color(live_str)
                        on_live_change(live_str, True)
                _on_live_ref = _on_live
                dlg.currentColorChanged.connect(_on_live_ref)

            try:
                if dlg.exec() == QColorDialog.DialogCode.Accepted:
                    chosen = dlg.selectedColor()
                    if chosen.isValid():
                        new_str = rgba_to_css(
                            chosen.red(), chosen.green(), chosen.blue(),
                            chosen.alpha() if self._allow_alpha else 255,
                        )
                        self.set_color(new_str)
                        if on_live_change is not None:
                            on_live_change(new_str, False)
                        return new_str

                # Cancelled: revert swatch and live preview cleanly
                self.set_color(orig_str)
                if on_live_change is not None:
                    on_live_change(orig_str, False)
                return None
            finally:
                if _on_live_ref is not None:
                    try:
                        dlg.currentColorChanged.disconnect(_on_live_ref)
                    except Exception:
                        pass
                dlg.hide()
                dlg.setParent(None)
                dlg.deleteLater()


    class ThemeStudioDialog(ThemedModalDialog):
        """Production interactive Theme Studio with Basic (3-color + tint),
        Advanced (per-token), and Manage Themes (duplicate/rename/delete) tabs."""

        def __init__(
            self,
            main_window,
            apply_live_fn: Callable[[Dict[str, Any]], Any],
            on_saved_fn: Callable[[str], Any],
            on_themes_changed_fn: Optional[Callable[[Optional[str]], Any]] = None,
            parent=None,
        ):
            base_dir = getattr(main_window, "base_dir", "") if main_window is not None else ""
            icon_path = os.path.join(base_dir, "BrassFork.png") if base_dir else ""
            if icon_path and not os.path.exists(icon_path):
                icon_path = os.path.join(base_dir, "BrassFork.ico")
            super().__init__(
                title="Theme Studio",
                theme_spec=get_active_theme(),
                icon_path=icon_path,
                parent=parent or main_window,
            )
            self.main_window = main_window
            self._apply_live_fn = apply_live_fn
            self._on_saved_fn = on_saved_fn
            self._on_themes_changed_fn = on_themes_changed_fn
            self._orig_theme_name = get_active_theme().get("name", "Dark")
            self._working_spec = copy.deepcopy(get_active_theme())
            self._saved_theme_name: Optional[str] = None
            self._advanced_swatches: Dict[str, _ColorSwatchButton] = {}
            self._preview_chips: Dict[str, QLabel] = {}
            self._syncing = False
            self._has_unsaved_preview = False
            self._pending_bg_only = True
            self._pending_live_drag = False
            self._is_light_mode = False
            self._advanced_dirty = False
            self._last_preview_ms = 25.0
            self._mood_buttons: List[QPushButton] = []
            self._staged_manage_ops: List[Tuple[str, ...]] = []
            self._loaded_base_name: str = ""
            self._loaded_base_fingerprint: str = ""
            self._design_dirty: bool = False
            self._name_manually_edited: bool = False

            self._preview_timer = QTimer(self)
            self._preview_timer.setSingleShot(True)
            self._preview_timer.timeout.connect(self._flush_live_preview)

            self.setMinimumSize(740, 590)
            self.resize(780, 650)
            self._build_ui()
            self._load_base_theme(self._orig_theme_name, preview=False)
            self._refresh_manage_list()

        def _build_ui(self):
            layout = self.body_layout

            # Top row: starting theme selector + output theme name
            top_grid = QGridLayout()
            top_grid.setHorizontalSpacing(10)
            top_grid.setVerticalSpacing(6)

            top_grid.addWidget(QLabel("Start from theme:"), 0, 0)
            self.base_combo = QComboBox()
            self.base_combo.setToolTip("Choose an existing theme to use as your starting point.")
            self._populate_base_combo(select_name=self._orig_theme_name)
            self.base_combo.currentTextChanged.connect(self._on_base_combo_changed)
            top_grid.addWidget(self.base_combo, 0, 1)

            top_grid.addWidget(QLabel("Save as name:"), 0, 2)
            self.name_input = QLineEdit()
            self.name_input.setToolTip("Name for your custom theme when saved.")
            self.name_input.setPlaceholderText("My Custom Theme")
            self.name_input.textEdited.connect(self._on_name_manually_edited)
            top_grid.addWidget(self.name_input, 0, 3)
            layout.addLayout(top_grid)

            # Live palette strip
            strip_row = QHBoxLayout()
            strip_row.setSpacing(6)
            strip_lbl = QLabel("Live Palette:")
            strip_lbl.setStyleSheet("font-size: 11px; font-weight: 600;")
            strip_row.addWidget(strip_lbl)
            for key, label in [
                ("window_bg", "Base"),
                ("surface_solid", "Surface"),
                ("accent", "Accent"),
                ("text", "Text"),
                ("scrim", "Tint"),
            ]:
                chip = _ColorPreviewChip(label)
                strip_row.addWidget(chip)
                self._preview_chips[key] = chip
            strip_row.addStretch()
            layout.addLayout(strip_row)

            # Basic / Advanced / Manage Themes tabs
            self.tabs = QTabWidget()
            self.tabs.addTab(self._build_basic_tab(), "Basic")
            self.tabs.addTab(self._build_advanced_tab(), "Advanced")
            self.tabs.addTab(self._build_manage_tab(), "Manage Themes")
            self.tabs.currentChanged.connect(self._on_tab_changed)
            layout.addWidget(self.tabs, stretch=1)

            # Footer buttons
            footer = QHBoxLayout()
            reset_btn = QPushButton("Reset")
            reset_btn.setToolTip("Revert sliders and colors back to the selected starting theme")
            reset_btn.clicked.connect(
                lambda: self._load_base_theme(self.base_combo.currentText(), preview=True)
            )
            footer.addWidget(reset_btn)
            footer.addStretch()

            cancel_btn = QPushButton("Cancel")
            cancel_btn.setToolTip("Discard unsaved theme changes and close Theme Studio.")
            cancel_btn.clicked.connect(self.reject)
            footer.addWidget(cancel_btn)

            self.save_btn = QPushButton("Save && Apply")
            self.save_btn.setToolTip("Save your theme and Manage Themes changes, and apply them immediately.")
            self.save_btn.setObjectName("primaryBtn")
            self.save_btn.clicked.connect(self._on_save_clicked)
            footer.addWidget(self.save_btn)
            layout.addLayout(footer)

        def _on_name_manually_edited(self, _text: str):
            if not self._syncing:
                self._name_manually_edited = True

        def _effective_catalog(self) -> List[Dict[str, Any]]:
            return apply_staged_manage_ops_to_catalog(get_theme_catalog(), self._staged_manage_ops)

        def _effective_theme_names(self) -> List[str]:
            return [entry["name"] for entry in self._effective_catalog()]

        def _has_design_changes(self) -> bool:
            if self._design_dirty or self._name_manually_edited:
                return True
            if not self._loaded_base_fingerprint:
                return False
            return theme_spec_fingerprint(self._working_spec) != self._loaded_base_fingerprint

        def _update_manage_pending_banner(self):
            lbl = getattr(self, "manage_pending_lbl", None)
            if lbl is None:
                return
            count = len(self._staged_manage_ops)
            if count > 0:
                noun = "change" if count == 1 else "changes"
                lbl.setText(
                    f"{count} pending {noun} — click Save && Apply to commit, or Cancel to discard."
                )
                lbl.setVisible(True)
            else:
                lbl.setText("")
                lbl.setVisible(False)

        def _populate_base_combo(self, select_name: Optional[str] = None):
            was_syncing = self._syncing
            self._syncing = True
            try:
                current = select_name or self.base_combo.currentText()
                self.base_combo.clear()
                for name in self._effective_theme_names():
                    self.base_combo.addItem(name)
                idx = self.base_combo.findText(current)
                if idx >= 0:
                    self.base_combo.setCurrentIndex(idx)
            finally:
                self._syncing = was_syncing

        def _on_base_combo_changed(self, name: str):
            if self._syncing or not name:
                return
            self._load_base_theme(name, preview=True)

        def _on_tab_changed(self, index: int):
            if index == 1 and self._advanced_dirty:
                c = self._working_spec.get("colors", {})
                for key, swatch in self._advanced_swatches.items():
                    if key in c:
                        swatch.set_color(c[key])
                self._advanced_dirty = False
            elif index == 2:
                self._refresh_manage_list()

        def _build_basic_tab(self) -> QWidget:
            page = QWidget()
            v = QVBoxLayout(page)
            v.setContentsMargins(10, 10, 10, 10)
            v.setSpacing(10)

            hint = QLabel(
                "Pick a Dark or Light tone and a single Primary Accent to auto-build a cohesive theme "
                "in real time, or pick a Quick Mood. Fine-tune individual colors anytime in Advanced."
            )
            hint.setWordWrap(True)
            v.addWidget(hint)

            # Simplified 1-Color Accent + Tone Controls
            core_grid = QGridLayout()
            core_grid.setHorizontalSpacing(12)
            core_grid.setVerticalSpacing(8)

            core_grid.addWidget(QLabel("Theme Tone"), 0, 0)
            tone_row = QHBoxLayout()
            tone_row.setSpacing(6)
            self.dark_tone_btn = QPushButton("Dark")
            self.dark_tone_btn.setToolTip("Build a dark color palette around your selected accent color.")
            self.dark_tone_btn.setCheckable(True)
            self.dark_tone_btn.setMinimumHeight(28)
            self.dark_tone_btn.clicked.connect(lambda: self._on_tone_toggled(False))
            self.light_tone_btn = QPushButton("Light")
            self.light_tone_btn.setToolTip("Build a light color palette around your selected accent color.")
            self.light_tone_btn.setCheckable(True)
            self.light_tone_btn.setMinimumHeight(28)
            self.light_tone_btn.clicked.connect(lambda: self._on_tone_toggled(True))
            tone_row.addWidget(self.dark_tone_btn)
            tone_row.addWidget(self.light_tone_btn)
            tone_row.addStretch()
            core_grid.addLayout(tone_row, 0, 1, 1, 2)

            core_grid.addWidget(QLabel("Primary Accent"), 1, 0)
            self.accent_swatch = _ColorSwatchButton("#d4a24c")
            self.accent_swatch.clicked.connect(self._on_accent_picked)
            core_grid.addWidget(self.accent_swatch, 1, 1)

            self.smart_match_cb = QCheckBox("Auto-match background && surfaces")
            self.smart_match_cb.setChecked(True)
            self.smart_match_cb.setToolTip(
                "Automatically harmonizes window background, cards, and tint from your Primary Accent"
            )
            core_grid.addWidget(self.smart_match_cb, 1, 2)

            core_grid.addWidget(QLabel("Button Style"), 2, 0)
            self.btn_style_combo = QComboBox()
            for key, label in BUTTON_STYLE_OPTIONS:
                self.btn_style_combo.addItem(label, key)
            self.btn_style_combo.setToolTip(
                "Smart-populated from the starting theme; switch anytime between Flat, Gradients, or Glass Outline"
            )
            self.btn_style_combo.currentIndexChanged.connect(self._on_button_style_changed)
            core_grid.addWidget(self.btn_style_combo, 2, 1, 1, 2)

            # Keep base/surface values tracked internally (editable in Advanced)
            self._base_color_val = "#0d1117"
            self._surface_color_val = "#161b22"

            v.addLayout(core_grid)

            # Adaptive Quick Moods (2x3 grid; automatically switches between Dark and Light moods)
            self.mood_hdr = QLabel("Quick moods (Dark):")
            v.addWidget(self.mood_hdr)
            mood_grid = QGridLayout()
            mood_grid.setHorizontalSpacing(8)
            mood_grid.setVerticalSpacing(6)
            self._mood_buttons = []
            for idx in range(6):
                btn = QPushButton("")
                btn.setMinimumHeight(28)
                btn.clicked.connect(lambda _=False, i=idx: self._on_mood_button_clicked(i))
                mood_grid.addWidget(btn, idx // 3, idx % 3)
                self._mood_buttons.append(btn)
            v.addLayout(mood_grid)
            self._refresh_mood_buttons()
            cur_bs = detect_button_style(self._working_spec)
            bs_idx = self.btn_style_combo.findData(cur_bs)
            if bs_idx >= 0:
                self.btn_style_combo.setCurrentIndex(bs_idx)

            sep = QFrame()
            sep.setFrameShape(QFrame.Shape.HLine)
            v.addWidget(sep)

            # Background Tint & Glass Controls
            bg_grid = QGridLayout()
            bg_grid.setHorizontalSpacing(10)
            bg_grid.setVerticalSpacing(8)

            bg_grid.addWidget(QLabel("Background Tint"), 0, 0)
            self.scrim_swatch = _ColorSwatchButton("#071118", allow_alpha=False)
            self.scrim_swatch.clicked.connect(self._on_scrim_color_picked)
            bg_grid.addWidget(self.scrim_swatch, 0, 1, 1, 2)

            self.bg_opacity_slider, self.bg_opacity_val = self._make_slider_row(0, 100, 75)
            self.bg_opacity_slider.valueChanged.connect(self._on_bg_sliders_changed)
            bg_grid.addWidget(QLabel("Wallpaper Visibility"), 1, 0)
            bg_grid.addWidget(self.bg_opacity_slider, 1, 1)
            bg_grid.addWidget(self.bg_opacity_val, 1, 2)

            self.scrim_opacity_slider, self.scrim_opacity_val = self._make_slider_row(0, 95, 35)
            self.scrim_opacity_slider.valueChanged.connect(self._on_bg_sliders_changed)
            bg_grid.addWidget(QLabel("Tint Strength"), 2, 0)
            bg_grid.addWidget(self.scrim_opacity_slider, 2, 1)
            bg_grid.addWidget(self.scrim_opacity_val, 2, 2)

            self.card_opacity_slider, self.card_opacity_val = self._make_slider_row(50, 100, 86)
            self.card_opacity_slider.valueChanged.connect(self._on_card_opacity_changed)
            bg_grid.addWidget(QLabel("Card Glass Opacity"), 3, 0)
            bg_grid.addWidget(self.card_opacity_slider, 3, 1)
            bg_grid.addWidget(self.card_opacity_val, 3, 2)

            # Wallpaper row (Change... opens bundled neutral wallpapers folder)
            bg_grid.addWidget(QLabel("Wallpaper Image"), 4, 0)
            wp_row = QHBoxLayout()
            self.wp_label = QLabel("None")
            wp_row.addWidget(self.wp_label, stretch=1)
            pick_wp_btn = QPushButton("Change...")
            pick_wp_btn.setToolTip("Browse bundled neutral wallpapers or any image on your PC")
            pick_wp_btn.clicked.connect(self._on_pick_wallpaper)
            wp_row.addWidget(pick_wp_btn)
            clear_wp_btn = QPushButton("Clear")
            clear_wp_btn.setToolTip("Remove the background wallpaper image from this theme.")
            clear_wp_btn.clicked.connect(self._on_clear_wallpaper)
            wp_row.addWidget(clear_wp_btn)
            bg_grid.addLayout(wp_row, 4, 1, 1, 2)

            v.addLayout(bg_grid)
            v.addStretch()
            return page

        def _build_advanced_tab(self) -> QWidget:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)

            container = QWidget()
            v = QVBoxLayout(container)
            v.setContentsMargins(10, 10, 10, 10)
            v.setSpacing(12)

            for group_title, entries in ADVANCED_TOKEN_GROUPS:
                hdr = QLabel(f"<b>{group_title}</b>")
                v.addWidget(hdr)

                grid = QGridLayout()
                grid.setHorizontalSpacing(10)
                grid.setVerticalSpacing(6)
                for idx, (token_key, label_text) in enumerate(entries):
                    row = idx // 2
                    col = (idx % 2) * 2
                    grid.addWidget(QLabel(label_text), row, col)
                    swatch = _ColorSwatchButton("#161b22", allow_alpha=True)
                    swatch.clicked.connect(
                        lambda _=False, k=token_key, s=swatch, l=label_text: self._on_advanced_token_picked(k, s, l)
                    )
                    grid.addWidget(swatch, row, col + 1)
                    self._advanced_swatches[token_key] = swatch
                v.addLayout(grid)

            v.addStretch()
            scroll.setWidget(container)
            return scroll

        def _build_manage_tab(self) -> QWidget:
            page = QWidget()
            v = QVBoxLayout(page)
            v.setContentsMargins(10, 10, 10, 10)
            v.setSpacing(10)

            intro = QLabel(
                "Manage your installed themes. Hold Ctrl or Shift to select multiple themes at once. "
                "You can duplicate any theme (including built-in themes) to make an editable copy, "
                "or rename and delete custom themes."
            )
            intro.setWordWrap(True)
            v.addWidget(intro)

            body = QHBoxLayout()
            body.setSpacing(12)

            self.manage_list = QListWidget()
            self.manage_list.setAlternatingRowColors(True)
            self.manage_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
            self.manage_list.itemSelectionChanged.connect(self._on_manage_selection_changed)
            self.manage_list.itemDoubleClicked.connect(lambda _item: self._on_manage_edit())
            body.addWidget(self.manage_list, stretch=1)

            btn_col = QVBoxLayout()
            btn_col.setSpacing(8)

            self.mgr_edit_btn = QPushButton("Edit in Studio")
            self.mgr_edit_btn.setToolTip("Load the selected theme into Basic and Advanced for editing.")
            self.mgr_edit_btn.clicked.connect(self._on_manage_edit)
            btn_col.addWidget(self.mgr_edit_btn)

            self.mgr_dup_btn = QPushButton("Duplicate...")
            self.mgr_dup_btn.setToolTip("Stage an editable copy of the selected theme(s) (saved when you click Save & Apply).")
            self.mgr_dup_btn.clicked.connect(self._on_manage_duplicate)
            btn_col.addWidget(self.mgr_dup_btn)

            self.mgr_rename_btn = QPushButton("Rename...")
            self.mgr_rename_btn.setToolTip("Stage a new name for the selected custom theme (saved when you click Save & Apply).")
            self.mgr_rename_btn.clicked.connect(self._on_manage_rename)
            btn_col.addWidget(self.mgr_rename_btn)

            self.mgr_delete_btn = QPushButton("Delete Theme")
            self.mgr_delete_btn.setToolTip("Stage deletion of the selected custom theme(s) (applied when you click Save & Apply).")
            self.mgr_delete_btn.setObjectName("dangerBtn")
            self.mgr_delete_btn.clicked.connect(self._on_manage_delete)
            btn_col.addWidget(self.mgr_delete_btn)

            btn_col.addSpacing(10)
            open_dir_btn = QPushButton("Open User Folder")
            open_dir_btn.setToolTip("Open your personal custom themes folder")
            open_dir_btn.clicked.connect(self._on_open_user_folder)
            btn_col.addWidget(open_dir_btn)

            btn_col.addStretch()
            body.addLayout(btn_col)
            v.addLayout(body, stretch=1)

            self.manage_pending_lbl = QLabel("")
            self.manage_pending_lbl.setWordWrap(True)
            self.manage_pending_lbl.setStyleSheet("font-size: 11px; font-weight: 600; color: #f59e0b;")
            self.manage_pending_lbl.setVisible(False)
            v.addWidget(self.manage_pending_lbl)

            self.manage_detail_lbl = QLabel("")
            self.manage_detail_lbl.setWordWrap(True)
            v.addWidget(self.manage_detail_lbl)
            return page

        def _make_slider_row(self, lo: int, hi: int, val: int):
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(lo, hi)
            slider.setValue(val)
            lbl = QLabel(f"{val}%")
            lbl.setMinimumWidth(38)
            lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return slider, lbl

        def _clear_legacy_qss_overrides(self):
            """Remove static qss_file/qss_extra overrides (such as Sanctuary Nocturne's
            hardcoded overrides.qss) so token & mood edits take full visual effect."""
            self._working_spec["qss_extra"] = ""
            self._working_spec.pop("qss_file", None)

        def _load_base_theme(self, theme_name: str, preview: bool = True):
            self._syncing = True
            try:
                disk_name = resolve_source_theme_on_disk(theme_name, self._staged_manage_ops)
                spec = copy.deepcopy(resolve_theme(disk_name))
                spec["name"] = theme_name
                spec["button_style"] = detect_button_style(spec)
                self._working_spec = spec
                protected = get_protected_theme_names()
                if spec.get("is_builtin") or theme_name in protected:
                    self.name_input.setText(f"{theme_name} Remix")
                else:
                    self.name_input.setText(theme_name)
                self._sync_controls_from_spec()
                self._loaded_base_name = theme_name
                self._loaded_base_fingerprint = theme_spec_fingerprint(self._working_spec)
                self._design_dirty = False
                self._name_manually_edited = False
            finally:
                self._syncing = False
            if preview:
                self._schedule_live_preview(mark_dirty=False)

        def _update_preview_strip(self):
            c = self._working_spec.get("colors", {})
            bg = self._working_spec.get("background", {})
            mapping = {
                "window_bg": c.get("window_bg", "#0d1117"),
                "surface_solid": c.get("surface_solid", "#161b22"),
                "accent": c.get("accent", "#d4a24c"),
                "text": c.get("text", "#f0f4f8"),
                "scrim": bg.get("scrim_color", c.get("window_bg", "#0d1117")),
            }
            for key, chip in self._preview_chips.items():
                chip.set_chip_color(mapping[key])

        def _sync_controls_from_spec(self):
            c = self._working_spec.get("colors", {})
            bg = self._working_spec.get("background", {})

            win_bg = c.get("window_bg", "#0d1117")
            self._base_color_val = win_bg
            self._surface_color_val = c.get("surface_solid", "#161b22")
            self.accent_swatch.set_color(c.get("accent", "#d4a24c"))
            self.scrim_swatch.set_color(bg.get("scrim_color", win_bg))
            br, bg_, bb, _ = parse_color_rgba(win_bg, (13, 17, 23, 255))
            self._is_light_mode = _luminance((br, bg_, bb)) > 0.42
            self.dark_tone_btn.setChecked(not self._is_light_mode)
            self.light_tone_btn.setChecked(self._is_light_mode)
            self._refresh_mood_buttons()

            bg_op = int(round(float(bg.get("opacity", 0.50)) * 100))
            sc_op = int(round(float(bg.get("scrim_opacity", 0.45)) * 100))
            _, _, _, surf_a = parse_color_rgba(c.get("surface", "#161b22"), (22, 27, 34, 220))
            card_op = max(50, min(100, int(round((surf_a / 255.0) * 100))))

            self.bg_opacity_slider.setValue(bg_op)
            self.bg_opacity_val.setText(f"{bg_op}%")
            self.scrim_opacity_slider.setValue(sc_op)
            self.scrim_opacity_val.setText(f"{sc_op}%")
            self.card_opacity_slider.setValue(card_op)
            self.card_opacity_val.setText(f"{card_op}%")

            resolved = bg.get("resolved_image", "")
            has_wp = bool(resolved and os.path.isfile(resolved))
            self.bg_opacity_slider.setEnabled(has_wp)
            if has_wp:
                self.wp_label.setText(os.path.basename(resolved))
                self.bg_opacity_slider.setToolTip("Adjust wallpaper image visibility")
            else:
                self.wp_label.setText("None (tint blends over base background)")
                self.bg_opacity_slider.setToolTip("Choose a wallpaper image to enable wallpaper visibility")

            for key, swatch in self._advanced_swatches.items():
                if key in c:
                    swatch.set_color(c[key])

            self._update_preview_strip()

        def _current_mood_seeds(self) -> List[Tuple[str, str, str, str, str]]:
            return LIGHT_MOOD_SEEDS if self._is_light_mode else DARK_MOOD_SEEDS

        def _refresh_mood_buttons(self):
            seeds = self._current_mood_seeds()
            self.mood_hdr.setText("Quick moods (Light):" if self._is_light_mode else "Quick moods (Dark):")
            for idx, btn in enumerate(self._mood_buttons):
                if idx < len(seeds):
                    btn.setText(seeds[idx][0])
                    btn.setVisible(True)
                else:
                    btn.setVisible(False)

        def _on_tone_toggled(self, is_light: bool):
            self._is_light_mode = is_light
            self.dark_tone_btn.setChecked(not is_light)
            self.light_tone_btn.setChecked(is_light)
            self._refresh_mood_buttons()
            self._apply_smart_from_accent(self.accent_swatch.color_str(), live_drag=False, force_match=True)

        def _on_button_style_changed(self):
            if self._syncing:
                return
            self._clear_legacy_qss_overrides()
            style_key = self.btn_style_combo.currentData() or "flat"
            self._working_spec["button_style"] = style_key
            self._schedule_live_preview(background_only=False, live_drag=False)

        def _on_mood_button_clicked(self, idx: int):
            seeds = self._current_mood_seeds()
            if 0 <= idx < len(seeds):
                _, b_hex, a_hex, s_hex, scrim_hex = seeds[idx]
                self._apply_mood_seed(b_hex, a_hex, s_hex, scrim_hex)

        def _recompute_from_basic_seeds(self, live_drag: bool = False):
            self._clear_legacy_qss_overrides()
            card_op = self.card_opacity_slider.value() / 100.0
            derived = derive_palette_from_seeds(
                base_color=self._base_color_val,
                accent_color=self.accent_swatch.color_str(),
                surface_tint=self._surface_color_val,
                card_opacity=card_op,
                existing_colors=self._working_spec.get("colors"),
            )
            self._working_spec["colors"] = derived
            br, bg_, bb, _ = parse_color_rgba(derived["window_bg"], (13, 17, 23, 255))
            self._is_light_mode = _luminance((br, bg_, bb)) > 0.42
            self._working_spec["base"] = "Light" if self._is_light_mode else "Dark"
            self._syncing = True
            try:
                self.dark_tone_btn.setChecked(not self._is_light_mode)
                self.light_tone_btn.setChecked(self._is_light_mode)
                self._refresh_mood_buttons()
                if live_drag and self.tabs.currentIndex() != 1:
                    self._advanced_dirty = True
                else:
                    for key, swatch in self._advanced_swatches.items():
                        if key in derived:
                            swatch.set_color(derived[key])
                    self._advanced_dirty = False
                self._update_preview_strip()
            finally:
                self._syncing = False
            self._schedule_live_preview(background_only=False, live_drag=live_drag)

        def _apply_smart_from_accent(self, accent_hex: str, live_drag: bool = False, force_match: bool = False):
            if force_match or self.smart_match_cb.isChecked():
                b_hex, _, s_hex, scrim_hex = derive_seeds_from_accent(accent_hex, is_light=self._is_light_mode)
                self._base_color_val = b_hex
                self._surface_color_val = s_hex
                self.scrim_swatch.set_color(scrim_hex)
                bg = self._working_spec.setdefault("background", {})
                bg["scrim_color"] = scrim_hex
                if float(bg.get("scrim_opacity", 0.0)) < 0.20:
                    self._syncing = True
                    try:
                        bg["scrim_opacity"] = 0.35
                        self.scrim_opacity_slider.setValue(35)
                        self.scrim_opacity_val.setText("35%")
                    finally:
                        self._syncing = False
            self._recompute_from_basic_seeds(live_drag=live_drag)

        def _on_accent_picked(self):
            self.accent_swatch.pick_color(
                "Pick Primary Accent Color",
                on_live_change=lambda col, is_drag: self._apply_smart_from_accent(col, live_drag=is_drag),
            )

        def _apply_mood_seed(self, base_hex: str, accent_hex: str, surf_hex: str, scrim_hex: str):
            self._clear_legacy_qss_overrides()
            self._syncing = True
            try:
                self._base_color_val = base_hex
                self._surface_color_val = surf_hex
                self.accent_swatch.set_color(accent_hex)
                self.scrim_swatch.set_color(scrim_hex)
                bg = self._working_spec.setdefault("background", {})
                bg["scrim_color"] = scrim_hex
                if float(bg.get("scrim_opacity", 0.0)) < 0.25:
                    bg["scrim_opacity"] = 0.38
                    self.scrim_opacity_slider.setValue(38)
                    self.scrim_opacity_val.setText("38%")
            finally:
                self._syncing = False
            self._recompute_from_basic_seeds(live_drag=False)

        def _apply_scrim_color(self, color_str: str, live_drag: bool = False):
            bg = self._working_spec.setdefault("background", {})
            prev_op = float(bg.get("scrim_opacity", 0.0))
            bg["scrim_color"] = color_str
            need_qss = False
            if prev_op < 0.05:
                self._syncing = True
                try:
                    bg["scrim_opacity"] = 0.35
                    self.scrim_opacity_slider.setValue(35)
                    self.scrim_opacity_val.setText("35%")
                finally:
                    self._syncing = False
                need_qss = True
            self._update_preview_strip()
            # Background-only fast path (<2ms, zero QSS reparse) once centralCanvas is transparent
            self._schedule_live_preview(background_only=not need_qss, live_drag=live_drag)

        def _on_scrim_color_picked(self):
            self.scrim_swatch.pick_color(
                "Pick Background Tint / Scrim Color",
                on_live_change=lambda col, is_drag: self._apply_scrim_color(col, live_drag=is_drag),
            )

        def _on_bg_sliders_changed(self):
            if self._syncing:
                return
            bg_val = self.bg_opacity_slider.value()
            sc_val = self.scrim_opacity_slider.value()
            self.bg_opacity_val.setText(f"{bg_val}%")
            self.scrim_opacity_val.setText(f"{sc_val}%")
            bg = self._working_spec.setdefault("background", {})
            was_zero = float(bg.get("scrim_opacity", 0.0)) <= 0.005
            bg["opacity"] = bg_val / 100.0
            bg["scrim_opacity"] = sc_val / 100.0
            now_zero = bg["scrim_opacity"] <= 0.005
            # Only recompile QSS if crossing the 0% <-> >0% tint threshold on a no-wallpaper theme
            crossed_threshold = (was_zero != now_zero) and not bg.get("resolved_image")
            self._schedule_live_preview(background_only=not crossed_threshold, live_drag=True)

        def _on_card_opacity_changed(self):
            if self._syncing:
                return
            self._clear_legacy_qss_overrides()
            val = self.card_opacity_slider.value()
            self.card_opacity_val.setText(f"{val}%")
            alpha = _clamp((val / 100.0) * 255)
            c = self._working_spec["colors"]
            for key in ("surface", "groupbox_bg", "tree_bg", "input_bg", "btn_bg"):
                if key in c:
                    r, g, b, _ = parse_color_rgba(c[key])
                    c[key] = rgba_to_css(r, g, b, alpha)
                    if key in self._advanced_swatches:
                        self._advanced_swatches[key].set_color(c[key])
            self._schedule_live_preview(background_only=False, live_drag=True)

        def _on_pick_wallpaper(self):
            path, _ = QFileDialog.getOpenFileName(
                self, "Choose Wallpaper Image", get_wallpapers_dir(),
                "Images (*.png *.jpg *.jpeg *.webp *.bmp);;All Files (*)",
            )
            if not path:
                return
            bg = self._working_spec.setdefault("background", {})
            bg["image"] = os.path.basename(path)
            bg["resolved_image"] = path
            self._syncing = True
            try:
                if float(bg.get("opacity", 0.0)) <= 0.05:
                    bg["opacity"] = 0.72
                    self.bg_opacity_slider.setValue(72)
                    self.bg_opacity_val.setText("72%")
                self.bg_opacity_slider.setEnabled(True)
                self.wp_label.setText(os.path.basename(path))
            finally:
                self._syncing = False
            self._schedule_live_preview()

        def _on_clear_wallpaper(self):
            bg = self._working_spec.setdefault("background", {})
            bg["image"] = ""
            bg["resolved_image"] = ""
            self.bg_opacity_slider.setEnabled(False)
            self.wp_label.setText("None (tint blends over base background)")
            self._schedule_live_preview()

        def _apply_advanced_token(self, key: str, color_str: str, live_drag: bool = False):
            self._clear_legacy_qss_overrides()
            self._working_spec["colors"][key] = color_str
            if key == "window_bg":
                self._working_spec["colors"]["palette_window"] = color_str
                self._base_color_val = color_str
            elif key == "accent":
                self.accent_swatch.set_color(color_str)
            elif key == "surface_solid":
                self._surface_color_val = color_str
            self._update_preview_strip()
            self._schedule_live_preview(background_only=False, live_drag=live_drag)

        def _on_advanced_token_picked(self, key: str, swatch: _ColorSwatchButton, label: str):
            swatch.pick_color(
                f"Pick {label}",
                on_live_change=lambda col, is_drag: self._apply_advanced_token(key, col, live_drag=is_drag),
            )

        # --- Manage Themes Tab Actions ---

        def _refresh_manage_list(self, select_name: Optional[str] = None):
            catalog = self._effective_catalog()
            base_active = (
                self.main_window.settings.get("theme", "Dark")
                if self.main_window is not None and hasattr(self.main_window, "settings")
                else self._orig_theme_name
            )
            active_name = resolve_staged_theme_name(base_active, self._staged_manage_ops) or "Dark"
            prev_items = self.manage_list.selectedItems()
            prev_name = select_name or (
                prev_items[0].data(Qt.ItemDataRole.UserRole)["name"] if prev_items else None
            )

            self.manage_list.blockSignals(True)
            try:
                self.manage_list.clear()
                selected_row = 0
                for idx, entry in enumerate(catalog):
                    badge = "Built-in" if entry.get("is_protected") else "Custom"
                    active_tag = "  •  Active" if entry["name"] == active_name else ""
                    wp_tag = "  •  Wallpaper" if entry["has_wallpaper"] else ""
                    staged_tag = "  •  Pending" if entry.get("staged") else ""
                    item = QListWidgetItem(f"{entry['name']}   [{badge}]{wp_tag}{active_tag}{staged_tag}")
                    item.setData(Qt.ItemDataRole.UserRole, entry)
                    self.manage_list.addItem(item)
                    if prev_name and entry["name"] == prev_name:
                        selected_row = idx

                if self.manage_list.count() > 0:
                    self.manage_list.setCurrentRow(selected_row)
            finally:
                self.manage_list.blockSignals(False)
            self._update_manage_pending_banner()
            self._on_manage_selection_changed()

        def _selected_manage_entries(self) -> List[Dict[str, Any]]:
            entries: List[Dict[str, Any]] = []
            for item in self.manage_list.selectedItems():
                data = item.data(Qt.ItemDataRole.UserRole)
                if data:
                    entries.append(data)
            return entries

        def _on_manage_selection_changed(self):
            entries = self._selected_manage_entries()
            count = len(entries)
            if count == 0:
                self.mgr_edit_btn.setEnabled(False)
                self.mgr_dup_btn.setEnabled(False)
                self.mgr_dup_btn.setText("Duplicate...")
                self.mgr_rename_btn.setEnabled(False)
                self.mgr_delete_btn.setEnabled(False)
                self.mgr_delete_btn.setText("Delete Theme")
                self.manage_detail_lbl.setText("")
                return

            deletable = [e for e in entries if not e.get("is_protected", True)]
            protected_count = count - len(deletable)

            self.mgr_edit_btn.setEnabled(count == 1)
            self.mgr_dup_btn.setEnabled(True)
            self.mgr_dup_btn.setText("Duplicate..." if count == 1 else f"Duplicate {count} Themes")

            self.mgr_rename_btn.setEnabled(count == 1 and len(deletable) == 1)
            self.mgr_delete_btn.setEnabled(len(deletable) > 0)
            self.mgr_delete_btn.setText(
                "Delete Theme" if len(deletable) <= 1 else f"Delete {len(deletable)} Themes"
            )

            if count == 1:
                entry = entries[0]
                is_protected = bool(entry.get("is_protected", True))
                if is_protected:
                    self.mgr_rename_btn.setToolTip("Built-in themes cannot be renamed. Use Duplicate to create an editable copy.")
                    self.mgr_delete_btn.setToolTip("Built-in themes cannot be deleted.")
                else:
                    self.mgr_rename_btn.setToolTip("Rename this custom theme")
                    self.mgr_delete_btn.setToolTip("Permanently delete this custom theme")
                desc = entry.get("description") or "No description."
                loc = "Built-in theme (protected)" if is_protected else f"User Theme ({entry.get('source_dir', '')})"
                self.manage_detail_lbl.setText(f"<b>{entry['name']}</b> — {desc}<br><span style='font-size:11px;'>{loc}</span>")
            else:
                self.mgr_rename_btn.setToolTip("Select a single custom theme to rename it.")
                if len(deletable) == 0:
                    self.mgr_delete_btn.setToolTip("Built-in themes cannot be deleted.")
                elif protected_count > 0:
                    self.mgr_delete_btn.setToolTip(f"Delete {len(deletable)} custom theme(s) ({protected_count} built-in theme(s) will be kept).")
                else:
                    self.mgr_delete_btn.setToolTip(f"Permanently delete {len(deletable)} custom themes.")
                summary = f"<b>{count} themes selected</b> — {len(deletable)} custom"
                if protected_count:
                    summary += f", {protected_count} built-in (protected)"
                self.manage_detail_lbl.setText(summary)

        def _on_manage_edit(self):
            entries = self._selected_manage_entries()
            if len(entries) != 1:
                return
            name = entries[0]["name"]
            self._populate_base_combo(select_name=name)
            self._load_base_theme(name, preview=True)
            self.tabs.setCurrentIndex(0)

        def _next_unique_copy_name(self, base_name: str, existing: set) -> str:
            cand = f"{base_name} Copy"
            n = 2
            while cand in existing:
                cand = f"{base_name} Copy {n}"
                n += 1
            return cand

        def _on_manage_duplicate(self):
            entries = self._selected_manage_entries()
            if not entries:
                return
            existing = set(self._effective_theme_names())
            protected = get_protected_theme_names()
            if len(entries) == 1:
                src_name = entries[0]["name"]
                default_name = self._next_unique_copy_name(src_name, existing)
                new_name, ok = QInputDialog.getText(
                    self,
                    "Duplicate Theme",
                    f"Create an editable copy of '{src_name}' named (applied on Save && Apply):",
                    text=default_name,
                )
                if not ok or not new_name.strip():
                    return
                clean_new = new_name.strip()
                if clean_new in protected:
                    QMessageBox.warning(
                        self,
                        "Reserved Theme Name",
                        f"'{clean_new}' is a built-in theme name. Please choose a different name.",
                    )
                    return
                if clean_new in existing:
                    QMessageBox.warning(
                        self,
                        "Theme Already Exists",
                        f"A theme named '{clean_new}' already exists.",
                    )
                    return
                self._staged_manage_ops.append(("duplicate", src_name, clean_new))
                last_created = clean_new
            else:
                created: List[str] = []
                for entry in entries:
                    src_name = entry["name"]
                    target = self._next_unique_copy_name(src_name, existing)
                    self._staged_manage_ops.append(("duplicate", src_name, target))
                    existing.add(target)
                    created.append(target)
                if not created:
                    return
                last_created = created[-1]

            self._populate_base_combo(select_name=self.base_combo.currentText())
            self._refresh_manage_list(select_name=last_created)

        def _on_manage_rename(self):
            entries = self._selected_manage_entries()
            if len(entries) != 1 or entries[0].get("is_protected"):
                return
            old_name = entries[0]["name"]
            new_name, ok = QInputDialog.getText(
                self,
                "Rename Custom Theme",
                f"Enter a new name for '{old_name}' (applied on Save && Apply):",
                text=old_name,
            )
            if not ok or not new_name.strip() or new_name.strip() == old_name:
                return
            clean_new = new_name.strip()
            if clean_new in get_protected_theme_names():
                QMessageBox.warning(
                    self,
                    "Reserved Theme Name",
                    f"'{clean_new}' is a built-in theme name. Please choose a different name.",
                )
                return
            if clean_new in set(self._effective_theme_names()):
                QMessageBox.warning(
                    self,
                    "Theme Already Exists",
                    f"A theme named '{clean_new}' already exists.",
                )
                return

            self._staged_manage_ops.append(("rename", old_name, clean_new))
            if self._loaded_base_name == old_name:
                self._loaded_base_name = clean_new
                if not self._name_manually_edited:
                    self._syncing = True
                    try:
                        self.name_input.setText(clean_new)
                    finally:
                        self._syncing = False
            self._populate_base_combo(select_name=self._loaded_base_name)
            self._refresh_manage_list(select_name=clean_new)

        def _on_manage_delete(self):
            entries = self._selected_manage_entries()
            deletable = [e for e in entries if not e.get("is_protected", True)]
            if not deletable:
                return

            protected_skipped = len(entries) - len(deletable)
            if len(deletable) == 1:
                prompt = (
                    f"Mark custom theme '{deletable[0]['name']}' for deletion?\n\n"
                    "It will be permanently removed when you click Save & Apply (or kept if you Cancel)."
                )
            else:
                names_preview = ", ".join(e["name"] for e in deletable[:6])
                if len(deletable) > 6:
                    names_preview += f", and {len(deletable) - 6} more"
                prompt = (
                    f"Mark {len(deletable)} custom themes ({names_preview}) for deletion?\n\n"
                    "They will be permanently removed when you click Save & Apply (or kept if you Cancel)."
                )
            if protected_skipped > 0:
                prompt += f"\n\n({protected_skipped} selected built-in theme(s) are protected and will not be removed.)"

            reply = QMessageBox.question(
                self,
                "Delete Custom Theme" if len(deletable) == 1 else "Delete Custom Themes",
                prompt,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

            deleted_names: set = set()
            for entry in deletable:
                tname = entry["name"]
                self._staged_manage_ops.append(("delete", tname))
                deleted_names.add(tname)

            if self._loaded_base_name in deleted_names and not self._has_design_changes():
                self._load_base_theme("Dark", preview=False)
            self._populate_base_combo(select_name=self._loaded_base_name)
            self._refresh_manage_list()

        def _on_open_user_folder(self):
            user_dir = get_user_themes_dir()
            try:
                os.makedirs(user_dir, exist_ok=True)
            except OSError:
                pass
            QDesktopServices.openUrl(QUrl.fromLocalFile(user_dir))

        # --- Live Preview, Save & Cancel ---

        def _schedule_live_preview(self, background_only: bool = False, live_drag: bool = False, mark_dirty: bool = True):
            self._has_unsaved_preview = True
            if mark_dirty:
                self._design_dirty = True
            # If any queued update needs full QSS, don't downgrade it to background_only
            if not background_only:
                self._pending_bg_only = False
            self._pending_live_drag = live_drag
            # Adaptive frame-paced coalescing: pace behind actual paint cost so Qt's event queue never backs up
            if self._pending_bg_only:
                interval_ms = 16
            elif live_drag:
                interval_ms = max(85, min(220, int(self._last_preview_ms * 2.2)))
            else:
                interval_ms = 20
            if not self._preview_timer.isActive():
                self._preview_timer.start(interval_ms)

        def _flush_live_preview(self):
            bg_only = self._pending_bg_only
            live_drag = self._pending_live_drag
            self._pending_bg_only = True
            self._pending_live_drag = False

            spec = copy.deepcopy(self._working_spec)
            spec["is_builtin"] = False
            spec["qss"] = build_qss_from_tokens(spec)
            t0 = time.perf_counter()
            try:
                self._apply_live_fn(spec, background_only=bg_only, live_drag=live_drag)
            except TypeError:
                self._apply_live_fn(spec)
            if not bg_only:
                self.apply_dialog_theme(spec)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                self._last_preview_ms = (self._last_preview_ms * 0.5) + (elapsed_ms * 0.5)

        def _on_save_clicked(self):
            self._preview_timer.stop()
            has_design_changes = self._has_design_changes()
            has_manage_ops = bool(self._staged_manage_ops)

            # Validate custom theme name BEFORE committing staged ops if we will save a design
            save_name = self.name_input.text().strip()
            if has_design_changes:
                if not save_name:
                    QMessageBox.warning(self, "Theme Name Required", "Please enter a name for your theme.")
                    return
                if save_name in get_protected_theme_names():
                    QMessageBox.warning(
                        self,
                        "Reserved Theme Name",
                        f"'{save_name}' is a built-in theme. Please choose a different name "
                        "so built-in themes stay intact.",
                    )
                    return

            # 1. Commit any staged Manage Themes operations (duplicate / rename / delete)
            active_override = None
            if has_manage_ops:
                active_override, errors = commit_staged_manage_ops(
                    self._staged_manage_ops,
                    active_theme_name=self._orig_theme_name,
                )
                self._staged_manage_ops.clear()
                if errors:
                    QMessageBox.warning(
                        self,
                        "Some Theme Changes Could Not Be Applied",
                        "\n".join(errors),
                    )
                if active_override:
                    self._orig_theme_name = active_override
                if self._on_themes_changed_fn:
                    self._on_themes_changed_fn(active_override)

            # 2. Save custom theme ONLY when the user actually edited the design (or typed a new name)
            if has_design_changes:
                try:
                    save_custom_theme_spec(save_name, self._working_spec)
                except Exception as exc:
                    QMessageBox.warning(self, "Could Not Save Theme", str(exc))
                    return
                self._saved_theme_name = save_name
                self._on_saved_fn(save_name)
                self.accept()
                return

            # 3. No design changes: apply the selected/updated theme without creating a duplicate copy
            available = set(list_theme_names())
            target_theme = self._loaded_base_name or self._orig_theme_name
            if target_theme not in available:
                target_theme = active_override if (active_override in available) else "Dark"
            self._saved_theme_name = target_theme
            if target_theme != self._orig_theme_name or self._has_unsaved_preview or active_override:
                self._on_saved_fn(target_theme)
            self.accept()

        def reject(self):
            self._preview_timer.stop()
            self._staged_manage_ops.clear()
            if self._saved_theme_name is None and self._has_unsaved_preview and self.main_window is not None:
                self.main_window.switch_theme(self._orig_theme_name, force=True)
            super().reject()


    class ThemeStudioIntroDialog(ThemedModalDialog):
        """One-time introduction modal shown on first boot of this version to introduce
        Theme Studio with a direct button to launch it."""

        def __init__(self, main_window, on_open_studio_fn: Callable[[], Any], parent=None):
            base_dir = getattr(main_window, "base_dir", "") if main_window is not None else ""
            icon_path = os.path.join(base_dir, "BrassFork.png") if base_dir else ""
            if icon_path and not os.path.exists(icon_path):
                icon_path = os.path.join(base_dir, "BrassFork.ico")
            super().__init__(
                title="Introducing Theme Studio",
                theme_spec=get_active_theme(),
                icon_path=icon_path,
                parent=parent or main_window,
            )
            self._on_open_studio_fn = on_open_studio_fn
            self.open_requested = False
            self.setMinimumWidth(480)
            self.resize(520, 340)

            layout = self.body_layout

            heading = QLabel("<b>Meet BrassFork Theme Studio</b>")
            heading.setStyleSheet("font-size: 16px; background: transparent;")
            layout.addWidget(heading)

            body = QLabel(
                "Create or remix themes on the fly with real-time live preview — no manual JSON editing required:<br><br>"
                "• <b>Basic Mode:</b> Pick a Dark or Light tone and a single Primary Accent to auto-build a cohesive palette, "
                "switch button styles (Flat, Soft Gradient, Jewel Gradient, Glass Outline), or apply adaptive Quick Moods.<br>"
                "• <b>Backdrops &amp; Tints:</b> Tint any theme's background live and browse 3 new neutral wallpapers ready for any mood.<br>"
                "• <b>Advanced &amp; Manage Themes:</b> Fine-tune individual borders, surfaces, and text colors, or duplicate, rename, and delete custom themes.<br><br>"
                "<span style='font-size: 11px;'>You can open Theme Studio anytime from <b>View → Theme → Theme Studio...</b></span>"
            )
            body.setWordWrap(True)
            body.setStyleSheet("background: transparent; line-height: 1.4;")
            layout.addWidget(body)
            layout.addStretch()

            footer = QHBoxLayout()
            footer.addStretch()
            later_btn = QPushButton("Maybe Later")
            later_btn.setToolTip("Close this intro without opening Theme Studio.")
            later_btn.clicked.connect(self.reject)
            footer.addWidget(later_btn)

            open_btn = QPushButton("Open Theme Studio")
            open_btn.setToolTip("Open Theme Studio to customize colors, button styles, and wallpapers.")
            open_btn.setObjectName("primaryBtn")
            open_btn.clicked.connect(self._on_open_clicked)
            footer.addWidget(open_btn)
            layout.addLayout(footer)

        def _on_open_clicked(self):
            self.open_requested = True
            self.accept()
