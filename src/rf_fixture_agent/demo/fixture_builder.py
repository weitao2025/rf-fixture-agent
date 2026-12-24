from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any


BOARD_UUID = "b1b2c3d4e5f60789"
PCB_UUID = "a1b2c3d4e5f60789"


def _record(record_type: str, ticket: int, record_id: str, body: dict[str, Any]) -> str:
    left = {"type": record_type, "ticket": ticket, "id": record_id}
    return json.dumps(left, ensure_ascii=False, separators=(",", ":")) + "||" + json.dumps(
        body, ensure_ascii=False, separators=(",", ":")
    ) + "|"


def _layer(ticket: int, layer_id: int, layer_type: str, name: str) -> str:
    return _record(
        "LAYER",
        ticket,
        json.dumps(["LAYER", layer_id], separators=(",", ":")),
        {
            "layerId": layer_id,
            "layerType": layer_type,
            "layerName": name,
            "use": True,
            "show": True,
            "locked": False,
            "activeColor": "#ff0000",
            "activateTransparency": 1,
            "inactiveColor": "#7f0000",
            "inactiveTransparency": 1,
        },
    )


def _layer_phys(ticket: int, layer_id: int, material: str | None, thickness: float, permittivity: float | None, loss: float | None, z: int) -> str:
    return _record(
        "LAYER_PHYS",
        ticket,
        json.dumps(["LAYER_PHYS", layer_id], separators=(",", ":")),
        {
            "material": material,
            "thickness": thickness,
            "permittivity": permittivity,
            "lossTangent": loss,
            "isKeepIsland": True,
            "zIndex": z,
        },
    )


def _net(ticket: int, name: str) -> str:
    return _record(
        "NET",
        ticket,
        json.dumps(["NET", name], separators=(",", ":")),
        {
            "netType": None,
            "specialColor": None,
            "retLine": True,
            "differentialName": None,
            "isPositiveNet": False,
            "equalLengthGroupName": None,
        },
    )


def _pad(
    ticket: int,
    pad_id: str,
    net: str,
    number: str,
    x: float,
    y: float,
    width: float,
    height: float,
    *,
    pad_type: str = "NORMAL",
    layer: int = 1,
    rotation: float = 0,
) -> str:
    return _record(
        "PAD",
        ticket,
        pad_id,
        {
            "partitionId": "",
            "groupId": 0,
            "netName": net,
            "layerId": layer,
            "num": number,
            "centerX": x,
            "centerY": y,
            "padAngle": rotation,
            "hole": None,
            "defaultPad": {"padType": "ELLIPSE", "width": width, "height": height},
            "specialPad": [],
            "padOffsetX": 0,
            "padOffsetY": 0,
            "relativeAngle": 0,
            "plated": False,
            "padType": pad_type,
            "topSolderExpansion": None,
            "bottomSolderExpansion": None,
            "topPasteExpansion": None,
            "bottomPasteExpansion": None,
            "locked": False,
            "zIndex": -1,
            "connectMode": None,
            "spokeSpace": None,
            "spokeWidth": None,
            "spokeAngle": None,
            "unusedInnerLayers": [],
            "padLen": 0,
            "propagationDelay": 0,
            "attrsMap": {},
        },
    )


def _line(
    ticket: int,
    line_id: str,
    net: str,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    width: float,
    *,
    layer: int = 1,
) -> str:
    return _record(
        "LINE",
        ticket,
        line_id,
        {
            "partitionId": "",
            "groupId": 0,
            "netName": net,
            "layerId": layer,
            "startX": x1,
            "startY": y1,
            "endX": x2,
            "endY": y2,
            "width": width,
            "locked": False,
            "zIndex": -1,
        },
    )


def _pour(ticket: int, pour_id: str, net: str, layer: int, name: str, x: float, y: float, width: float, height: float, priority: int = 0) -> str:
    return _record(
        "POUR",
        ticket,
        pour_id,
        {
            "partitionId": "",
            "groupId": 0,
            "netName": net,
            "layerId": layer,
            "width": 8,
            "name": name,
            "order": priority,
            "path": [["R", x, y, width, height, 0, 0]],
            "pourType": {"pourType": "SOLID", "fineness": 8},
            "keepIsland": False,
            "locked": False,
            "zIndex": -1,
        },
    )


