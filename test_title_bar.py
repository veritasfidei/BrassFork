import os
import unittest

import theme_manager
import title_bar


class TestCustomTitleBarPalette(unittest.TestCase):
    def test_palette_adapts_to_builtin_and_custom_themes(self):
        dark_spec = theme_manager.resolve_theme("Dark")
        light_spec = theme_manager.resolve_theme("Light")
        nocturne_spec = theme_manager.resolve_theme("Sanctuary Nocturne")
        vespers_spec = theme_manager.resolve_theme("Vespers Twilight")

        dark_pal = title_bar.compute_titlebar_colors(dark_spec)
        light_pal = title_bar.compute_titlebar_colors(light_spec)
        nocturne_pal = title_bar.compute_titlebar_colors(nocturne_spec)
        vespers_pal = title_bar.compute_titlebar_colors(vespers_spec)

        self.assertFalse(dark_pal["is_light"])
        self.assertTrue(light_pal["is_light"])
        self.assertFalse(nocturne_pal["is_light"])
        self.assertFalse(vespers_pal["is_light"])

        # Each theme produces a genuine soft gradient (distinct start/end stops)
        self.assertNotEqual(dark_pal["grad_start_hex"], dark_pal["grad_end_hex"])
        self.assertNotEqual(light_pal["grad_start_hex"], light_pal["grad_end_hex"])
        self.assertNotEqual(nocturne_pal["grad_start_hex"], nocturne_pal["grad_end_hex"])
        self.assertNotEqual(vespers_pal["grad_start_hex"], vespers_pal["grad_end_hex"])

        # Different themes produce distinct title bar palettes
        self.assertNotEqual(dark_pal["grad_start_hex"], light_pal["grad_start_hex"])
        self.assertNotEqual(nocturne_pal["grad_start_hex"], dark_pal["grad_start_hex"])

    def test_palette_honors_custom_gradient_overrides(self):
        spec = {
            "colors": {
                "menubar_bg": "#101010",
                "titlebar_grad_start": "#221133",
                "titlebar_grad_end": "#0a0a12",
            }
        }
        pal = title_bar.compute_titlebar_colors(spec)
        self.assertEqual(pal["grad_start_hex"], "#221133")
        self.assertEqual(pal["grad_end_hex"], "#0a0a12")


    def test_compute_resized_geometry_all_edges_and_minimums(self):
        # Expand right & bottom
        self.assertEqual(
            title_bar.compute_resized_geometry((100, 100, 300, 200), 50, 40, False, True, False, True, 200, 150),
            (100, 100, 350, 240),
        )
        # Drag left & top inward, clamped at minimum size
        self.assertEqual(
            title_bar.compute_resized_geometry((100, 100, 300, 200), 250, 180, True, False, True, False, 200, 150),
            (200, 150, 200, 150),
        )
        # Modal animation timing & backdrop alpha sanity
        self.assertGreater(title_bar.MODAL_FADE_OUT_MS, title_bar.MODAL_FADE_IN_MS)
        self.assertGreaterEqual(title_bar.MODAL_FADE_OUT_MS, 350)
        self.assertTrue(80 <= title_bar.MODAL_BACKDROP_ALPHA <= 200)
        self.assertTrue(30 <= title_bar.MENU_BACKDROP_ALPHA < title_bar.MODAL_BACKDROP_ALPHA)


@unittest.skipUnless(title_bar._HAS_PYQT6, "PyQt6 not installed in this environment")
class TestCustomTitleBarWidgets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_title_bar_structure_and_controls(self):
        from PyQt6.QtWidgets import QMainWindow
        win = QMainWindow()
        win.resize(900, 600)
        bar = title_bar.CustomTitleBar(win, icon_path="BrassFork.png", parent=win)
        win.setMenuWidget(bar)
        bar.menu_bar.addMenu("&File")
        bar.menu_bar.addMenu("&View")
        bar.menu_bar.addMenu("&Help")
        bar.menu_bar.addMenu("&About")

        self.assertEqual(bar.height(), title_bar.TITLEBAR_HEIGHT)
        self.assertIs(win.menuWidget(), bar)
        self.assertEqual(len(bar.menu_bar.actions()), 4)

        bar.apply_theme_spec(theme_manager.resolve_theme("Sanctuary Nocturne"))
        bar.sync_maximized_state(True)
        self.assertTrue(bar.max_btn._is_maximized)
        self.assertEqual(bar.max_btn.toolTip(), "Restore")

        bar.sync_maximized_state(False)
        self.assertFalse(bar.max_btn._is_maximized)
        self.assertEqual(bar.max_btn.toolTip(), "Maximize")
        win.close()

    def test_resize_helper_edges_and_cursors(self):
        from PyQt6.QtCore import QPoint, Qt
        from PyQt6.QtWidgets import QMainWindow
        win = QMainWindow()
        win.resize(800, 500)
        helper = title_bar.FramelessResizeHelper(win, margin=6)

        tl = helper._edges_at(QPoint(2, 2))
        self.assertEqual(helper._cursor_for_edges(tl), Qt.CursorShape.SizeFDiagCursor)
        tr = helper._edges_at(QPoint(798, 2))
        self.assertEqual(helper._cursor_for_edges(tr), Qt.CursorShape.SizeBDiagCursor)
        right = helper._edges_at(QPoint(798, 250))
        self.assertEqual(helper._cursor_for_edges(right), Qt.CursorShape.SizeHorCursor)
        bottom = helper._edges_at(QPoint(400, 498))
        self.assertEqual(helper._cursor_for_edges(bottom), Qt.CursorShape.SizeVerCursor)
        center = helper._edges_at(QPoint(400, 250))
        self.assertIsNone(helper._cursor_for_edges(center))
        win.close()




class TestDialogDisposal(unittest.TestCase):
    def test_dispose_dialog_detaches_and_schedules_deletion(self):
        from title_bar import dispose_dialog

        calls = []

        class _FakeDialog:
            def _release_resources(self):
                calls.append("release")

            def hide(self):
                calls.append("hide")

            def setParent(self, p):
                calls.append(("setParent", p))

            def deleteLater(self):
                calls.append("deleteLater")

        dispose_dialog(_FakeDialog(), reclaim_memory=True)
        self.assertEqual(calls, ["release", "hide", ("setParent", None), "deleteLater"])
        # Safe no-op on None
        dispose_dialog(None)


if __name__ == "__main__":
    unittest.main()
