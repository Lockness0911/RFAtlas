# Troubleshooting

## Setup requires administrator permission

Run `RFAtlas-Setup.exe` from an account that can approve the administrator prompt. Install, repair, resume and uninstall all require elevation.

## Setup asks for a reboot

WSL enablement or usbipd-win installation can require a reboot. After Windows starts, setup can continue from the saved state. You can also run `RFAtlas-Setup.exe /resume`.

## Installation fails while provisioning Linux packages

Internet access is required. Check the network, then run **Repair** or start setup again. A failed provision leaves the `RFAtlas` distribution in place so setup can be retried. Unrelated WSL distributions and Documents `\RF Atlas` user data are not modified by that failure path.

## RF Atlas starts, but RF hardware is unavailable

Connection-only use is expected when:

- no compatible adapter is attached
- the adapter is not attached into WSL
- the Phase037 driver cannot be loaded
- the WSL2 kernel is not `6.18.58.1-microsoft-standard-WSL2`

The status line reports `RF hardware unavailable`. Connection Diagnostics Only, historical recordings, floor plans, surveys, heatmaps and reports remain available.

## Kernel mismatch

Check the WSL2 kernel used by the `RFAtlas` distribution. RF hardware requires:

```text
6.18.58.1-microsoft-standard-WSL2
```

If Windows Update or a WSL update installs a different kernel, RF Atlas skips module loading and continues in connection-only mode. This release does not rebuild the driver for other kernels.

## Adapter unplugged during use

RF Atlas disables RF acquisition after a disconnect. Reattach the adapter, then use **Maintenance: recover adapter**. Recovery reattaches the USB device through usbipd and reloads the trusted Phase037 driver. The adapter must be unassociated.

## Hardware permission failed

RF capture uses a restricted root-owned helper. Ordinary startup does not grant unrestricted passwordless sudo. If helper access is missing, floor-plan and survey editing remain available. **Repair** restores the installed helper and module files.

## Scope capture does nothing useful

Scope capture is not currently supported. Use **Capture logic analyser** instead.

## Heatmap looks incomplete

A cancelled or failed survey keeps partial measurements. The heatmap includes those measurements and labels incomplete coverage. Missing channels are not shown as zero. Capture the remaining points or scan steps to complete coverage.

## Heatmap values are not dBm or RSSI

RF heatmap layers use relative PSD in driver arbitrary units. They are not RSSI, coverage maps or calibrated dBm.

## Connection probes start after the first sample

Connection sampling waits for Windows helper startup before the first sample. After that sample, gateway probes start promptly. DNS probes use the configured interval, 10 seconds by default.

## Penguin icon on the taskbar

The WSLg penguin overlay is expected for this Linux GUI application on Windows.

## Uninstall left usbipd-win or WSL installed

That is intentional. Uninstall removes RF Atlas and its dedicated distribution. It leaves usbipd-win and Windows Subsystem for Linux in place.

## User data after uninstall

By default, uninstall keeps Documents `\RF Atlas` and installed settings. To remove them, clear the keep-data option or use `/removeuserdata`.