def build_pcb_source() -> str:
    """Create a valid, minimal but RF-meaningful GSM harmonic fixture PCB.

    Coordinates use mil, matching the EDA PCB API.  The board is deliberately
    simple: four RF/high-current nets, two edge-launch style ports, two test
    pads, parallel RF/PA and RF/VBAT traces, and GND pours on both copper
    layers.  All numbers are geometry inputs only; risk conclusions are
    computed later from the CLI snapshot.
    """

    lines: list[str] = []
    ticket = 1
    lines.append(_record("DOCHEAD", ticket, "", {
        "docType": "PCB",
        "client": "0000000000000000",
        "uuid": PCB_UUID,
        "updateTime": 1797930909347,
        "version": "1797930909347",
        "editVersion": "4.1.128",
        "user": {},
    }))
    ticket += 1
    lines.append(_record("META", ticket, "META", {
        "title": "PCB1",
        "parent": "",
        "source": "",
        "board": BOARD_UUID,
        "zIndex": None,
    }))
    ticket += 1
    lines.append(_record("CANVAS", ticket, "CANVAS", {
        "originX": 0,
        "originY": 0,
        "unit": "mil",
        "gridXSize": 5,
        "gridYSize": 5,
        "snapXSize": 5,
        "snapYSize": 5,
        "altSnapXSize": 1,
        "altSnapYSize": 1,
        "gridType": "GRID",
        "multiGridType": "NONE",
        "multiGridRatio": 5,
        "highlightValue": 0.5,
        "layerBrightness": "NORMAL",
    }))
    ticket += 1
    lines.append(_record("ACTIVE_LAYER", ticket, "ACTIVE_LAYER", {"layerId": 1}))
    ticket += 1
    lines.append(_layer(ticket, 1, "TOP", "Top Layer"))
    ticket += 1
    lines.append(_layer(ticket, 2, "BOTTOM", "Bottom Layer"))
    ticket += 1
    lines.append(_layer(ticket, 11, "BOARD_OUTLINE", "Board Outline Layer"))
    ticket += 1
    lines.append(_layer_phys(ticket, 1, None, 1.4, None, None, 1000))
    ticket += 1
    lines.append(_layer_phys(ticket, 361, "FR4", 59.0, 4.5, 0.02, 1001))
    ticket += 1
    lines.append(_layer_phys(ticket, 2, None, 1.4, None, None, 9000))
    ticket += 1

    for net_name in ["GND", "GSM_TX", "PA_OUT", "HARM_MEAS", "VBAT"]:
        lines.append(_net(ticket, net_name))
        ticket += 1

    # 101.6 mm × 63.5 mm board.
    lines.append(_record("POLY", ticket, "boardpoly1", {
        "partitionId": "",
        "groupId": 0,
        "netName": "",
        "layerId": 11,
        "width": 10,
        "path": ["R", 0, 0, 4000, 2500, 0, 0],
        "locked": False,
        "zIndex": -1,
        "polyType": "BOARD_OUTLINE",
    }))
    ticket += 1

    pads = [
        # Port and test pads.
        ("J1", "GSM_TX", "J1", 200, 1250, 100, 100, "NORMAL"),
        ("J2", "HARM_MEAS", "J2", 200, 1450, 100, 100, "NORMAL"),
        ("TP1", "GSM_TX", "TP1", 1200, 1250, 60, 60, "TEST"),
        ("TP2", "VBAT", "TP2", 1200, 2050, 60, 60, "TEST"),
        ("GND1", "GND", "GND1", 200, 1000, 60, 60, "NORMAL"),
        ("GND2", "GND", "GND2", 350, 1600, 60, 60, "NORMAL"),
        ("GND3", "GND", "GND3", 350, 2000, 60, 60, "NORMAL"),
        ("GND4", "GND", "GND4", 350, 2300, 60, 60, "NORMAL"),
        ("GND5", "GND", "GND5", 3800, 1250, 60, 60, "NORMAL"),
        ("GND6", "GND", "GND6", 3800, 2000, 60, 60, "NORMAL"),
    ]
    for pad_id, net, number, x, y, width, height, pad_type in pads:
        lines.append(_pad(ticket, pad_id, net, number, x, y, width, height, pad_type=pad_type))
        ticket += 1

    traces = [
        # GSM RF path, with a deliberately tight parallel PA_OUT and VBAT run.
        ("l_gsm", "GSM_TX", 200, 1250, 3200, 1250, 12),
        ("l_pa", "PA_OUT", 400, 1150, 3000, 1150, 12),
        ("l_harm", "HARM_MEAS", 200, 1450, 3200, 1450, 12),
        ("l_vbat", "VBAT", 400, 1050, 3000, 1050, 50),
        # A short GND stitch trace on the bottom side to give the return rule
        # a real copper object in addition to the plane pours.
        ("l_gnd", "GND", 200, 1000, 350, 1600, 20),
    ]
    for line_id, net, x1, y1, x2, y2, width in traces:
        lines.append(_line(ticket, line_id, net, x1, y1, x2, y2, width, layer=1))
        ticket += 1

    lines.append(_pour(ticket, "pour_top", "GND", 1, "GND_TOP", 20, 20, 3960, 2460))
    ticket += 1
    lines.append(_pour(ticket, "pour_bottom", "GND", 2, "GND_BOTTOM", 20, 20, 3960, 2460))
    ticket += 1
    # The 4.1.128 editor persists its built-in primitive display records on
    # save.  Generating them up-front keeps ``format validate`` strict-clean
    # after a revision instead of relying on the CLI's lenient fallback.
    for primitive_id, body in (
        ('["PRIMITIVE","ALL",0]', {"display": True, "color": None}),
        ('["PRIMITIVE","DRC",0]', {"display": True, "color": "#FFCC00"}),
        ('["PRIMITIVE","PROHIBITEDREGION",0]', {"display": True, "color": "#9966FF"}),
        ('["PRIMITIVE","PARTITION",0]', {"display": True, "color": "#C0C0C0"}),
    ):
        lines.append(_record("PRIMITIVE", ticket, primitive_id, body))
        ticket += 1
    return "\n".join(lines) + "\n"


