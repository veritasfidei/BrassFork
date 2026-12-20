"""Unit tests for Task 1: libtorrent packaging configuration and smoke-test contract."""

from pathlib import Path
import unittest

import verify_libtorrent_packaging as vlp


REPO_DIR = Path(__file__).resolve().parent


class TestLibtorrentPackaging(unittest.TestCase):
    def test_requirements_pins_libtorrent_2_1_3_plus(self):
        req_text = (REPO_DIR / "requirements.txt").read_text(encoding="utf-8")
        self.assertIn("libtorrent>=2.1.3,<3.0", req_text)

    def test_build_bat_collects_libtorrent_and_skips_playwright_copy(self):
        bat_text = (REPO_DIR / "build_exe.bat").read_text(encoding="utf-8")
        self.assertIn('--collect-binaries "libtorrent"', bat_text)
        self.assertIn('--hidden-import "libtorrent"', bat_text)
        self.assertNotIn("ms-playwright", bat_text)

    def test_version_parser_handles_standard_and_suffix_strings(self):
        self.assertEqual(vlp._parse_version_tuple("2.1.3"), (2, 1, 3))
        self.assertEqual(vlp._parse_version_tuple("2.1.3.0"), (2, 1, 3, 0))
        self.assertGreaterEqual(vlp._parse_version_tuple("2.1.3"), (2, 1, 3))
        self.assertLess(vlp._parse_version_tuple("2.0.13"), (2, 1, 3))


if __name__ == "__main__":
    unittest.main()
