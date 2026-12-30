# Known limitations

RF Atlas v0.45.4 has the following limits.

## Platform

- RF Atlas currently supports Windows 11 x64 with WSL2 and WSLg only.
- Native Linux is not supported.
- Windows 10 and other Windows editions are not supported in this release.

## Kernel

- RF hardware diagnostics require WSL2 kernel `6.18.58.1-microsoft-standard-WSL2` to match the bundled Phase037 driver.
- Connection-only diagnostics are designed to remain available when compatible RF hardware or the required kernel is unavailable.
- Kernel-mismatch behaviour has not been fully validated.

## Installation

- Internet access is required during installation to provision dependencies.
- Python packages are installed during provisioning. They are not bundled as wheels inside the setup file.
- Installation, repair and uninstallation were successfully tested during v0.45.4 development. The final public installer contains a licensing-only update, with all functional components unchanged.
- Installer reboot/resume and uninstallation with complete user-data removal have not been fully validated.

## Hardware

- The TP-Link Archer TXE70UH (`35bc:0102`) is the only physically verified RF adapter.
- Additional Phase037 adapter compatibility is experimental. Dual-band adapters cannot provide 6 GHz measurements.
- Additional adapter models have not been fully validated.
- RF Atlas is not universally compatible with all wireless adapters.

## Measurements

- RF spectrum and heatmap measurements use relative PSD values rather than calibrated dBm.
- They are not RSSI or coverage figures.
- Each RF capture is not peak-normalised.
- Environmental heatmap values use driver-derived units, not calibrated laboratory instruments.
- RF Atlas is an initial public pre-release and is not a professionally calibrated or production-certified RF measurement instrument.

## Surveys

- Incomplete survey acquisitions retain available measurements but do not represent complete frequency coverage.
- Heatmaps include partial measurements and label incomplete coverage.
- Missing channels are not plotted as zero.

## Scope

- Scope capture is not currently supported.
- Logic analyser capture remains available.

## Desktop integration

- The normal WSLg penguin overlay remains on the Windows taskbar.

## Connection diagnostics

- Connection Diagnostics may require several seconds to initialise before recording its first sample.
- After that sample, gateway probes start promptly.
- DNS probes use the configured 10-second interval by default.
