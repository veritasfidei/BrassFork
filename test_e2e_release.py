"""End-to-end release verification & packaging smoke suite (Task 9 / Build #44)."""

import os
import re
import tempfile
import unittest
from types import SimpleNamespace

import download_backends as db
import extraction
import integrity
import libtorrent_installer as lti
import providers
import torrent_engine as te
from test_torrent_engine import _FakeLibtorrent

HERE = os.path.dirname(os.path.abspath(__file__))


class _MiniHandle:
    def __init__(self, name="Pack.Release"):
        self._valid = True
        self._status = SimpleNamespace(
            progress=0.5,
            download_rate=2 * 1024 * 1024,
            upload_rate=512 * 1024,
            num_peers=12,
            num_seeds=4,
            is_seeding=False,
            paused=False,
            total_done=500_000,
            total_wanted=1_000_000,
            all_time_download=500_000,
            all_time_upload=100_000,
            state=3,
            name=name,
            errc=SimpleNamespace(value=lambda: 0, message=lambda: ""),
        )

    def is_valid(self):
        return self._valid

    def status(self):
        return self._status

    def pause(self):
        self._status.paused = True

    def resume(self):
        self._status.paused = False

    def save_resume_data(self, flags=0):
        pass

    def set_flags(self, flags):
        pass

    def unset_flags(self, flags):
        pass

    def info_hash(self):
        return "a" * 40


class _MiniSession:
    def __init__(self, settings=None):
        self.settings = dict(settings or {})
        self.handles = []

    def apply_settings(self, s):
        self.settings.update(s)

    def add_torrent(self, params):
        h = _MiniHandle()
        self.handles.append(h)
        return h

    def remove_torrent(self, h, flags=0):
        h._valid = False

    def pop_alerts(self):
        return []

    def pause(self):
        pass

    def abort(self):
        return SimpleNamespace()


class _MiniLT:
    class torrent_flags:
        paused = 1
        auto_managed = 2
        disable_pex = 4

    class save_resume_flags_t:
        flush_disk_cache = 1
        save_info_dict = 2

    class session_flags_t:
        delete_files = 1

    class settings_pack:
        pe_forced = 0
        pe_enabled = 1
        pe_disabled = 2
        proxy_type_t = SimpleNamespace(
            none=0, socks5=1, socks5_pw=2, http=3, http_pw=4
        )

    def session(self, settings=None):
        return _MiniSession(settings)

    def parse_magnet_uri(self, uri):
        return SimpleNamespace(save_path="", flags=0, name="Pack.Release")


