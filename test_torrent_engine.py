"""Unit tests for Tasks 3 & 4: torrent_engine session, fastresume, VPN binding, encryption, proxy, and path hardening."""

import os
import tempfile
import unittest
from types import SimpleNamespace

from torrent_engine import (
    LoopbackIpcServer,
    TorrentEngine,
    send_ipc_sources,
    build_libtorrent_settings_pack,
    default_torrent_settings,
    get_windows_association_status,
    inspect_torrent_file,
    parse_torrent_display_name,
    register_windows_torrent_associations,
    sanitize_torrent_settings,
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
        self.flags_set = 0
        self.flags_unset = 0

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

    def set_flags(self, flag):
        self.flags_set |= flag

    def unset_flags(self, flag):
        self.flags_unset |= flag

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

    class torrent_flags:
        disable_pex = 1 << 7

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


    def test_sanitize_torrent_settings_merges_and_clamps(self):
        cleaned = sanitize_torrent_settings(
            {
                "bind_interface": "  Mullvad  ",
                "listen_port": 999999,
                "encryption_mode": "INVALID",
                "proxy_type": "bogus",
                "proxy_port": -5,
                "max_connections": 5,
                "upload_limit_mb_s": -3.5,
                "seed_ratio_limit": 999.0,
            }
        )
        self.assertEqual(cleaned["bind_interface"], "Mullvad")
        self.assertEqual(cleaned["listen_port"], 65535)
        self.assertEqual(cleaned["encryption_mode"], "required")
        self.assertEqual(cleaned["proxy_type"], "none")
        self.assertEqual(cleaned["proxy_port"], 1)
        self.assertEqual(cleaned["max_connections"], 10)
        self.assertEqual(cleaned["upload_limit_mb_s"], 0.0)
        self.assertEqual(cleaned["seed_ratio_limit"], 50.0)
        self.assertTrue(cleaned["anonymous_mode"])
        self.assertTrue(cleaned["enable_dht"])

    def test_update_torrent_config_applies_settings_and_pex_flags_live(self):
        lt = _FakeLibtorrent()
        with tempfile.TemporaryDirectory() as tmp:
            engine = TorrentEngine(state_dir=tmp, lt_module=lt)
            task = _make_task(tmp)
            self.assertTrue(engine.start_task(task))
            handle = engine._handles[task.uid]

            engine.update_torrent_config(
                {
                    "bind_interface": "wg0",
                    "enable_pex": False,
                    "upload_limit_mb_s": 1.5,
                }
            )
            self.assertEqual(engine._session.settings["outgoing_interfaces"], "wg0")
            self.assertEqual(engine._session.settings["upload_rate_limit"], int(1.5 * 1024 * 1024))
            self.assertEqual(handle.flags_set & lt.torrent_flags.disable_pex, lt.torrent_flags.disable_pex)

            engine.update_torrent_config({"enable_pex": True})
            self.assertEqual(handle.flags_unset & lt.torrent_flags.disable_pex, lt.torrent_flags.disable_pex)
            engine.shutdown()

    def test_parse_torrent_display_name_variants(self):
        self.assertEqual(
            parse_torrent_display_name("magnet:?xt=urn:btih:0123456789abcdef&dn=Ubuntu+24.04+LTS"),
            "Ubuntu 24.04 LTS",
        )
        self.assertEqual(
            parse_torrent_display_name("magnet:?xt=urn:btih:abcdef1234567890fedcba"),
            "Torrent (abcdef123456)",
        )
        self.assertEqual(
            parse_torrent_display_name("/tmp/MyGame.Repack.torrent"),
            "MyGame.Repack",
        )

    def test_inspect_torrent_file_returns_files_and_blocks_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            tor_path = os.path.join(tmp, "sample.torrent")
            with open(tor_path, "wb") as fh:
                fh.write(b"fake")

            class _FakeInspectFiles:
                flag_symlink = 1

                def __init__(self, items):
                    self._items = items

                def num_files(self):
                    return len(self._items)

                def file_path(self, i):
                    return self._items[i][0]

                def file_size(self, i):
                    return self._items[i][1]

                def file_flags(self, i):
                    return 0

            good_ti = SimpleNamespace(
                name=lambda: "SamplePack",
                info_hash=lambda: "deadbeef1234",
                files=lambda: _FakeInspectFiles([("SamplePack/a.bin", 1024), ("SamplePack/b.bin", 2048)]),
            )
            good_lt = SimpleNamespace(torrent_info=lambda p: good_ti)
            info = inspect_torrent_file(tor_path, save_dir=tmp, lt_module=good_lt)
            self.assertEqual(info["name"], "SamplePack")
            self.assertEqual(info["info_hash"], "deadbeef1234")
            self.assertEqual(info["total_size"], 3072)
            self.assertEqual(len(info["files"]), 2)

            bad_ti = SimpleNamespace(
                name=lambda: "EvilPack",
                info_hash=lambda: "bad000",
                files=lambda: _FakeInspectFiles([("../evil.exe", 512)]),
            )
            bad_lt = SimpleNamespace(torrent_info=lambda p: bad_ti)
            with self.assertRaises(ValueError):
                inspect_torrent_file(tor_path, save_dir=tmp, lt_module=bad_lt)

    def test_windows_torrent_and_magnet_registration_and_status(self):
        store = {}

        class _FakeKey:
            def __init__(self, path):
                self.path = path

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        class _FakeWinreg:
            HKEY_CURRENT_USER = "HKCU"
            REG_SZ = 1

            @staticmethod
            def CreateKey(root, subkey):
                store.setdefault(subkey, {})
                return _FakeKey(subkey)

            @staticmethod
            def OpenKey(root, subkey):
                if subkey not in store:
                    raise OSError("not found")
                return _FakeKey(subkey)

            @staticmethod
            def SetValueEx(key, name, reserved, rtype, value):
                store[key.path][name] = value

            @staticmethod
            def QueryValueEx(key, name):
                if name not in store[key.path]:
                    raise OSError("value not found")
                return store[key.path][name], 1

        before = get_windows_association_status(winreg_module=_FakeWinreg)
        self.assertFalse(before["registered"])

        ok, _ = register_windows_torrent_associations(
            open_command='"C:\\BrassFork\\BrassFork.exe" "%1"',
            icon_path='"C:\\BrassFork\\BrassFork.exe",0',
            winreg_module=_FakeWinreg,
        )
        self.assertTrue(ok)
        after = get_windows_association_status(winreg_module=_FakeWinreg)
        self.assertTrue(after["registered"])
        self.assertTrue(after["torrent"])
        self.assertTrue(after["magnet"])
        self.assertEqual(
            store[r"Software\BrassFork\Capabilities\FileAssociations"][".torrent"],
            "BrassFork.Torrent",
        )
        self.assertEqual(
            store[r"Software\BrassFork\Capabilities\URLAssociations"]["magnet"],
            "BrassFork.Magnet",
        )

    def test_loopback_ipc_forwards_magnet_and_rejects_bad_token(self):
        import json, socket, threading

        received = []
        evt = threading.Event()

        def _on_sources(items):
            received.append(list(items))
            evt.set()

        with tempfile.TemporaryDirectory() as tmp:
            state_path = os.path.join(tmp, "ipc.json")
            srv = LoopbackIpcServer(on_sources=_on_sources, state_path=state_path)
            self.assertTrue(srv.start())
            try:
                magnet = "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567&dn=TestFile"
                self.assertTrue(send_ipc_sources([magnet], state_path=state_path))
                self.assertTrue(evt.wait(2.0))
                self.assertEqual(received, [[magnet]])

                # Bad auth token must be rejected
                with socket.create_connection(("127.0.0.1", srv.port), timeout=1.0) as s:
                    s.sendall((json.dumps({"token": "wrong", "sources": ["magnet:?xt=bad"]}) + "\n").encode())
                    resp = s.recv(64).decode().strip()
                self.assertEqual(resp, "ERR")
                self.assertEqual(len(received), 1)
            finally:
                srv.stop()
            self.assertFalse(os.path.exists(state_path))

    def test_shutdown_and_ipc_stop_are_non_blocking(self):
        import time

        lt = _FakeLibtorrent()
        with tempfile.TemporaryDirectory() as tmp:
            engine = TorrentEngine(state_dir=tmp, lt_module=lt)
            task = _make_task(tmp)
            self.assertTrue(engine.start_task(task))
            engine.remove_task(task, delete_files=False)

            # Simulate a slow libtorrent C++ session abort/destructor
            engine._session.abort = lambda: time.sleep(2.0)

            t0 = time.monotonic()
            engine.shutdown()
            elapsed_engine = time.monotonic() - t0
            self.assertLess(elapsed_engine, 0.4)

            state_path = os.path.join(tmp, "ipc_fast.json")
            srv = LoopbackIpcServer(on_sources=lambda items: None, state_path=state_path)
            self.assertTrue(srv.start())
            t1 = time.monotonic()
            srv.stop()
            elapsed_ipc = time.monotonic() - t1
            self.assertLess(elapsed_ipc, 0.15)
            self.assertFalse(os.path.exists(state_path))

if __name__ == "__main__":
    unittest.main()
