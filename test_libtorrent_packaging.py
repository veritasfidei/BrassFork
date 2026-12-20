"""Unit tests for Task 1/2: slim installer packaging contract and smoke-test helpers."""

from pathlib import Path
import unittest

import verify_libtorrent_packaging as vlp


REPO_DIR = Path(__file__).resolve().parent


class TestLibtorrentPackaging(unittest.TestCase):
    def test_build_bat_excludes_libtorrent_and_skips_playwright_copy(self):
        bat_text = (REPO_DIR / "build_exe.bat").read_text(encoding="utf-8")
        self.assertIn('--exclude-module "libtorrent"', bat_text)
        self.assertNotIn('--collect-binaries "libtorrent"', bat_text)
        self.assertNotIn("ms-playwright", bat_text)

    def test_version_parser_handles_standard_and_suffix_strings(self):
        self.assertEqual(vlp._parse_version_tuple("2.1.3"), (2, 1, 3))
        self.assertEqual(vlp._parse_version_tuple("2.1.3.0"), (2, 1, 3, 0))
        self.assertGreaterEqual(vlp._parse_version_tuple("2.1.3"), (2, 1, 3))
        self.assertLess(vlp._parse_version_tuple("2.0.13"), (2, 1, 3))


if __name__ == "__main__":
    unittest.main()