class TestTask9EndToEndRelease(unittest.TestCase):
    def test_mixed_http_torrent_verify_extract_seeding_and_shutdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Create a nested archive inside the torrent save dir
            pack_dir = os.path.join(tmp, "Pack.Release")
            os.makedirs(pack_dir)
            arc_file = os.path.join(pack_dir, "game.part01.rar")
            with open(arc_file, "wb") as fh:
                fh.write(b"Rar!\x1a\x07\x01\x00" + b"0" * 64)

            eng = te.TorrentEngine(state_dir=os.path.join(tmp, "state"), lt_module=_FakeLibtorrent())
            reg = db.BackendRegistry(
                http_backend=db.HttpDownloadBackend(),
                torrent_backend=db.TorrentDownloadBackend(engine=eng),
            )

            http_task = SimpleNamespace(
                uid="http1",
                url="https://example.com/file.zip",
                backend_type="http",
                status="Queued",
                cancel_flag=False,
                pause_flag=False,
            )
            tor_task = SimpleNamespace(
                uid="tor1",
                url="magnet:?xt=urn:btih:" + "a" * 40 + "&dn=Pack.Release",
                backend_type="torrent",
                folder_name="Pack.Release",
                filename="Pack.Release",
                save_dir=tmp,
                status="Queued",
                progress=0.0,
                speed=0.0,
                upload_speed=0.0,
                peers=0,
                seeds=0,
                ratio=0.0,
                total_size=1_000_000,
                downloaded_bytes=0,
                info_hash="a" * 40,
                torrent_verified=False,
                torrent_extracted=False,
                post_process_note="",
                cancel_flag=False,
                pause_flag=False,
            )

            self.assertFalse(reg.is_task_seeding(http_task))
            self.assertTrue(eng.start_task(tor_task))

            # Transition torrent to Seeding (ratio 0.3 < default 1.0)
            h = eng._handles[tor_task.uid]
            h._status.progress = 1.0
            h._status.is_seeding = True
            h._status.total_done = 1_000_000
            h._status.all_time_download = 1_000_000
            h._status.all_time_upload = 300_000
            reg.poll_all([http_task, tor_task])
            self.assertEqual(tor_task.status, "Seeding")
            self.assertTrue(reg.is_task_seeding(tor_task))
            self.assertFalse(reg.is_task_seeding(http_task))

            # Verify payload on disk via integrity.py
            tor_task.downloaded_bytes = 1_000_000
            ver = integrity.verify_torrent_payload(tor_task)
            self.assertTrue(ver["ok"], ver)
            tor_task.torrent_verified = True

            # Discover nested archive volume and verify Zip Slip guard
            vols = extraction.discover_archive_volumes(tmp, recursive=True, max_depth=3)
            self.assertEqual([os.path.basename(v) for v in vols], ["game.part01.rar"])
            self.assertEqual(extraction.validate_entry_paths([("safe/out.bin", 10)], tmp), [])
            self.assertTrue(extraction.validate_entry_paths([("../escape.exe", 10)], tmp))

            # Mark extracted while still seeding -> poll_all must preserve Seeding
            tor_task.torrent_extracted = True
            tor_task.status = te.resolve_post_process_status(tor_task, is_seeding=True)
            self.assertEqual(tor_task.status, "Seeding")

            # Stop seeding -> promotes to Extracted (keeping files on disk)
            self.assertTrue(reg.stop_seeding(tor_task))
            self.assertEqual(tor_task.status, "Extracted")
            self.assertTrue(os.path.isfile(arc_file))
            reg.shutdown_all()

    def test_vpn_indicator_reads_bind_interface_and_auth_proxies(self):
        s_ok = te.compute_vpn_indicator_state(
            {"bind_interface": "Mullvad", "proxy_type": "socks5_pw", "proxy_host": "127.0.0.1", "proxy_port": 1080},
            active_interfaces=[("Mullvad", "10.64.0.1")],
        )
        self.assertTrue(s_ok["visible"])
        self.assertEqual(s_ok["level"], "ok")
        self.assertIn("Mullvad", s_ok["text"])
        self.assertIn("SOCKS5", s_ok["tooltip"])

        s_proxy = te.compute_vpn_indicator_state(
            {"bind_interface": "", "proxy_type": "http_pw", "proxy_host": "proxy.local", "proxy_port": 8080},
            active_interfaces=[],
        )
        self.assertTrue(s_proxy["visible"])
        self.assertEqual(s_proxy["level"], "info")
        self.assertEqual(s_proxy["text"], "Proxy: HTTP")

    def test_libtorrent_installer_and_providers_imports_clean(self):
        self.assertTrue(hasattr(lti, "urllib"))
        self.assertTrue(hasattr(lti, "tempfile"))
        self.assertTrue(hasattr(lti.importlib, "util"))
        handler = providers._make_no_redirect_handler()
        self.assertIsNotNone(handler)
        self.assertIsNone(handler.redirect_request(None, None, 302, "", {}, "https://x"))

    def test_build_installer_version_parity_and_easter_egg_compliance(self):
        with open(os.path.join(HERE, "pyqt_downloader.py"), "r", encoding="utf-8") as f:
            pq = f.read()
        m_ver = re.search(r'^CURRENT_VERSION\s*=\s*"v([^"]+)"', pq, re.M)
        m_bld = re.search(r"^INTERNAL_BUILD_NUMBER\s*=\s*(\d+)", pq, re.M)
        self.assertIsNotNone(m_ver)
        self.assertIsNotNone(m_bld)
        ver = m_ver.group(1)
        self.assertGreaterEqual(int(m_bld.group(1)), 44)

        with open(os.path.join(HERE, "BrassFork.iss"), "r", encoding="utf-8") as f:
            iss = f.read()
        self.assertIn(f'#define MyAppVersion "{ver}"', iss)
        self.assertIn("ChangesAssociations=yes", iss)
        self.assertIn('Subkey: "Software\\Classes\\magnet"; ValueType: string; ValueName: ""; ValueData: "URL:Magnet Protocol"; Flags: uninsdeletekey', iss)

        with open(os.path.join(HERE, "build_exe.bat"), "r", encoding="utf-8") as f:
            bat = f.read()
        self.assertIn("--optimize 2", bat)
        self.assertIn('--exclude-module "libtorrent"', bat)
        self.assertIn('cd /d "%~dp0"', bat)
        self.assertIn(r"%VENV_DIR%\Scripts\python.exe", bat)
        self.assertIn("-r requirements.txt pyinstaller", bat)
        self.assertIn("-m PyInstaller", bat)
        self.assertNotIn("ms-playwright", bat)

        wf_path = os.path.join(HERE, ".github", "workflows", "build-exe.yml")
        with open(wf_path, "r", encoding="utf-8") as f:
            wf = f.read()
        self.assertIn("--optimize 2", wf)
        self.assertIn('--exclude-module "libtorrent"', wf)

        # README.md & CONTRIBUTING.md stay focused on core features; CHANGELOG.md & About carry full v1.0.3 notes
        secret_re = re.compile(r"telemetry_runner|snowman|knight|minigame|mini-game|easter.?egg|dino", re.I)
        for doc_name in ("README.md", "CONTRIBUTING.md"):
            with open(os.path.join(HERE, doc_name), "r", encoding="utf-8") as f:
                content = f.read()
            self.assertIsNone(secret_re.search(content), f"Easter egg should stay out of {doc_name}")
            if doc_name == "README.md":
                self.assertIn(ver, content, f"Version {ver} missing in {doc_name}")
                self.assertIn("all-in-one", content.lower())

        with open(os.path.join(HERE, "CHANGELOG.md"), "r", encoding="utf-8") as f:
            cl_content = f.read()
        self.assertIn(ver, cl_content, f"Version {ver} missing in CHANGELOG.md")
        self.assertIn("Live Telemetry Seasonal Runner", cl_content)

        about_start = pq.index("def show_about_dialog(self):")
        about_end = pq.index("def show_warning_dialog(self):", about_start)
        about_block = pq[about_start:about_end]
        self.assertIn("all-in-one", about_block.lower())



