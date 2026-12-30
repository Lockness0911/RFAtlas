# Known limitations

RF Atlas v0.45.4 has the following limits.

## Platform

- Supported platform is Windows 11 x64 with WSL2.
- Native Linux is not supported.
- Windows 10 and other Windows editions are not supported in this release.

## Kernel

- The packaged Phase037 module vermagic is `6.18.58.1-microsoft-standard-WSL2`.
- A mismatched kernel skips module loading.
- Connection-only use remains available after a kernel mismatch.

## Installation

- Installation requires internet access to provision Ubuntu packages, Python dependencies and `wireless-regdb`.
- Python packages are installed during provisioning. They are not bundled as wheels inside the setup file.

## Hardware

- Only `35bc:0102` is hardware verified.
- Other Phase037 USB aliases are experimental.
- Dual-band experimental adapters do not present 6 GHz.
- RF Atlas is not universally compatible with all wireless adapters.

## Measurements

- RF and heatmap values are relative PSD in driver arbitrary units.
- They are not RSSI, coverage or calibrated dBm.
- Each RF capture is not peak-normalised.
- Environmental heatmap values use driver-derived units, not calibrated laboratory instruments.
- RF Atlas is not professionally calibrated and is not production-certified.

## Surveys

- Partial survey coverage remains incomplete until the remaining scan steps are acquired.
- Heatmaps include partial measurements and label incomplete coverage.
- Missing channels are not plotted as zero.

## Scope

- Scope capture is not currently supported.
- Logic analyser capture remains available.

## Desktop integration

- The normal WSLg penguin overlay remains on the Windows taskbar.

## Connection diagnostics

- Connection sampling waits for Windows helper startup before the first sample.
- After that sample, gateway probes start promptly.
- DNS probes use the configured 10-second interval by default.

## Additional untested scenarios

The following scenarios are not fully confirmed for this exact installer:

- Fresh clean install
- Uninstall, with or without data retention
- Reboot and resume continuation
- Kernel-mismatch fallback
- Adapters other than `35bc:0102`
- Native Linux
