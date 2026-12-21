# Changelog

All notable changes to **BrassFork** (and its upstream **SilverSpoon** foundation by **billysams21**) are documented in this file.

## [BrassFork v1.0.4.1] - 2026-12-21

### Fixed
* **HTTP Delete & Empty Folder Cleanup (`pyqt_downloader.py`, `torrent_engine.py`)**: Deleting active or queued HTTP downloads with **Also delete downloaded files from disk** checked now cleans up the file, `.segments` state file, and empty task folder reliably after active worker file handles close, instead of failing silently on Windows file locks. Also fixed BitTorrent subfolder cleanup on removal.
* **Background Chromium Taskbar Visibility (`cf_turnstile.py`)**: Switched Win32 taskbar hiding to match BrassFork's tracked Chromium PIDs directly with short startup polling and post-navigation re-checks, preventing the off-screen solver window from lingering in the Windows taskbar.
* **Concurrent CAPTCHA Solver Stability (`cf_turnstile.py`)**: Kept error teardown and profile-lock release inside the solver browser lock, terminated the browser job object cleanly on teardown, added brief pacing between back-to-back warm solves, and added an automatic one-shot retry on transient browser errors so queued parts do not fail in pairs.
* **Windows Metadata & Defender False-Positive Hardening (`version_info.txt`, `BrassFork.iss`, `build_exe.bat`, `torrent_engine.py`, `cf_turnstile.py`)**: Added proper Windows executable/installer version metadata (`BrassFork`), disabled UPX/solid installer compression, and removed hidden PowerShell process-kill calls.

## [BrassFork v1.0.4] - 2026-12-20

### Added
* **Torrent Details Panel & Detachable Torrent Panels (`torrent_inspector.py`, `layout_manager.py`)**: Dockable bottom **Torrent Details** panel (`General`, `Graph`, `Trackers`, `Peers`, `Content`, `HTTP Sources`) with a piece-map bar, per-file priority/skip controls, sequential download, **Prioritize Start and End (Media Preview)**, super-seeding, and per-torrent speed limits. Individual tabs and the Pieces Bar can be popped out as standalone panels via right-click, drag-to-detach, or **View → Layout → Panels → Torrent Panels**.
* **Customizable Queue Columns**: Right-click the Download Queue header to toggle 18 columns (core columns plus Seeds, Peers, Up Speed, Ratio, Uploaded, Availability, Tracker, Save Path, Added On, Completed On, Info Hash), with a BitTorrent setting to show BitTorrent columns by default.
* **Queue Folder Collapse/Expand Controls**: Added **Start download folders collapsed by default** (checked by default) in **File → Settings**, **Collapse** and **Expand** actions in Action Controls and queue item context menus, and **Collapse All** / **Expand All** in the `Filename / Folder` column header right-click menu.
* **Auto-Start & Layout Options**: Added **Start downloads automatically when added** (checked by default) in **File → Settings**, plus an opt-in **Include Torrent Details panel in built-in layouts by default** setting and BitTorrent setup wizard options.
* **Tooltips**: Added tooltips across Torrent Details controls, **File → Settings**, Action Controls, the Queue toolbar, the Ingest card, and Theme Studio.

### Changed
* **Theme Switching Performance & Memory**: Folded title-bar menu QSS into the app stylesheet, deferred building secondary Torrent Details tabs until opened, added bounded wallpaper byte/pixmap caches with direct-to-target decode and partial-rect painting, and cached queue status colors while keeping the 140 ms cross-fade transition.
* **Theme Studio Manage-Tab Staging**: Staged duplicate, rename, and delete operations in **Manage Themes** so disk changes only commit on **Apply / Save**.
* **Appearance & Layout Setup**: Layout preset cards and thumbnails only include the bottom Torrent Details bar when enabled in BitTorrent settings, with tightened vertical card padding.
* **Disk I/O & Shutdown**: Switched libtorrent disk I/O to bounded 8 MiB queued POSIX I/O and added immediate Turnstile browser/job termination on exit.

