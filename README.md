<p align="center">
  <img src="Application/branding/rfatlas-256.png" alt="RF Atlas logo" width="128">
</p>

<h1 align="center">RF Atlas — Wireless &amp; RF Diagnostics</h1>

<p align="center">
  Developed by Lockness01<br>
  Version 0.45.4
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Windows%2011-x64-0078D4" alt="Windows 11 x64">
  <img src="https://img.shields.io/badge/WSL2-required-5C2D91" alt="WSL2 required">
  <img src="https://img.shields.io/badge/licence-LSL--1.0-2E7D32" alt="Licence LSL-1.0">
</p>

RF Atlas is a Windows application for wireless connection monitoring and RF diagnostics. It helps you inspect a live Wi-Fi connection, measure relative RF spectrum from a compatible adapter, survey a floor plan, and review recorded sessions later.

Typical uses include checking whether dropouts come from the local link, gateway, internet path or DNS; comparing signal and RF measurements across rooms; and keeping a record of a site survey for later review.

RF Atlas runs on Windows 11 x64 with WSL2. RF hardware measurements currently require a compatible RTL8852CU USB adapter. Connection diagnostics can run without that adapter.

## Download RF Atlas

Ordinary users only need the Windows installer.

**[Download RFAtlas-Setup.exe](https://github.com/Lockness0911/RFAtlas/releases/download/v0.45.4/RFAtlas-Setup.exe)**

[RF Atlas v0.45.4 release page](https://github.com/Lockness0911/RFAtlas/releases/tag/v0.45.4)

| Item | Details |
|------|---------|
| File | `RFAtlas-Setup.exe` |
| Version | 0.45.4 |
| Size | Approximately 417 MB |
| Platform | Windows 11 x64 with WSL2 |
| Package | Single-file Windows installer |
| Network | Internet access required during installation |

The installer is available from the RF Atlas v0.45.4 GitHub release. It is not stored in this Git source repository.

The other release files provide corresponding source, checksum verification and licensing information. They are not required for ordinary installation.

After downloading, confirm the installer and follow the [installation guide](docs/INSTALL.md).

## Getting Started

- [Download RF Atlas](#download-rf-atlas) — get the Windows installer and release files
- [Installation and uninstallation](docs/INSTALL.md) — install, repair, resume after reboot, and uninstall
- [System requirements](docs/SYSTEM_REQUIREMENTS.md) — Windows, WSL2, kernel and disk requirements
- [Supported hardware](docs/HARDWARE.md) — verified adapter and experimental Phase037 adapters
- [User guide](docs/USER_GUIDE.md) — how to use each RF Atlas tab
- [Screenshots](docs/SCREENSHOTS.md) — all ten application tabs
- [Troubleshooting](docs/TROUBLESHOOTING.md) — setup, kernel, adapter and connection problems
- [Known limitations](docs/LIMITATIONS.md) — platform, measurement and hardware limits
- [Bug reporting and support](https://github.com/Lockness0911/RFAtlas/issues) — report a problem or request help

## Features

### RF Diagnostics

- RF Spectrum
- Baseband Spectrum
- Logic Analyser
- Environmental measurements

RF values are relative measurements from the adapter. They are not calibrated dBm, RSSI or coverage figures. Scope capture is not currently supported. Logic analyser capture remains available.

### Connection Diagnostics

- Connection monitoring
- Signal strength and link rate
- Gateway and internet latency
- DNS monitoring
- Dropout and degradation detection
- Combined connection and RF monitoring

Connection-only mode does not require the RF adapter.

### Spatial Diagnostics

- Floor plans
- Site surveys
- Heatmaps
- Survey comparison
- Partial measurement retention

If a multi-step survey is cancelled or incomplete, RF Atlas keeps the measurements already taken and labels incomplete coverage.

### Recording and Analysis

- Recorded sessions
- Historical playback
- Raw measurement inspection
- Reports
- Portable export and import archives

## Screenshots

These are genuine RF Atlas application screenshots. Personal wireless identifiers and local file paths have been removed from the published copies.

<p align="center">
  <img src="docs/images/screenshots/rf-spectrum.png" alt="RF Spectrum tab showing relative power spectral density" width="960">
</p>
<p align="center"><em>RF Spectrum — relative power spectral density and waterfall history.</em></p>

<p align="center">
  <img src="docs/images/screenshots/connection-diagnostics.png" alt="Connection Diagnostics tab showing historical combined connection and RF measurements" width="960">
</p>
<p align="center"><em>Connection Diagnostics — historical combined connection and RF measurements.</em></p>

<p align="center">
  <img src="docs/images/screenshots/site-survey.png" alt="Site Survey tab showing a measurement marker on a floor plan" width="960">
</p>
<p align="center"><em>Site Survey — measurement points placed on a floor plan.</em></p>

<p align="center">
  <img src="docs/images/screenshots/survey-heatmap.png" alt="Survey Heatmap tab showing a relative PSD visualisation with partial coverage" width="960">
</p>
<p align="center"><em>Survey Heatmap — relative PSD visualisation with partial coverage.</em></p>

<p align="center">
  <img src="docs/images/screenshots/survey-compare.png" alt="Survey Compare tab showing a demonstration comparison of the same survey" width="960">
</p>
<p align="center"><em>Survey Compare — demonstration comparing the same survey, not two independent surveys.</em></p>

**[View all ten application screenshots](docs/SCREENSHOTS.md)**

## Hardware

The verified adapter is the TP-Link Archer TXE70UH, USB ID `35bc:0102`, RTL8852CU, 2.4 / 5 / 6 GHz.

Other Phase037 USB adapters are experimental. See [Supported hardware](docs/HARDWARE.md).

RF hardware loading requires WSL2 kernel `6.18.58.1-microsoft-standard-WSL2`. If the kernel is different, RF Atlas is designed to skip driver loading and remain available for connection-only use. Kernel-mismatch behaviour has not been fully validated.

## Developer Information

This repository contains the RF Atlas application source, Windows launcher and installer source, cleaned Phase037 driver source, documentation and licence files. Large binaries are published as GitHub Release assets.

| Path | Contents |
|------|----------|
| [`Application/`](Application/) | Windows application, launcher, installer, branding and tests |
| [`Application/rfatlas/`](Application/rfatlas/) | Python application source |
| [`Application/launcher/`](Application/launcher/) | Windows launcher source and hardware helper |
| [`Application/installer/`](Application/installer/) | Windows installer source and packaging scripts |
| [`Application/branding/`](Application/branding/) | RF Atlas logo and icon assets |
| [`Application/tests/`](Application/tests/) | Regression tests |
| [`Application/docs/`](Application/docs/) | Additional developer notes |
| [`Builds/Phase037/`](Builds/Phase037/) | Phase037 driver build script and kernel identity. The compiled module is packaged in the installer, not stored in Git |
| [`Source_Code/`](Source_Code/) | Cleaned Phase037 RTL8852CU corresponding source, including firmware arrays |
| [`docs/`](docs/) | User, installation, hardware, build and licensing documentation |
| [`LICENCES/`](LICENCES/) | Original LSL-1.0 text and third-party licence texts |
| [`Release/`](Release/) | Source-repository notes and checksum information for the installer. This directory is not GitHub Releases |
| [`corresponding-source/`](corresponding-source/) | Corresponding-source notes, Ubuntu inventory, copyright notices and usbipd-win source |
| [GitHub Releases](https://github.com/Lockness0911/RFAtlas/releases) | Installer, checksums, corresponding-source archives and packaged third-party notice |

Developer links:

- [Build instructions](docs/BUILD.md)
- [Phase037 driver source](Source_Code/rtl8852cu-20251113-phase037/)
- [Launcher build notes](Application/launcher/BUILD.md)
- [Installer build notes](Application/installer/README.md)
- [Regression tests](Application/tests/)
- [Corresponding source](docs/CORRESPONDING_SOURCE.md)
- [Release and verification notes](docs/RELEASE.md)
- [Screenshot gallery](docs/SCREENSHOTS.md)
- [Changelog](CHANGELOG.md)

## Licence

Original RF Atlas software is source-available under the [Lockness01 Software Licence (LSL) v1.0](LICENCE). The unmodified original LSL-1.0 text is in [LICENCES/LSL-1.0.txt](LICENCES/LSL-1.0.txt).

Third-party components remain under their original licences. LSL-1.0 does not relicense the Realtek driver, firmware, Ubuntu root filesystem, usbipd-win, Python packages or Windows components.

See [third-party notices](LICENCES/THIRD-PARTY-NOTICES.md), [licensing information](docs/LICENSING_COMPLIANCE.md) and [corresponding source](docs/CORRESPONDING_SOURCE.md).

Commercial and organisational permission requests, and corresponding-source requests, may be submitted through [GitHub Issues](https://github.com/Lockness0911/RFAtlas/issues) or the [RF Atlas repository](https://github.com/Lockness0911/RFAtlas).

Copyright © 2026 Lockness01.
