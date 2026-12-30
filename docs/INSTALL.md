# Installation and uninstallation

RF Atlas v0.45.4 is installed from the single-file Windows setup program `RFAtlas-Setup.exe`.

Download the installer from the [RF Atlas v0.45.4 release page](https://github.com/Lockness0911/RFAtlas/releases/tag/v0.45.4):

[Download RFAtlas-Setup.exe](https://github.com/Lockness0911/RFAtlas/releases/download/v0.45.4/RFAtlas-Setup.exe)

Ordinary users only need the installer. The installer is available from the v0.45.4 GitHub release.

## Before you start

- Use Windows 11 x64.
- Sign in with an account that can approve administrator permission.
- Connect to the internet. Setup needs network access to provision Ubuntu packages, Python dependencies and `wireless-regdb`.
- Close RF Atlas if it is already running.
- Existing unrelated WSL distributions are not modified.

The packaged Phase037 driver matches WSL2 kernel `6.18.58.1-microsoft-standard-WSL2`. If the kernel is different, setup is designed to complete, skip RF hardware loading, and leave connection-only use available. Kernel-mismatch behaviour has not been fully validated.

## Install

1. Run `RFAtlas-Setup.exe`.
2. Approve the administrator prompt.
3. Choose **Install**.
4. Wait for payload verification, WSL preparation, usbipd-win setup and Linux provisioning to finish.
5. If setup reports that a reboot is required, reboot Windows. Setup can continue with `RFAtlas-Setup.exe /resume`.
6. Start **RF Atlas** from the Start menu.

Setup creates:

| Item | Location |
|------|----------|
| Application files | `%ProgramFiles%\RF Atlas` |
| Dedicated WSL distribution | `RFAtlas` under `%ProgramData%\RF Atlas\wsl` |
| User data | Documents `\RF Atlas\{FloorPlans,Surveys,Sessions,ConnectionDiagnostics,Exports,Reports}` |
| Settings and logs | `%LOCALAPPDATA%\RF Atlas\installed` |
| Installation state | `%ProgramData%\RF Atlas\install_state.json` |

The installed Linux user is `rfatlas`. The GUI does not run as root.

If usbipd-win is already installed, setup reuses it. If WSL is missing, setup enables the required Windows features and asks for a reboot.

## Repair

Choose **Repair** in setup, or run `RFAtlas-Setup.exe /repair`. Repair restores the installed application, dedicated distribution provisioning and hardware support without removing Documents user data.

## Resume after reboot

If setup stops for a required reboot, start Windows again. Setup can continue automatically from the saved state, or you can run `RFAtlas-Setup.exe /resume`. Installer reboot/resume has not been fully validated.

## Uninstall

1. Run **Uninstall RF Atlas** from the Start menu, or run `RFAtlas-Setup.exe /uninstall`.
2. Leave **Keep Documents\RF Atlas user data and settings on uninstall** selected to retain recordings, floor plans, surveys and settings.
3. Clear that option, or run `RFAtlas-Setup.exe /uninstall /removeuserdata`, to remove RF Atlas user data, installed settings and installed logs.
4. Approve the administrator prompt and wait for uninstall to finish.

Installation, repair and uninstallation that retains Documents user data were successfully tested during v0.45.4 development. The final public installer contains a licensing-only update, with all functional components unchanged. Uninstallation with complete user-data removal has not been fully validated.

Uninstall removes the RF Atlas application files, the dedicated `RFAtlas` WSL distribution, shortcuts and RF Atlas installation state. It does not remove unrelated WSL distributions.

usbipd-win is left installed, because it may be used by other software. Windows Subsystem for Linux is also left enabled.

## Verify the setup file

The v0.45.4 setup file is 417060877 bytes with SHA-256:

```text
58cecab9e69b66302ef071c4627d895e0782af66d21959f64fc0b2fc56d3283f
```

Users do not need a separate payload ZIP, Ubuntu image or usbipd MSI.
