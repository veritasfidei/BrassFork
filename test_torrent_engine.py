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

            # Complete torrent with default seed_ratio_limit=1.0 seeds until 1:1 ratio
            handle = eng._handles[task.uid]
            handle._status.progress = 1.0
            handle._status.is_seeding = True
            handle._status.total_done = 1_000_000
            handle._status.all_time_download = 1_000_000
            handle._status.all_time_upload = 250_000  # ratio 0.25 < 1.0
            eng.poll_tasks([task])
            self.assertEqual(task.status, "Seeding")
            self.assertFalse(handle._status.paused)

            # Once ratio hits 1.0 (1:1 fair share), seeding stops automatically
            handle._status.all_time_upload = 1_000_000  # ratio 1.0 >= 1.0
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
        # Default ratio is 1.0 (1:1 fair share), while explicit 0.0 is preserved
        self.assertEqual(sanitize_torrent_settings({})["seed_ratio_limit"], 1.0)
        self.assertEqual(sanitize_torrent_settings({"seed_ratio_limit": None})["seed_ratio_limit"], 1.0)
        self.assertEqual(sanitize_torrent_settings({"seed_ratio_limit": 0.0})["seed_ratio_limit"], 0.0)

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



class TestTask7SwarmFormatting(unittest.TestCase):
    def test_http_regression_unchanged(self):
        from types import SimpleNamespace
        from torrent_engine import format_torrent_status, format_torrent_speed, format_torrent_tooltip

        http_dl = SimpleNamespace(backend_type="http", status="Downloading", speed=4.2, upload_speed=1.5, seeds=10, peers=3)
        self.assertEqual(format_torrent_status(http_dl), "Downloading")
        self.assertEqual(format_torrent_speed(http_dl), "4.20 MB/s")
        self.assertIsNone(format_torrent_tooltip(http_dl))

        http_idle = SimpleNamespace(backend_type="http", status="Paused", speed=2.5)
        self.assertEqual(format_torrent_speed(http_idle), "-")

    def test_torrent_status_and_speed_variants(self):
        from types import SimpleNamespace
        from torrent_engine import format_torrent_status, format_torrent_speed

        t_both = SimpleNamespace(backend_type="torrent", status="Downloading", speed=4.2, upload_speed=0.35, seeds=12, peers=4)
        self.assertEqual(format_torrent_status(t_both), "Downloading · S:12 P:4")
        self.assertEqual(format_torrent_speed(t_both), "↓ 4.20 · ↑ 0.35 MB/s")

        t_dl_only = SimpleNamespace(backend_type="torrent", status="Downloading", speed=4.2, upload_speed=0.002, seeds=5, peers=2)
        self.assertEqual(format_torrent_speed(t_dl_only), "↓ 4.20 MB/s")

        t_stalled_dl_ul = SimpleNamespace(backend_type="torrent", status="Downloading", speed=0.0, upload_speed=0.4, seeds=0, peers=1)
        self.assertEqual(format_torrent_speed(t_stalled_dl_ul), "↓ 0.00 · ↑ 0.40 MB/s")

        t_stalled = SimpleNamespace(backend_type="torrent", status="Downloading", speed=0.0, upload_speed=0.0, seeds=0, peers=0)
        self.assertEqual(format_torrent_speed(t_stalled), "↓ 0.00 MB/s")

        t_seed = SimpleNamespace(backend_type="torrent", status="Seeding", speed=0.0, upload_speed=0.40, seeds=5, peers=2)
        self.assertEqual(format_torrent_status(t_seed), "Seeding · S:5 P:2")
        self.assertEqual(format_torrent_speed(t_seed), "↑ 0.40 MB/s")

        t_seed_idle = SimpleNamespace(backend_type="torrent", status="Seeding", speed=0.0, upload_speed=0.001, seeds=1, peers=0)
        self.assertEqual(format_torrent_speed(t_seed_idle), "-")

        t_meta = SimpleNamespace(backend_type="torrent", status="Fetching Metadata...", speed=1.2, upload_speed=0.5, seeds=3, peers=4)
        self.assertEqual(format_torrent_status(t_meta), "Fetching Metadata...")
        self.assertEqual(format_torrent_speed(t_meta), "-")

    def test_dirty_numeric_inputs_and_tooltip(self):
        from types import SimpleNamespace
        from torrent_engine import format_torrent_status, format_torrent_speed, format_torrent_tooltip

        dirty = SimpleNamespace(
            backend_type="torrent",
            status="Downloading",
            speed=float("nan"),
            upload_speed=float("inf"),
            seeds=-5,
            peers=None,
            ratio=float("nan"),
            info_hash="",
            error_message="",
        )
        self.assertEqual(format_torrent_status(dirty), "Downloading · S:0 P:0")
        self.assertEqual(format_torrent_speed(dirty), "↓ 0.00 MB/s")
        tip = format_torrent_tooltip(dirty)
        self.assertIn("Info Hash: N/A", tip)
        self.assertIn("Swarm: 0 seeds · 0 peers", tip)
        self.assertIn("Ratio: 0.00", tip)
        self.assertNotIn("Error:", tip)

        with_err = SimpleNamespace(
            backend_type="torrent",
            status="Error",
            speed=0.0,
            upload_speed=0.0,
            seeds=2,
            peers=8,
            ratio=1.25,
            info_hash="abcdef123456",
            error_message="Disk full",
        )
        tip2 = format_torrent_tooltip(with_err)
        self.assertIn("Info Hash: abcdef123456", tip2)
        self.assertIn("Ratio: 1.25", tip2)
        self.assertIn("Error: Disk full", tip2)