class TestStep10HardeningRegressions(unittest.TestCase):
    def test_update_url_allowlist(self):
        import update_logic
        self.assertTrue(update_logic.is_allowed_update_url("https://github.com/veritasfidei/BrassFork/releases/download/v1.0.3/BrassFork.zip"))
        self.assertTrue(update_logic.is_allowed_update_url("https://objects.githubusercontent.com/github-production-release-asset/foo.zip"))
        self.assertFalse(update_logic.is_allowed_update_url("http://github.com/veritasfidei/BrassFork/releases/download/v1.0.3/BrassFork.zip"))
        self.assertFalse(update_logic.is_allowed_update_url("https://evil.example.com/BrassFork.zip"))
        self.assertFalse(update_logic.is_allowed_update_url("https://user:pass@github.com/foo.zip"))

    def test_safe_extract_wheel_blocks_symlinks_and_ads(self):
        import zipfile
        with tempfile.TemporaryDirectory() as tmp:
            # 1. Symlink entry
            sym_whl = os.path.join(tmp, "sym.whl")
            with zipfile.ZipFile(sym_whl, "w") as zf:
                zi = zipfile.ZipInfo("evil_link")
                zi.external_attr = (0o120777 << 16)
                zf.writestr(zi, "/etc/passwd")
            with self.assertRaises(ValueError):
                lti.safe_extract_wheel(sym_whl, os.path.join(tmp, "out1"))

            # 2. NTFS ADS entry
            ads_whl = os.path.join(tmp, "ads.whl")
            with zipfile.ZipFile(ads_whl, "w") as zf:
                zf.writestr("libtorrent/mod.pyd:hidden", b"bad")
            with self.assertRaises(ValueError):
                lti.safe_extract_wheel(ads_whl, os.path.join(tmp, "out2"))

    def test_extraction_validate_entry_paths_blocks_ads(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = extraction.validate_entry_paths([("game/file.bin:ads", 10), ("game/ok.bin", 20)], tmp)
            self.assertEqual(bad, ["game/file.bin:ads"])

    def test_ipc_server_rejects_oversized_and_non_dict_payloads(self):
        import socket
        received = []
        with tempfile.TemporaryDirectory() as tmp:
            state_file = os.path.join(tmp, "ipc.json")
            srv = te.LoopbackIpcServer(on_sources=lambda s: received.extend(s), state_path=state_file)
            self.assertTrue(srv.start())
            try:
                # Non-dict JSON payload
                with socket.create_connection(("127.0.0.1", srv.port), timeout=2.0) as sock:
                    sock.sendall(b"[1, 2, 3]\n")
                    resp = sock.recv(64)
                self.assertIn(b"ERR", resp)

                # Oversized > 256KB payload
                with socket.create_connection(("127.0.0.1", srv.port), timeout=2.0) as sock:
                    sock.sendall(b"A" * (300 * 1024) + b"\n")
                    resp2 = sock.recv(64)
                self.assertIn(b"ERR", resp2)
                self.assertEqual(received, [])
            finally:
                srv.stop()

    def test_build_45_and_dev_reset_keys_and_seeding_recovery(self):
        with open(os.path.join(HERE, "pyqt_downloader.py"), "r", encoding="utf-8") as f:
            pq = f.read()
        m_bld = re.search(r"^INTERNAL_BUILD_NUMBER\s*=\s*(\d+)", pq, re.M)
        self.assertIsNotNone(m_bld)
        self.assertGreaterEqual(int(m_bld.group(1)), 67)
        self.assertIn("layout_manager.get_preset_description(", pq)
        self.assertIn("include_torrent_details=include_td", pq)
        self.assertIn('"start_folders_collapsed": True', pq)
        self.assertIn("self.start_folders_collapsed_checkbox", pq)
        self.assertIn('self.collapse_btn = QPushButton("Collapse")', pq)
        self.assertIn('self.expand_btn = QPushButton("Expand")', pq)
        self.assertIn("def collapse_all_folders(self):", pq)
        self.assertIn("def expand_all_folders(self):", pq)
        self.assertIn("logicalIndexAt(position.x())", pq)
        self.assertNotIn("inline swarm stats", pq)
        self.assertNotIn("fromImageInPlace", pq)
        self.assertIn("QIODevice.OpenModeFlag.ReadOnly", pq)
        self.assertIn("build_titlebar_menubar_qss", pq)
        self.assertIn("def _read_bg_file_bytes(", pq)
        self.assertIn("def _decode_wallpaper_to_target(", pq)
        self.assertIn("_BG_COMPOSITED_MAX_BYTES = 12 * 1024 * 1024", pq)
        self.assertIn("CompositionMode_Source", pq)
        self.assertIn("self._status_color_cache", pq)
        with open(os.path.join(HERE, "title_bar.py"), "r", encoding="utf-8") as tbf:
            tb_src = tbf.read()
        self.assertIn("def build_titlebar_menubar_qss(", tb_src)
        self.assertIn("def apply_theme_spec(self, spec: dict, apply_menubar_qss: bool = False):", tb_src)
        with open(os.path.join(HERE, "torrent_inspector.py"), "r", encoding="utf-8") as tif:
            ti_src = tif.read()
        self.assertIn("def _ensure_tab_built(self, panel_id: str)", ti_src)
        self.assertIn("self._tab_builders =", ti_src)
        self.assertIn("widget.reload_theme_background(async_load=True)", pq)
        self.assertIn("reset_stylesheet=(_LIVE_QSS_APPLY_COUNT >= 12)", pq)
        self.assertIn("duration_ms=140", pq)
        self.assertNotIn("def _commit_theme_switch(", pq)
        with open(os.path.join(HERE, "torrent_engine.py"), "r", encoding="utf-8") as tef2:
            te2_src = tef2.read()
        self.assertIn('"disk_io_write_mode": 0', te2_src)
        self.assertIn('"max_queued_disk_bytes": 8 * 1024 * 1024', te2_src)
        self.assertIn("posix_disk_io_constructor", te2_src)
        self.assertIn("not self._is_handle_paused(st)", te2_src)
        self.assertIn("def _atomic_write_json(", pq)
        self.assertIn("self.tree.setUniformRowHeights(True)", pq)
        self.assertIn("self._turnstile_solver.stop_immediate()", pq)
        self.assertIn("os._exit(0)", pq)
        with open(os.path.join(HERE, "theme_editor.py"), "r", encoding="utf-8") as tef:
            te_src = tef.read()
        self.assertIn("def theme_spec_fingerprint(", te_src)
        self.assertIn("def apply_staged_manage_ops_to_catalog(", te_src)
        self.assertIn("def commit_staged_manage_ops(", te_src)
        self.assertIn("def _has_design_changes(", te_src)
        self.assertIn('"auto_start_on_add": True', pq)
        self.assertIn("self.auto_start_add_checkbox", pq)
        self.assertIn("def _apply_bittorrent_wizard_choices(", pq)
        self.assertIn("self.include_td_checkbox.setVisible(True)", pq)
        self.assertIn("self.show_bt_cols_checkbox.setVisible(True)", pq)
        # Guard against missing top-level imports (like QThread) crashing startup
        import ast, builtins
        tree = ast.parse(pq)
        defined = set(dir(builtins))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    defined.add(a.asname or a.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                for a in node.names:
                    if a.name != "*":
                        defined.add(a.asname or a.name)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                defined.add(node.name)
            elif isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        defined.add(t.id)
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                for base in node.bases:
                    if isinstance(base, ast.Name):
                        self.assertIn(base.id, defined, f"Undefined class base {base.id} on {node.name}")
        self.assertIn("def clamp_progress(value) -> float:", pq)
        self.assertIn("def is_indeterminate_progress_status(", pq)
        self.assertIn("class _LibtorrentUninstallWorker(QThread):", pq)
        self.assertIn("self._progress_anim_timer = QTimer(self)", pq)
        self.assertIn("def _download_worker_body(self, task, my_token):", pq)
        self.assertIn("should_stop=stop_fn", pq)
        with open(os.path.join(HERE, "cf_turnstile.py"), "r", encoding="utf-8") as cf:
            cf_src = cf.read()
        self.assertIn("class SolverAborted", cf_src)
        self.assertIn("def _sleep_interruptible", cf_src)
        self.assertIn("class _Win32BrowserJob", cf_src)
        self.assertIn("def stop_immediate(self):", cf_src)
        self.assertNotIn("existing_set = set(existing_children)", pq)
        self.assertIn("existing_ids = {id(ch) for ch in existing_children}", pq)
        self.assertIn("StandalonePieceMapPanel", pq)
        self.assertIn("def _pop_out_torrent_subpanel", pq)
        self.assertIn("TORRENT_SUBPANEL_IDS", pq)
        self.assertIn("QUEUE_COLUMNS", pq)
        self.assertIn("def _show_queue_header_menu", pq)
        self.assertIn("show_bt_columns_by_default", pq)
        self.assertIn("show_bt_columns_checkbox", pq)
        self.assertIn("IsIconic(hwnd)", pq)
        self.assertIn('len(info.get("files") or []) >= 1', pq)
        self.assertIn("_sync_torrent_inspector_selection(clicked_item=item)", pq)
        self.assertIn("include_torrent_details_in_layouts", pq)
        self.assertIn("Prioritize Start and End (Media Preview)", pq)
        self.assertNotIn("Swarm & Speed", pq)
        with open(os.path.join(HERE, "torrent_inspector.py"), "r", encoding="utf-8") as tf:
            ti_src = tf.read()
        self.assertIn('"Graph"', ti_src)
        self.assertIn("Prioritize Start and End (Media Preview)", ti_src)
        self.assertNotIn("Swarm & Speed", ti_src)
        self.assertNotIn('"Speed & Peers"', ti_src)
        self.assertNotIn('"First & Last Pieces First"', ti_src)
        self.assertIn("class DetachableTabBar", ti_src)
        self.assertIn("class StandalonePieceMapPanel", ti_src)
        self.assertIn("pieces_popout_requested", ti_src)
        self.assertIn("tab_popout_requested", ti_src)
        self.assertTrue(os.path.isfile(os.path.join(HERE, "torrent_inspector.py")))
        self.assertIn("TorrentInspectorPanel", pq)
        self.assertIn("_sync_torrent_inspector_selection", pq)
        self.assertIn('CURRENT_VERSION = "v1.0.3"', pq)
        self.assertIn("def _copy_crash_log(self):", pq)
        self.assertIn("def _copy_support_bundle(self):", pq)
        self.assertIn('self.main_window.settings["first_launch_setup_done"] = False', pq)
        self.assertIn('self.main_window.settings["theme_studio_intro_seen"] = False', pq)
        self.assertNotIn("appearance_setup_completed", pq)
        self.assertNotIn("theme_studio_intro_shown", pq)
        self.assertIn('if task.status in ("Extracting...", "Verifying...", "Seeding"):', pq)

if __name__ == "__main__":
    unittest.main()
