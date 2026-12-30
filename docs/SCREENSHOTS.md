# RF Atlas screenshots

These screenshots show the RF Atlas v0.45.4 application tabs. Personal wireless identifiers, local file paths and desktop overlays have been removed from the published copies.

Blank graphs in these screenshots do not contain measurements.

[Back to the RF Atlas README](../README.md)

## RF Diagnostics

### RF Spectrum

![RF Spectrum tab showing relative power spectral density and waterfall history](images/screenshots/rf-spectrum.png)

RF Spectrum shows a live relative power spectral density sweep and waterfall history for the selected band and channel. The displayed values are relative, not calibrated dBm.

### Baseband Spectrum

![Baseband Spectrum tab showing a Path A baseband capture](images/screenshots/baseband-spectrum.png)

Baseband Spectrum shows a captured Path A baseband power spectral density plot.

### Logic Analyser

![Logic Analyser tab showing raw captured words and unsupported scope capture](images/screenshots/logic-analyser.png)

Logic Analyser shows raw captured words from the adapter. Scope capture is not currently supported. The empty scope graph does not contain a measurement.

### Environment

![Environment tab showing driver-reported channel measurements](images/screenshots/environment.png)

Environment shows driver-reported noise, channel utilization and EDCCA / CCA values for the selected channel. These values are not calibrated laboratory measurements.

## Recording and Analysis

### Sessions

![Sessions tab showing saved recordings and an empty review graph](images/screenshots/sessions.png)

Sessions lists saved recordings and provides recording review controls. In this screenshot no recording is open, so the review graphs are blank and do not contain measurements.

## Spatial Diagnostics

### Floor Plan

![Floor Plan tab showing a simple living-room plan](images/screenshots/floor-plan.png)

Floor Plan stores the property layout used by site surveys.

### Site Survey

![Site Survey tab showing a measurement marker on a floor plan](images/screenshots/site-survey.png)

Site Survey places measurement points on a floor plan. This screenshot shows a paused manual survey with one marked point.

### Survey Heatmap

![Survey Heatmap tab showing a relative PSD visualisation with partial coverage](images/screenshots/survey-heatmap.png)

Survey Heatmap shows a relative PSD visualisation. This capture has partial coverage: incomplete acquisition is included, missing channels are not plotted as zero, and grey cells are outside the interpolation radius. The values are not RSSI, coverage or calibrated dBm.

### Survey Compare

![Survey Compare tab showing a demonstration comparison of the same survey](images/screenshots/survey-compare.png)

Survey Compare shows baseline, comparison and difference views. This screenshot is a demonstration comparing the same survey with itself, not two independent surveys.

## Connection Diagnostics

### Connection Diagnostics

![Connection Diagnostics tab showing historical combined connection and RF measurements](images/screenshots/connection-diagnostics.png)

Connection Diagnostics shows historical combined connection and RF measurements, including RSSI, gateway latency and derived RF PSD peak. The personal Wi-Fi network name and recording identifier have been removed from this published screenshot.
