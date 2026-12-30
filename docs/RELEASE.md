# RF Atlas v0.45.4 release

RF Atlas v0.45.4 is distributed as a Windows installer through GitHub Releases. The installer is available from the v0.45.4 release.

Release page: [https://github.com/Lockness0911/RFAtlas/releases/tag/v0.45.4](https://github.com/Lockness0911/RFAtlas/releases/tag/v0.45.4)

## Main installer download

Ordinary users only need:

- File: `RFAtlas-Setup.exe`
- Download: [https://github.com/Lockness0911/RFAtlas/releases/download/v0.45.4/RFAtlas-Setup.exe](https://github.com/Lockness0911/RFAtlas/releases/download/v0.45.4/RFAtlas-Setup.exe)
- Size: 417060877 bytes, approximately 417 MB
- Platform: Windows 11 x64 with WSL2

The installer is a GitHub Release asset. It is not stored in the Git source repository.

The other release assets provide checksum verification, corresponding source and licensing information. They are not required for ordinary installation.

## System requirements

- Windows 11 x64
- WSL2 and WSLg
- Administrator permission for setup
- Internet access during installation

RF hardware requires WSL2 kernel `6.18.58.1-microsoft-standard-WSL2`. See [System requirements](SYSTEM_REQUIREMENTS.md).

## Verified hardware

- TP-Link Archer TXE70UH
- USB VID:PID `35bc:0102`
- RTL8852CU, 2.4 / 5 / 6 GHz

Other Phase037 adapters are experimental. See [Hardware compatibility](HARDWARE.md).

## Installation

1. Download `RFAtlas-Setup.exe`.
2. Confirm the checksum below.
3. Run the setup file as administrator.
4. Allow internet access for Linux package provisioning.
5. Reboot if setup requests it, then resume setup if needed.

Installation, repair and uninstallation were successfully tested during v0.45.4 development. The final public installer contains a licensing-only update, with all functional components unchanged. Installer reboot/resume has not been fully validated.

See [Installation and uninstallation](INSTALL.md).

## Checksums

| Asset | Size | SHA-256 |
|-------|------|---------|
| `RFAtlas-Setup.exe` | 417060877 bytes | `58cecab9e69b66302ef071c4627d895e0782af66d21959f64fc0b2fc56d3283f` |
| `RFAtlas-Setup.exe.sha256` | 84 bytes | `621e428cf37bd8ec8b8910d9a98e60529101a6fd284fdb61a9887fe1430a4a42` |
| `RFAtlas-Phase037-corresponding-source-0.45.4.tar.gz` | 8681412 bytes | `b007eb9fda100583554ca40ed26417734d00db6a54e868a867db15ea8ec7ae59` |
| `usbipd-win-5.3.0.tar.gz` | 1278957 bytes | `0094fd18f8d7659d68942226680a5394c7979b3a5e43127ab7eb68e1e01011bb` |
| `RFAtlas-Ubuntu-corresponding-source-0.45.4.tar.gz` | 826572134 bytes | `a7ec1a8aea834f95a7898d675825ad83f7c973e6a2d92d53ecf5c501a5f6c943` |
| `THIRD_PARTY.md` | 3579 bytes | `b7b92a699b86ef4830e6619803b4175740852ffa0080f0d0b04f1a68edb0ca3a` |

The compiled Phase037 module is distributed inside the installer. It is not a separate required download.

## Corresponding-source downloads

- [Phase037 corresponding source](https://github.com/Lockness0911/RFAtlas/releases/download/v0.45.4/RFAtlas-Phase037-corresponding-source-0.45.4.tar.gz)
- [usbipd-win 5.3.0 source](https://github.com/Lockness0911/RFAtlas/releases/download/v0.45.4/usbipd-win-5.3.0.tar.gz)
- [Ubuntu corresponding source](https://github.com/Lockness0911/RFAtlas/releases/download/v0.45.4/RFAtlas-Ubuntu-corresponding-source-0.45.4.tar.gz)

See [Corresponding source](CORRESPONDING_SOURCE.md).

## Licensing

Original RF Atlas software is source-available under LSL-1.0. Third-party components remain under their original licences.

See [LICENCE](../LICENCE), [third-party notices](../LICENCES/THIRD-PARTY-NOTICES.md) and [licensing information](LICENSING_COMPLIANCE.md).

## Known limitations

RF Atlas is an initial public pre-release and is not a professionally calibrated or production-certified RF measurement instrument.

See [Known limitations](LIMITATIONS.md).
