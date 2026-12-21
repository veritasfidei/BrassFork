<div align="center">
  <img src="BrassFork.png" alt="BrassFork Logo" width="110" />
  <h1>BrassFork</h1>
  <p>A desktop BitTorrent client and download manager forked from <a href="https://github.com/billysams21/SilverSpoon">SilverSpoon</a>, with native support for <code>.torrent</code> files, <code>magnet:</code> links, direct HTTP/HTTPS downloads, and file hosts like FuckingFast, DataNodes, FileKeeper, and BZZHR.</p>
  <p>
    <a href="https://github.com/veritasfidei/BrassFork/releases">
      <img src="https://img.shields.io/badge/release-v1.0.4.1-d4a24c?style=for-the-badge" alt="Release v1.0.4" />
    </a>
    <a href="LICENSE">
      <img src="https://img.shields.io/badge/license-GPL--3.0-22c55e?style=for-the-badge" alt="License GPL-3.0" />
    </a>
    <img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux-1f6feb?style=for-the-badge" alt="Platform Windows | Linux" />
    <img src="https://img.shields.io/badge/built%20with-PyQt6-8b5cf6?style=for-the-badge" alt="Built with PyQt6" />
  </p>
</div>

<p align="center">
  <img src="assets/screenshots/brassfork_main.jpg" alt="BrassFork main window with Torrent Details panel" width="100%" />
</p>

## What It Does

### BitTorrent
- Supports `magnet:` links and `.torrent` files via `libtorrent >= 2.1.3`, downloaded on demand into your user folder when you first use BitTorrent or enable it in **File → Settings → BitTorrent**.
- Includes a dockable **Torrent Details** panel (`General`, `Graph`, `Trackers`, `Peers`, `Content`, `HTTP Sources`) with a piece map, per-file priority and skip controls, sequential download, **Prioritize Start and End (Media Preview)**, super-seeding, and per-torrent speed limits.
- Individual Torrent Details tabs and the Pieces Bar can be detached into standalone floating windows via right-click, drag-to-detach, or **View → Layout → Panels → Torrent Panels**.
- Supports VPN / network interface binding (`bind_interface`), forced MSE/PE encryption, SOCKS5/HTTP proxies (with authentication and DNS-leak protection), anonymous mode, configurable seeding limits, and Windows `.torrent` / `magnet:` file associations.

### Native BitTorrent Client (`libtorrent >= 2.1.3`)
- **Slim On-Demand Install**: `libtorrent` is never bundled in the installer. Paste a `magnet:` link, open a `.torrent` file, or visit **File → Settings → BitTorrent** to download and verify it automatically from PyPI into your user folder.
- **Privacy & Security Hardening**: VPN / network interface kill-switch binding (`bind_interface`) with a live status pill, forced MSE/PE transport encryption, SOCKS5/HTTP proxy support (with authentication and DNS-leak prevention enabled by default), anonymous mode, Windows default-app registration (`.torrent` & `magnet:`), single-instance authenticated loopback IPC, and strict path-traversal/symlink/ADS guards.
- **Queue & Post-Processing Integration**: Displays inline swarm stats (`peers/seeds`, upload speed, ratio tooltips) with zero extra columns, includes a multi-file **Torrent File Picker**, configurable seeding limits, right-click **Stop Seeding**, **Copy Info Hash**, and safe **Remove & Delete Files…**, and plugs directly into BrassFork's integrity verification and nested 7-Zip extraction pipeline.

### Direct & File-Host Downloads (SilverSpoon Heritage)
- Keeps full support for **FuckingFast**, **DataNodes**, **FileKeeper**, **BZZHR**, and other hosts supported by SilverSpoon, along with an off-screen Cloudflare Turnstile solver using Chrome for Testing.
- Multi-connection HTTP/HTTPS downloads with pause/resume, speed limits, scheduling, and automatic or manual 7-Zip / WinRAR extraction.
- Built-in **Verify Integrity** (right-click any finished download or folder, or enable auto-verify in Settings) to check archive headers, torrent piece/file integrity, and 7-Zip CRC streams without extracting, with one-click re-download for bad parts.

