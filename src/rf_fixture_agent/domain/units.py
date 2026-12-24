from __future__ import annotations

import math
import re

MM_PER_MIL = 0.0254


def mil_to_mm(value: float) -> float:
    return float(value) * MM_PER_MIL


def mm_to_mil(value: float) -> float:
    return float(value) / MM_PER_MIL


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def parse_length_mm(value: str | float | int, default_unit: str = "mm") -> float:
    """Parse a user-facing length and return millimetres.

    Accepted examples: ``4mm``, ``4 mm``, ``12mil``, ``0.5cm``, ``0.2in``.
    A bare number uses ``default_unit``.
    """

    if isinstance(value, (int, float)):
        number, unit = float(value), default_unit
    else:
        text = str(value).strip().lower().replace(" ", "")
        match = re.fullmatch(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+))(mm|mil|cm|in|m)?", text)
        if not match:
            raise ValueError(f"无法解析长度: {value!r}")
        number = float(match.group(1))
        unit = match.group(2) or default_unit

    if not math.isfinite(number):
        raise ValueError(f"长度不是有限数值: {value!r}")
    if unit == "mm":
        return number
    if unit == "mil":
        return mil_to_mm(number)
    if unit == "cm":
        return number * 10.0
    if unit == "in":
        return number * 25.4
    if unit == "m":
        return number * 1000.0
    raise ValueError(f"不支持的长度单位: {unit}")


def parse_frequency_mhz(value: str | float | int) -> float:
    """Parse a frequency expression and return MHz."""

    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().lower().replace(" ", "")
    match = re.fullmatch(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+))(ghz|mhz|khz|hz)?", text)
    if not match:
        raise ValueError(f"无法解析频率: {value!r}")
    number = float(match.group(1))
    unit = match.group(2) or "mhz"
    factors = {"ghz": 1000.0, "mhz": 1.0, "khz": 0.001, "hz": 1e-6}
    return number * factors[unit]


def format_mm(value_mm: float, digits: int = 3) -> str:
    return f"{value_mm:.{digits}f} mm"
