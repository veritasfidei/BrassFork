"""Unit tests for shared HTTP/Torrent download backend abstraction."""

import tempfile
import unittest

from download_backends import (
    BackendRegistry,
    BackendType,
    HttpDownloadBackend,
    TorrentDownloadBackend,
    detect_backend_type,
)


class TestDownloadBackends(unittest.TestCase):
    def test_detect_backend_type_classifies_magnets_torrents_and_http(self):
        self.assertEqual(
            detect_backend_type("magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567"),
            BackendType.TORRENT,
        )
        self.assertEqual(detect_backend_type("C:\\Downloads\\ubuntu.torrent"), BackendType.TORRENT)
        self.assertEqual(detect_backend_type("https://example.com/file.torrent?dl=1"), BackendType.TORRENT)
        self.assertEqual(detect_backend_type("https://example.com/archive.part1.rar"), BackendType.HTTP)
        self.assertEqual(detect_backend_type(""), BackendType.HTTP)

    def test_registry_routing_bandwidth_and_throughput_aggregation(self):
        with tempfile.TemporaryDirectory() as empty_root:
            http_b = HttpDownloadBackend(speed_provider=lambda: 12_500_000.0)
            tor_b = TorrentDownloadBackend(install_root=empty_root)
            reg = BackendRegistry(http_backend=http_b, torrent_backend=tor_b)

            self.assertIs(reg.route_source("https://example.com/a.rar"), http_b)
            self.assertIs(reg.route_source("magnet:?xt=urn:btih:abc"), tor_b)
            self.assertTrue(http_b.is_available())
            self.assertFalse(reg.is_torrent_ready())

            reg.apply_bandwidth_limit(25.0)
            self.assertEqual(http_b.bandwidth_limit_mb_s, 25.0)
            self.assertEqual(tor_b.bandwidth_limit_mb_s, 25.0)
            self.assertAlmostEqual(reg.total_download_bps(), 12_500_000.0)

            reg.shutdown_all()


if __name__ == "__main__":
    unittest.main()
