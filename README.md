<div align="center">
  <img src="BrassFork.png" alt="BrassFork Logo" width="110" />
  <h1>BrassFork</h1>
  <p><strong>A modernized, themeable, modular fork of SilverSpoon.</strong></p>
  <p>
    <a href="https://github.com/veritasfidei/BrassFork/releases">
      <img src="https://img.shields.io/badge/release-v1.0.2.1-d4a24c?style=for-the-badge" alt="Release v1.0.2.1" />
    </a>
    <a href="LICENSE">
      <img src="https://img.shields.io/badge/license-GPL--3.0-22c55e?style=for-the-badge" alt="License GPL-3.0" />
    </a>
    <img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux-1f6feb?style=for-the-badge" alt="Platform Windows | Linux" />
    <img src="https://img.shields.io/badge/built%20with-PyQt6-8b5cf6?style=for-the-badge" alt="Built with PyQt6" />
  </p>
  <p>
    <em>Forked from <a href="https://github.com/billysams21/SilverSpoon">SilverSpoon</a> (v1.6.0) by <strong>billysams21</strong> — same rock-solid bulk download engine, rebuilt around a sleek desktop UI, drop-in theming, modular layouts, background tray mode, and built-in archive verification.</em>
  </p>
</div>

<br />

<div align="center">
  <img src="assets/screenshots/sanctuary_nocturne_modern_sidebar.jpg" alt="BrassFork — Sanctuary Nocturne theme with Modern Sidebar layout" width="100%" />
  <br />
  <sub><em>BrassFork running the bundled <strong>Sanctuary Nocturne</strong> theme with the <strong>Modern Sidebar</strong> layout, integrated title bar, live queue filters, and Completed divider.</em></sub>
</div>

---

## What Makes BrassFork Different

If you already know SilverSpoon, here is everything BrassFork adds on top of it:

| Feature | Upstream SilverSpoon | BrassFork `v1.0.2.1` |
| :--- | :---: | :---: |
| **Frameless Integrated Title Bar** (theme-matched soft gradient) | — | **Yes** |
| **Drop-In Custom Theme Engine** (JSON + QSS + wallpaper scrims) | Dark / Light only | **Yes (+2 bundled themes)** |
| **Modular Drag-and-Drop Layouts** (`Ctrl+Shift+L` + 4 presets) | Fixed layout | **Yes** |
| **First-Launch Appearance & Layout Setup** (live previews) | — | **Yes** |
| **Queue Search Bar & Filter Pills** (`All` / `Active` / `Done` / `Errors`) | — | **Yes** |
| **Separate `─── COMPLETED ───` Divider** | — | **Yes (toggleable)** |
| **Built-In Archive Integrity Verification** (`Completed ✓` + 1-click re-download) | — | **Yes (manual + optional auto)** |
| **Close to System Tray** (background mode; Minimize stays normal) | — | **Yes** |
| **Boot Auto-Start** (per-item right-click + smallest-folder-first global mode) | — | **Yes** |

---

## Showcase

### 1. First-Launch Appearance & Layout Setup
Pick your look in seconds on first boot—or revisit it anytime under **`View → Appearance & Layout Setup...`**. Every theme and layout preset previews live before you hit **Apply**.

<div align="center">
  <img src="assets/screenshots/appearance_layout_setup.png" alt="BrassFork Appearance and Layout Setup dialog" width="82%" />
</div>

### 2. Custom Integrated Title Bar & Drop-In Theme Engine
BrassFork replaces the standard Windows title bar with a slim, GitHub Desktop–style unified bar combining the BrassFork icon, **`File` / `View` / `Help` / `About`** menus, native Windows Aero Snap, and vector window controls painted over a soft gradient pulled directly from your active theme.

* **Bundled Flagship Themes**: **Sanctuary Nocturne** (nocturnal watercolor backdrop, smoked-glass cards, antique-brass accents) and **Vespers Twilight** (twilight indigo-violet palette), alongside classic **Dark** and **Light**.
* **Bring Your Own Theme**: Drop any `theme.json` (plus optional `overrides.qss` and wallpaper) into the themes folder via **`View → Theme → Open Themes Folder...`** and reload live—no restart required.

