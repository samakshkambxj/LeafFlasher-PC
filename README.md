<p align="center">
  <img src="assets/banner.png" alt="Leaf Flasher PC Banner" />
</p>

<h1 align="center">Leaf Flasher PC</h1>

<p align="center">
  <b>Flash Android ROMs, <code>payload.bin</code> OTAs, <code>.img</code> partitions, and ADB Sideload ZIPs from Windows or Linux PC.</b><br />
  by <b>sid_imp</b> (<a href="https://github.com/devvsid">@devvsid</a> · <a href="https://t.me/sid_imp">Telegram</a>)
</p>

<p align="center">
  <a href="https://github.com/devvsid/LeafFlasher-PC/releases/latest">
    <img src="https://img.shields.io/github/v/release/devvsid/LeafFlasher-PC?style=for-the-badge&label=Release&logo=github&logoColor=white&color=10B981" alt="Latest Release" />
  </a>
  <a href="https://github.com/devvsid/LeafFlasher-PC/actions/workflows/release.yml">
    <img src="https://img.shields.io/github/actions/workflow/status/devvsid/LeafFlasher-PC/release.yml?style=for-the-badge&label=CI%20Build&logo=githubactions&logoColor=white&color=22C55E" alt="GitHub Actions Build" />
  </a>
  <a href="https://github.com/devvsid/LeafFlasher">
    <img src="https://img.shields.io/badge/Android%20App-LeafFlasher-3DDC84?style=for-the-badge&logo=android&logoColor=black" alt="Leaf Flasher for Android" />
  </a>
  <a href="LICENSE">
    <img src="https://img.shields.io/badge/License-Apache--2.0-0EA5E9?style=for-the-badge&logo=open-source-initiative&logoColor=white" alt="Apache-2.0 License" />
  </a>
</p>

<p align="center">
  <a href="#download">Download</a> •
  <a href="#features">What It Can Do</a> •
  <a href="#screenshots">Screenshots</a> •
  <a href="#quick-guide">Quick Guide</a> •
  <a href="#build-from-source">Build</a> •
  <a href="#credits">Credits</a>
</p>

---

**Leaf Flasher PC** brings the clean, guided Leaf Flasher experience to **Windows** and **Linux** computers. Everything you need (`adb`, `fastboot`, and multi-threaded `payload.bin` unpacking) is built right in — no manual command typing or environment PATH setup needed.

---

## Download

