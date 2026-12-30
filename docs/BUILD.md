# Build instructions

These instructions rebuild RF Atlas from the public source tree. They do not install the application.

## Requirements

- Windows with .NET Framework 4.x `csc.exe`
- WSL2
- Python 3
- A WSL2 kernel tree matching `6.18.58.1-microsoft-standard-WSL2` if the Phase037 module is rebuilt
- Ubuntu 24.04 WSL root filesystem and usbipd-win 5.3.0 x64 MSI for installer construction

The packaged Phase037 module hash is `2dd60525d4d31256d1e07d497c497e5d240585c6a54f673b21349d2e9a2dcf78`. Rebuilding the module may produce a different hash if the toolchain or kernel tree differs.

## Launcher

```bash
cd Application/launcher
chmod +x build_launcher.sh wsl_prepare.sh
./build_launcher.sh
```

See `Application/launcher/BUILD.md`.

## Installer

Place the Ubuntu root filesystem and usbipd MSI in `Release/cache`, or allow the installer build to download them.

```bash
cd Application/installer
chmod +x build_installer.sh stage_release.sh provision_wsl.sh configure_wsl.sh
./build_installer.sh
```

See `Application/installer/README.md`.

The distributed installer packages `Application/installer/THIRD_PARTY.md`. A rebuilt installer should include the current notice file.

## Phase037 driver

Corresponding source is `Source_Code/rtl8852cu-20251113-phase037/`.

```bash
cd Builds/Phase037
chmod +x build.sh
KSRC=/path/to/WSL2-Linux-Kernel-6.18.58.1 ./build.sh
```

Do not treat a rebuilt module as the packaged v0.45.4 binary unless its SHA-256 matches the packaged hash.