def build_project(project_root: str | Path, *, overwrite: bool = False) -> Path:
    """Build ``gsm_harmonic_fixture.eprj3`` and return its entry path."""

    root = Path(project_root).resolve()
    project_dir = root / "gsm_harmonic_fixture"
    entry = project_dir / "gsm_harmonic_fixture.eprj3"
    if entry.exists() and not overwrite:
        return entry
    (project_dir / "pcb").mkdir(parents=True, exist_ok=True)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    metadata = {
        "name": "gsm_harmonic_fixture",
        "owner_uuid": "0000000000000000",
        "creator_uuid": "0000000000000000",
        "created_at": now,
        "updated_at": now,
        "modifier_uuid": "0000000000000000",
        "content": "",
        "archive": False,
        "cbb_project": 0,
        "thumb": "",
        "ticket": 1,
        "g_ticket": 1,
        "boards": [],
        "block_symbol_attrs_groups": {},
        "default_sheet": "",
        "branch_uuid": "",
        "pcb_count": 1,
        "format": "folder",
        "profile": {
            "boards": {
                BOARD_UUID: {"uuid": BOARD_UUID, "title": "Board1", "zIndex": 1}
            },
            "schematics": {},
            "sheets": {},
            "pcbs": {
                PCB_UUID: {
                    "uuid": PCB_UUID,
                    "title": "PCB1",
                    "board": BOARD_UUID,
                    "parent_uuid": "",
                    "source": "",
                    "version": "1797930909347",
                    "updateTime": 1797930909347,
                }
            },
            "panels": {},
            "blockSymbols": {},
            "owner": {"uuid": "0000000000000000"},
            "simSchematics": {},
            "simulations": {},
        },
        "config": {"defaultSheet": "", "settings": {}},
    }
    with entry.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n")
    with (project_dir / "pcb" / "PCB1.epcb2").open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(build_pcb_source())
    return entry


def ensure_demo_project(project_root: str | Path, *, overwrite: bool = False) -> Path:
    return build_project(project_root, overwrite=overwrite)
