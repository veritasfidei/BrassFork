&lt;div align=&quot;center&quot;&gt;
  &lt;img src=&quot;BrassFork.png&quot; alt=&quot;BrassFork Logo&quot; width=&quot;110&quot; /&gt;
  &lt;h1&gt;BrassFork&lt;/h1&gt;
  &lt;p&gt;A desktop bulk downloader for FuckingFast, DataNodes, FileKeeper, BZZHR, and direct links.&lt;/p&gt;
  &lt;p&gt;
    &lt;a href=&quot;https://github.com/veritasfidei/BrassFork/releases&quot;&gt;
      &lt;img src=&quot;https://img.shields.io/badge/release-v1.0.2.1-d4a24c?style=for-the-badge&quot; alt=&quot;Release v1.0.2.1&quot; /&gt;
    &lt;/a&gt;
    &lt;a href=&quot;LICENSE&quot;&gt;
      &lt;img src=&quot;https://img.shields.io/badge/license-GPL--3.0-22c55e?style=for-the-badge&quot; alt=&quot;License GPL-3.0&quot; /&gt;
    &lt;/a&gt;
    &lt;img src=&quot;https://img.shields.io/badge/platform-Windows%20%7C%20Linux-1f6feb?style=for-the-badge&quot; alt=&quot;Platform Windows | Linux&quot; /&gt;
    &lt;img src=&quot;https://img.shields.io/badge/built%20with-PyQt6-8b5cf6?style=for-the-badge&quot; alt=&quot;Built with PyQt6&quot; /&gt;
  &lt;/p&gt;
&lt;/div&gt;

&lt;br /&gt;

&lt;div align=&quot;center&quot;&gt;
  &lt;img src=&quot;assets/screenshots/sanctuary_nocturne_modern_sidebar.jpg&quot; alt=&quot;BrassFork main window&quot; width=&quot;100%&quot; /&gt;
&lt;/div&gt;

---

## Features

### Customizable Themes & Layouts
- Ships with multiple built-in themes and supports custom user themes (`theme.json`, optional QSS overrides, and background images) via **View → Theme → Open Themes Folder...**.
- Includes four layout presets under **View → Layout**, plus drag-and-drop panel customization (`Ctrl+Shift+L`) so you can arrange or dock panels however you prefer.
- First-launch setup screen (also available under **View → Appearance & Layout Setup...**) lets you preview themes and layouts live before applying them.

&lt;div align=&quot;center&quot;&gt;
  &lt;img src=&quot;assets/screenshots/appearance_layout_setup.png&quot; alt=&quot;Appearance and Layout Setup&quot; width=&quot;82%&quot; /&gt;
&lt;/div&gt;

&lt;br /&gt;

&lt;div align=&quot;center&quot;&gt;
  &lt;img src=&quot;assets/screenshots/vespers_twilight_command_center.jpg&quot; alt=&quot;BrassFork widescreen layout&quot; width=&quot;100%&quot; /&gt;
&lt;/div&gt;

### Queue Organization
- Filter large queues with a live search bar and status filters (`All`, `Active`, `Done`, `Errors`).
- Toggleable **Completed** divider keeps finished downloads tucked below active ones instead of cluttering the queue.

### Archive Integrity Verification
- Right-click any completed file or folder and click **Verify Integrity** (or enable **Auto-verify archive integrity after download** in **File → Settings**).
- Checks file sizes, archive headers (RAR4, RAR5, ZIP, 7z), and full CRC integrity via `7z` without extracting anything to disk.
- Verified items stay in the **Completed** section with a **Completed ✓** badge. Any corrupt parts are flagged with a one-click option to delete and re-download only the damaged files.

### Background Mode, Auto-Start & Updates
- **Close to System Tray**: Optional setting in **File → Settings** so closing the window hides BrassFork to the tray and keeps downloads running in the background, while minimizing still minimizes to the taskbar normally.
- **Auto-Start on Launch**: Right-click individual downloads or folders to auto-start them on boot, or enable global auto-start in Settings to work through unfinished folders from smallest to largest.
- **Silent Updates**: **Help → Check for Updates...** checks the latest GitHub release and downloads and installs updates in the background.

### Core Downloading
- Multi-threaded queue with pause/resume, multi-connection segmented downloads, bandwidth limiting, off-peak scheduling, and automatic or manual archive extraction (7-Zip / WinRAR / bundled `7z.exe`).
- Reads existing SilverSpoon settings (`~/.silverspoon_settings.json`) and download history (`~/.silverspoon_history.json`) automatically, so moving over keeps your queue and preferences intact.

---

## Installation

### Windows Installer
Download **BrassFork-1.0.2.1-Setup.exe** from the [Releases](https://github.com/veritasfidei/BrassFork/releases) page and run it.

### From Source
```bash
git clone https://github.com/veritasfidei/BrassFork.git
cd BrassFork
pip install -r requirements.txt
playwright install chromium
python pyqt_downloader.py
```

---

## Credits & License
Based on [SilverSpoon](https://github.com/billysams21/SilverSpoon) by [billysams21](https://github.com/billysams21). See [CHANGELOG.md](CHANGELOG.md) for version history.

Licensed under the [GNU General Public License v3.0](https://www.google.com/search?q=LICENSE).