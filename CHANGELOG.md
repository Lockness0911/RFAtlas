# Changelog

## 0.45.4 — Windows 11 x64 with WSL2

RF Atlas — Wireless & RF Diagnostics, version 0.45.4.

### Included

- Windows 11 x64 application using a dedicated WSL2 distribution named `RFAtlas`
- Single-file `RFAtlas-Setup.exe` with application payload, Ubuntu 24.04 WSL root filesystem, usbipd-win 5.3.0 and the Phase037 RTL8852CU driver
- RF Spectrum, Baseband Spectrum, Logic Analyser and Environment diagnostics
- Connection Diagnostics, including connection-only, RF-only and combined modes
- Sessions, Floor Plan, Site Survey, Survey Heatmap and Survey Compare
- Connection-only fallback when RF hardware is unavailable or the WSL2 kernel does not match `6.18.58.1-microsoft-standard-WSL2`
- Partial survey retention: cancelled or incomplete acquisitions keep measured values, and heatmaps label incomplete coverage

### Hardware

- Verified: `35bc:0102` TP-Link Archer TXE70UH
- Experimental: remaining Phase037 USB aliases listed in [Hardware compatibility](docs/HARDWARE.md)

### Not included

- Scope capture. The application reports: `Scope capture is not currently supported. Logic analyser capture remains available.`
- Native Linux distribution
- Calibrated dBm, RSSI or coverage claims for RF heatmap values

### Licensing

Original RF Atlas software is source-available under LSL-1.0. Third-party components remain under their original licences. Corresponding source for the modified Phase037 driver, usbipd-win 5.3.0 and the bundled Ubuntu GPL/LGPL packages is provided with the project.
