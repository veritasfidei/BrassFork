# BrassFork Custom Themes

BrassFork automatically loads themes from two locations:

1. Built-in themes shipped with BrassFork (`Dark`, `Light`, `Sanctuary Nocturne`, `Vespers Twilight`)
2. `~/.silverspoon_themes/` in your home directory (your personal custom themes — open directly via **View → Theme → Open Themes Folder...**)

You can switch themes from **View → Theme**, build or edit themes live in **View → Theme → Theme Studio...** (Basic 3-color generator, Quick Moods, Advanced per-token swatches, and Manage Themes), or use **View → Theme → Reload Themes** to pick up manual file edits without restarting.

## Creating a Theme Manually

Create either a JSON file (`~/.silverspoon_themes/my_theme.json`) or a folder (`~/.silverspoon_themes/my_theme/theme.json`, recommended if you include a background image). Every field is optional and inherits from `"base"` (`"Dark"` or `"Light"`):

```json
{
  "name": "My Theme",
  "base": "Dark",
  "background": {
    "image": "wallpaper.jpg",
    "opacity": 0.55,
    "scrim_color": "#0d111e",
    "scrim_opacity": 0.50,
    "fit": "cover"
  },
  "colors": {
    "window_bg": "#101421",
    "surface": "rgba(18, 23, 38, 0.80)",
    "text": "#eef1f8",
    "accent": "#859df0",
    "accent_bg": "#4d64b8"
  },
  "widgets": {
    "speed_graph_line": "#68d391",
    "progress_download_start": "#859df0",
    "progress_download_end": "#4d64b8"
  },
  "qss_file": "overrides.qss",
  "qss_extra": ""
}
```

### Keeping Background Images Readable

- Keep `surface`, `input_bg`, and `tree_bg` around `0.78`–`0.88` alpha so the frosted panels let the wallpaper show through while keeping text contrast high.
- Adjust `background.opacity` and `background.scrim_opacity` to tune how vivid or subtle the backdrop appears. `scrim_color` and `scrim_opacity` also blend over solid-color backgrounds when no wallpaper image is set.
- `background.fit` supports `"cover"` (default, center-cropped with no stretching), `"contain"`, or `"stretch"`.