<p align="center">
  <img src="assets/screenshots/brassfork_modular_panels.jpg" alt="BrassFork with detached floating Torrent Trackers, Content, and Graph panels" width="100%" />
</p>

### Queue, Layouts & Themes
- Right-click the queue header to customize up to 18 columns (including Seeds, Peers, Up Speed, Ratio, Uploaded, Availability, Tracker, Save Path, Added On, Completed On, and Info Hash).
- Live queue search, status filters (`All`, `Active`, `Done`, `Errors`), a toggleable **Completed** divider, folder collapse/expand controls, and a **Download Queue Manager** (**Manage Queue**) for reordering folders and parts.
- Four built-in layouts under **View → Layout**, drag-and-drop panel rearrangement (`Ctrl+Shift+L`), and pop-out windows for any panel.
- Built-in **Theme Studio** (**View → Theme → Theme Studio...**) with live color previews, Dark/Light presets, four button styles, custom wallpapers, and drop-in JSON/QSS themes in `~/.silverspoon_themes/`.
- Optional **Close to System Tray**, per-item or global **Auto-Start on Launch**, and automatic import of existing SilverSpoon settings and history.

<table>
  <tr>
    <td align="center" width="50%">
      <img src="assets/screenshots/theme_studio_basic.png" alt="Theme Studio Basic Controls" width="100%" />
      <p><sub><b>Theme Studio</b>: Live accent matching, Quick Moods, and tint/opacity controls</sub></p>
    </td>
    <td align="center" width="50%">
      <img src="assets/screenshots/theme_studio_button_styles.png" alt="Theme Studio Button Styles" width="100%" />
      <p><sub><b>Button Styles</b>: Flat, Soft Gradient, Jewel Gradient, and Glass Outline</sub></p>
    </td>
  </tr>
</table>

<p align="center">
  <img src="assets/screenshots/appearance_layout_setup.png" alt="Appearance and Layout Setup" width="82%" />
</p>

<p align="center">
  <img src="assets/screenshots/vespers_twilight_command_center.jpg" alt="BrassFork widescreen layout with Vespers Twilight theme" width="100%" />
</p>

### Background Mode, Auto-Start & Silent Updates
- **Close to System Tray**: Optional setting in **File → Settings** so closing the window hides BrassFork to the tray and keeps downloads running in the background.
- **Auto-Start on Launch**: Right-click individual downloads or folders to auto-start them on boot, or enable global auto-start in Settings.
- **Silent Updates & SilverSpoon Migration**: **Help → Check for Updates...** checks GitHub Releases over verified HTTPS hosts and updates BrassFork silently in the background. Existing SilverSpoon settings (`~/.silverspoon_settings.json`) and queue history (`~/.silverspoon_history.json`) are imported automatically.

---


## Installation

### Windows Installer
Download **BrassFork-1.0.4-Setup.exe** from the [Releases](https://github.com/veritasfidei/BrassFork/releases) page and run it. On first launch, BrassFork will prompt to download Chrome for Testing into your user folder for file-host solving.

### Build From Source (Windows)
Clone or download the repository and run **`build_exe.bat`**. It sets up a local `.venv`, installs `requirements.txt` and `pyinstaller`, and builds `dist\BrassFork`.

### Run From Source (Windows / Linux)
```bash
git clone [https://github.com/veritasfidei/BrassFork.git](https://github.com/veritasfidei/BrassFork.git)
cd BrassFork
pip install -r requirements.txt
python pyqt_downloader.py
```

## Credits & License
Forked from [SilverSpoon](https://github.com/billysams21/SilverSpoon) by [billysams21](https://github.com/billysams21). See [CHANGELOG.md](CHANGELOG.md) for the full version history.

Licensed under the [GNU General Public License v3.0](LICENSE).
