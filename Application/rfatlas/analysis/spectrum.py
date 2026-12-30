"""Spectrum processing without modifying raw measurements."""

import numpy as np


def suppress_dc(power):
    result = np.asarray(power, dtype=float).copy()

    centre = len(result) // 2

    result[centre] = (
        result[centre - 1] + result[centre + 1]
    ) / 2

    return result


def relative_power(power):
    result = np.asarray(power, dtype=float).copy()
    return result - np.median(result)


def peak_hold(previous, current):
    current = np.asarray(current, dtype=float)

    if previous is None:
        return current.copy()

    return np.maximum(previous, current)


def frequency_axis(centre_mhz, offsets):
    return centre_mhz + np.asarray(offsets)
