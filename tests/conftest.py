from __future__ import annotations

from pathlib import Path

import pytest

from rf_fixture_agent.config import ConfigBundle, load_configs
from rf_fixture_agent.domain.models import DesignSnapshot


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def project_root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def config(project_root: Path) -> ConfigBundle:
    return load_configs(project_root)


def make_snapshot() -> DesignSnapshot:
    """Small but RF-meaningful snapshot used by unit and rule tests."""

    return DesignSnapshot(
        project={"name": "unit_fixture", "friendlyName": "unit_fixture"},
        pcb={"uuid": "pcb-test", "name": "PCB1"},
        layers=[
            {"id": 1, "name": "Top Layer", "type": "TOP", "kind": "copper"},
            {"id": 2, "name": "Bottom Layer", "type": "BOTTOM", "kind": "copper"},
            {"id": 11, "name": "Board Outline", "type": "BOARD_OUTLINE", "kind": "mechanical"},
        ],
        stackup={
            "layers": [
                {"layerId": 1, "layerType": "TOP", "kind": "copper", "thickness": 1.4, "permittivity": 0.0, "zIndex": 1000},
                {"layerId": 361, "layerType": "SUBSTRATE", "kind": "dielectric", "thickness": 59.0, "permittivity": 4.5, "zIndex": 1001},
                {"layerId": 2, "layerType": "BOTTOM", "kind": "copper", "thickness": 1.4, "permittivity": 0.0, "zIndex": 9000},
            ]
        },
        nets=[
            {"name": "GND"},
            {"name": "GSM_TX"},
            {"name": "PA_OUT"},
            {"name": "HARM_MEAS"},
            {"name": "VBAT"},
        ],
        pads=[
            {"id": "J1", "number": "J1", "net": "GSM_TX", "layer": 1, "x": 200, "y": 1250, "width": 100, "height": 100, "rotation": 0, "pad_type": "NORMAL", "parent_component_id": None},
            {"id": "J2", "number": "J2", "net": "HARM_MEAS", "layer": 1, "x": 200, "y": 1450, "width": 100, "height": 100, "rotation": 0, "pad_type": "NORMAL", "parent_component_id": None},
            {"id": "TP1", "number": "TP1", "net": "GSM_TX", "layer": 1, "x": 1200, "y": 1250, "width": 60, "height": 60, "rotation": 0, "pad_type": "TEST", "parent_component_id": None},
            {"id": "TP2", "number": "TP2", "net": "VBAT", "layer": 1, "x": 1200, "y": 2050, "width": 60, "height": 60, "rotation": 0, "pad_type": "TEST", "parent_component_id": None},
            {"id": "GND1", "number": "GND1", "net": "GND", "layer": 1, "x": 200, "y": 1000, "width": 60, "height": 60, "rotation": 0, "pad_type": "NORMAL", "parent_component_id": None},
            {"id": "GND2", "number": "GND2", "net": "GND", "layer": 1, "x": 350, "y": 1600, "width": 60, "height": 60, "rotation": 0, "pad_type": "NORMAL", "parent_component_id": None},
        ],
        lines=[
            {"id": "l_gsm", "net": "GSM_TX", "layer": 1, "x1": 200, "y1": 1250, "x2": 3200, "y2": 1250, "width": 12, "locked": False},
            {"id": "l_pa", "net": "PA_OUT", "layer": 1, "x1": 400, "y1": 1150, "x2": 3000, "y2": 1150, "width": 12, "locked": False},
            {"id": "l_harm", "net": "HARM_MEAS", "layer": 1, "x1": 200, "y1": 1450, "x2": 3200, "y2": 1450, "width": 12, "locked": False},
            {"id": "l_vbat", "net": "VBAT", "layer": 1, "x1": 400, "y1": 1050, "x2": 3000, "y2": 1050, "width": 50, "locked": False},
        ],
        pours=[
            {"id": "pour_top", "net": "GND", "layer": 1, "name": "GND_TOP", "priority": 0, "outline": ["R", 20, 2480, 3960, 2460, 0, 0], "fills": []},
            {"id": "pour_bottom", "net": "GND", "layer": 2, "name": "GND_BOTTOM", "priority": 0, "outline": ["R", 20, 2480, 3960, 2460, 0, 0], "fills": []},
        ],
        board_outline=[[
            {"x": 0.0, "y": 0.0},
            {"x": 4000.0, "y": 0.0},
            {"x": 4000.0, "y": 2500.0},
            {"x": 0.0, "y": 2500.0},
        ]],
        drc={"state": "failed", "totalCount": 11, "violations": []},
        extraction_meta={"cli_version": "test", "session_id": "test-session"},
    )


@pytest.fixture
def snapshot() -> DesignSnapshot:
    return make_snapshot()
