"""Unit tests for Tasks 3 & 4: torrent_engine session, fastresume, VPN binding, encryption, proxy, and path hardening."""

import os
import tempfile
import unittest
from types import SimpleNamespace

from torrent_engine import (
    TorrentEngine,
    build_libtorrent_settings_pack,
    default_torrent_settings,
    validate_torrent_info_paths,
    validate_torrent_relative_path,
)


class _FakeStatus:
    def __init__(self, name="Ubuntu ISO", progress=0.45, dl_rate=5_242_880, ul_rate=524_288):
        self.name = name
        self.progress = progress
        self.download_payload_rate = dl_rate
        self.upload_payload_rate = ul_rate
        self.total_wanted_done = int(progress * 100_000_000)
        self.total_wanted = 100_000_000
        self.num_peers = 18
        self.num_seeds = 9
        self.all_time_download = self.total_wanted_done
        self.all_time_upload = 25_000_000
        self.paused = False
        self.is_seeding = progress >= 1.0
        self.has_metadata = True
        self.need_save_resume = True
        self.info_hash = "0123456789abcdef0123456789abcdef01234567"


class _FakeFiles:
    flag_symlink = 0x4

    def __init__(self, entries):
        self._entries = entries  # list of (path, flags)

    def num_files(self):
        return len(self._entries)

    def file_path(self, i):
        return self._entries[i][0]

    def file_flags(self, i):
        return self._entries[i][1]


class _FakeHandle:
    def __init__(self, session, params):
        self._session = session
        self.params = params
        self._valid = True
        self._status = _FakeStatus()
        self.resume_requests = 0

    def is_valid(self):
        return self._valid

    def info_hash(self):
        return self._status.info_hash

    def status(self):
        return self._status

    def pause(self):
        self._status.paused = True

    def resume(self):
        self._status.paused = False

    def save_resume_data(self, flags=0):
        self.resume_requests += 1
        alert = type("save_resume_data_alert", (), {"handle": self, "params": self.params})()
        self._session._alerts.append(alert)


class _FakeSession:
    delete_files = 1

    def __init__(self, settings):
        self.settings = dict(settings)
        self.handles = []
        self.removed = []
        self._alerts = []
        self.paused = False

    def apply_settings(self, s):
        self.settings.update(s)

    def add_torrent(self, params):
        h = _FakeHandle(self, params)
        self.handles.append(h)
        return h

    def remove_torrent(self, handle, flags=0):
        self.removed.append((handle, flags))
        handle._valid = False

    def pop_alerts(self):
        out = list(self._alerts)
        self._alerts.clear()
        return out

    def pause(self):
        self.paused = True


class _FakeLibtorrent:
    session = _FakeSession

    class save_resume_flags_t:
        flush_disk_cache = 1

    class enc_policy:
        forced = 0
        enabled = 1

    class enc_level:
        rc4 = 2
        both = 3

    class proxy_type_t:
        none = 0
        socks4 = 1
        socks5 = 2
        socks5_pw = 3
        http = 4
        http_pw = 5

    class alert:
        class category_t:
            status_notification = 1
            storage_notification = 2
            error_notification = 4

    def __init__(self):
        self.read_resume_calls = 0

    def parse_magnet_uri(self, uri):
        return SimpleNamespace(uri=uri, save_path="", ti=None)

    def add_torrent_params(self):
        return SimpleNamespace(save_path="", ti=None)

    def torrent_info(self, path):
        return SimpleNamespace(
            path=path,
            num_files=lambda: 1,
            name=lambda: "Sample",
            total_size=lambda: 1000,
            files=lambda: _FakeFiles([("Sample/file.bin", 0)]),
        )

    def write_resume_data_buf(self, params):
        return b"d11:fastresume1i1ee"

    def read_resume_data(self, raw):
        self.read_resume_calls += 1
        return SimpleNamespace(resumed_from=raw, save_path="", ti=None)


def _make_task(uid="task001", link="magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567", save_dir="."):
    return SimpleNamespace(
        uid=uid,
        link=link,
        save_dir=save_dir,
        base_save_dir=save_dir,
        filename="",
        status="Pending",
        progress=0.0,
        speed=0.0,
        upload_speed=0.0,
        downloaded_bytes=0,
        total_bytes=0,
        peers=0,
        seeds=0,
        ratio=0.0,
        info_hash="",
        selected_files=None,
        error_message="",
    )


