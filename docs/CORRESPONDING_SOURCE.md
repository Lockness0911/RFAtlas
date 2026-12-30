# Corresponding source

This note describes the corresponding-source arrangements for RF Atlas v0.45.4. Upstream links are recorded for identification. The corresponding source itself is collected and packaged for release.

## Phase037 driver and firmware

Distributed binary:

- `Builds/Phase037/8852cu.ko`
- SHA-256: `2dd60525d4d31256d1e07d497c497e5d240585c6a54f673b21349d2e9a2dcf78`

Licence: GPL-2.0

Corresponding source:

- `Source_Code/rtl8852cu-20251113-phase037/`
- Includes local modifications and compiled-in firmware arrays
- Excludes local object files and other build products

The public Git repository includes that cleaned source. The compiled module is distributed inside `RFAtlas-Setup.exe`.

## usbipd-win 5.3.0

Distributed binary:

- `usbipd-win_5.3.0_x64.msi`
- SHA-256: `1c984914aec944de19b64eff232421439629699f8138e3ddc29301175bc6d938`

Licence evidence from the v5.3.0 source tree: GPL-3.0-only

Corresponding source:

- `usbipd-win-5.3.0.tar.gz`
- SHA-256: `0094fd18f8d7659d68942226680a5394c7979b3a5e43127ab7eb68e1e01011bb`

## Ubuntu 24.04 WSL root filesystem

Distributed image:

- `ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz`
- SHA-256: `8251e27ffff381a4af5f41dcb94d867de3e0d9774a9241908ab34555d99315ea`
- Size: 356739129 bytes
- Installed packages recorded from the image: 527

Corresponding source collected for this image:

- 234 unique GPL/LGPL source packages matching the recorded binary versions
- Debian/Ubuntu packaging files, including distribution patches
- Copyright notices extracted from the image, with recovered notices for `openssl` and `console-setup`
- Binary-to-source mapping and collection report

Source packages shared by more than one binary package are stored once. Non-GPL source packages were not collected as corresponding source.

The collected Ubuntu source is a release asset, not a Git-tracked tree.

## Release archives

Prepared corresponding-source release assets:

- `RFAtlas-Phase037-corresponding-source-0.45.4.tar.gz` — 8681412 bytes, SHA-256 `b007eb9fda100583554ca40ed26417734d00db6a54e868a867db15ea8ec7ae59`
- `usbipd-win-5.3.0.tar.gz` — 1278957 bytes, SHA-256 `0094fd18f8d7659d68942226680a5394c7979b3a5e43127ab7eb68e1e01011bb`
- `RFAtlas-Ubuntu-corresponding-source-0.45.4.tar.gz` — 826572134 bytes, SHA-256 `a7ec1a8aea834f95a7898d675825ad83f7c973e6a2d92d53ecf5c501a5f6c943`

Each archive is under GitHub's 2 GiB per-asset limit. No corresponding-source archive needed to be split.

## Python packages

The installer does not bundle Python wheels. Setup downloads the pinned packages during provisioning.

## Contact

Corresponding-source and commercial-permission requests:

`https://github.com/Lockness0911/RFAtlas`