| Your device | Download |
| :-- | :-- |
| **Android** (Phone / USB OTG) | [Download APK](https://github.com/devvsid/LeafFlasher/releases/latest) |
| **Windows PC** (64-bit Installer & Portable) | [Download Windows](https://github.com/devvsid/LeafFlasher-PC/releases/latest) |
| **Linux PC** (AppImage · .deb · .rpm · .tar.gz) | [Download Linux](https://github.com/devvsid/LeafFlasher-PC/releases/latest) |

All releases are built directly from source by [GitHub Actions](.github/workflows/release.yml).

- **Windows Setup note:** Click **More info → Run anyway** if Microsoft Defender SmartScreen shows an "Unknown publisher" notice (open-source releases are not commercially code-signed).
- **Linux quick run:** Make the AppImage executable (`chmod +x LeafFlasher-PC-*.AppImage && ./LeafFlasher-PC-*.AppImage`) or install via `.deb` (`sudo apt install ./LeafFlasher-PC-*.deb`) / `.rpm` (`sudo dnf install ./LeafFlasher-PC-*.rpm`).

---

## Features

Everything you can do with **Leaf Flasher PC**:

- **Flash Full ROM Packages:** Install Fastboot ROM `.zip` archives, A/B OTA `payload.bin` files, or extracted ROM folders with a simple 4-step guide (choose **Slot A / B**, **Clean Wipe** or **Dirty Update**, optional **extra rooted `.img` files** or **custom kernel patching** from an AnyKernel3 ZIP / kernel Image via `magiskboot`, and **dm-verity disable** for port ROMs / GSIs).
- **Flash Individual Partitions (`.img`):** Flash custom recoveries (`TWRP` / `OrangeFox`), custom kernels, Magisk / KernelSU patched `boot.img` or `init_boot.img`, `dtbo.img`, or `vbmeta.img` with automatic partition name detection.
- **Extract Images from ROM ZIPs:** Pull out only `boot.img`, `init_boot.img`, `vendor_boot.img`, or `dtbo.img` straight from multi-GB OTA ZIPs into your Downloads folder for root patching — without unpacking the whole ROM.
- **ADB Sideload in Recovery:** Flash recovery `.zip` packages (GApps, Magisk, OTA updates) cleanly in Recovery mode with live percentage progress.
- **Built-in Reboot & Fastboot Tools:** One-click reboot into **System**, **Bootloader**, **FastbootD**, or **Recovery**, switch active A/B slots, **Format Data**, or run custom `fastboot`/`adb` commands with easy `.img`/`.zip` file attach.
- **Pause, Resume, Cancel & Disconnect Safety:** Pause or cancel mid-flash anytime, handle automatic Bootloader → FastbootD mode transitions, and recover cleanly if a USB cable unplugs.
- **35 Languages & Optional Storage Cleanup:** Switch the entire UI live across **35 languages** (`🌐`), and choose after flashing completes whether to delete temporary unpacked files to free up PC disk space.

---

## Screenshots

<p align="center">
  <img src="docs/screenshots/flasher.png" alt="Flasher Wizard & Live Progress" /><br />
  <b>Flasher</b> — Guided 4-step ROM setup &amp; live flashing progress
</p>

<p align="center">
  <img src="docs/screenshots/partition.png" alt="Partition Flasher & OTA Extractor" /><br />
  <b>Partition</b> — Flash single <code>.img</code> files or pull root images out of ROM ZIPs
</p>

<p align="center">
  <img src="docs/screenshots/sideload.png" alt="ADB Sideload" /><br />
  <b>Sideload</b> — Install recovery ZIPs over ADB Sideload
</p>

<p align="center">
  <img src="docs/screenshots/tools.png" alt="Tools & Command Runner" /><br />
  <b>Tools</b> — Command Runner, Reboot Controls, Active Slot switcher &amp; Format Data
</p>

---

## Quick Guide

1. **Install USB Drivers (Windows):** Make sure Google USB / Fastboot drivers are installed so Windows detects your phone in Bootloader, FastbootD, and Recovery modes. *(On Linux, ensure USB `udev` rules allow Android access.)*
2. **Connect Your Phone:** Boot into **Fastboot / Bootloader** (unlocked bootloader required) or **Recovery → Apply from ADB**, plug in your USB cable, and launch **Leaf Flasher**.
3. **Start Your Task:** Pick **Flasher** (full ROM), **Partition** (one `.img` or extract from ZIP), **Sideload** (recovery `.zip`), or **Tools**.

> **Reminder:** Always double-check that the ROM or `.img` matches your exact phone model, and do not unplug the USB cable while partitions are writing.

---

## CLI & TUI

Leaf Flasher also ships with a command-line interface and a terminal UI.

```bash
# CLI
./lf --help
./lf devices
./lf flash /path/to/rom.zip --slot a --reboot system
./lf flash /path/to/rom.zip --kernel /path/to/AnyKernel3.zip
./lf partition boot boot.img
./lf sideload update.zip
./lf payload inspect payload.bin
./lf payload extract payload.bin --out extracted

# Open TUI
./lftui
# or
./lf tui
```

If installed to your PATH, you can use `lf` and `lftui` directly. The CLI uses stdlib `argparse` and reuses the same core flashing/payload/platform-tools modules as the GUI. The TUI uses `textual` and provides interactive tabs for device status, flashing, partition flashing, sideload, payload extraction, and tools.

Custom kernel flashing (`--kernel` in CLI, the kernel field in TUI, or **Custom Kernel** in the GUI flasher wizard) accepts an AnyKernel3 ZIP or a raw kernel `Image`/`Image.gz-dtb`/`zImage` file. Leaf Flasher extracts the kernel, patches the ROM's `boot.img` with `magiskboot`, and flashes the patched image. `magiskboot` must be available in `PATH` (or placed next to the app).

## Build from Source

Requires **Python 3.12+** (Windows or Linux):

```bash
git clone https://github.com/devvsid/LeafFlasher-PC.git
cd LeafFlasher-PC

pip install -r requirements.txt
python scripts/download_platform_tools.py
python main.py
```

Package standalone executable:

```bash
python -m PyInstaller --noconfirm LeafFlasher.spec
```

*(On Windows, compile the setup wrapper around `dist\LeafFlasher.exe` using `csc.exe` on `installer\LeafFlasherSetup.cs`.)*

---

## Credits

- **[Leaf Flasher (Android)](https://github.com/devvsid/LeafFlasher)** (`Apache-2.0`) by `sid_imp` — Original Android USB OTG architecture, workflow, UI, and 35-language localizations
- **[Android SDK Platform-Tools & AOSP `libsparse` / `update_engine`](https://developer.android.com/tools/releases/platform-tools)** (`Apache-2.0`)
- **[samakshkambxj](https://github.com/samakshkambxj)** — Linux platform support & packaging
- **[otaripper](https://github.com/syedinsaf/otaripper)** (`syedinsaf`) & **[payload_dumper](https://github.com/vm03/payload_dumper)** (`vm03`) — OTA `payload.bin` extraction references
- **[nothing_flasher](https://github.com/spike0en/nothing_flasher)** (`spike0en`) — FastbootD logical-partition flashing references
- **[PySide6](https://www.qt.io/qt-for-python)** (`LGPL-3.0`), **[PyUSB](https://github.com/pyusb/pyusb)** (`BSD-3-Clause`), **[libusb](https://libusb.info/)** (`LGPL-2.1`), **[zstandard](https://github.com/indygreg/python-zstandard)** (`BSD-3-Clause`), **[protobuf](https://protobuf.dev/)** (`BSD-3-Clause`), **[cryptography](https://cryptography.io/)** (`Apache-2.0`/`BSD-3-Clause`), **[Pillow](https://python-pillow.org/)** (`HPND`), and **[Nunito](https://fonts.google.com/specimen/Nunito)** (`SIL OFL 1.1`)

---

## License

Copyright © 2026 **sid_imp** — Licensed under the [**Apache License, Version 2.0**](LICENSE) (see [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE)).