class TestTask7StopSeedingAndSafeDelete(unittest.TestCase):
    def test_stop_seeding_detaches_handle_keeps_files_and_deletes_fastresume(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            fake_lt = _FakeLibtorrent()
            engine = TorrentEngine(state_dir=tmp, lt_module=fake_lt)
            payload = os.path.join(tmp, "game.iso")
            with open(payload, "wb") as fh:
                fh.write(b"12345")

            task = SimpleNamespace(
                uid="seed-uid-1",
                backend_type="torrent",
                link="magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
                save_dir=tmp,
                filename="game.iso",
                filepath=payload,
                status="Seeding",
                progress=100.0,
                speed=0.0,
                upload_speed=1.5,
                info_hash="",
                selected_files=None,
            )
            self.assertTrue(engine.start_task(task))
            task.status = "Seeding"
            task.upload_speed = 1.5
            resume_path = engine._resume_file_path(task.uid)
            with open(resume_path, "wb") as fh:
                fh.write(b"fastresume")

            self.assertTrue(engine.stop_seeding(task))
            self.assertEqual(task.status, "Completed")
            self.assertEqual(task.progress, 100.0)
            self.assertEqual(task.upload_speed, 0.0)
            self.assertNotIn(task.uid, engine._handles)
            self.assertFalse(os.path.exists(resume_path))
            self.assertTrue(os.path.exists(payload))

            # Second call is a safe no-op
            self.assertFalse(engine.stop_seeding(task))
            engine.shutdown()

    def test_safe_delete_torrent_payload_single_folder_and_containment(self):
        from types import SimpleNamespace
        from torrent_engine import safe_delete_torrent_payload

        with tempfile.TemporaryDirectory() as outer:
            save_dir = os.path.join(outer, "save")
            os.makedirs(save_dir)
            outside_file = os.path.join(outer, "secret.txt")
            with open(outside_file, "w", encoding="utf-8") as fh:
                fh.write("keep")

            # 1. Single-file torrent inside save_dir
            single_file = os.path.join(save_dir, "iso.bin")
            with open(single_file, "wb") as fh:
                fh.write(b"abc")
            t_single = SimpleNamespace(save_dir=save_dir, filename="iso.bin", filepath=single_file)
            self.assertEqual(safe_delete_torrent_payload(t_single), 1)
            self.assertFalse(os.path.exists(single_file))
            self.assertTrue(os.path.isdir(save_dir))

            # 2. Multi-file folder torrent with symlink escape attempt
            folder = os.path.join(save_dir, "release_pack")
            sub = os.path.join(folder, "sub")
            os.makedirs(sub)
            f1 = os.path.join(folder, "a.bin")
            f2 = os.path.join(sub, "b.bin")
            for fp in (f1, f2):
                with open(fp, "wb") as fh:
                    fh.write(b"data")
            link_path = os.path.join(folder, "escape_link.txt")
            os.symlink(outside_file, link_path)

            t_folder = SimpleNamespace(save_dir=save_dir, filename="release_pack", filepath=folder)
            deleted = safe_delete_torrent_payload(t_folder)
            self.assertEqual(deleted, 2)
            self.assertFalse(os.path.exists(f1))
            self.assertFalse(os.path.exists(f2))
            self.assertTrue(os.path.exists(outside_file))  # symlink target untouched!

            # 3. Traversal / save_dir self-deletion blocked
            t_escape = SimpleNamespace(save_dir=save_dir, filename="../secret.txt", filepath=outside_file)
            self.assertEqual(safe_delete_torrent_payload(t_escape), 0)
            self.assertTrue(os.path.exists(outside_file))

            t_self = SimpleNamespace(save_dir=save_dir, filename="", filepath=save_dir)
            self.assertEqual(safe_delete_torrent_payload(t_self), 0)
            self.assertTrue(os.path.isdir(save_dir))

    def test_remove_task_post_restart_fallback_deletes_files(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            save_dir = os.path.join(tmp, "dl")
            os.makedirs(save_dir)
            f = os.path.join(save_dir, "movie.mkv")
            with open(f, "wb") as fh:
                fh.write(b"video")
            engine = TorrentEngine(state_dir=tmp, lt_module=_FakeLibtorrent())
            # Not started in engine._handles (simulating post-restart loaded from history.json)
            task = SimpleNamespace(uid="hist-uid-1", backend_type="torrent", save_dir=save_dir, filename="movie.mkv", filepath=f)
            engine.remove_task(task, delete_files=True)
            self.assertFalse(os.path.exists(f))
            self.assertTrue(os.path.isdir(save_dir))


class TestTask7VpnIndicator(unittest.TestCase):
    def test_compute_vpn_indicator_all_states(self):
        from torrent_engine import compute_vpn_indicator_state

        # Unconfigured -> hidden
        s0 = compute_vpn_indicator_state({}, active_interfaces=[("wg0", "wg0")])
        self.assertFalse(s0["visible"])
        self.assertEqual(s0["level"], "hidden")

        # Proxy without host -> hidden
        s_bad_proxy = compute_vpn_indicator_state({"proxy_type": "socks5", "proxy_host": ""}, active_interfaces=[])
        self.assertFalse(s_bad_proxy["visible"])

        # Proxy-only -> info
        s_proxy = compute_vpn_indicator_state({"proxy_type": "socks5", "proxy_host": "127.0.0.1", "proxy_port": 1080}, active_interfaces=[])
        self.assertTrue(s_proxy["visible"])
        self.assertEqual(s_proxy["level"], "info")
        self.assertEqual(s_proxy["text"], "Proxy: SOCKS5")
        self.assertIn("127.0.0.1:1080", s_proxy["tooltip"])

        # Pending probe (active_interfaces=None) -> info, never false warn
        s_pending = compute_vpn_indicator_state({"network_interface": "wg0"}, active_interfaces=None)
        self.assertTrue(s_pending["visible"])
        self.assertEqual(s_pending["level"], "info")
        self.assertEqual(s_pending["text"], "VPN: wg0")

        # Active VPN case-insensitive tuple match -> ok
        s_ok = compute_vpn_indicator_state({"network_interface": "WG0"}, active_interfaces=[("wg0", "WireGuard (wg0)")])
        self.assertTrue(s_ok["visible"])
        self.assertEqual(s_ok["level"], "ok")
        self.assertEqual(s_ok["text"], "VPN: WG0")

        # Disconnected VPN -> warn
        s_off = compute_vpn_indicator_state({"network_interface": "MullvadVPN"}, active_interfaces=[("eth0", "Ethernet")])
        self.assertTrue(s_off["visible"])
        self.assertEqual(s_off["level"], "warn")
        self.assertEqual(s_off["text"], "VPN: Offline")
        self.assertIn("MullvadVPN", s_off["tooltip"])

        # Long interface name truncation + proxy combined tooltip
        s_long = compute_vpn_indicator_state(
            {"network_interface": "ProtonVPN-WireGuard-US", "proxy_type": "http", "proxy_host": "10.0.0.1", "proxy_port": 8080},
            active_interfaces=["ProtonVPN-WireGuard-US"],
        )
        self.assertEqual(s_long["level"], "ok")
        self.assertTrue(s_long["text"].endswith("…"))
        self.assertIn("HTTP (10.0.0.1:8080)", s_long["tooltip"])




class TestTask8StateHarmony(unittest.TestCase):
    def test_poll_tasks_never_clobbers_extracting_or_verifying_while_seeding(self):
        from types import SimpleNamespace
        from torrent_engine import format_torrent_tooltip, resolve_post_process_status

        with tempfile.TemporaryDirectory() as tmp:
            fake_lt = _FakeLibtorrent()
            engine = TorrentEngine(
                state_dir=tmp,
                lt_module=fake_lt,
                torrent_config={"seed_ratio_limit": 5.0},
            )
            task = SimpleNamespace(
                uid="harmony-1",
                backend_type="torrent",
                link="magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
                save_dir=tmp,
                filename="Pack",
                status="Downloading",
                progress=100.0,
                speed=0.0,
                upload_speed=0.0,
                downloaded_bytes=1000,
                total_bytes=1000,
                peers=0,
                seeds=0,
                ratio=0.2,
                info_hash="",
                selected_files=None,
                torrent_verified=False,
                torrent_extracted=False,
                post_process_note="",
            )
            self.assertTrue(engine.start_task(task))
            h = engine._handles[task.uid]
            h._status.progress = 1.0
            h._status.is_seeding = True
            h._status.upload_payload_rate = 2 * 1024 * 1024

            # Simulate extraction in progress while seeding -> poll_tasks MUST NOT clobber status
            task.status = "Extracting..."
            engine.poll_tasks([task])
            self.assertEqual(task.status, "Extracting...")
            self.assertAlmostEqual(task.upload_speed, 2.0, places=2)
            self.assertTrue(engine.is_task_seeding(task))

            # Simulate verification in progress while seeding -> poll_tasks MUST NOT clobber status
            task.status = "Verifying..."
            engine.poll_tasks([task])
            self.assertEqual(task.status, "Verifying...")

            # Finish verification + extraction while seeding -> tooltip shows badges, Stop Seeding promotes to Extracted
            task.torrent_verified = True
            task.torrent_extracted = True
            task.status = resolve_post_process_status(task, is_seeding=True)
            self.assertEqual(task.status, "Seeding")
            tip = format_torrent_tooltip(task)
            self.assertIn("Piece-verified", tip)
            self.assertIn("Extracted", tip)

            self.assertTrue(engine.stop_seeding(task))
            self.assertEqual(task.status, "Extracted")
            engine.shutdown()




class TestBuild49PauseFixAndInspectorAPIs(unittest.TestCase):
    """Build #49 regressions: paused torrents never auto-resume + qBittorrent inspector APIs."""

    def _make_rich_lt(self):
        class _RichHandle(_FakeHandle):
            def __init__(self, session, params):
                super().__init__(session, params)
                self._status.flags = getattr(params, "flags", 0)
                self._status.pieces = [True, True, False, False]
                self._status.num_pieces = 4
                self._status.active_time = 120
                self._status.seeding_time = 10
                self._status.save_path = getattr(params, "save_path", "")
                self._status.sequential_download = False
                self._status.super_seeding = False
                self._trackers = [
                    {"url": "udp://tracker.opentrackr.org:1337/announce", "tier": 0, "verified": True, "message": "", "endpoints": []}
                ]
                self._peers = [
                    SimpleNamespace(
                        ip=("198.51.100.7", 51413),
                        client=b"qBittorrent/5.0.0",
                        flags=0,
                        progress=0.75,
                        down_speed=512_000,
                        up_speed=64_000,
                        total_download=2_000_000,
                        total_upload=500_000,
                        connection_type=0,
                    )
                ]
                self._web_seeds = ["https://mirror.example.org/ubuntu.iso"]
                self._file_priorities = [4, 4]
                self._dl_limit = -1
                self._ul_limit = -1
                self.reannounce_calls = 0
                self.recheck_calls = 0
                self.connected_peers = []
                self.moved_to = None

            def pause(self):
                self._status.paused = True
                self._status.flags |= _RichLT.torrent_flags.paused

            def resume(self):
                self._status.paused = False
                self._status.flags &= ~_RichLT.torrent_flags.paused

            def set_flags(self, flag):
                super().set_flags(flag)
                self._status.flags |= flag
                if flag & _RichLT.torrent_flags.paused:
                    self._status.paused = True

            def unset_flags(self, flag):
                super().unset_flags(flag)
                self._status.flags &= ~flag
                if flag & _RichLT.torrent_flags.paused:
                    self._status.paused = False

            def trackers(self):
                return list(self._trackers)

            def add_tracker(self, entry):
                self._trackers.append(entry)

            def replace_trackers(self, entries):
                self._trackers = list(entries)

            def force_reannounce(self, *args, **kwargs):
                self.reannounce_calls += 1

            def force_recheck(self):
                self.recheck_calls += 1

            def get_peer_info(self):
                return list(self._peers)

            def connect_peer(self, ep):
                self.connected_peers.append(ep)

            def url_seeds(self):
                return list(self._web_seeds)

            def add_url_seed(self, url):
                if url not in self._web_seeds:
                    self._web_seeds.append(url)

            def remove_url_seed(self, url):
                if url in self._web_seeds:
                    self._web_seeds.remove(url)

            def file_priorities(self):
                return list(self._file_priorities)

            def file_priority(self, idx, prio):
                if 0 <= idx < len(self._file_priorities):
                    self._file_priorities[idx] = prio

            def file_progress(self, *args, **kwargs):
                return [50_000_000, 10_000_000]

            def set_download_limit(self, limit):
                self._dl_limit = limit

            def download_limit(self):
                return self._dl_limit

            def set_upload_limit(self, limit):
                self._ul_limit = limit

            def upload_limit(self):
                return self._ul_limit

            def set_sequential_download(self, enabled):
                self._status.sequential_download = bool(enabled)

            def super_seeding(self, enabled):
                self._status.super_seeding = bool(enabled)

            def move_storage(self, new_dir):
                self.moved_to = new_dir
                self._status.save_path = new_dir

            def torrent_file(self):
                files = SimpleNamespace(
                    num_files=lambda: 2,
                    file_path=lambda i: ["iso/ubuntu.iso", "iso/README.txt"][i],
                    file_size=lambda i: [90_000_000, 10_000_000][i],
                )
                return SimpleNamespace(
                    files=lambda: files,
                    num_pieces=lambda: 4,
                    piece_length=lambda: 262144,
                    total_size=lambda: 100_000_000,
                    creation_date=lambda: 1700000000,
                    creator=lambda: "BrassForkTest",
                    comment=lambda: "Unit test torrent",
                    priv=lambda: False,
                )

        class _RichSession(_FakeSession):
            def __init__(self, settings):
                super().__init__(settings)
                self.ip_filter_obj = None

            def add_torrent(self, params):
                h = _RichHandle(self, params)
                self.handles.append(h)
                return h

            def set_ip_filter(self, flt):
                self.ip_filter_obj = flt

        class _FakeIpFilter:
            def __init__(self):
                self.rules = []

            def add_rule(self, start, end, flags):
                self.rules.append((start, end, flags))

        class _RichLT(_FakeLibtorrent):
            session = _RichSession
            ip_filter = _FakeIpFilter

            class torrent_flags:
                paused = 1 << 4
                auto_managed = 1 << 5
                disable_pex = 1 << 7
                sequential_download = 1 << 10
                super_seeding = 1 << 12

            def parse_magnet_uri(self, uri):
                # Mirror libtorrent 2.x default: auto_managed is ON by default!
                return SimpleNamespace(
                    uri=uri,
                    save_path="",
                    ti=None,
                    flags=self.torrent_flags.auto_managed,
                )

            def make_magnet_uri(self, handle):
                return f"magnet:?xt=urn:btih:{handle.info_hash()}"

        return _RichLT()

    def _make_task(self, tmp):
        return SimpleNamespace(
            uid="b49-1",
            backend_type="torrent",
            link="magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
            save_dir=tmp,
            filename="Ubuntu ISO",
            status="Queued",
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
            pause_flag=False,
            cancel_flag=False,
        )

    def test_paused_torrent_strips_auto_managed_and_never_auto_resumes(self):
        with tempfile.TemporaryDirectory() as tmp:
            lt = self._make_rich_lt()
            engine = TorrentEngine(state_dir=tmp, lt_module=lt)
            task = self._make_task(tmp)

            # Start task: auto_managed MUST be stripped even though parse_magnet_uri set it
            self.assertTrue(engine.start_task(task))
            h = engine._handles[task.uid]
            self.assertEqual(h._status.flags & lt.torrent_flags.auto_managed, 0)
            self.assertFalse(task.pause_flag)

            # Pause task: sets pause_flag, unsets auto_managed, sets paused flag
            engine.pause_task(task)
            self.assertTrue(task.pause_flag)
            self.assertEqual(task.status, "Paused")
            self.assertTrue(h._status.paused)
            self.assertTrue(bool(h.flags_unset & lt.torrent_flags.auto_managed))
            self.assertTrue(bool(h.flags_set & lt.torrent_flags.paused))

            # Simulate rogue external unpause (e.g. stale auto_manage tick) while task.pause_flag is True
            h._status.paused = False
            h._status.flags &= ~lt.torrent_flags.paused
            engine.poll_tasks([task])
            self.assertTrue(h._status.paused, "poll_tasks must defensively re-pause when task.pause_flag is True")
            self.assertEqual(task.status, "Paused")

            # Explicit resume via start_task clears pause_flag and unpauses cleanly
            self.assertTrue(engine.start_task(task))
            self.assertFalse(task.pause_flag)
            self.assertFalse(h._status.paused)
            engine.shutdown()

    def test_qbittorrent_inspector_engine_apis_and_helpers(self):
        import torrent_inspector as ti

        # Pure formatting helpers
        self.assertEqual(ti.format_bytes_human(0), "0 B")
        self.assertIn("MB", ti.format_bytes_human(5 * 1024 * 1024))
        self.assertIn("KB/s", ti.format_speed_human(256 * 1024))
        self.assertEqual(ti.format_duration_human(3665), "1h 1m")
        self.assertEqual(ti.priority_to_label(0), "Do Not Download")
        self.assertEqual(ti.priority_to_label(4), "Normal")
        self.assertEqual(ti.priority_to_label(7), "Maximum")

        with tempfile.TemporaryDirectory() as tmp:
            lt = self._make_rich_lt()
            engine = TorrentEngine(state_dir=tmp, lt_module=lt)
            task = self._make_task(tmp)
            self.assertTrue(engine.start_task(task))
            h = engine._handles[task.uid]

            # Details snapshot
            details = engine.get_torrent_details(task)
            self.assertIsNotNone(details)
            self.assertEqual(details["num_pieces"], 4)
            self.assertEqual(len(details["trackers"]), 1)
            self.assertEqual(len(details["peers_list"]), 1)
            self.assertEqual(details["peers_list"][0]["ip"], "198.51.100.7")
            self.assertEqual(len(details["files"]), 2)
            self.assertEqual(details["web_seeds"], ["https://mirror.example.org/ubuntu.iso"])

            # Trackers add/remove/reannounce/recheck
            self.assertEqual(engine.add_trackers(task, ["https://tracker.example.net/announce"]), 1)
            self.assertEqual(len(h._trackers), 2)
            self.assertEqual(engine.remove_trackers(task, ["https://tracker.example.net/announce"]), 1)
            self.assertEqual(len(h._trackers), 1)
            self.assertTrue(engine.force_reannounce(task))
            self.assertGreaterEqual(h.reannounce_calls, 2)
            self.assertTrue(engine.force_recheck(task))
            self.assertEqual(h.recheck_calls, 1)

            # File priorities + speed limits + flags
            self.assertTrue(engine.set_file_priorities(task, {1: 0}))
            self.assertEqual(h._file_priorities[1], 0)
            self.assertTrue(engine.set_torrent_download_limit(task, 500))
            self.assertEqual(h._dl_limit, 500 * 1024)
            self.assertTrue(engine.set_torrent_upload_limit(task, 0))
            self.assertEqual(h._ul_limit, 0)
            self.assertTrue(engine.set_sequential_download(task, True))
            self.assertTrue(bool(h._status.flags & lt.torrent_flags.sequential_download))
            self.assertTrue(engine.set_super_seeding(task, True))
            self.assertTrue(bool(h._status.flags & lt.torrent_flags.super_seeding))

            # Peers add + IP ban
            self.assertEqual(engine.add_peers(task, ["203.0.113.5:6881", "bad-entry"]), 1)
            self.assertEqual(h.connected_peers, [("203.0.113.5", 6881)])
            self.assertTrue(engine.ban_peer("198.51.100.7"))
            self.assertIn("198.51.100.7", engine._banned_ips)

            # Web seeds + magnet + move storage
            self.assertTrue(engine.add_web_seed(task, "https://cdn2.example.org/ubuntu.iso"))
            self.assertIn("https://cdn2.example.org/ubuntu.iso", h._web_seeds)
            self.assertTrue(engine.remove_web_seed(task, "https://cdn2.example.org/ubuntu.iso"))
            self.assertNotIn("https://cdn2.example.org/ubuntu.iso", h._web_seeds)
            self.assertTrue(engine.get_magnet_uri(task).startswith("magnet:?xt=urn:btih:"))

            new_dir = os.path.join(tmp, "moved")
            self.assertTrue(engine.move_torrent_storage(task, new_dir))
            self.assertEqual(h.moved_to, new_dir)
            self.assertEqual(task.save_dir, new_dir)
            engine.shutdown()




class TestBuild50PauseHardeningFolderCleanupAndGraph(unittest.TestCase):
    """Build #50 regressions: libtorrent 2.x non-int torrent_flags_t pause, folder deletion, and SwarmHistoryBuffer."""

    def test_libtorrent2_non_int_flags_object_never_auto_resumes(self):
        from torrent_engine import _flag_is_set, _clear_flag, _set_flag

        class _FlagObj:
            """Mimics Boost.Python libtorrent 2.x torrent_flags_t (supports &, |, ~, bool, NOT int())."""
            def __init__(self, v):
                self._v = int(v)
            def __and__(self, o):
                return _FlagObj(self._v & (o._v if isinstance(o, _FlagObj) else int(o)))
            def __or__(self, o):
                return _FlagObj(self._v | (o._v if isinstance(o, _FlagObj) else int(o)))
            def __invert__(self):
                return _FlagObj(~self._v & 0xFFFF)
            def __bool__(self):
                return self._v != 0
            def __int__(self):
                raise TypeError("libtorrent 2.x torrent_flags_t is not convertible to int")

        PAUSED = _FlagObj(1 << 4)
        AUTO = _FlagObj(1 << 5)

        f0 = AUTO
        self.assertTrue(_flag_is_set(f0, AUTO))
        self.assertFalse(_flag_is_set(f0, PAUSED))
        f1 = _clear_flag(f0, AUTO)
        self.assertFalse(_flag_is_set(f1, AUTO))
        f2 = _set_flag(f1, PAUSED)
        self.assertTrue(_flag_is_set(f2, PAUSED))

        # Now test live TorrentEngine with a handle that has NO .paused attribute (libtorrent 2.x)
        class _LT2Status:
            def __init__(self):
                self.name = "LT2 Test"
                self.progress = 0.25
                self.download_payload_rate = 1_048_576
                self.upload_payload_rate = 0
                self.total_wanted_done = 2500
                self.total_wanted = 10000
                self.num_peers = 5
                self.num_seeds = 2
                self.all_time_download = 2500
                self.all_time_upload = 0
                self.is_seeding = False
                self.has_metadata = True
                self.need_save_resume = True
                self.info_hash = "abcdef0123456789abcdef0123456789abcdef01"
                self.flags = AUTO

        class _LT2Handle(_FakeHandle):
            def __init__(self, session, params):
                super().__init__(session, params)
                self._status = _LT2Status()
                self._status.flags = getattr(params, "flags", AUTO)
                self.pause_calls = 0
            def pause(self):
                self.pause_calls += 1
                self._status.flags = _set_flag(self._status.flags, PAUSED)
                self._status.download_payload_rate = 0
            def resume(self):
                self._status.flags = _clear_flag(self._status.flags, PAUSED)
            def set_flags(self, flag):
                self._status.flags = _set_flag(self._status.flags, flag)
            def unset_flags(self, flag):
                self._status.flags = _clear_flag(self._status.flags, flag)

        class _LT2Session(_FakeSession):
            def add_torrent(self, params):
                h = _LT2Handle(self, params)
                self.handles.append(h)
                return h

        class _LT2(_FakeLibtorrent):
            session = _LT2Session
            class torrent_flags:
                paused = PAUSED
                auto_managed = AUTO
                disable_pex = _FlagObj(1 << 7)
            def parse_magnet_uri(self, uri):
                return SimpleNamespace(uri=uri, save_path="", ti=None, flags=AUTO)

        with tempfile.TemporaryDirectory() as tmp:
            lt2 = _LT2()
            eng = TorrentEngine(state_dir=tmp, lt_module=lt2)
            task = SimpleNamespace(
                uid="lt2-1", backend_type="torrent",
                link="magnet:?xt=urn:btih:abcdef0123456789abcdef0123456789abcdef01",
                save_dir=tmp, base_save_dir=tmp, filename="LT2 Test", status="Queued",
                progress=0.0, speed=0.0, upload_speed=0.0, downloaded_bytes=0, total_bytes=0,
                peers=0, seeds=0, ratio=0.0, info_hash="", selected_files=None,
                pause_flag=False, cancel_flag=False,
            )
            self.assertTrue(eng.start_task(task))
            h = eng._handles["lt2-1"]
            self.assertFalse(_flag_is_set(h._status.flags, AUTO))

            # Pause it
            eng.pause_task(task)
            self.assertIn("lt2-1", eng._paused_uids)
            self.assertTrue(eng._is_handle_paused(h._status))
            self.assertEqual(task.status, "Paused")

            # Simulate libtorrent rogue auto-unpause AND clearing pause_flag externally? No, pause_flag stays True, handle unpauses
            h._status.flags = AUTO
            h._status.download_payload_rate = 500_000
            eng.poll_tasks([task])
            self.assertTrue(eng._is_handle_paused(h._status))
            self.assertFalse(_flag_is_set(h._status.flags, AUTO))
            self.assertEqual(task.status, "Paused")
            self.assertEqual(task.speed, 0.0)
            eng.shutdown()

    def test_cleanup_empty_task_folder_deletes_created_subfolder_and_protects_base(self):
        from torrent_engine import cleanup_empty_task_folder
        with tempfile.TemporaryDirectory() as base:
            sub = os.path.join(base, "MyGame")
            nested = os.path.join(sub, "subdir")
            os.makedirs(nested, exist_ok=True)
            # Empty nested dir + empty MyGame folder -> both removed, base preserved
            self.assertTrue(cleanup_empty_task_folder(sub, base))
            self.assertFalse(os.path.exists(sub))
            self.assertTrue(os.path.isdir(base))

            # Non-empty folder is NOT deleted
            sub2 = os.path.join(base, "KeepMe")
            os.makedirs(sub2, exist_ok=True)
            with open(os.path.join(sub2, "keep.txt"), "w") as f:
                f.write("data")
            self.assertFalse(cleanup_empty_task_folder(sub2, base))
            self.assertTrue(os.path.isdir(sub2))

            # Base folder itself is NEVER deleted
            self.assertFalse(cleanup_empty_task_folder(base, base))
            self.assertTrue(os.path.isdir(base))

    def test_swarm_history_buffer_and_layout_preset_torrent_details_dock(self):
        import torrent_inspector as ti
        import layout_manager as lm

        buf = ti.SwarmHistoryBuffer(max_points=10)
        for i in range(15):
            buf.record("u1", i * 1024 * 1024, (i % 3) * 512 * 1024, seeds=i, peers=i * 2)
        samples = buf.get_samples("u1")
        self.assertEqual(len(samples), 10)
        self.assertEqual(samples[-1]["seeds"], 14.0)
        self.assertEqual(samples[-1]["peers"], 28.0)

        self.assertIn("torrent_details", lm.PANEL_IDS)
        for name, spec in lm.LAYOUT_PRESETS.items():
            self.assertEqual(spec["areas"]["torrent_details"], "bottom", f"{name} missing bottom torrent_details")
            self.assertIn(("controls", "torrent_details", "vertical"), spec["splits"], f"{name} missing controls/torrent_details split")
            self.assertFalse(spec["visible"]["torrent_details"])




class TestBuild53LongPauseResumeFix(unittest.TestCase):
    def test_pending_resume_after_long_pause_is_not_clobbered_and_wakes_trackers(self):
        """Regression for Build #53: pausing a torrent, polling repeatedly, then queuing
        status='Pending' & pause_flag=False must NOT be stomped back to 'Paused' by poll_tasks
        before download_manager calls start_task(), and start_task() must clear errors, unset
        paused/stop_when_ready flags, resume, and force tracker/DHT reannounce."""
        class _FlagsObj:
            def __init__(self, v):
                self._v = int(v)
            def __and__(self, other):
                ov = other._v if isinstance(other, _FlagsObj) else int(other)
                return _FlagsObj(self._v & ov)
            def __or__(self, other):
                ov = other._v if isinstance(other, _FlagsObj) else int(other)
                return _FlagsObj(self._v | ov)
            def __invert__(self):
                return _FlagsObj(~self._v & 0xFFFF)
            def __bool__(self):
                return self._v != 0

        class _FakeTFlags:
            auto_managed = _FlagsObj(0x20)
            paused = _FlagsObj(0x01)
            stop_when_ready = _FlagsObj(0x40)
            upload_mode = _FlagsObj(0x80)

        class _FakeLT:
            torrent_flags = _FakeTFlags

        class _FakeHandle:
            def __init__(self):
                self.flags = _FlagsObj(0)
                self.paused_bool = False
                self.cleared_error = 0
                self.resumed = 0
                self.reannounced = 0
                self.dht_announced = 0
            def is_valid(self):
                return True
            def set_flags(self, f):
                self.flags = self.flags | f
            def unset_flags(self, f):
                self.flags = self.flags & (~f)
            def auto_managed(self, on):
                if on:
                    self.set_flags(_FakeTFlags.auto_managed)
                else:
                    self.unset_flags(_FakeTFlags.auto_managed)
            def pause(self):
                self.paused_bool = True
                self.set_flags(_FakeTFlags.paused)
            def clear_error(self):
                self.cleared_error += 1
            def resume(self):
                self.paused_bool = False
                self.unset_flags(_FakeTFlags.paused)
                self.resumed += 1
            def force_reannounce(self):
                self.reannounced += 1
            def force_dht_announce(self):
                self.dht_announced += 1
            def save_resume_data(self):
                pass
            def status(self):
                return SimpleNamespace(
                    progress=0.42,
                    download_payload_rate=0.0 if self.paused_bool else 2_000_000.0,
                    upload_payload_rate=0.0,
                    total_wanted_done=420,
                    total_wanted=1000,
                    num_peers=0 if self.paused_bool else 12,
                    num_seeds=0 if self.paused_bool else 5,
                    all_time_download=420,
                    all_time_upload=0,
                    info_hash="a" * 40,
                    name="Ubuntu.iso",
                    paused=self.paused_bool,
                    flags=self.flags,
                    is_seeding=False,
                    has_metadata=True,
                )

        eng = TorrentEngine()
        eng._lt = _FakeLT
        eng._session = object()
        eng.ensure_started = lambda: None
        h = _FakeHandle()
        task = SimpleNamespace(
            uid="tor-long-pause",
            backend_type="torrent",
            status="Downloading",
            pause_flag=False,
            cancel_flag=False,
            speed=2.0,
            upload_speed=0.0,
            progress=42.0,
            downloaded_bytes=420,
            total_bytes=1000,
            peers=12,
            seeds=5,
            ratio=0.0,
            info_hash="a" * 40,
            filename="Ubuntu.iso",
            error_message="",
        )
        eng._handles[task.uid] = h
        eng._tasks_by_uid[task.uid] = task

        # 1. Pause and simulate being paused for a long time (many polls + stale stop_when_ready)
        eng.pause_task(task)
        h.set_flags(_FakeTFlags.stop_when_ready)
        for _ in range(10):
            eng.poll_tasks([task])
            self.assertEqual(task.status, "Paused")
            self.assertTrue(h.paused_bool)

        # 2. User clicks Start / Resume -> UI sets pause_flag=False and status="Pending"
        task.pause_flag = False
        task.status = "Pending"

        # 3. download_manager() ALWAYS calls poll_tasks() BEFORE start_task()!
        eng.poll_tasks([task])
        self.assertEqual(task.status, "Pending", "poll_tasks must NOT stomp Pending back to Paused")
        self.assertNotIn(task.uid, eng._paused_uids)

        # 4. download_manager() now dispatches start_task(task)
        ok = eng.start_task(task)
        self.assertTrue(ok)
        self.assertEqual(task.status, "Downloading")
        self.assertFalse(h.paused_bool)
        self.assertEqual(h.cleared_error, 1)
        self.assertEqual(h.resumed, 1)
        self.assertEqual(h.reannounced, 1)
        self.assertEqual(h.dht_announced, 1)
        self.assertFalse(bool(h.flags & _FakeTFlags.stop_when_ready))

        # 5. Subsequent poll keeps it Downloading
        eng.poll_tasks([task])
        self.assertEqual(task.status, "Downloading")


if __name__ == "__main__":
    unittest.main()
