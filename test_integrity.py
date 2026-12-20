import os
import struct
import tempfile
import unittest
import zipfile
import zlib

import integrity


def _encode_vint(val: int) -> bytes:
    out = bytearray()
    while True:
        b = val & 0x7F
        val >>= 7
        if val:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _make_rar5_block(block_type: int, flags: int = 0, payload: bytes = b"") -> bytes:
    header_body = _encode_vint(block_type) + _encode_vint(flags)
    if flags & 0x0002:
        header_body += _encode_vint(len(payload))
    size_vint = _encode_vint(len(header_body))
    crc = zlib.crc32(size_vint + header_body) & 0xFFFFFFFF
    return struct.pack("<I", crc) + size_vint + header_body + payload


def _make_valid_rar5_bytes(payload: bytes = b"hello rar5 data") -> bytes:
    main_block = _make_rar5_block(1, flags=0)
    file_block = _make_rar5_block(2, flags=0x0002, payload=payload)
    end_block = _make_rar5_block(5, flags=0)
    return integrity.RAR5_MAGIC + main_block + file_block + end_block


class TestIntegrityVerification(unittest.TestCase):
    def test_valid_rar5_passes(self):
        with tempfile.TemporaryDirectory() as td:
            fp = os.path.join(td, "archive.part01.rar")
            raw = _make_valid_rar5_bytes(b"A" * 512)
            with open(fp, "wb") as f:
                f.write(raw)
            res = integrity.verify_single_file_structure(fp, expected_size=len(raw))
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["archive_type"], "rar5")

    def test_corrupt_rar5_header_crc_caught(self):
        with tempfile.TemporaryDirectory() as td:
            fp = os.path.join(td, "archive.part07.rar")
            raw = bytearray(_make_valid_rar5_bytes(b"B" * 256))
            # Flip a bit inside the first block's header CRC
            raw[8] ^= 0xFF
            with open(fp, "wb") as f:
                f.write(raw)
            res = integrity.verify_single_file_structure(fp)
            self.assertFalse(res["ok"])
            self.assertIn("CRC", res["reason"])

    def test_truncated_rar5_data_block_caught(self):
        with tempfile.TemporaryDirectory() as td:
            fp = os.path.join(td, "archive.part03.rar")
            raw = _make_valid_rar5_bytes(b"C" * 1024)[:-100]
            with open(fp, "wb") as f:
                f.write(raw)
            res = integrity.verify_single_file_structure(fp)
            self.assertFalse(res["ok"])
            self.assertIn("Truncated", res["reason"])

    def test_html_error_page_disguised_as_rar_caught(self):
        with tempfile.TemporaryDirectory() as td:
            fp = os.path.join(td, "bigpack.part12.rar")
            with open(fp, "wb") as f:
                f.write(b"<!DOCTYPE html><html><body>502 Bad Gateway</body></html>")
            res = integrity.verify_single_file_structure(fp)
            self.assertFalse(res["ok"])
            self.assertEqual(res["archive_type"], "html")

    def test_size_mismatch_caught(self):
        with tempfile.TemporaryDirectory() as td:
            fp = os.path.join(td, "bigpack.part02.rar")
            raw = _make_valid_rar5_bytes(b"D" * 128)
            with open(fp, "wb") as f:
                f.write(raw)
            res = integrity.verify_single_file_structure(fp, expected_size=len(raw) + 5000)
            self.assertFalse(res["ok"])
            self.assertIn("Size mismatch", res["reason"])

    def test_valid_and_corrupt_zip(self):
        with tempfile.TemporaryDirectory() as td:
            good = os.path.join(td, "good.zip")
            with zipfile.ZipFile(good, "w") as zf:
                zf.writestr("hello.txt", "world")
            self.assertTrue(integrity.verify_single_file_structure(good)["ok"])

            bad = os.path.join(td, "bad.zip")
            with open(bad, "wb") as f:
                f.write(b"PK\x03\x04corrupted_truncated_zip")
            self.assertFalse(integrity.verify_single_file_structure(bad)["ok"])

    def test_find_test_targets_deduplicates_multipart_rar(self):
        with tempfile.TemporaryDirectory() as td:
            paths = []
            for idx in (1, 2, 3):
                fp = os.path.join(td, f"bundle.part0{idx}.rar")
                with open(fp, "wb") as f:
                    f.write(_make_valid_rar5_bytes())
                paths.append(fp)
            targets = integrity.find_test_targets(paths)
            self.assertEqual(len(targets), 1)
            self.assertTrue(targets[0].endswith("bundle.part01.rar"))

    def test_parse_corrupt_volume_names(self):
        out = (
            "Testing archive: bundle.part01.rar\n"
            "ERROR: Data Error : bundle.part14.rar\n"
            "Sub items Errors: 1\n"
        )
        found = integrity.parse_corrupt_volume_names(
            out, ["bundle.part01.rar", "bundle.part14.rar", "bundle.part15.rar"]
        )
        self.assertEqual(found, ["bundle.part14.rar"])

    def test_verify_file_batch_flags_only_bad_parts(self):
        with tempfile.TemporaryDirectory() as td:
            p1 = os.path.join(td, "set.part01.rar")
            p2 = os.path.join(td, "set.part02.rar")
            with open(p1, "wb") as f:
                f.write(_make_valid_rar5_bytes(b"ok"))
            with open(p2, "wb") as f:
                f.write(b"<html>error</html>")

            report = integrity.verify_file_batch(
                [{"filepath": p1, "expected_size": 0}, {"filepath": p2, "expected_size": 0}],
                tool_cmd=None,
                tool_type=None,
            )
            self.assertFalse(report["ok"])
            self.assertEqual(len(report["passed"]), 1)
            self.assertEqual(len(report["corrupt"]), 1)
            self.assertEqual(report["corrupt"][0]["filename"], "set.part02.rar")




