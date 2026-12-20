<div align="center">
  <img src="BrassFork.png" alt="BrassFork Logo" width="110" />
  <h1>BrassFork</h1>
  <p>An all-in-one, all-purpose desktop download manager and BitTorrent client—combining native BitTorrent (<code>magnet:</code> &amp; <code>.torrent</code>), multi-connection direct HTTP/HTTPS downloads, and bulk file-host support (DataNodes, FileKeeper, FuckingFast, BZZHR, and more).</p>
  <p>
    <a href="https://github.com/veritasfidei/BrassFork/releases">
      <img src="https://img.shields.io/badge/release-v1.0.3-d4a24c?style=for-the-badge" alt="Release v1.0.3" />
    </a>
    <a href="LICENSE">
      <img src="https://img.shields.io/badge/license-GPL--3.0-22c55e?style=for-the-badge" alt="License GPL-3.0" />
    </a>
    <img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux-1f6feb?style=for-the-badge" alt="Platform Windows | Linux" />
    <img src="https://img.shields.io/badge/built%20with-PyQt6-8b5cf6?style=for-the-badge" alt="Built with PyQt6" />
  </p>
</div>

<p align="center">
  <img src="assets/screenshots/sanctuary_nocturne_modern_sidebar.jpg" alt="BrassFork main window with Sanctuary Nocturne theme" width="100%" />
</p>

---

## Features

### Native BitTorrent Client (`libtorrent >= 2.1.3`)
- **Slim On-Demand Install**: `libtorrent` is never bundled in the installer. Paste a `magnet:` link, open a `.torrent` file, or visit **File → Settings → BitTorrent** to download and verify it automatically from PyPI into your user folder.
- **Privacy & Security Hardening**: VPN / network interface kill-switch binding (`bind_interface`) with a live status pill, forced MSE/PE transport encryption, SOCKS5/HTTP proxy support (with authentication and DNS-leak prevention enabled by default), anonymous mode, Windows default-app registration (`.torrent` & `magnet:`), single-instance authenticated loopback IPC, and strict path-traversal/symlink/ADS guards.
- **Fair-Share Seeding & Post-Processing Harmony**: Defaults to a **1.00 (1:1)** seeding ratio (customizable in Settings), displays inline swarm stats (`peers/seeds`, upload speed, ratio tooltips) with zero extra columns, includes a multi-file **Torrent File Picker**, right-click **Stop Seeding**, **Copy Info Hash**, and safe **Remove & Delete Files…**, and plugs directly into BrassFork's integrity verification and nested 7-Zip extraction pipeline.

### All-Purpose Direct & Bulk File-Host Downloading
- **Direct Links & Multi-Connection Acceleration**: Download any direct HTTP/HTTPS URL over parallel segmented connections with pause/resume, bandwidth limiting, off-peak scheduling, and automatic or manual archive extraction (7-Zip / WinRAR / bundled `7z.exe`).
- **Specialized File-Host Support**: Full support for **DataNodes**, **FileKeeper**, **FuckingFast**, **BZZHR**, and compatible hosts—with automatic container resolution and an off-screen Cloudflare Turnstile solver powered by self-updating Chrome for Testing.
- **Archive Integrity Verification**: Right-click any completed file, folder, or torrent and click **Verify Integrity** (or enable auto-verify in Settings) to run structural header checks, torrent piece/payload checks, and full 7-Zip CRC verification without extracting—marking clean items **Completed ✓** with one-click re-download of corrupt parts.

