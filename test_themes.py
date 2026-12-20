"""Headless unit tests for custom theme discovery, QSS compilation, and readability."""

import json
import os
import tempfile
import unittest

import theme_manager as tm


def _relative_luminance(rgb):
    def _channel(v):
        s = v / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def _contrast_ratio(rgb1, rgb2):
    l1, l2 = _relative_luminance(rgb1), _relative_luminance(rgb2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


class TestThemeManager(unittest.TestCase):
    def test_builtin_themes_preserve_upstream_qss(self):
        dark = tm.resolve_theme("Dark")
        light = tm.resolve_theme("Light")
        self.assertEqual(dark["name"], "Dark")
        self.assertTrue(dark["is_builtin"])
        self.assertIn("QMainWindow", dark["qss"])
        self.assertNotIn("__CHECK_WHITE__", dark["qss"])
        self.assertEqual(light["name"], "Light")
        self.assertTrue(light["is_builtin"])
        self.assertIn("QMainWindow", light["qss"])
        self.assertNotIn("__CHECK_WHITE__", light["qss"])

    def test_vespers_twilight_discovered_and_complete(self):
        names = tm.list_theme_names()
        self.assertIn("Vespers Twilight", names)
        spec = tm.resolve_theme("Vespers Twilight")
        self.assertEqual(spec["name"], "Vespers Twilight")
        self.assertFalse(spec["is_builtin"])
        bg_path = spec["background"]["resolved_image"]
        self.assertTrue(bg_path and os.path.isfile(bg_path), f"Missing background image: {bg_path}")
        self.assertIn("QWidget#centralCanvas", spec["qss"])
        self.assertIn("background-color: transparent;", spec["qss"])
        self.assertNotIn("__CHECK_WHITE__", spec["qss"])

    def test_vespers_twilight_text_readability_contrast(self):
        spec = tm.resolve_theme("Vespers Twilight")
        text_rgb = tm.parse_color_rgba(spec["colors"]["text"])[:3]
        secondary_rgb = tm.parse_color_rgba(spec["colors"]["text_secondary"])[:3]
        surf_r, surf_g, surf_b, surf_a = tm.parse_color_rgba(spec["colors"]["surface"])
        alpha = surf_a / 255.0
        # Worst-case bright patch behind the frosted panel after scrim (mid-bright #808080)
        scrim_r, scrim_g, scrim_b, _ = tm.parse_color_rgba(spec["background"]["scrim_color"])
        scrim_a = spec["background"]["scrim_opacity"]
        # Composite worst-case wallpaper pixel (#a0a0a0) -> scrim -> frosted surface
        under = [
            int(round(160 * (1 - scrim_a) + c * scrim_a))
            for c in (scrim_r, scrim_g, scrim_b)
        ]
        effective_surface = tuple(
            int(round(u * (1 - alpha) + s * alpha))
            for u, s in zip(under, (surf_r, surf_g, surf_b))
        )
        primary_contrast = _contrast_ratio(text_rgb, effective_surface)
        secondary_contrast = _contrast_ratio(secondary_rgb, effective_surface)
        self.assertGreaterEqual(primary_contrast, 7.0, f"Primary contrast too low: {primary_contrast:.2f}")
        self.assertGreaterEqual(secondary_contrast, 5.5, f"Secondary contrast too low: {secondary_contrast:.2f}")

    def test_custom_theme_from_extra_dir_and_qss_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = os.path.join(tmp, "amber_crt")
            os.makedirs(tdir)
            with open(os.path.join(tdir, "extra.qss"), "w", encoding="utf-8") as fh:
                fh.write("QLabel#speedDisplay { font-style: italic; }\n")
            with open(os.path.join(tdir, "theme.json"), "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "name": "Amber CRT",
                        "base": "Dark",
                        "colors": {"accent": "#ffb000"},
                        "qss_file": "extra.qss",
                    },
                    fh,
                )
            names = tm.list_theme_names(extra_dirs=[tmp])
            self.assertIn("Amber CRT", names)
            spec = tm.resolve_theme("Amber CRT", extra_dirs=[tmp])
            self.assertEqual(spec["colors"]["accent"], "#ffb000")
            self.assertIn("font-style: italic;", spec["qss"])

    def test_unknown_theme_falls_back_to_dark(self):
        spec = tm.resolve_theme("Nonexistent Theme 123")
        self.assertEqual(spec["name"], "Dark")
        self.assertTrue(spec["is_builtin"])

    def test_parse_color_rgba_variants(self):
        self.assertEqual(tm.parse_color_rgba("#fff"), (255, 255, 255, 255))
        self.assertEqual(tm.parse_color_rgba("#101421"), (16, 20, 33, 255))
        self.assertEqual(tm.parse_color_rgba("rgba(18, 23, 38, 0.80)"), (18, 23, 38, 204))
        self.assertEqual(tm.parse_color_rgba("rgb(10, 20, 30)"), (10, 20, 30, 255))



    def test_resolve_theme_caches_and_invalidates_cleanly(self):
        import theme_manager
        theme_manager.invalidate_theme_cache()
        first = theme_manager.resolve_theme("Sanctuary Nocturne")
        second = theme_manager.resolve_theme("Sanctuary Nocturne")
        self.assertIs(first, second)
        theme_manager.invalidate_theme_cache()
        third = theme_manager.resolve_theme("Sanctuary Nocturne")
        self.assertIsNot(first, third)
        self.assertEqual(first["name"], third["name"])

if __name__ == "__main__":
    unittest.main(verbosity=2)
