# User guide

RF Atlas v0.45.4 opens as a Windows desktop application. The main window contains these tabs:

- RF Spectrum
- Baseband Spectrum
- Logic Analyser
- Environment
- Sessions
- Floor Plan
- Site Survey
- Survey Heatmap
- Survey Compare
- Connection Diagnostics

RF measurement tabs need a compatible adapter, a matching WSL2 kernel and a loaded Phase037 driver. If RF hardware is unavailable, Connection Diagnostics, historical recordings, floor plans, surveys, heatmaps and reports remain available.

The normal WSLg penguin overlay on the Windows taskbar is expected.

## RF Spectrum

Use **RF Spectrum** to capture power spectral density from the adapter.

- **Scan**: Single channel, Full band or All bands
- **Band**, **Channel** and **Path A** / **Path B**
- **Suppress centre artefact**, **Relative power** and **Alternate A/B**
- **Capture RF spectrum**, **Start live spectrum**, **Scan band once** and **Continuous band scan**
- **Peak hold**, **Averaging** and **Clear history**
- Waterfall history of recent sweeps

Displayed RF values are relative. They are not calibrated dBm.

**Maintenance: recover adapter** reattaches a compatible USB adapter and reloads the trusted Phase037 driver after a disconnect. Recovery requires an unassociated adapter.

## Baseband Spectrum

**Capture baseband spectrum - Path A** records a baseband power spectral density plot. This view is a diagnostic capture of the adapter baseband path.

## Logic Analyser

**Capture logic analyser** records a logic-analyser dump for the current channel.

The same tab contains scope controls. Scope capture is not currently supported. Logic analyser capture remains available. The application displays:

```text
Scope capture is not currently supported. Logic analyser capture remains available.
```

## Environment

Select **Band** and **Channel**, then **Read environment**. Environment readings include driver-reported noise, channel utilization and EDCCA / CCA values for the selected channel.

## Sessions

**Sessions** records, pauses, resumes and stops measurement sessions. Saved recordings can be opened, exported and imported as archives. Playback restores recorded measurements for review.

## Floor Plan

**Floor Plan** stores property plans used by surveys.

- Create, save, rename, duplicate and delete plans
- Add floors
- Draw rooms, doors, windows, routers and mesh access points
- Select, delete, undo, redo and fit the view

Floor-plan editing remains available when RF hardware is unavailable.

## Site Survey

**Site Survey** places measurement points on a floor plan.

Modes:

- **Manual**
- **Guided grid**
- **Continuous walk**

Acquisition profiles:

- **Quick**: one or more RF sweeps on the selected band and channel. The default is one sweep.
- **Full**: tri-band channel scan, with optional Environment and Path A, Path B or both receiver paths
- **Advanced**: selected combination of RF, baseband, logic analyser, environment and scope. Scope remains unsupported.

Place markers, then capture. Markers remain available after leaving and returning to the tab, and an existing marker can be selected again after deselection.

If a Full or other multi-step acquisition is cancelled or fails, RF Atlas keeps the measurements already taken and reports that coverage is incomplete.

Surveys can be saved, deleted and exported as archives.

## Survey Heatmap

**Survey Heatmap** plots saved survey measurements on the floor plan.

RF layers use **relative PSD (arb.)**:

```text
Mean of centre-bin-suppressed RF PSD bins in driver arbitrary units.
Each capture is not peak-normalised. This is not RSSI, coverage, or calibrated dBm.
```

Available layers include relative RF spectrum power, frequency-specific RF, band-specific RF, environmental noise, channel utilization, EDCCA / CCA, and Receiver Path A vs B.

If a survey contains partial measurements, the heatmap includes those measurements and labels incomplete coverage. Missing channels are not plotted as zero.

## Survey Compare

**Survey Compare** compares historical surveys, inspects heatmap layers and exports diagnostic reports and measurement CSV files.

## Connection Diagnostics

**Connection Diagnostics** can run without RF hardware.

Modes:

- **Connection Diagnostics Only**
- **RF Diagnostics Only**
- **Combined Connection and RF Diagnostics**

Connection mode records live samples and probes gateway, internet and DNS targets. Default intervals are 1 second for samples and probes, and 10 seconds for DNS. Combined mode can also record RF and environment measurements.

RF-only and combined modes need compatible RF hardware. Connection-only mode remains available when the adapter is missing, recovery fails, or the WSL2 kernel does not match the packaged driver.

## Hardware status

The status line reports either the active RTL8852CU interface or that RF hardware is unavailable. Connection-only startup does not require the restricted hardware helper.

## Further information

See [Known limitations](LIMITATIONS.md) for platform, hardware and measurement limits, and [Troubleshooting](TROUBLESHOOTING.md) if setup or RF hardware does not behave as expected.