class TestTorrentEngine(unittest.TestCase):
    def test_security_settings_pack_vpn_binding_encryption_and_proxy(self):
        lt = _FakeLibtorrent()
        cfg = default_torrent_settings()
        cfg.update(
            {
                "bind_interface": "wg0",
                "listen_port": 51413,
                "encryption_mode": "required",
                "anonymous_mode": True,
                "enable_upnp": True,  # must be forced OFF when VPN interface is bound
                "proxy_type": "socks5_pw",
                "proxy_host": "127.0.0.1",
                "proxy_port": 1080,
                "proxy_username": "alice",
                "proxy_password": "secret",
                "max_connections": 150,
                "upload_limit_mb_s": 2.0,
            }
        )
        pack = build_libtorrent_settings_pack(cfg, lt_module=lt, download_limit_mb_s=15.0)
        self.assertEqual(pack["outgoing_interfaces"], "wg0")
        self.assertEqual(pack["listen_interfaces"], "wg0:51413")
        self.assertFalse(pack["enable_upnp"])
        self.assertFalse(pack["enable_natpmp"])
        self.assertTrue(pack["anonymous_mode"])
        self.assertEqual(pack["user_agent"], "")
        self.assertEqual(pack["in_enc_policy"], lt.enc_policy.forced)
        self.assertEqual(pack["out_enc_policy"], lt.enc_policy.forced)
        self.assertEqual(pack["allowed_enc_level"], lt.enc_level.rc4)
        self.assertEqual(pack["proxy_type"], lt.proxy_type_t.socks5_pw)
        self.assertTrue(pack["proxy_hostnames"])
        self.assertEqual(pack["connections_limit"], 150)
        self.assertEqual(pack["download_rate_limit"], 15 * 1024 * 1024)
        self.assertEqual(pack["upload_rate_limit"], 2 * 1024 * 1024)

    def test_path_sanitization_blocks_traversal_ads_reserved_names_and_symlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Valid relative path passes
            ok_path = validate_torrent_relative_path("Folder/sub/file.bin", tmp)
            self.assertTrue(ok_path.startswith(os.path.abspath(tmp)))

            bad_paths = [
                "../escape.exe",
                "a/../../escape.dll",
                "/etc/passwd",
                "\\\\server\\share\\evil.exe",
                "C:\\Windows\\System32\\evil.dll",
                "folder/file.txt:evil.exe",
                "folder/CON.txt",
                "NUL",
                "folder/bad_trailing.",
                "bad\x00name.bin",
            ]
            for bp in bad_paths:
                with self.assertRaises(ValueError, msg=f"Should have blocked {bp!r}"):
                    validate_torrent_relative_path(bp, tmp)

            # Symlink metadata entry must be rejected
            bad_ti = SimpleNamespace(files=lambda: _FakeFiles([("ok/link", _FakeFiles.flag_symlink)]))
            with self.assertRaises(ValueError):
                validate_torrent_info_paths(bad_ti, tmp)

    def test_lazy_session_start_poll_bandwidth_fastresume_and_seeding_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = os.path.join(tmp, "state")
            dl_dir = os.path.join(tmp, "downloads")
            fake_lt = _FakeLibtorrent()

            eng = TorrentEngine(state_dir=state_dir, lt_module=fake_lt)
            self.assertFalse(eng.is_running())

            eng.apply_bandwidth_limit(10.0)
            task = _make_task(save_dir=dl_dir)
            self.assertTrue(eng.start_task(task))
            self.assertTrue(eng.is_running())
            self.assertEqual(eng._session.settings["download_rate_limit"], 10 * 1024 * 1024)

            eng.poll_tasks([task])
            self.assertAlmostEqual(task.progress, 45.0, places=1)
            self.assertAlmostEqual(task.speed, 5.0, places=2)
            self.assertEqual(task.peers, 18)
            self.assertEqual(task.seeds, 9)
            self.assertEqual(task.status, "Downloading")

            # Complete torrent with default seed_ratio_limit=0.0 stops seeding immediately
            handle = eng._handles[task.uid]
            handle._status.progress = 1.0
            handle._status.is_seeding = True
            eng.poll_tasks([task])
            self.assertEqual(task.status, "Completed")
            self.assertTrue(handle._status.paused)

            eng.shutdown(timeout_sec=2.0)
            self.assertFalse(eng.is_running())
            resume_file = os.path.join(state_dir, "task001.fastresume")
            self.assertTrue(os.path.isfile(resume_file))

            # Restart reloads fastresume without re-hashing
            eng2 = TorrentEngine(state_dir=state_dir, lt_module=fake_lt)
            self.assertTrue(eng2.start_task(task))
            self.assertEqual(fake_lt.read_resume_calls, 1)
            eng2.remove_task(task, delete_files=True)
            self.assertFalse(os.path.exists(resume_file))
            eng2.shutdown(timeout_sec=1.0)


if __name__ == "__main__":
    unittest.main()
