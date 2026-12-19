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

if __name__ == "__main__":
    unittest.main(verbosity=2)
