# Third-party notices

The complete licence texts are the other files in this folder, except where a component keeps its notices inside its own source or installed package. This note identifies which text covers which part.

LSL-1.0 covers only original Lockness01 RF Atlas software. It does not apply to the third-party material listed here.

| Part | Licence | Covers |
| --- | --- | --- |
| Lockness01 Software Licence v1.0 | [LSL-1.0.txt](LSL-1.0.txt) and [../LICENCE](../LICENCE) | Original RF Atlas application, launcher, installer sources, branding and original scripts |
| GNU General Public Licence, version 2 | [GPL-2.0.txt](GPL-2.0.txt) | Modified Realtek RTL8852CU driver, Phase037 module, and firmware arrays in the driver source |
| GNU Lesser General Public Licence, version 3 | [LGPL-3.0.txt](LGPL-3.0.txt) | PySide6, PySide6 Addons, PySide6 Essentials, PySide6 PDF, PySide6 WebEngine and shiboken6 6.12.1, which are also offered under GPL-2.0 or GPL-3.0 |
| GNU General Public Licence, version 3 | [GPL-3.0.txt](GPL-3.0.txt) | usbipd-win 5.3.0; alternative licence for PySide6 / Qt components |
| MIT Licence | [MIT.txt](MIT.txt) | pyqtgraph 0.14.0 |
| BSD 3-Clause Licence | [BSD-3-Clause.txt](BSD-3-Clause.txt) | numpy 2.5.5 and colorama 0.4.6 |
| Python Software Foundation Licence | [Python-2.0.txt](Python-2.0.txt) | Python interpreter provisioned into the RF Atlas environment |
| Ubuntu and other provisioned packages | Notices in the imported distribution, principally `/usr/share/doc/*/copyright` | Ubuntu 24.04 WSL root filesystem and packages installed during setup, including `wireless-regdb` |
| Microsoft Windows components | Microsoft licence terms | WSL, WSLg, .NET Framework and WinForms |

## Application Python packages

These packages are installed into `/opt/rfatlas/venv` during setup from `Application/requirements.txt`. They are not relicensed under LSL-1.0.

| Package | Version | Licence |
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

## RTL8852CU driver and firmware

`Builds/Phase037/8852cu.ko` is built from the modified Realtek RTL8852CU driver in `Source_Code/rtl8852cu-20251113-phase037/`. The driver source is licensed under GNU General Public License version 2. Firmware required by the validated Phase037 build is compiled into the module. The firmware arrays in that source tree carry Realtek GPL-2.0 notices.

Corresponding source for the distributed module is the cleaned Phase037 driver source tree, including local modifications and firmware arrays, excluding local build products.

## Ubuntu WSL root filesystem

The installer imports Canonical's Ubuntu 24.04 WSL root filesystem as a dedicated distribution named `RFAtlas`. Ubuntu packages remain under their original licences.

Bundled image SHA-256: `8251e27ffff381a4af5f41dcb94d867de3e0d9774a9241908ab34555d99315ea`

Corresponding source for the GPL and LGPL packages in that image is collected as matching Ubuntu source packages and published as a release archive. See `docs/CORRESPONDING_SOURCE.md`.

## usbipd-win

USB attach uses usbipd-win 5.3.0 x64. The v5.3.0 source identifies the project as GPL-3.0-only.

Corresponding source: `corresponding-source/usbipd-win-5.3.0.tar.gz`

Earlier RF Atlas notices described usbipd-win as MIT with GPL-3.0-only drivers. The v5.3.0 source tree itself uses GPL-3.0-only SPDX identifiers. Redistribution notices now follow the v5.3.0 source evidence.

## Windows components

WSL, WSLg, .NET Framework and WinForms are Microsoft Windows components and remain subject to Microsoft license terms.
