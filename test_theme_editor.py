import json
import os
import tempfile
import unittest

from theme_editor import (
    DARK_MOOD_SEEDS,
    LIGHT_MOOD_SEEDS,
    BUTTON_STYLE_OPTIONS,
    derive_seeds_from_accent,
    detect_button_style,
    get_wallpapers_dir,
    delete_custom_theme,
    derive_palette_from_seeds,
    duplicate_theme,
    apply_staged_manage_ops_to_catalog,
    commit_staged_manage_ops,
    rename_custom_theme,
    resolve_source_theme_on_disk,
    resolve_staged_theme_name,
    save_custom_theme_spec,
    theme_spec_fingerprint,
)
from theme_manager import (
    build_qss_from_tokens,
    get_protected_theme_names,
    get_theme_catalog,
    has_custom_background_paint,
    invalidate_theme_cache,
    parse_color_rgba,
    resolve_theme,
)


class TestThemeEditor(unittest.TestCase):
    def test_derive_palette_from_seeds_dark_and_light_contrast(self):
        dark = derive_palette_from_seeds("#0b1018", "#e0b354", "#151f2d", card_opacity=0.84)
        self.assertEqual(dark["window_bg"], "#0b1018")
        self.assertEqual(dark["accent"], "#e0b354")
        # Dark background must produce light readable text
        r, g, b, _ = parse_color_rgba(dark["text"])
        self.assertGreater((r + g + b) / 3, 200)
        # Card surface should carry alpha channel
        self.assertTrue(dark["surface"].startswith("rgba("))

        light = derive_palette_from_seeds("#f5f1e8", "#b45309", "#ffffff", card_opacity=0.92)
        lr, lg, lb, _ = parse_color_rgba(light["text"])
        self.assertLess((lr + lg + lb) / 3, 60)

    def test_scrim_tint_enables_custom_paint_without_wallpaper(self):
        spec = resolve_theme("Dark")
        # Default Dark has no wallpaper and scrim matches/is not painted as custom tint
        import copy
        tinted = copy.deepcopy(spec)
        tinted["background"]["resolved_image"] = ""
        tinted["background"]["scrim_color"] = "#1a3048"
        tinted["background"]["scrim_opacity"] = 0.40
        self.assertTrue(has_custom_background_paint(tinted))
        qss = build_qss_from_tokens(tinted)
        self.assertIn("QWidget#centralCanvas {\n    background-color: transparent;\n}", qss)

    def test_save_custom_theme_spec_copies_wallpaper_and_protects_builtins(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_wp = os.path.join(tmp, "meadow.jpg")
            with open(fake_wp, "wb") as fh:
                fh.write(b"\xff\xd8\xff\xe0FAKEJPEG")

            user_dir = os.path.join(tmp, "user_themes")
            spec = resolve_theme("Dark")
            import copy
            working = copy.deepcopy(spec)
            working["colors"] = derive_palette_from_seeds("#0c1017", "#34d399", "#142026")
            working["background"]["resolved_image"] = fake_wp
            working["background"]["opacity"] = 0.72
            working["background"]["scrim_color"] = "#051916"
            working["background"]["scrim_opacity"] = 0.35
            working["qss_extra"] = "/* should not persist */"

            # Built-in and bundled names must be rejected
            for reserved in ("Dark", "Light", "Sanctuary Nocturne", "Vespers Twilight"):
                if reserved in get_protected_theme_names():
                    with self.assertRaises(ValueError):
                        save_custom_theme_spec(reserved, working, user_dir=user_dir)

            json_path = save_custom_theme_spec("Midnight Mint", working, user_dir=user_dir)
            self.assertTrue(os.path.isfile(json_path))
            with open(json_path, "r", encoding="utf-8") as fh:
                saved = json.load(fh)
            self.assertNotIn("qss_file", saved)
            self.assertNotIn("qss_extra", saved)

            copied_wp = os.path.join(os.path.dirname(json_path), "meadow.jpg")
            self.assertTrue(os.path.isfile(copied_wp))

            invalidate_theme_cache()
            resolved = resolve_theme("Midnight Mint", extra_dirs=[user_dir])
            self.assertEqual(resolved["name"], "Midnight Mint")
            self.assertEqual(resolved["colors"]["accent"], "#34d399")
            self.assertEqual(os.path.abspath(resolved["background"]["resolved_image"]), os.path.abspath(copied_wp))

    def test_duplicate_rename_and_delete_lifecycle_with_protection(self):
        with tempfile.TemporaryDirectory() as tmp:
            user_dir = os.path.join(tmp, "user_themes")

            # Duplicate bundled Sanctuary Nocturne into user dir (keeps wallpaper, drops qss_file)
            dup_json = duplicate_theme("Sanctuary Nocturne", "Sanctuary Remix", user_dir=user_dir)
            self.assertTrue(os.path.isfile(dup_json))
            with open(dup_json, "r", encoding="utf-8") as fh:
                dup_data = json.load(fh)
            self.assertEqual(dup_data["name"], "Sanctuary Remix")
            self.assertNotIn("qss_file", dup_data)
            self.assertTrue(bool(dup_data["background"]["image"]))

            # Rename custom theme
            renamed_json = rename_custom_theme("Sanctuary Remix", "Golden Meadow", user_dir=user_dir)
            self.assertTrue(os.path.isfile(renamed_json))
            with open(renamed_json, "r", encoding="utf-8") as fh:
                renamed_data = json.load(fh)
            self.assertEqual(renamed_data["name"], "Golden Meadow")

            # Built-in and bundled themes CANNOT be renamed or deleted
            for protected in ("Dark", "Light", "Sanctuary Nocturne", "Vespers Twilight"):
                with self.assertRaises(PermissionError):
                    rename_custom_theme(protected, "Hacked Name", user_dir=user_dir)
                with self.assertRaises(PermissionError):
                    delete_custom_theme(protected, user_dir=user_dir)

            # Delete custom theme succeeds
            deleted = delete_custom_theme("Golden Meadow", user_dir=user_dir)
            self.assertTrue(deleted)
            self.assertFalse(os.path.exists(os.path.dirname(renamed_json)))

    def test_theme_catalog_marks_protected_themes(self):
        catalog = get_theme_catalog()
        by_name = {entry["name"]: entry for entry in catalog}
        self.assertTrue(by_name["Dark"]["is_protected"])
        self.assertEqual(by_name["Dark"]["kind"], "builtin")
        self.assertTrue(by_name["Light"]["is_protected"])
        if "Sanctuary Nocturne" in by_name:
            self.assertTrue(by_name["Sanctuary Nocturne"]["is_protected"])
            self.assertEqual(by_name["Sanctuary Nocturne"]["kind"], "bundled")



    def test_smart_accent_and_light_moods_and_wallpapers(self):
        # Dark smart harmony produces dark base/surface
        db, da, ds, dsc = derive_seeds_from_accent("#34d399", is_light=False)
        dr, dg, dbb, _ = parse_color_rgba(db)
        self.assertLess((dr + dg + dbb) / 3, 60)

        # Light smart harmony produces light base/surface
        lb, la, ls, lsc = derive_seeds_from_accent("#34d399", is_light=True)
        lr, lg, lbb, _ = parse_color_rgba(lb)
        self.assertGreater((lr + lg + lbb) / 3, 210)

        # Light moods all have light backgrounds and high-contrast dark text when derived
        self.assertEqual(len(DARK_MOOD_SEEDS), 6)
        self.assertEqual(len(LIGHT_MOOD_SEEDS), 6)
        for name, b_hex, a_hex, s_hex, sc_hex in LIGHT_MOOD_SEEDS:
            r, g, b, _ = parse_color_rgba(b_hex)
            self.assertGreater((r + g + b) / 3, 220, f"Light mood {name} base too dark")
            pal = derive_palette_from_seeds(b_hex, a_hex, s_hex)
            tr, tg, tb, _ = parse_color_rgba(pal["text"])
            self.assertLess((tr + tg + tb) / 3, 60, f"Light mood {name} text contrast too low")

        # Bundled neutral wallpapers folder exists with at least 3 wallpapers
        wp_dir = get_wallpapers_dir()
        self.assertTrue(os.path.isdir(wp_dir))
        imgs = [f for f in os.listdir(wp_dir) if f.lower().endswith((".jpg", ".png", ".jpeg", ".webp"))]
        self.assertGreaterEqual(len(imgs), 3)



    def test_button_style_smart_detection_and_qss_generation(self):
        # Sanctuary Nocturne has gradient buttons in overrides.qss -> smart-populates jewel_gradient
        sn = resolve_theme("Sanctuary Nocturne")
        self.assertEqual(detect_button_style(sn), "jewel_gradient")
        # Built-in Dark/Light default to flat
        self.assertEqual(detect_button_style(resolve_theme("Dark")), "flat")
        self.assertEqual(detect_button_style(resolve_theme("Light")), "flat")

        # All 4 button styles compile valid QSS
        import copy
        for key, _label in BUTTON_STYLE_OPTIONS:
            spec = copy.deepcopy(resolve_theme("Dark"))
            spec["button_style"] = key
            spec["qss_extra"] = ""
            qss = build_qss_from_tokens(spec)
            if key in ("soft_gradient", "jewel_gradient"):
                self.assertIn("qlineargradient(", qss)
            elif key == "glass_outline":
                self.assertIn("Button Style: Glass Outline", qss)

        # Duplicating Sanctuary Nocturne preserves jewel_gradient in saved theme.json
        with tempfile.TemporaryDirectory() as tmp:
            user_dir = os.path.join(tmp, "user_themes")
            dup_json = duplicate_theme("Sanctuary Nocturne", "Nocturne Gradient Copy", user_dir=user_dir)
            with open(dup_json, "r", encoding="utf-8") as fh:
                saved = json.load(fh)
            self.assertEqual(saved.get("button_style"), "jewel_gradient")
            invalidate_theme_cache()
            loaded = resolve_theme("Nocturne Gradient Copy", extra_dirs=[user_dir])
            self.assertEqual(loaded.get("button_style"), "jewel_gradient")
            self.assertIn("qlineargradient(", loaded["qss"])



    def test_catalog_pins_builtin_themes_at_top(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Custom theme named "AAA First" must still appear AFTER all built-in/bundled themes
            save_custom_theme_spec("AAA First", resolve_theme("Dark"), user_dir=tmp)
            catalog = get_theme_catalog(extra_dirs=[tmp])
            protected_indices = [i for i, e in enumerate(catalog) if e["is_protected"]]
            custom_indices = [i for i, e in enumerate(catalog) if not e["is_protected"]]
            self.assertTrue(protected_indices and custom_indices)
            self.assertLess(max(protected_indices), min(custom_indices))

    def test_theme_spec_fingerprint_detects_design_edits_only(self):
        import copy
        base = resolve_theme("Dark")
        fp1 = theme_spec_fingerprint(base)
        same_copy = copy.deepcopy(base)
        same_copy["name"] = "Dark Remix"
        same_copy["description"] = "Different description"
        # Renaming metadata alone must not alter the design fingerprint
        self.assertEqual(fp1, theme_spec_fingerprint(same_copy))

        edited = copy.deepcopy(base)
        edited["colors"]["accent"] = "#34d399"
        self.assertNotEqual(fp1, theme_spec_fingerprint(edited))

    def test_staged_manage_ops_do_not_mutate_disk_until_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            user_dir = os.path.join(tmp, "user_themes")
            save_custom_theme_spec("Alpha Theme", resolve_theme("Dark"), user_dir=user_dir)
            save_custom_theme_spec("Beta Theme", resolve_theme("Dark"), user_dir=user_dir)
            invalidate_theme_cache()

            base_catalog = get_theme_catalog(extra_dirs=[user_dir])
            ops = [
                ("duplicate", "Dark", "Dark Copy"),
                ("rename", "Alpha Theme", "Alpha Renamed"),
                ("delete", "Beta Theme"),
            ]

            # Staged preview reflects all 3 changes in-memory
            preview = apply_staged_manage_ops_to_catalog(base_catalog, ops)
            preview_names = [e["name"] for e in preview]
            self.assertIn("Dark Copy", preview_names)
            self.assertIn("Alpha Renamed", preview_names)
            self.assertNotIn("Alpha Theme", preview_names)
            self.assertNotIn("Beta Theme", preview_names)

            # Name resolution helpers track renames, deletes, and backing disk source
            self.assertEqual(resolve_staged_theme_name("Alpha Theme", ops), "Alpha Renamed")
            self.assertIsNone(resolve_staged_theme_name("Beta Theme", ops))
            self.assertEqual(resolve_source_theme_on_disk("Alpha Renamed", ops), "Alpha Theme")
            self.assertEqual(resolve_source_theme_on_disk("Dark Copy", ops), "Dark")

            # Disk MUST still be untouched (simulating user clicking Cancel)
            disk_before = [e["name"] for e in get_theme_catalog(extra_dirs=[user_dir])]
            self.assertIn("Alpha Theme", disk_before)
            self.assertIn("Beta Theme", disk_before)
            self.assertNotIn("Dark Copy", disk_before)
            self.assertNotIn("Alpha Renamed", disk_before)

            # Commit applies all staged ops and updates active theme if renamed
            active_override, errors = commit_staged_manage_ops(
                ops, active_theme_name="Alpha Theme", user_dir=user_dir
            )
            self.assertEqual(errors, [])
            self.assertEqual(active_override, "Alpha Renamed")

            invalidate_theme_cache()
            disk_after = [e["name"] for e in get_theme_catalog(extra_dirs=[user_dir])]
            self.assertIn("Dark Copy", disk_after)
            self.assertIn("Alpha Renamed", disk_after)
            self.assertNotIn("Alpha Theme", disk_after)
            self.assertNotIn("Beta Theme", disk_after)

            # Deleting the active theme falls back to Dark on commit
            active_override2, errors2 = commit_staged_manage_ops(
                [("delete", "Alpha Renamed")], active_theme_name="Alpha Renamed", user_dir=user_dir
            )
            self.assertEqual(errors2, [])
            self.assertEqual(active_override2, "Dark")


if __name__ == "__main__":
    unittest.main()
