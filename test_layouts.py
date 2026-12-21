import layout_manager
"""Headless unit tests for modular layout presets, queue filtering, and theme-layout QSS."""

import unittest

import layout_manager as lm
import theme_manager as tm


class TestLayoutManager(unittest.TestCase):
    def test_all_presets_define_every_panel(self):
        presets = lm.list_preset_names()
        self.assertIn("Modern Sidebar", presets)
        self.assertIn("Classic Bento", presets)
        self.assertIn("Command Center", presets)
        self.assertIn("Compact Focus", presets)
        valid_areas = {"left", "right", "top", "bottom"}
        for name in presets:
            resolved_name, spec = lm.resolve_preset(name)
            self.assertEqual(resolved_name, name)
            for pid in lm.PANEL_IDS:
                self.assertIn(pid, spec["areas"])
                self.assertIn(spec["areas"][pid], valid_areas)
                self.assertIn(pid, spec["visible"])

    def test_unknown_preset_falls_back_to_default(self):
        name, spec = lm.resolve_preset("Nonexistent Layout")
        self.assertEqual(name, lm.DEFAULT_PRESET)
        self.assertIn("areas", spec)

    def test_queue_filter_predicate(self):
        self.assertTrue(lm.matches_queue_filter("game.part01.rar", "Downloading", "", "All"))
        self.assertTrue(lm.matches_queue_filter("game.part01.rar", "Downloading", "part01", "Active"))
        self.assertFalse(lm.matches_queue_filter("game.part01.rar", "Completed", "", "Active"))
        self.assertTrue(lm.matches_queue_filter("game.part01.rar", "Completed", "", "Done"))
        self.assertTrue(lm.matches_queue_filter("game.part01.rar", "Error: timeout", "", "Errors"))
        self.assertFalse(lm.matches_queue_filter("game.part01.rar", "Completed", "", "Errors"))
        self.assertFalse(lm.matches_queue_filter("game.part01.rar", "Downloading", "part99", "All"))

    def test_all_themes_include_dock_and_toolbar_styles(self):
        for theme_name in tm.list_theme_names():
            spec = tm.resolve_theme(theme_name)
            qss = spec["qss"]
            self.assertIn("QDockWidget", qss, f"{theme_name} missing QDockWidget style")
            self.assertIn("QFrame#dockDragHandle", qss, f"{theme_name} missing dockDragHandle style")
            self.assertIn("QFrame#customizeBanner", qss, f"{theme_name} missing customizeBanner style")
            self.assertIn("QPushButton#filterPill", qss, f"{theme_name} missing filterPill style")
            self.assertIn("QMainWindow::separator", qss, f"{theme_name} missing separator style")


    def test_boot_autostart_orders_smallest_folder_to_largest(self):
        class FakeTask:
            def __init__(self, folder, filename, total_bytes, status="Queued", auto_start=False):
                self.folder_name = folder
                self.filename = filename
                self.total_bytes = total_bytes
                self.status = status
                self.auto_start = auto_start

        tasks = [
            # Big folder: 2 parts x 5 GB = 10 GB
            FakeTask("BigGame", "big.part1.rar", 5_000_000_000),
            FakeTask("BigGame", "big.part2.rar", 5_000_000_000),
            # Small folder: 2 parts x 500 MB = 1 GB (even though individual part > TinyFile? No, smaller folder)
            FakeTask("SmallGame", "small.part1.rar", 500_000_000),
            FakeTask("SmallGame", "small.part2.rar", 500_000_000),
            # Medium folder: 1 part x 2 GB = 2 GB
            FakeTask("MedGame", "med.rar", 2_000_000_000),
            # Already completed folder (must be skipped)
            FakeTask("DoneGame", "done.rar", 100, status="Completed"),
        ]

        # Global ON: SmallGame (1GB) -> MedGame (2GB) -> BigGame (10GB), preserving part order inside each folder
        ordered = layout_manager.select_boot_autostart_tasks(tasks, global_autostart=True)
        self.assertEqual(
            [t.filename for t in ordered],
            ["small.part1.rar", "small.part2.rar", "med.rar", "big.part1.rar", "big.part2.rar"],
        )

        # Global OFF, explicit right-click auto_start on BigGame only
        tasks[0].auto_start = True
        tasks[1].auto_start = True
        ordered_exp = layout_manager.select_boot_autostart_tasks(tasks, global_autostart=False)
        self.assertEqual([t.filename for t in ordered_exp], ["big.part1.rar", "big.part2.rar"])


    def test_popout_geometry_preserves_size_and_clamps_to_screen(self):
        # Preserves docked size when larger than panel minimum
        x, y, w, h = lm.compute_popout_geometry(
            "ingest", (100, 120, 420, 560), saved_geom=None, screen_rect=(0, 0, 1920, 1080)
        )
        self.assertEqual((w, h), (420, 560))
        self.assertEqual((x, y), (124, 144))

        # Clamps tiny docked size up to sensible per-panel minimum
        _, _, w2, h2 = lm.compute_popout_geometry(
            "telemetry", (50, 50, 100, 80), saved_geom=None, screen_rect=(0, 0, 1920, 1080)
        )
        self.assertGreaterEqual(w2, lm.PANEL_MIN_SIZES["telemetry"][0])
        self.assertGreaterEqual(h2, lm.PANEL_MIN_SIZES["telemetry"][1])

        # Reuses user's saved resized floating geometry
        x3, y3, w3, h3 = lm.compute_popout_geometry(
            "telemetry",
            (50, 50, 300, 200),
            saved_geom={"x": 400, "y": 250, "w": 640, "h": 420},
            screen_rect=(0, 0, 1920, 1080),
        )
        self.assertEqual((x3, y3, w3, h3), (400, 250, 640, 420))

        # Keeps popped-out window on screen even if saved coordinates are off-screen
        x4, y4, w4, h4 = lm.compute_popout_geometry(
            "ingest",
            (1800, 900, 400, 400),
            saved_geom={"x": 3000, "y": 2000, "w": 450, "h": 450},
            screen_rect=(0, 0, 1920, 1080),
        )
        self.assertLessEqual(x4 + w4, 1920)
        self.assertLessEqual(y4 + h4, 1080)

    def test_first_boot_dialog_sequence_order(self):
        # Fresh boot: Welcome FIRST, then Appearance & Layout Setup
        self.assertEqual(
            lm.get_first_boot_dialog_sequence({"show_warning_dialog": True, "first_launch_setup_done": False}),
            ["welcome", "appearance_setup"],
        )
        # Returning user who dismissed Welcome but hasn't done Appearance Setup
        self.assertEqual(
            lm.get_first_boot_dialog_sequence({"show_warning_dialog": False, "first_launch_setup_done": False}),
            ["appearance_setup"],
        )
        # Returning user with Welcome still enabled after setup is done
        self.assertEqual(
            lm.get_first_boot_dialog_sequence({"show_warning_dialog": True, "first_launch_setup_done": True}),
            ["welcome"],
        )
        # Both completed/dismissed
        self.assertEqual(
            lm.get_first_boot_dialog_sequence({"show_warning_dialog": False, "first_launch_setup_done": True}),
            [],
        )

    def test_all_themes_include_dock_popout_btn(self):
        for theme_name in tm.list_theme_names():
            spec = tm.resolve_theme(theme_name)
            self.assertIn("QPushButton#dockPopoutBtn", spec["qss"], f"{theme_name} missing dockPopoutBtn")

    def test_preset_descriptions_respect_torrent_details_flag(self):
        for name in lm.list_preset_names():
            desc_without = lm.get_preset_description(name, include_torrent_details=False)
            desc_with = lm.get_preset_description(name, include_torrent_details=True)
            self.assertTrue(desc_without, f"{name} missing base description")
            self.assertNotIn("Torrent Details", desc_without, f"{name} base description should omit Torrent Details")
            self.assertIn("Torrent Details", desc_with, f"{name} with-torrent-details description should mention Torrent Details")
            self.assertNotEqual(desc_without, desc_with)

if __name__ == "__main__":
    unittest.main(verbosity=2)
