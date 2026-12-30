# RF Atlas Windows installer

This directory contains the Windows x64 installer source for RF Atlas.

## Build

From WSL, after the Phase037 module and launcher sources are present:

```bash
cd Application/installer
chmod +x build_installer.sh stage_release.sh provision_wsl.sh configure_wsl.sh
./build_installer.sh
```

The build:

1. Generates the RF Atlas branding assets and rebuilds `Application/launcher/RFAtlas.exe`.
2. Stages an allowlisted payload under `Release/stage`.
3. Uses the Ubuntu 24.04 WSL rootfs and usbipd-win 5.3.0 x64 already cached in `Release/cache`, downloading them only if they are missing.
4. Compiles a branded setup stub and appends a verified payload overlay to produce the single-file `Release/RFAtlas-Setup.exe`.
5. Writes `Release/RELEASE_MANIFEST.json`, `Release/PRIVACY_AUDIT.md`, `Release/PACKAGE_VALIDATION.json` and `Release/DISTRIBUTABLE.txt`.

`Release/RFAtlas-Setup.exe` is the complete distributable. Users do not need a separate payload ZIP, root filesystem or MSI file.

Intermediate files remain under `Release/stage`, `Release/cache` and `Release/build`.

## Install layout

- Application files: `%ProgramFiles%\RF Atlas`
- Dedicated WSL distribution: `RFAtlas` under `%ProgramData%\RF Atlas\wsl`
- User data: Documents known folder `\RF Atlas\{FloorPlans,Surveys,Sessions,ConnectionDiagnostics,Exports,Reports}`
- Settings and logs: `%LOCALAPPDATA%\RF Atlas\installed`
- Installation state: `%ProgramData%\RF Atlas\install_state.json`

Setup extracts the embedded payload to a private temporary directory under `%ProgramData%\RF Atlas\setup-extract`, verifies SHA-256 hashes, then removes the temporary files. Existing user WSL distributions are not modified. Setup merges `/etc/wsl.conf` and preserves existing keys such as `systemd=true`. Uninstall keeps Documents user data by default. If a reboot is required, setup writes the current step and can be continued with `RFAtlas-Setup.exe /resume`.

Internet access is required during installation to provision Ubuntu packages, including Python dependencies and `wireless-regdb`.

## Kernel limitation

The packaged Phase037 module vermagic is `6.18.58.1-microsoft-standard-WSL2`. If the managed distribution kernel does not match, setup and startup skip module loading and RF Atlas remains available for connection-only use.

## Do not install over a development environment

This installer creates a separate `RF Atlas` distribution and Program Files layout. Do not run it against a machine where that would interfere with an active development WSL environment unless that is intended.