### 3. Modular Workstations & Queue Organization
Switch instantly between **Modern Sidebar**, **Classic Bento**, **Command Center**, and **Compact Focus** under **`View → Layout`**, or press **`Ctrl+Shift+L`** to drag, stack, tab, and dock panels anywhere you want.

<div align="center">
  <img src="assets/screenshots/vespers_twilight_command_center.jpg" alt="BrassFork — Vespers Twilight theme with Command Center 3-column layout" width="100%" />
  <br />
  <sub><em><strong>Vespers Twilight</strong> paired with the widescreen 3-column <strong>Command Center</strong> preset.</em></sub>
</div>

* **Clutter-Free Queue**: Toggle **`Separate Completed Downloads`** to tuck finished batches neatly beneath a **`─── COMPLETED (N) ───`** divider, and filter large queues instantly with the live search bar and `All` / `Active` / `Done` / `Errors` pills.

### 4. Built-In Archive Integrity Verification (`Completed ✓`)
Stop discovering corrupt `.partXX.rar` files half an hour into extracting a 100+ GB batch. Right-click any completed file or folder and hit **`Verify Integrity`** (or enable optional **`Auto-verify archive integrity after download`** in **`File → Settings`**):

* **Fast Per-Part Structural Scan**: Catches missing/0-byte files, truncated downloads (size mismatches), HTML error pages saved as archives, corrupt ZIP directories, and RAR4/RAR5 block-header CRC errors by exact filename in milliseconds.
* **Full Stream CRC Test**: Uses 7-Zip (`7z t`) in the background with live progress—zero disk extraction.
* **`Completed ✓` Badge & One-Click Recovery**: Verified files stay neatly in the Completed section with a **`Completed ✓`** badge and hover tooltip. If any parts are damaged, BrassFork flags them **`Corrupt`** and offers a one-click **`Re-download Corrupt Files`** button that replaces *only* the broken parts.

### 5. Background Tray Mode & Boot Auto-Start
* **Close to System Tray**: Enable **`File → Settings → Close to system tray (run in background)`** so clicking **X** hides BrassFork to the tray with live speed tooltips and tray controls while downloads continue—leaving **Minimize** behaving normally to the taskbar.
* **Smart Boot Auto-Start**: Right-click any download or folder and check **`Auto-Start on Launch`**, or turn on **`Auto-start downloads on launch (smallest folder first)`** in Settings to automatically work through queued folders from smallest total folder size to largest.

---

## Core Capabilities at a Glance
Built on SilverSpoon's foundation, BrassFork supports multi-threaded bulk downloads, pause/resume, multi-connection segmented downloads, off-peak scheduling, bandwidth limiting, automatic/manual archive extraction (7-Zip / WinRAR / bundled `7z.exe`), and link resolution for FuckingFast, DataNodes, FileKeeper, BZZHR, and direct URLs.

> **Seamless Migration**: BrassFork reads your existing `~/.silverspoon_settings.json` and `~/.silverspoon_history.json` automatically, so all your settings and completed download history carry right over.

---

## Installation

### Windows Installer (Recommended)
1. Download **`BrassFork-1.0.2.1-Setup.exe`** from the [**Releases**](https://github.com/veritasfidei/BrassFork/releases) page.
2. Run the installer—everything (including bundled `7z.exe` and `playwright-chromium`) is packaged and ready out of the box.

### Run from Source
```bash
git clone https://github.com/veritasfidei/BrassFork.git
cd BrassFork
pip install -r requirements.txt
playwright install chromium
python pyqt_downloader.py
```

---

## Credits & License
* **Upstream Project**: Forked from [**SilverSpoon**](https://github.com/billysams21/SilverSpoon) (`v1.6.0`), created and developed by [**billysams21**](https://github.com/billysams21).
* **Changelog**: See [`CHANGELOG.md`](CHANGELOG.md) for the complete BrassFork and upstream SilverSpoon release history.
* **License**: Released under the [**GNU General Public License v3.0 (GNU GPLv3)**](LICENSE), retaining the original SilverSpoon license.
