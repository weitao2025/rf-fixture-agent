from __future__ import annotations

import pytest

from rf_fixture_agent.domain.units import mil_to_mm, mm_to_mil, parse_length_mm


def test_mil_mm_round_trip():
    assert mil_to_mm(1000) == pytest.approx(25.4)
    assert mm_to_mil(25.4) == pytest.approx(1000)


@pytest.mark.parametrize(
    ("value", "expected_mm"),
    [
        ("4mm", 4.0),
        ("4 mm", 4.0),
        ("12mil", 0.3048),
        ("0.5cm", 5.0),
        ("0.2in", 5.08),
        ("1m", 1000.0),
        (2.5, 2.5),
    ],
)
def test_parse_length_mm(value, expected_mm):
    assert parse_length_mm(value) == pytest.approx(expected_mm)


@pytest.mark.parametrize("value", ["", "4 nautical-mile", "abc", "nan"])
def test_parse_length_mm_rejects_invalid(value):
    with pytest.raises(ValueError):
        parse_length_mm(value)