class TestTask8TorrentIntegrity(unittest.TestCase):
    def test_verify_torrent_payload_single_multi_incomplete_and_missing(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            # Single-file OK
            f_ok = os.path.join(tmp, "game.iso")
            with open(f_ok, "wb") as fh:
                fh.write(b"x" * 1024)
            res = integrity.verify_torrent_payload(
                SimpleNamespace(filepath=f_ok, save_dir=tmp, filename="game.iso", total_bytes=1024, progress=100.0, status="Completed")
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["status"], "ok")
            self.assertIn("BitTorrent piece hashes", res["tooltip"])

            # Single-file size mismatch
            res_bad = integrity.verify_torrent_payload(
                {"filepath": f_ok, "total_bytes": 2048, "progress": 100.0, "status": "Completed"}
            )
            self.assertFalse(res_bad["ok"])
            self.assertEqual(res_bad["status"], "corrupt")
            self.assertIn("Size mismatch", res_bad["reason"])

            # Incomplete (<100%)
            res_inc = integrity.verify_torrent_payload(
                {"filepath": f_ok, "total_bytes": 1024, "progress": 85.5, "status": "Paused"}
            )
            self.assertFalse(res_inc["ok"])
            self.assertEqual(res_inc["status"], "incomplete")

            # Multi-file folder OK (with Seeding prefix & padding tolerance)
            folder = os.path.join(tmp, "Pack")
            os.makedirs(folder)
            with open(os.path.join(folder, "a.bin"), "wb") as fh:
                fh.write(b"hello")
            res_dir = integrity.verify_torrent_payload(
                {"filepath": folder, "total_bytes": 999999, "progress": 100.0, "status": "Seeding"}
            )
            self.assertTrue(res_dir["ok"])
            self.assertTrue(res_dir["is_dir"])
            self.assertEqual(res_dir["file_count"], 1)
            self.assertTrue(res_dir["tooltip"].startswith("Seeding — "))

            # Empty directory -> corrupt
            empty_dir = os.path.join(tmp, "EmptyPack")
            os.makedirs(empty_dir)
            res_empty = integrity.verify_torrent_payload(
                {"filepath": empty_dir, "progress": 100.0, "status": "Completed"}
            )
            self.assertFalse(res_empty["ok"])
            self.assertEqual(res_empty["status"], "corrupt")

            # Missing path -> corrupt
            res_miss = integrity.verify_torrent_payload(
                {"filepath": os.path.join(tmp, "gone.iso"), "progress": 100.0, "status": "Completed"}
            )
            self.assertFalse(res_miss["ok"])
            self.assertEqual(res_miss["status"], "corrupt")

    def test_verify_torrent_batch_cancellation(self):
        with self.assertRaises(integrity.VerificationCancelled):
            integrity.verify_torrent_batch(
                [{"filepath": "/nope", "progress": 100.0}],
                should_stop=lambda: True,
            )


if __name__ == "__main__":
    unittest.main()
