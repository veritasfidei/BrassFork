import os
import tempfile
import unittest
import zipfile

import chromium_updater


def _make_fake_win_chromium(folder: str, include_dll: bool = True, exe_bytes: bytes = None):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "chrome.exe"), "wb") as f:
        f.write(exe_bytes if exe_bytes is not None else b"MZ" + b"\x00" * (70 * 1024))
    if include_dll:
        with open(os.path.join(folder, "chrome.dll"), "wb") as f:
            f.write(b"MZ" + b"\x00" * (1100 * 1024))
    with open(os.path.join(folder, "resources.pak"), "wb") as f:
        f.write(b"\x00" * (70 * 1024))
    with open(os.path.join(folder, "icudtl.dat"), "wb") as f:
        f.write(b"\x00" * (70 * 1024))


class TestChromiumUpdater(unittest.TestCase):
    def test_version_parsing_and_comparison(self):
        self.assertEqual(chromium_updater.parse_chrome_version("143.0.7499.40"), (143, 0, 7499, 40))
        self.assertTrue(chromium_updater.is_newer_chrome_version("143.0.7499.40", "142.0.7444.175"))
        self.assertTrue(chromium_updater.is_newer_chrome_version("143.0.7499.41", "143.0.7499.40"))
        self.assertFalse(chromium_updater.is_newer_chrome_version("143.0.7499.40", "143.0.7499.40"))
        self.assertFalse(chromium_updater.is_newer_chrome_version("142.0.7444.175", "143.0.7499.40"))
        self.assertTrue(chromium_updater.is_newer_chrome_version("143.0.7499.40", None))

    def test_boot_integrity_detects_missing_and_corrupt_installs(self):
        with tempfile.TemporaryDirectory() as tmp:
            managed = os.path.join(tmp, "managed")
            bundled = os.path.join(tmp, "bundled")

            # 1. Missing completely -> ("missing")
            ok, status, _ = chromium_updater.verify_chromium_installation(
                bundled_dir=bundled, base_dir=managed, sys_platform="win32"
            )
            self.assertFalse(ok)
            self.assertEqual(status, "missing")

            # 2. Missing chrome.dll -> ("corrupt")
            _make_fake_win_chromium(os.path.join(managed, "current"), include_dll=False)
            ok, status, detail = chromium_updater.verify_chromium_installation(
                bundled_dir=bundled, base_dir=managed, sys_platform="win32"
            )
            self.assertFalse(ok)
            self.assertEqual(status, "corrupt")
            self.assertIn("chrome.dll", detail)

            # 3. Intact install -> ("ok")
            _make_fake_win_chromium(os.path.join(managed, "current"), include_dll=True)
            ok, status, _ = chromium_updater.verify_chromium_installation(
                bundled_dir=bundled, base_dir=managed, sys_platform="win32"
            )
            self.assertTrue(ok)
            self.assertEqual(status, "ok")

            # 4. Recorded exe size mismatch -> ("corrupt")
            chromium_updater.write_updater_state(managed, {"installed_exe_size": 999999})
            ok, status, detail = chromium_updater.verify_chromium_installation(
                bundled_dir=bundled, base_dir=managed, sys_platform="win32"
            )
            self.assertFalse(ok)
            self.assertEqual(status, "corrupt")
            self.assertIn("size_mismatch", detail)

    def test_parse_cft_stable_feed_and_url_allowlist(self):
        payload = {
            "channels": {
                "Stable": {
                    "version": "143.0.7499.40",
                    "downloads": {
                        "chrome": [
                            {
                                "platform": "win64",
                                "url": "https://storage.googleapis.com/chrome-for-testing-public/143.0.7499.40/win64/chrome-win64.zip",
                            },
                            {
                                "platform": "linux64",
                                "url": "https://storage.googleapis.com/chrome-for-testing-public/143.0.7499.40/linux64/chrome-linux64.zip",
                            },
                        ]
                    },
                }
            }
        }
        ver, url = chromium_updater.parse_cft_stable_feed(payload, target_platform="win64")
        self.assertEqual(ver, "143.0.7499.40")
        self.assertTrue(url.endswith("chrome-win64.zip"))

        self.assertFalse(chromium_updater.is_allowed_download_url("http://storage.googleapis.com/a.zip"))
        self.assertFalse(chromium_updater.is_allowed_download_url("https://evil.example.com/chrome.zip"))

    def test_safe_extract_unwraps_top_folder_and_blocks_zip_slip(self):
        with tempfile.TemporaryDirectory() as tmp:
            good_zip = os.path.join(tmp, "chrome-win64.zip")
            with zipfile.ZipFile(good_zip, "w") as zf:
                zf.writestr("chrome-win64/chrome.exe", b"MZ" + b"\x00" * (70 * 1024))
                zf.writestr("chrome-win64/chrome.dll", b"MZ" + b"\x00" * (1100 * 1024))
                zf.writestr("chrome-win64/resources.pak", b"\x00" * (70 * 1024))
                zf.writestr("chrome-win64/icudtl.dat", b"\x00" * (70 * 1024))
                zf.writestr("chrome-win64/143.0.7499.40.manifest", b"<assembly/>")

            dest = os.path.join(tmp, "staging")
            exe_path = chromium_updater.safe_extract_chromium_zip(
                good_zip, dest, exe_name="chrome.exe", sys_platform="win32"
            )
            self.assertEqual(exe_path, os.path.join(dest, "chrome.exe"))
            self.assertTrue(os.path.isfile(os.path.join(dest, "143.0.7499.40.manifest")))

            bad_zip = os.path.join(tmp, "evil.zip")
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("../../pwned.exe", b"bad")
            with self.assertRaises(ValueError):
                chromium_updater.safe_extract_chromium_zip(
                    bad_zip, os.path.join(tmp, "out2"), exe_name="chrome.exe", sys_platform="win32"
                )

    def test_apply_pending_update_atomic_swap(self):
        with tempfile.TemporaryDirectory() as tmp:
            cur_dir = os.path.join(tmp, "current")
            _make_fake_win_chromium(cur_dir, exe_bytes=b"OLD" + b"\x00" * (70 * 1024))

            stg_dir = os.path.join(tmp, "staging")
            new_bytes = b"NEW" + b"\x00" * (70 * 1024)
            _make_fake_win_chromium(stg_dir, exe_bytes=new_bytes)

            chromium_updater.write_updater_state(
                tmp,
                {
                    "installed_version": "142.0.7444.175",
                    "pending_version": "143.0.7499.40",
                    "pending_exe_size": len(new_bytes),
                },
            )

            activated = chromium_updater.apply_pending_chromium_update(
                base_dir=tmp, exe_name="chrome.exe", sys_platform="win32"
            )
            self.assertEqual(activated, "143.0.7499.40")
            with open(os.path.join(cur_dir, "chrome.exe"), "rb") as f:
                self.assertEqual(f.read(), new_bytes)
            self.assertFalse(os.path.exists(stg_dir))
            state = chromium_updater.read_updater_state(tmp)
            self.assertEqual(state["installed_version"], "143.0.7499.40")
            self.assertEqual(state["installed_exe_size"], len(new_bytes))
            self.assertIsNone(state["pending_version"])

    def test_detect_bundled_manifest_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundled = os.path.join(tmp, "bundled")
            os.makedirs(bundled)
            with open(os.path.join(bundled, "131.0.6778.85.manifest"), "w", encoding="utf-8") as f:
                f.write("<assembly/>")
            ver = chromium_updater.detect_installed_chromium_version(os.path.join(tmp, "managed"), bundled_dir=bundled)
            self.assertEqual(ver, "131.0.6778.85")


if __name__ == "__main__":
    unittest.main()