### Fixed
* **BitTorrent Pause, Resume & Seeding**: Stripped `auto_managed` on pause and fixed libtorrent 2.x flag handling so paused torrents do not auto-resume, pending resumes after long pauses wake trackers cleanly, and `is_task_seeding()` does not misreport paused handles.
* **Startup, UI & Concurrency**: Fixed PyQt6 `QPixmap`/`QBuffer` compatibility, queue child-item hashing, unescaped `&` characters in rich-text headers/labels, async wallpaper decode pending state, thread-safe locking on theme/QSS caches, `BitTorrentSetupDialog` signal cleanup on close, minimized-window restore (`IsIconic`), and empty download folder cleanup on removal.
* **HTTP & Turnstile Cancellation**: Made Cloudflare Turnstile wait loops interruptible so pausing or canceling during challenge resolution stops promptly.

## [BrassFork v1.0.3] - 2026-12-20

### Rebrand & Positioning
* **All-in-One Download Manager & BitTorrent Client**: BrassFork has evolved beyond its original single-purpose file-host roots into a unified, all-purpose desktop download manager and native BitTorrent client—combining `magnet:` and `.torrent` downloads, multi-connection direct HTTP/HTTPS downloads, and full bulk file-host support (**DataNodes**, **FileKeeper**, **FuckingFast**, **BZZHR**, and more) in a single customizable interface.

