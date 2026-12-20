import unittest
import update_logic


class TestUpdateLogic(unittest.TestCase):
    def test_four_part_version_comparisons(self):
        self.assertTrue(update_logic.is_newer_version("v1.0.2.1", "v1.0.2"))
        self.assertTrue(update_logic.is_newer_version("v1.0.2.2", "v1.0.2.1"))
        self.assertTrue(update_logic.is_newer_version("v1.0.2.2_01", "v1.0.2.2"))
        self.assertTrue(update_logic.is_newer_version("1.0.2.2_01", "v1.0.2.2"))
        self.assertTrue(update_logic.is_newer_version("v1.0.2.2_02", "v1.0.2.2_01"))
        self.assertTrue(update_logic.is_newer_version("v1.0.2.3", "v1.0.2.2_01"))
        self.assertFalse(update_logic.is_newer_version("v1.0.2.2_01", "v1.0.2.2_01"))
        self.assertTrue(update_logic.is_newer_version("v1.0.2.10", "v1.0.2.2"))
        self.assertTrue(update_logic.is_newer_version("v1.0.3", "v1.0.2.1"))
        self.assertTrue(update_logic.is_newer_version("v1.1.0", "v1.0.9.9"))
        self.assertFalse(update_logic.is_newer_version("v1.0.2.1", "v1.0.2.1"))
        self.assertFalse(update_logic.is_newer_version("v1.0.2", "v1.0.2.1"))
        self.assertFalse(update_logic.is_newer_version("1.0.2.3_01", "v1.0.2.3_01"))
        self.assertFalse(update_logic.is_newer_version("v1.0.2.3_01", "v1.0.2.3_01"))
        self.assertTrue(update_logic.is_newer_version("1.0.2.3_02", "v1.0.2.3_01"))
        self.assertTrue(update_logic.is_newer_version("v1.0.2.4", "v1.0.2.3_01"))

    def test_select_release_asset_prefers_setup_exe(self):
        assets = [
            {"name": "BrassFork-1.0.3-source.zip", "browser_download_url": "https://example.com/src.zip"},
            {"name": "BrassFork-1.0.3-Setup.exe", "browser_download_url": "https://example.com/setup.exe"},
        ]
        name, url = update_logic.select_release_asset(assets)
        self.assertEqual(name, "BrassFork-1.0.3-Setup.exe")
        self.assertEqual(url, "https://example.com/setup.exe")

    def test_select_release_asset_falls_back_to_zip(self):
        assets = [
            {"name": "BrassFork-1.0.3.zip", "browser_download_url": "https://example.com/bf.zip"},
        ]
        name, url = update_logic.select_release_asset(assets)
        self.assertEqual(name, "BrassFork-1.0.3.zip")
        self.assertEqual(url, "https://example.com/bf.zip")


if __name__ == "__main__":
    unittest.main()