### Theme Studio & Live Customization
- **Built-in Theme Studio** (**View → Theme → Theme Studio...**): Remix any built-in or custom theme with real-time live preview as you drag across the color palette—no manual JSON or QSS editing required.
- **Basic & Advanced Controls**: Pick a **Dark** or **Light** tone and a single **Primary Accent** to auto-generate a cohesive palette, choose from four **Button Styles** (**Flat**, **Soft Gradient**, **Jewel Gradient**, **Glass Outline**), apply Dark/Light-adaptive **Quick Moods**, dial in **Background Tint / Scrim**, **Wallpaper Visibility**, and **Card Glass Opacity**, or fine-tune every individual color token in the **Advanced** tab.
- **Bundled Neutral Wallpapers**: Includes neutral wallpapers in `themes/wallpapers/` designed to take any tint or mood cleanly, alongside custom user themes stored in `~/.silverspoon_themes/` (**View → Theme → Open Themes Folder...**).
- **Manage Themes**: Duplicate, rename, or batch-delete custom themes (`Shift+Click` / `Ctrl+Click` multi-select) while built-in themes (`Dark`, `Light`, `Sanctuary Nocturne`, `Vespers Twilight`) stay pinned and protected at the top.

<table>
  <tr>
    <td align="center" width="50%">
      <img src="assets/screenshots/theme_studio_basic.png" alt="Theme Studio Basic Controls" width="100%" />
      <p><sub><b>Theme Studio</b> — Live accent matching, Quick Moods &amp; tint/opacity controls</sub></p>
    </td>
    <td align="center" width="50%">
      <img src="assets/screenshots/theme_studio_button_styles.png" alt="Theme Studio Button Styles" width="100%" />
      <p><sub><b>Button Styles</b> — Flat, Soft Gradient, Jewel Gradient &amp; Glass Outline</sub></p>
    </td>
  </tr>
</table>

### Modular Layouts & Queue Organization
- Four layout presets under **View → Layout**, click-and-drag panel customization (`Ctrl+Shift+L`), and independent resizable pop-out panel windows.
- First-launch setup screen (also available under **View → Appearance & Layout Setup...**) lets you preview themes and layouts live before applying them.
- Live queue search bar, status filters (`All`, `Active`, `Done`, `Errors`), toggleable **Completed** divider, and the built-in **Download Queue Manager** (**Manage Queue** or **File → Manage Queue Order...**) for macro/micro drag-and-drop ordering.

<p align="center">
  <img src="assets/screenshots/appearance_layout_setup.png" alt="Appearance and Layout Setup" width="82%" />
</p>

<p align="center">
  <img src="assets/screenshots/vespers_twilight_command_center.jpg" alt="BrassFork widescreen layout with Vespers Twilight theme" width="100%" />
</p>

### Background Mode, Auto-Start & Silent Updates
- **Close to System Tray**: Optional setting in **File → Settings** so closing the window hides BrassFork to the tray and keeps downloads and seeding running in the background.
- **Auto-Start on Launch**: Right-click individual downloads or folders to auto-start them on boot, or enable global auto-start in Settings.
- **Silent Updates & SilverSpoon Migration**: **Help → Check for Updates...** checks GitHub Releases over verified HTTPS hosts and updates BrassFork silently in the background. Existing SilverSpoon settings (`~/.silverspoon_settings.json`) and queue history (`~/.silverspoon_history.json`) are imported automatically.

---

## Installation

### Windows Installer
Download **BrassFork-1.0.3-Setup.exe** from the [Releases](https://github.com/veritasfidei/BrassFork/releases) page and run it. On first launch, BrassFork prompts to download the latest Chromium build automatically into your user folder.

### Build From Source (Windows One-Click)
Clone or download the repository and double-click **`build_exe.bat`**. It automatically creates a local `.venv` (using `uv` or Python 3.12), installs `requirements.txt` and `pyinstaller`, and compiles the standalone `dist\BrassFork` distribution.

### Run From Source (Windows / Linux)
```bash
git clone https://github.com/veritasfidei/BrassFork.git
cd BrassFork
pip install -r requirements.txt
python pyqt_downloader.py
```

No separate Playwright browser setup is required—on first launch, BrassFork checks for Chromium and prompts to download the latest official Chrome for Testing build automatically (and keeps it patched in the background).

---

## Credits & License
Evolved from [SilverSpoon](https://github.com/billysams21/SilverSpoon) by [billysams21](https://github.com/billysams21). See [CHANGELOG.md](CHANGELOG.md) for the full version history.

Licensed under the [GNU General Public License v3.0](LICENSE).