### Added
* **Native BitTorrent Engine (`torrent_engine.py`, `download_backends.py`, `libtorrent_installer.py`)**: Full native BitTorrent support powered by on-demand `libtorrent >= 2.1.3` installed from PyPI into `%LOCALAPPDATA%\BrassFork\extensions\` (never bundled in the slim executable or installer).
* **BitTorrent Privacy, VPN & Network Hardening**:
  * Network/VPN interface kill-switch binding (`bind_interface`) with a live status indicator pill (detecting active bound interfaces and authenticated SOCKS5/HTTP proxies).
  * Forced MSE/PE transport encryption (`required` by default), SOCKS5/HTTP proxy support (`socks5`, `socks5_pw`, `http`, `http_pw`) with DNS-leak prevention (`proxy_hostnames`, `proxy_peer_connections`, `proxy_tracker_connections`), and anonymous mode.
  * Single-instance authenticated loopback IPC for instant `.torrent` file and `magnet:` URI handoff from browsers or Explorer, plus Windows HKCU default-app registration (also integrated into `BrassFork.iss`).
  * Multi-file **Torrent File Selection Dialog** (`TorrentFileSelectionDialog`) for inspecting and choosing files before starting a `.torrent`.
* **Fair-Share Seeding, Swarm Telemetry & Post-Processing Harmony**:
  * Defaults to a **1.00 (1:1)** fair-share seeding ratio (configurable in **File → Settings → BitTorrent**, preserving explicit `0.00` to stop immediately).
  * Displays inline swarm stats (`peers/seeds`, upload speed, and rich ratio tooltips) with zero extra queue columns.
  * Adds right-click **Stop Seeding**, **Copy Info Hash**, and themed **Remove & Delete Files…** confirmation with strict save-directory containment checks.
  * Connects completed and seeding torrents directly to **Verify Integrity** (trusting BitTorrent SHA-1/SHA-256 piece hashes + on-disk payload verification) and symlink-safe nested **7-Zip extraction** (with Zip Slip protection and `-aos` seeding-safe extraction).
* **Developer Options Toolkit & Support Diagnostics (`DeveloperOptionsDialog`)**:
  * Accessible via **About BrassFork → Right-Click → Developer Options…** with on-demand launchers for setup and triggered dialogs, live runtime/RAM diagnostics, and internal build tracking displayed in both **About BrassFork** and **Developer Options**.
  * One-click **Copy Diagnostics**, **Copy Crash Log**, **Copy App Log (Last 200 Lines)**, **Copy Full Support Bundle**, and **Open Crash Log** actions, plus automatic 2 MB startup size capping on `~/.silverspoon_crash.log`.
* **One-Click Windows Source Builder (`build_exe.bat`)**: Double-clicking `build_exe.bat` on a fresh Windows checkout now switches to the repo directory, automatically bootstraps `.venv` via `uv` (preferring Python 3.12) or Python 3, installs `requirements.txt` and `pyinstaller`, and compiles the slim `dist\BrassFork` distribution.

### Security, Performance & Reliability Hardening
* **Auto-Updater & Wheel Installer Security (`update_logic.py`, `libtorrent_installer.py`, `pyqt_downloader.py`)**: Enforced HTTPS + GitHub/PyPI host allowlists with redirect validation and credential rejection, `Content-Length` verification, atomic `.tmp`/staging swaps with safe rollback preservation, constant-time `hmac.compare_digest` SHA-256 & IPC token checks, POSIX symlink + NTFS Alternate Data Stream (`:`) + `os.path.realpath` Zip-Slip guards, and oversized/malformed IPC payload rejection.
* **Archive Extraction Hardening (`extraction.py`)**: Added Windows NTFS reparse-point (`0x0400`) and symlink skipping during recursive archive discovery, plus NTFS ADS colon blocking in `validate_entry_paths()`.
* **Dialog & Context-Menu Memory Hygiene (`title_bar.py`, `pyqt_downloader.py`)**: Added deterministic modal and `QMenu` disposal (`dispose_dialog`, `_release_resources`), weakref-safe resize helper cleanup, cached 18×18 dialog title-bar icons, and menu-owned `QAction`s so RAM stays flat across repeated dialog opens.
* **Crash Recovery & Lifecycle Polish**:
  * Normalized persisted `"Seeding"` tasks on unclean crash recovery (`DownloadTask.from_dict`), guarded `load_history()` per-item so a single malformed entry never wipes the queue, and deep-merged nested `panel_visibility` in `load_settings()`.
  * Fixed `DeveloperOptionsDialog` first-boot flag reset keys (`first_launch_setup_done`, `theme_studio_intro_seen`), decoupled `SettingsDialog`'s `LibtorrentInstallWorker` lifecycle from dialog teardown, protected terminal/post-process torrent statuses in `poll_tasks()` and `_check_seeding_limit()`, and ensured all timers and active extractions terminate cleanly on exit.
  * Fixed missing imports (`urllib.request`, `tempfile`, `importlib.util`, `math`), `providers.py` no-redirect recursion, and `TorrentDownloadBackend.is_task_seeding()`.

### Extras
* **Live Telemetry Seasonal Runner (Easter Egg, `telemetry_runner.py`)**: When no downloads are active, click inside the **Live Telemetry** speed graph card and press any arrow key to launch a hidden retro side-scrolling runner right inside the telemetry card—featuring a Snowman and falling snow in December, and a Medieval Knight under clouds and stars the rest of the year (`Up` to jump, `Down` to duck/fast-fall, `Left`/`Right` to move, `M` to mute retro sound effects, `Esc` to exit; automatically tucks away the instant a download starts).

## [BrassFork v1.0.2.3] - 2026-12-19

### Added
* **Theme Studio (`theme_editor.py`, View → Theme → Theme Studio...)**: Interactive on-the-fly theme editor featuring a simplified **Basic** tab (Dark/Light tone toggle, single Primary Accent auto-harmony, Dark/Light adaptive Quick Moods, selectable Button Styles — Flat, Soft Gradient, Jewel Gradient, Glass Outline — with smart auto-population, background tint/scrim and glass sliders, and 3 bundled neutral wallpapers in `themes/wallpapers/`), real-time live color-picker preview across **Basic** and **Advanced** controls, a one-time **Introducing Theme Studio** boot modal, and a **Manage Themes** tab (built-in themes pinned at top, `Ctrl`/`Shift` multi-select to duplicate, rename, or delete custom themes).

### Performance & Fixes
* **Instant Theme Switching**: Eliminated remaining theme-switch UI hangs by stripping global `QWidget` font-layout invalidation from runtime QSS, skipping redundant `QPalette` cascades on same-tone switches, pre-scaling wallpapers off the UI thread, and replacing blocking DWM window screenshots with a zero-capture cross-fade veil.
* **Open Themes Folder Fix**: Pointed **View → Theme → Open Themes Folder...** directly to the user's personal `~/.silverspoon_themes/` directory.

## [BrassFork v1.0.2.2_01] (Security Hotfix) - 2026-12-19

### Security Hotfix
* **Playwright Chromium Auto-Updater & Boot Integrity Check (`chromium_updater.py`)**: Keeps BrassFork's Chromium browser continuously patched against security vulnerabilities by checking Google's official Chrome for Testing Stable feed on boot, periodically while running in the tray, and via **Help → Check for Updates** (with strict HTTPS/host allowlisting and zip-slip extraction protection).
* **Zero-Interruption Staging**: New Chromium builds download and extract silently into `%LOCALAPPDATA%\BrassFork\playwright-chromium\staging\` and activate immediately only when idle; if any download or browser session is active, the atomic swap defers cleanly to the next boot.
* **First-Boot Setup / Repair Prompt & Lightweight Installer**: Verifies BrassFork's own Chromium folder integrity on every boot (`chrome.exe`, `chrome.dll`, `resources.pak`, `icudtl.dat`, and recorded binary size) and opens a themed **Playwright Chromium Setup / Repair** modal if missing or damaged—eliminating the need to bundle `playwright-chromium` inside the Windows installer.

## [BrassFork v1.0.2.2] - 2026-12-19

### Added
* **Download Queue Manager (`queue_manager.py`)**: Full macro (archive folder) and micro (individual file/part) drag-and-drop queue ordering, Up/Down/Top/Bottom nudge buttons, interactively resizable columns with full-name tooltips, **Default (Active + Smallest First)** auto-sort (plus Smallest, Largest, and Natural Name modes), **Revert Changes**, and **Reset to Auto-Sort**—accessible from the Queue toolbar (**Manage Queue**), Queue right-click menu, and **File → Manage Queue Order...**.
* **Pop-Out Modular Windows & Interactive Resize**: Right-click any panel (or double-click its `⋮⋮` handle in Customize Mode) to pop it out as an independent themed floating window that preserves its size, supports 8-way edge/corner resizing plus right-click **Resize Window** mode, remembers floating dimensions, and docks cleanly back on close.
* **Unified Themed Modals & Translucent Menus**: Applied BrassFork's themed gradient title bar, unbroken outer border overlay, dimmed black backdrop, and slow `420ms` fade-out across **Welcome**, **Appearance & Layout Setup**, **Settings**, **Download Scheduler**, **Queue Manager**, **Contributing Guide**, and **About BrassFork**; added translucent fade-in and a lighter dim overlay for top dropdown menus (**File**, **View**, **Help**, **About**).

### Fixed
* **Queue Toolbar Persistence**: Fixed `_capture_layout_state` checking `.isVisible()` instead of `not .isHidden()`, which could accidentally hide the Download Queue toolbar when saving state while hidden or closing to tray.
* **First-Boot Dialog Ordering**: Chained **Welcome** → **Appearance & Layout Setup** sequentially on first launch instead of firing overlapping timers.

## [BrassFork v1.0.2.1] - 2026-12-19

### UI & Polish
* **Verified Downloads Stay in Completed (`Completed ✓`)**: Verified downloads and folders now display a **`Completed ✓`** badge with a hover tooltip (`"Archive integrity verified — file size, headers, and CRC passed with no errors."`) and remain neatly grouped under the **Completed** divider and **Done** filter pill.
* **Silent Background Auto-Updater (`veritasfidei/BrassFork`)**: Rewrote `Check for Updates...` to check `veritasfidei/BrassFork` GitHub Releases, silently download the latest `BrassFork-*-Setup.exe` in the background (without cluttering your download queue), install silently via Inno Setup, and relaunch BrassFork automatically.
* **Help Menu & Full Rebrand Cleanup**: Removed deprecated `Contact Us` link, pointed `Help -> GitHub Repository` directly to `veritasfidei/BrassFork`, and scrubbed remaining SilverSpoon user-facing strings (keeping upstream credits in About BrassFork).
* **Version & Docs Sync**: Updated application version (`v1.0.2.1`), About BrassFork dialog, GitHub update repo (`veritasfidei/BrassFork`), `CHANGELOG.md`, `BrassFork.iss`, and `README.md`.

## [BrassFork v1.0.2] - 2026-12-19

### New Features
* **Archive Integrity Verification (`integrity.py`)**: Added right-click **Verify Integrity** on any completed file or folder, plus an optional **File -> Settings -> Auto-verify archive integrity after download** toggle (off by default).
  * **Phase 1 (Fast Structural Check)**: Checks every part individually for missing/0-byte files, truncated downloads (size mismatch), HTML error pages masquerading as archives, corrupt ZIP central directories, and RAR4/RAR5 block-header CRC errors.
  * **Phase 2 (Full CRC Stream Test)**: Runs `7z.exe t` (or installed 7-Zip/WinRAR) with live progress without extracting anything to disk.
  * **One-Click Recovery**: Corrupt parts are flagged **Corrupt** with the exact failure reason and a **Re-download Corrupt Files** button that removes and re-queues only the broken parts.

## [BrassFork v1.0.1] - 2026-12-18

### New Features
* **Custom Frameless Integrated Title Bar (`title_bar.py`)**: Replaced the default Windows title bar with a sleek 34 px GitHub Desktop–style unified bar combining the BrassFork icon, integrated `File` / `View` / `Help` / `About` menus, draggable empty space with native Windows Aero Snap, 8-direction edge/corner resizing, and custom vector Minimize / Maximize-Restore / Close controls painted over a soft theme-matched gradient that updates live with every theme.

## [BrassFork v1.0.0] - 2026-12-18
*Forked from [SilverSpoon v1.6.0](https://github.com/billysams21/SilverSpoon) by **billysams21**, licensed under GNU GPLv3.*

### Rebrand & Identity
* **BrassFork Rebrand**: Established BrassFork v1.0.0 with a custom flat minimalist antique-brass fork application icon (`BrassFork.ico` / `BrassFork.png`), updated About dialog crediting **billysams21** and the SilverSpoon project, removed donation links, and retained the GNU GPLv3 license.

### New Features
* **Custom Theme Engine (`View -> Theme`)**: Added a JSON + optional QSS drop-in theme system supporting custom backgrounds with readability scrims, dynamic theme reloading, and an **Open Themes Folder...** shortcut. Theme selection was moved exclusively to the `View` menu (removed from `File -> Settings`).
* **Bundled Flagship Themes**: Included **Sanctuary Nocturne** (bespoke nocturnal watercolor backdrop, smoked-glass cards, antique-brass accents, >14.5:1 primary text contrast) and **Vespers Twilight**.
* **Modular Click-and-Drag Layout System (`View -> Layout`)**: Overhauled the UI into dockable panels (`Ingest & Links`, `Live Telemetry`, `Action Controls`) around a central Download Queue hero canvas with live search and `All` / `Active` / `Done` / `Errors` filter pills. Includes 4 presets (**Modern Sidebar**, **Classic Bento**, **Command Center**, **Compact Focus**) plus **Customize Layout (Drag & Drop)** (`Ctrl+Shift+L`) with persistent custom layout saving.
* **First-Launch Appearance & Layout Setup**: Added a visual first-launch setup dialog (also accessible anytime via `View -> Appearance & Layout Setup...`) featuring theme palette swatches, wireframe layout thumbnails, queue organization toggle, and live previews.
* **Separate Completed Downloads Divider**: Added a toggleable `─── COMPLETED (N) ───` divider (available in `View -> Layout` and in the Appearance & Layout Setup dialog) that keeps finished batches collapsed below active downloads across every layout.
* **Close to System Tray (Background Mode)**: Added `File -> Settings -> Close to system tray (run in background)` so clicking the window's `X` button hides BrassFork to the system tray and keeps downloads running, while minimizing still minimizes normally to the taskbar. Includes live speed tooltips and tray controls (`Show BrassFork`, `Start / Resume`, `Pause All`, `Exit BrassFork`).
* **Per-Download & Global Boot Auto-Start**: Added a right-click **Auto-Start on Launch** toggle (persisted per task/folder in history) plus `File -> Settings -> Auto-start downloads on launch (smallest folder first)`, which orders unfinished folders from smallest total folder size to largest while preserving part order inside each folder.
* **Windows Installer Script (`BrassFork.iss`)**: Included an Inno Setup script to package `dist\BrassFork` into a standard `BrassFork-1.0.0-Setup.exe` installer.

### Fixes & Reliability Improvements
* **Chromium Turnstile Solver Hardening**: Suppressed Chromium's "Chrome did not shut down correctly" restore popup, enforced single-instance browser process-tree cleanup (`taskkill /F /T /PID`), hid off-screen solver windows from the Windows taskbar via properly typed 64-bit Win32 `ctypes` calls, closed stray popup tabs, and added 15-second idle auto-close.
* **Crash & Startup Stability**: Fixed pre-show `resizeDocks()` timing, Qt6 dock title-bar widget lifecycles, `LiveSpeedGraph` height constraint conflicts, and added silent crash logging (`~/.silverspoon_crash.log` via `faulthandler` and `sys.excepthook`) with a persistent "Don't warn me again" option on fatal error dialogs.

---

## Upstream SilverSpoon History (by billysams21)

## [v1.6.0] - 2026-10-17

### New Features
* **BZZHR (`bzzhr.to`) Support**: BZZHR links get through the site's Cloudflare check with the built-in solver (the browser pops up only if the check needs a click), then download with the direct downloader: multiple connections and resume. Uploads bzzhr only serves to visitors from the uploader's site (e.g. SteamRIP) are reopened with that site as the referrer, as a click there would. BZZHR links carry no file name, so the name the server sends is used (and kept across restarts) instead of the link's ID.
* **Multi-Connection Downloads**: Direct links (FileKeeper and any plain download URL) are fetched over several parallel connections when the server supports it — 4 by default, set under `File -> Settings -> Connections per Download` (1 turns it off). Each connection writes its own part straight into one file (sparse on Windows, so there's no slow pre-allocation or merge step), idle connections take over half of a slower one's remaining work, and progress is saved beside the file so pause and app restarts resume every part where it stopped. Hosts that refuse extra connections are handled by carrying on with fewer; the global bandwidth limit now also applies to direct downloads.
* **FileKeeper (`filekeeper.net`) Support**: FileKeeper links are resolved automatically over plain HTTP (no browser): SilverSpoon waits out the host's countdown, requests the direct link the way the page's "Free download" button does, and downloads it with resume/pause/progress. A fresh link is fetched every time a download starts or resumes, so expired links don't get stuck; files that need a CAPTCHA or password fail with a clear message.
* **Extraction Progress Bar**: Auto-extraction and "Extract Now" show live progress in the task and batch rows (a violet bar, so it reads differently from a download). Folders with several archives are weighted by unpacked size so the bar moves evenly.
* **Skip Already-Extracted Archives**: Before auto-extracting, SilverSpoon checks the archive contents against the folder. If every file is already there with the right size (extracted earlier, outside the app, or before the history was reset), the batch is simply marked **Extracted** instead of being unpacked again. A partial or interrupted extraction is still redone.
* **Cancel Extraction**: **Cancel** (or Delete) on an extracting task stops the extractor and marks it **Extract Cancelled**; auto-extract won't restart it, and **Extract Now** can resume it later.
* **Re-extract Confirmation**: **Extract Now** on a batch that's already extracted asks before overwriting the existing files.
* **General Direct-URL Downloads**: Any link whose host isn't a Cloudflare/Turnstile provider (FuckingFast, DataNodes) now downloads straight over HTTP with resume/pause/progress — the queue is no longer limited to those providers. FuckingFast and DataNodes links still go through the Turnstile solver.
* **Single Instance**: Opening SilverSpoon while it's already running shows a notice instead of starting a second copy that could corrupt the shared queue and partial files. Scheduled wake launches exit silently if the app is already open.
* **Linux Browser Detection**: The Turnstile solver finds Playwright's Chromium on Linux (current `chrome-linux64` / `chrome-linux-arm64` and older `chrome-linux` layouts) and falls back to system Chrome, Chromium, Brave or Edge.

### Fixes & Improvements
* **CAPTCHA Browser Stays Out of the Way**: The browser that solves Cloudflare checks for FuckingFast and DataNodes now runs off-screen instead of popping up for every link. If a check needs a human click, the window comes to the front, the task shows **Waiting for you to solve CAPTCHA** and you get an extra 90 seconds; it hides again once the check passes. `File -> Settings -> Show the CAPTCHA browser window` keeps it visible.
* **DataNodes Downloads Fixed**: DataNodes changed its download page to a two-step flow ("Continue to Download", then Turnstile, "Free Download", a countdown and "Start Download"); links were timing out on every attempt. The solver now follows the new flow and no longer lets its own browser start downloading the file. A Turnstile that never passes is reported as a CAPTCHA Timeout, like FuckingFast.
* **Updates download in the queue (no more crash):** The auto-updater no longer uses a separate modal downloader (which could crash mid-download on large releases). A new version is now added to your normal download queue — start it when you like, and pause/resume it like any other download; it saves to your Save-To folder. When it finishes, choose **Install now** (restart) or **Install on next open**; a deferred update is offered again the next time you launch. Update downloads skip the Cloudflare/CAPTCHA step and are never auto-extracted.
* **Solver No Longer Spawns Endless Browsers**: A failed link resolution now tears the browser down instead of leaving a broken one to be reused, so Chromium no longer keeps re-spawning without ever reaching the download page; CAPTCHA timeouts are no longer auto-retried.
* **Safe Filenames for Direct Links**: Direct links with a query string (signed CDN URLs, `?id=` links) no longer produce file names Windows can't create, and a port or user name in a FuckingFast/DataNodes link no longer skips the solver.
* **Batch Status While Extracting**: A batch that's extracting now shows **Extracting...** instead of falling back to **Queued**.
* **Status Pill Overflow**: The STATUS tag no longer overflows into the PROGRESS column for long statuses (e.g. "Solving CAPTCHA...") — it's clamped to its column and elided.
* **Release CI**: Fixed the Windows build workflow so it actually produces and attaches the release `.zip` (added `contents: write` permission; resolve bundled Chromium via Playwright's own path instead of a fragile glob; verify the bundle before zipping).

## [v1.5.1] - 2026-08-22

### New Features
* **DataNodes (`datanodes.to`) Provider Support**: Added native support for downloading from `datanodes.to` links. SilverSpoon automatically bypasses Cloudflare Turnstile, handles the countdown sequence, and captures direct CDN download links with resume and chunk streaming support.
* **Smart URL & Filename Decoding**: Added automatic percent-encoding unquoting to ensure downloaded files and batch folder suggestions have clean, readable names across all supported providers.

### Fixes & Improvements
* **Build Size Reduction**: Excluded unused packages (`cv2`, `numpy`, `matplotlib`, `scipy`, `pandas`, `torch`, `PIL`, `PyQt6.QtPdf`, etc.) and pruned unnecessary Chromium locales and background service binaries, saving ~187 MB uncompressed.
* **Build Process Safety**: Added automatic termination of active instances in `build_exe.bat` to prevent file-locking permissions errors during PyInstaller compilation.

## [v1.5.0] - 2026-08-21

### New Features
* **Bento Grid UI & Dual Theme Engine**: Redesigned the application layout with a clean industrial Bento Card interface and introduced full Dark and Light theme support (switchable via `View -> Theme`), complete with bundled high-contrast checkbox and radio assets.
* **Live Speed Graph**: Added an interactive rolling download speed graph widget inside the Live Status card that renders real-time bandwidth metrics with smooth antialiased gradients.
* **Download Scheduler**: Added a `File -> Download Scheduler` dialog to define download windows (repeating weekly on chosen days, or a one-off date; windows may cross midnight) with clear 12-hour AM/PM time pickers. Individual tasks can also be scheduled via right-click **Schedule download at specific interval**. Includes a dedicated "Remove Schedule" button, date/day validation guards, Windows wake timers, and keep-awake power management.
* **Armed Schedule Indicator**: Added a compact, theme-aware mini clock indicator to the Live Status header that displays the active schedule details on hover and opens the scheduler dialog on click.

### Fixes & Improvements
* **Smart Clipboard Link Extractor**: Pasting from clipboard now automatically parses rich HTML data to extract valid `http` download links from formatted webpage tables or text selections.
* **Smart Startup Queue Folding**: Completed and extracted download batches are now collapsed by default when opening the application, keeping the active queue clean and organized.
* **Build & Packaging**: Updated the PyInstaller build configuration to bundle `theme_assets/` and added GitHub Actions CI workflows for automated headless test execution and code compilation.



## [v1.4.0] - 2026-08-03

### New Features
* **Bundled Playwright Chromium**: The application now ships with a bundled version of Playwright Chromium for the CAPTCHA solver to function.
* **Auto-Retry Failed Downloads**: Added an "Automatically retry failed downloads" option in Settings that will transparently requeue a failed or timed-out download up to 3 times before giving up.
* **Custom CAPTCHA Timeout**: Added a new setting to explicitly define how long the background browser should wait for a Cloudflare Turnstile token before timing out (defaults to 10 seconds).
* **Open Folder**: Added an "Open Folder" action to the right-click context menu to quickly launch the download directory in your system's file explorer.
* **Bandwidth Limiter**: Added a new setting to cap global download speed, letting you reserve network bandwidth for other applications.
* **CAPTCHA Solver Integration**: Replaced cloudscraper with a automated Chromium browser (but sometimes you need to check the box) to solve Cloudflare Turnstile challenges invisibly. 
* **Inline Progress Bars**: Download progress bars are now painted behind the filename and folder text directly within the tree view.
* **Manual Extraction**: Added an "Extract Now" option to the right-click context menu, allowing you to trigger archive extraction manually on selected batches.

### Fixes & Improvements
* **Resume Paused Stability**: Fixed a bug where a task could become stuck in a "Pausing..." state if the application was closed during a transition, and allowed "CAPTCHA Timeout" states to properly resume via the Start button.
* **Stable Speed & ETA**: Replaced per-chunk speed swings with a 3-second rolling average, yielding much more accurate ETA calculations for files and batches.
* **Smart Folder Names**: Improved the default folder naming logic when adding new links, automatically trimming out generic fitgirl prefixes.

## [v1.3.0] - 2026-07-17

### New Features
* **Auto-Updater**: Implemented a built-in automatic updater for Windows executables that seamlessly downloads, replaces the binary, and restarts the application.
* **VPN Warning Dialog**: Added a welcome dialog to warn users about aggressive Cloudflare blocking of known VPN IPs, which can cause persistent download failures.
* **Smart Default Save Directory**: The default save location now automatically detects and falls back to the user's "Downloads" folder on Windows (or the current directory otherwise).
* **Reset Settings**: Added a "Reset Defaults" button in the Settings menu to easily revert all configurations (including UI sizes and warning dialog visibility) to their factory defaults.
* **Spacebar Toggle**: You can now conveniently toggle pause and resume for selected downloads using the `Space` key.

### Fixes & Improvements
* **Directory Creation Stability**: Improved error handling when creating save directories during downloads, preventing crashes if the path is invalid or restricted.

## [v1.2.1] - 2026-07-16

### New Features
* **Cross-Platform Extraction**: Added extraction support for Linux and macOS (`/usr/bin/7z` / `p7zip`) alongside Windows (`7-Zip`/`WinRAR`).
* **Context Menu & Keyboard Shortcuts**: Added a right-click context menu to the download table and handy keyboard shortcuts for starting (`S`), pausing (`P`), cancelling (`C`), retrying (`R`), redownloading (`F`), and deleting (`Delete`/`Backspace`) tasks.
* **Force Redownload**: Added a "Force Redownload" button/action to easily delete an existing downloaded file and restart the task from scratch.
* **Error Diagnostics & Logging**: Added descriptive hover tooltips (`HTTP status codes`, timeouts, disconnection reasons) on errored tasks, background error logging (`~/.silverspoon.log`), and a dedicated "Copy Error Details" button for easy troubleshooting.
* **License**: Added the `GNU General Public License v3.0` (`GPLv3`).

## [v1.2.0] - 2026-07-15

### New Features
* **Persistent Download History**: Automatically saves and restores your task queue, progress, and folder groupings across sessions.
* **Grouped Batch Folders**: Replaced the flat table with a collapsible tree view. Downloads are automatically grouped by batch, showing aggregated progress, speed, and ETA for the entire folder.
* **Live Speed & ETAs**: Added a real-time global download speed tracker and estimated time remaining (ETA) for individual files and entire batches.
* **Customizable UI**: Interactive, resizable columns that save their state so your layout is preserved across app restarts.
* **Paste from Clipboard**: Added a dedicated button to paste links safely as unstyled plain text.
* **Task & File Deletion**: Added a "Delete" button and keyboard shortcut support (`Delete`/`Backspace`) to remove tasks, complete with an option to permanently delete associated physical downloaded files.
* **Retry Action**: Added a dedicated "Retry Error" button to quickly restart failed downloads.

### Changes
* **Improved Selection Logic**: Added `Shift/Ctrl+Click` highlighting support and visually moved the selection column to the far left.
* **Extractor Thread Safety**: Fixed race conditions that could cause extraction threads to overlap when multiple batches finish or are loaded from history.
* **UI Polish**: Removed dotted focus boxes when clicking cells for a cleaner, modern look.


## [v1.1.0] - 2026-07-05

### New Features
* **Top Menu Bar**: Added a new top menu bar for easier navigation and quick access to tools.
* **Persistent Settings**: Added a Settings page (`File -> Settings`) with persistent configurations for your Base Save Directory, Max Concurrent Downloads, and Auto-extract preference.
* **Import Links**: You can now import links directly from `.txt` files via the File menu.
* **Batch Folder Prompt**: Automatically groups main game parts and optional files into the exact same folder when adding links, keeping your downloads perfectly organized.
* **Help Menu**: Added a Help menu containing quick links to the GitHub Repository, Contact Us (Issues), a Contributing Guide, and an About page.

### Changes
* **Action Buttons**: Consolidated 'Start' and 'Resume' into a single, smarter action button for a cleaner interface.