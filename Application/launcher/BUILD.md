# RF Atlas Windows launcher build

This builds a Windows x64 `RFAtlas.exe` for the existing WSL application. The launcher embeds the RF Atlas icon and product metadata. It does not create a self-contained installer.

## Requirements

- Windows with .NET Framework 4.x (`csc.exe`)
- WSL 2 with the configured Ubuntu distribution
- `usbipd-win` for optional RTL8852CU USB attach
- Existing `Application/.venv` and `Builds/Phase037/8852cu.ko`

## Build from WSL

```bash
cd Application/launcher
chmod +x build_launcher.sh wsl_prepare.sh
./build_launcher.sh
```

## Build from Windows PowerShell

```powershell
cd Application\launcher
powershell -ExecutionPolicy Bypass -File .\build_launcher.ps1
```

## Smoke test

```text
RFAtlas.exe --smoke
RFAtlas.exe --console
```

Optional arguments:

- `--adapter vid:pid` selects one compatible adapter when more than one is present
- `--distro name` overrides the WSL distribution
- `--recover` reattaches USB and reloads the Phase037 driver before launch
- `--recover --recover-only` recovers hardware without starting the GUI

`rfatlas_launcher.json` sets the installed `wsl_distro` to `RFAtlas`. Development launches load `rfatlas_launcher.local.json`, which pins `Ubuntu-24.04` and is excluded from public packages. The launcher never selects a distribution automatically.

The compatibility table is `hardware_compatibility.json`. Do not hardcode a USB BUSID. Adapter models, chipsets, supported bands and verified/experimental status are documented in `docs/HARDWARE.md`.

`RFAtlas.exe` is a Windows GUI executable. Ordinary startup does not open a terminal window. WSL, PowerShell and usbipd child processes run silently. Development diagnostic output is written to `%LOCALAPPDATA%\RF Atlas\development\launcher.log`, `%LOCALAPPDATA%\RFAtlas\development\launcher.log` and the development tree `Logs\launcher.log`. Installed diagnostic output is written to `%LOCALAPPDATA%\RF Atlas\installed\launcher.log` and `%LOCALAPPDATA%\RFAtlas\installed\launcher.log`. Logging starts before hardware initialization and continues if that initialization fails. Startup errors show a dialog. Use `--console` or `--debug` for an optional console. `--smoke`, `--help` and `--recover-only` also attach console output so recovery and smoke logging remain available. Installed launches run the GUI as the Linux user `rfatlas` and refuse to start as root.

## Restricted hardware permissions

When a compatible adapter is selected, `RFAtlas.exe` installs a root-owned helper at `/usr/local/lib/rfatlas/rfatlas-hw-helper` and a sudoers rule that allows only that helper. The GUI continues to run as the normal Linux user. The installer entry point is:

```text
Application/launcher/install_hw_permissions.sh <linux-user> <rfatlas-root>
```

This does not grant unrestricted passwordless sudo. Connection-only startup without RF hardware does not require the helper.

Privileged module loading uses root-owned copies under `/usr/local/lib/rfatlas/modules/`. Ordinary users cannot replace those files. Helper and module hashes are pinned. Ordinary startup keeps an already trusted install and refuses to promote modified user-writable helper or module files into those root-owned locations.

## USB hot-plug recovery

If the adapter is unplugged while RF Atlas is running, the application invalidates the stale interface and disables RF acquisition. **Maintenance: recover adapter** asks `RFAtlas.exe --recover --recover-only` to detect and reattach the compatible USB adapter through usbipd, then rediscovers the interface and loads the trusted Phase037 driver if needed. Windows recovery reattaches USB and reloads the trusted driver.

## Scope capture

The visible Scope tab description is: `Scope capture is not currently supported. Logic analyser capture remains available.`

Scope capture is not currently supported. Logic analyser capture remains available.
