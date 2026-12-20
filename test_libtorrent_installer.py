"""Unit tests for on-demand libtorrent wheel selection, SHA-256 checks, zip-slip blocking, and install/uninstall."""

import hashlib
import json
import os
import tempfile
import unittest
import zipfile

import libtorrent_installer as lti


class TestLibtorrentInstaller(unittest.TestCase):
    def test_host_allowlist_blocks_untrusted_and_http_urls(self):
        self.assertTrue(lti.is_allowed_download_url("https://files.pythonhosted.org/packages/a/b/libtorrent.whl"))
        self.assertTrue(lti.is_allowed_download_url("https://pypi.org/pypi/libtorrent/json"))
        self.assertFalse(lti.is_allowed_download_url("http://files.pythonhosted.org/packages/a/b/libtorrent.whl"))
        self.assertFalse(lti.is_allowed_download_url("https://evil.example.com/libtorrent.whl"))

    def test_select_matching_wheel_picks_newest_matching_abi_and_platform(self):
        payload = {
            "releases": {
                "2.0.13": [
                    {
                        "packagetype": "bdist_wheel",
                        "filename": "libtorrent-2.0.13-cp312-cp312-win_amd64.whl",
                        "url": "https://files.pythonhosted.org/packages/old/lt.whl",
                        "digests": {"sha256": "a" * 64},
                        "size": 4_000_000,
                    }
                ],
                "2.1.3": [
                    {
                        "packagetype": "bdist_wheel",
                        "filename": "libtorrent-2.1.3-cp312-cp312-win32.whl",
                        "url": "https://files.pythonhosted.org/packages/32/lt.whl",
                        "digests": {"sha256": "b" * 64},
                        "size": 4_400_000,
                    },
                    {
                        "packagetype": "bdist_wheel",
                        "filename": "libtorrent-2.1.3-cp312-cp312-win_amd64.whl",
                        "url": "https://files.pythonhosted.org/packages/64/lt.whl",
                        "digests": {"sha256": "c" * 64},
                        "size": 5_000_000,
                    },
                ],
                "2.1.4": [
                    {
                        "packagetype": "bdist_wheel",
                        "filename": "libtorrent-2.1.4-cp312-cp312-win_amd64.whl",
                        "url": "https://files.pythonhosted.org/packages/yanked/lt.whl",
                        "digests": {"sha256": "d" * 64},
                        "yanked": True,
                    }
                ],
            }
        }
        chosen = lti.select_matching_wheel(payload, python_abi="cp312", platform_tag="win_amd64")
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["version"], "2.1.3")
        self.assertEqual(chosen["filename"], "libtorrent-2.1.3-cp312-cp312-win_amd64.whl")
        self.assertEqual(chosen["sha256"], "c" * 64)

    def test_safe_extract_blocks_zip_slip(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad_whl = os.path.join(tmp, "bad.whl")
            with zipfile.ZipFile(bad_whl, "w") as zf:
                zf.writestr("../escape.dll", b"nope")
            with self.assertRaises(ValueError):
                lti.safe_extract_wheel(bad_whl, os.path.join(tmp, "dest"))

    def test_install_verify_abi_mismatch_and_uninstall_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            whl_path = os.path.join(tmp, "libtorrent-2.1.3-cp312-cp312-win_amd64.whl")
            with zipfile.ZipFile(whl_path, "w") as zf:
                zf.writestr("libtorrent/__init__.cp312-win_amd64.pyd", b"MZ-mock-pyd")
                zf.writestr("libtorrent.libs/libcrypto.dll", b"MZ-mock-dll")

            with open(whl_path, "rb") as fh:
                sha = hashlib.sha256(fh.read()).hexdigest()
            root = os.path.join(tmp, "ext_root")

            # Wrong checksum must fail cleanly
            with self.assertRaises(ValueError):
                lti.install_libtorrent_from_wheel(
                    whl_path, "2.1.3", "0" * 64, override_root=root, python_abi="cp312"
                )

            # Valid checksum installs and reports ready for cp312
            ver = lti.install_libtorrent_from_wheel(
                whl_path, "2.1.3", sha, override_root=root, python_abi="cp312", platform_tag="win_amd64"
            )
            self.assertEqual(ver, "2.1.3")
            ok, code, _ = lti.get_libtorrent_status(override_root=root, python_abi="cp312")
            self.assertTrue(ok)
            self.assertEqual(code, "2.1.3")

            # Different Python ABI triggers abi_mismatch
            ok2, code2, _ = lti.get_libtorrent_status(override_root=root, python_abi="cp313")
            self.assertFalse(ok2)
            self.assertEqual(code2, "abi_mismatch")

            # Uninstall cleans up completely
            self.assertTrue(lti.uninstall_libtorrent(override_root=root))
            ok3, code3, _ = lti.get_libtorrent_status(override_root=root, python_abi="cp312")
            self.assertFalse(ok3)
            self.assertEqual(code3, "missing")


    def test_build_bat_excludes_libtorrent_and_skips_playwright(self):
        bat = os.path.join(os.path.dirname(os.path.abspath(__file__)), "build_exe.bat")
        with open(bat, "r", encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn('--exclude-module "libtorrent"', text)
        self.assertNotIn("ms-playwright", text)


if __name__ == "__main__":
    unittest.main()
