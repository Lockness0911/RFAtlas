# Licensing and redistribution

This note records the licensing position of RF Atlas v0.45.4. It is not a completed professional legal review.

## Application licence

Original RF Atlas software is source-available under the Lockness01 Software Licence (LSL) v1.0.

- Unmodified original text: [`LICENCES/LSL-1.0.txt`](../LICENCES/LSL-1.0.txt)
- RF Atlas application of that licence: [`LICENCE`](../LICENCE)

Commercial and organisational permission requests use [https://github.com/Lockness0911/RFAtlas](https://github.com/Lockness0911/RFAtlas).

## Third-party components

Third-party components stay under their original licences. They are not relicensed under LSL-1.0.

| Component | Licence evidence | Corresponding source arrangement |
|-----------|------------------|----------------------------------|
| Modified Realtek RTL8852CU driver and compiled firmware arrays | GPL-2.0 | Cleaned Phase037 source in the Git repository and Phase037 corresponding-source release archive |
| Ubuntu 24.04 WSL root filesystem | Original Ubuntu / package licences | 234 collected GPL/LGPL source packages matching the bundled image, plus copyright notices |
| usbipd-win 5.3.0 | GPL-3.0-only according to the v5.3.0 source | usbipd-win 5.3.0 source archive |
| Python packages | BSD-3-Clause, MIT, LGPL-3.0 / GPL | Provisioned at install time; licence texts in `LICENCES/` |
| WSL, WSLg, .NET Framework, WinForms | Microsoft terms | Not redistributed as RF Atlas source |

## Corresponding source

See [Corresponding source](CORRESPONDING_SOURCE.md).

Available corresponding source:

- Phase037 driver source, including local modifications and firmware arrays
- usbipd-win 5.3.0 source
- Ubuntu GPL/LGPL source packages for the exact bundled image versions, with packaging files and copyright notices

`openssl` and `console-setup` copyright files were missing or dangling in the bundled image. Notices were recovered from `libssl3t64` and the collected `console-setup` source package.

## Installer notices

The packaged installer includes `THIRD_PARTY.md` with the current third-party and corresponding-source notices.
