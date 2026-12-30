# System requirements

## Supported platform

| Requirement | v0.45.4 |
|-------------|---------|
| Operating system | Windows 11 x64 |
| Linux environment | WSL2 with WSLg |
| Privilege | Administrator permission for setup, repair and uninstall |
| Network | Internet access during installation |
| Display | WSLg desktop application support |

Native Linux is not supported in this release. Windows 10 and other Windows editions are not supported.

## WSL2

RF Atlas installs a dedicated WSL2 distribution named `RFAtlas`. It does not use or modify unrelated user distributions.

WSL2 and the Virtual Machine Platform must be available. If they are missing, setup enables them and asks for a reboot.

WSLg is required for the graphical application. The penguin overlay on the Windows taskbar is the normal WSLg badge.

## Kernel compatibility

The packaged Phase037 module vermagic is exactly:

```text
6.18.58.1-microsoft-standard-WSL2
```

RF hardware loading requires the managed distribution kernel release to match that string. If the kernel is different, RF Atlas is designed to:

- skip module loading during setup and startup
- leave RF Spectrum, Baseband Spectrum, Logic Analyser, Environment and RF survey capture unavailable
- keep Connection Diagnostics Only, historical recordings, floor plans, surveys, heatmaps and reports available

Kernel-mismatch behaviour has not been fully validated. A later WSL kernel update can therefore disable RF hardware until a matching driver is packaged.

## Internet provisioning

The setup file contains the Ubuntu 24.04 WSL root filesystem, but it does not contain the provisioned Ubuntu packages or Python wheels. Installation needs internet access to:

- update and install Ubuntu packages, including Python, USB and wireless tools, and `wireless-regdb`
- create `/opt/rfatlas/venv` and install the pinned Python dependencies

If provisioning fails, setup leaves the `RFAtlas` distribution in place so installation can be retried or repaired.

## Hardware

RF measurements require a compatible USB adapter. The verified adapter is `35bc:0102`. See [Hardware compatibility](HARDWARE.md).

Connection-only use does not require the RF adapter.

## Disk and setup file

`RFAtlas-Setup.exe` is 417060877 bytes. Additional disk space is required for the dedicated WSL distribution, provisioned packages and user recordings. Exact installed size depends on the provisioned Ubuntu and Python packages.

## Software installed or reused by setup

- Dedicated Ubuntu 24.04 WSL distribution
- usbipd-win 5.3.0 x64, reused if already present
- Phase037 `8852cu.ko`, loaded only on a matching kernel
- Python packages listed in the application requirements, installed into the RF Atlas virtual environment during provisioning
