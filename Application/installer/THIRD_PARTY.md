# RF Atlas third-party components

This file lists third-party software used by the RF Atlas Windows installer and application. Original Lockness01 RF Atlas software is licensed under the Lockness01 Software Licence (LSL) v1.0. Third-party components remain under their original licences.

LSL-1.0 does not apply to the third-party material listed here.

Copyright and permission contact for original Lockness01 RF Atlas software:

https://github.com/Lockness0911/RFAtlas

## Application Python packages

Installed into `/opt/rfatlas/venv` during setup from `Application/requirements.txt`:

| Package | Version | License |
|---------|---------|---------|
| colorama | 0.4.6 | BSD-3-Clause |
| numpy | 2.5.5 | BSD-3-Clause |
| pyqtgraph | 0.14.0 | MIT |
| PySide6 | 6.12.1 | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only |
| PySide6_Addons | 6.12.1 | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only |
| PySide6_Essentials | 6.12.1 | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only |
| PySide6_Pdf | 6.12.1.140 | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only |
| PySide6_WebEngine | 6.12.1.140 | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only |
| shiboken6 | 6.12.1 | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only |

Qt / PySide6 remain subject to the Qt Company LGPL/GPL terms.

## RTL8852CU driver

`Builds/Phase037/8852cu.ko` is built from the modified Realtek RTL8852CU driver. The driver is licensed under GNU General Public License version 2. Firmware required by the validated Phase037 build is compiled into the module.

Corresponding source for the distributed module is the cleaned Phase037 driver source, including local modifications and firmware arrays. That source is published with the RF Atlas GitHub project and the corresponding-source release archive.

Module SHA-256: `2dd60525d4d31256d1e07d497c497e5d240585c6a54f673b21349d2e9a2dcf78`

## Ubuntu WSL root filesystem

The installer imports Canonical's Ubuntu 24.04 WSL root filesystem as a dedicated distribution named `RFAtlas`. Ubuntu packages remain under their original licenses. See `/usr/share/doc/*/copyright` inside the imported distribution. Setup requires internet access to provision additional Ubuntu packages, including `wireless-regdb`.

Bundled image identity:

- File: `ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz`
- SHA-256: `8251e27ffff381a4af5f41dcb94d867de3e0d9774a9241908ab34555d99315ea`
- Size: 356739129 bytes
- Installed packages recorded from the image: 527

Corresponding source for the GPL and LGPL packages in this image is provided as Ubuntu source packages matching the recorded versions, together with the image package inventory and copyright notices. Those materials are published in the RF Atlas corresponding-source release archive.

## usbipd-win

USB attach uses usbipd-win 5.3.0 x64. The v5.3.0 source tree identifies the project as GPL-3.0-only.

Bundled MSI SHA-256: `1c984914aec944de19b64eff232421439629699f8138e3ddc29301175bc6d938`

Corresponding source: usbipd-win 5.3.0 source archive published with the RF Atlas corresponding-source release archive.

## Corresponding source

Corresponding source for the modified Phase037 driver, usbipd-win 5.3.0, and the GPL/LGPL packages in the bundled Ubuntu image is provided with the RF Atlas GitHub project and release assets:

https://github.com/Lockness0911/RFAtlas

## Windows components

WSL, WSLg, .NET Framework and WinForms are Microsoft Windows components and remain subject to Microsoft license terms.

Copyright © 2026 Lockness01 for original RF Atlas software. Third-party copyrights remain with their respective holders.
