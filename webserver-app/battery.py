"""Estimate how full the battery is from its voltage."""

# Typical single-cell LiPo at a light load: (voltage, percent). The feeder stops at 3.3 V.
CURVE = [
    (3.30, 0), (3.61, 5), (3.69, 10), (3.71, 15), (3.73, 20), (3.75, 25), (3.77, 30),
    (3.79, 35), (3.80, 40), (3.82, 45), (3.84, 50), (3.85, 55), (3.87, 60), (3.91, 65),
    (3.95, 70), (3.98, 75), (4.02, 80), (4.08, 85), (4.11, 90), (4.15, 95), (4.20, 100),
]
LOW_PERCENT = 15


def percent(voltage):
    """Rounded to 5 %, as the voltage does not tell more than that."""
    if voltage <= CURVE[0][0]:
        return 0
    for (low, below), (high, above) in zip(CURVE, CURVE[1:]):
        if voltage <= high:
            exact = below + (above - below) * (voltage - low) / (high - low)
            return 5 * round(exact / 5)
    return 100


def describe(reading):
    """Battery state from the newest reading (voltage, unix time), or None."""
    if not reading:
        return None
    voltage, time = reading
    full = percent(voltage)
    low = full <= LOW_PERCENT
    return {"voltage": voltage, "time": time, "percent": full, "low": low,
            "icon": "battery" if low else "battery-full" if full >= 75 else "battery-half"}
