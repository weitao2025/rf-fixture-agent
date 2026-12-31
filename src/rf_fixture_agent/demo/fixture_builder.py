from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any


BOARD_UUID = "b1b2c3d4e5f60789"
PCB_UUID = "a1b2c3d4e5f60789"
FCT_BOARD_UUID = "c2d3e4f506172839"
FCT_PCB_UUID = "d3e4f5061728394a"
FCT_PROJECT_NAME = "fct_rf_probe_fixture_4l"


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


def _via(
    ticket: int,
    via_id: str,
    net: str,
    x: float,
    y: float,
    *,
    hole_diameter: float = 12,
    via_diameter: float = 24,
    rule_name: str = "default",
) -> str:
    return _record(
        "VIA",
        ticket,
        via_id,
        {
            "groupId": 0,
            "locked": False,
            "partitionId": None,
            "netName": net,
            "ruleName": rule_name,
            "centerX": x,
            "centerY": y,
            "holeDiameter": hole_diameter,
            "viaDiameter": via_diameter,
            "viaType": "NORMAL",
            "topSolderExpansion": None,
            "bottomSolderExpansion": None,
            "unusedInnerLayers": [],
            "propagationDelay": 0,
        },
    )


def _poly(
    ticket: int,
    poly_id: str,
    net: str,
    layer: int,
    path: list[Any],
    *,
    width: float = 6,
    poly_type: str = "NORMAL",
) -> str:
    return _record(
        "POLY",
        ticket,
        poly_id,
        {
            "partitionId": "",
            "groupId": 0,
            "netName": net,
            "layerId": layer,
            "width": width,
            "path": path,
            "locked": False,
            "zIndex": -1,
            "polyType": poly_type,
        },
    )


def _region(
    ticket: int,
    region_id: str,
    layer: int,
    path: list[Any],
    *,
    name: str = "PROHIBIT",
    width: float = 6,
    prohibit_types: list[str] | None = None,
) -> str:
    return _record(
        "REGION",
        ticket,
        region_id,
        {
            "groupId": 0,
            "locked": False,
            "layerId": layer,
            "partitionId": None,
            "width": width,
            "prohibitType": prohibit_types or ["TRACK", "COPPER", "VIA"],
            "path": [path],
            "regionType": "PROHIBIT",
            "name": name,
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


def build_fct_pcb_source() -> str:
    """Create the real four-layer ``fct_rf_probe_fixture_4l`` PCB source.

    The geometry mirrors ``docs/sample-project-requirements.md``: a 4000 mil x
    2400 mil board, L1 microstrip referenced to L2 GND, a split L2 reference
    plane across the RF runs, a full L3 VBAT plane and a full L4 GND plane.
    The sample intentionally embeds the documented defects: 8 mil RF traces
    (approximately 65 ohm), L1/L2 ground splits beneath the RF path, TP1/TP2
    edge spacing of zero, no local ground near the RF probes, and a parallel
    RF_TX/RF_HARM segment for harmonic-coupling screening.
    """

    lines: list[str] = []
    ticket = 1
    lines.append(
        _record(
            "DOCHEAD",
            ticket,
            "",
            {
                "docType": "PCB",
                "client": "0000000000000000",
                "uuid": FCT_PCB_UUID,
                "updateTime": 1797930909348,
                "version": "1797930909348",
                "editVersion": "4.1.128",
                "user": {},
            },
        )
    )
    ticket += 1
    lines.append(
        _record(
            "META",
            ticket,
            "META",
            {
                "title": "PCB1",
                "parent": "",
                "source": "",
                "board": FCT_BOARD_UUID,
                "zIndex": None,
            },
        )
    )
    ticket += 1
    lines.append(
        _record(
            "CANVAS",
            ticket,
            "CANVAS",
            {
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
            },
        )
    )
    ticket += 1
    lines.append(_record("ACTIVE_LAYER", ticket, "ACTIVE_LAYER", {"layerId": 1}))
    ticket += 1

    for layer_id, layer_type, name in (
        (1, "TOP", "Top Layer"),
        # Use SIGNAL so the EDA stores the GND/VBAT copper as regular POUR
        # primitives that the external snapshot bridge can read back.  A
        # PLANE layer is rendered by the editor's plane engine and exposes no
        # pcb_PrimitivePour objects to the CLI bridge.
        (15, "SIGNAL", "Inner1_GND"),
        (16, "SIGNAL", "Inner2_PWR"),
        (2, "BOTTOM", "Bottom Layer"),
        (11, "OUTLINE", "Board Outline Layer"),
    ):
        lines.append(_layer(ticket, layer_id, layer_type, name))
        ticket += 1

    # LAYER_PHYS values are written in the PCB file's native length unit
    # (mil), matching the existing two-layer sample and pcb_Layer.getStackup().
    stackup = (
        (1, None, 1.378, None, None, 1000),
        (361, "FR4 PP", 7.874, 4.2, 0.020, 1001),
        (15, None, 1.378, None, None, 2000),
        (362, "FR4", 41.732, 4.5, 0.020, 2001),
        (16, None, 1.378, None, None, 3000),
        (363, "FR4 PP", 7.874, 4.2, 0.020, 3001),
        (2, None, 1.378, None, None, 4000),
    )
    for layer_id, material, thickness, permittivity, loss, z_index in stackup:
        lines.append(
            _layer_phys(
                ticket,
                layer_id,
                material,
                thickness,
                permittivity,
                loss,
                z_index,
            )
        )
        ticket += 1

    for net_name in ["GND", "RF_TX", "RF_HARM", "VBAT"]:
        lines.append(_net(ticket, net_name))
        ticket += 1

    lines.append(
        _poly(
            ticket,
            "fct_board_outline",
            "",
            11,
            ["R", 0, 0, 4000, 2400, 0, 0],
            width=10,
            poly_type="BOARD_OUTLINE",
        )
    )
    ticket += 1

    pads = [
        ("J1", "RF_TX", "J1", 200, 1500, 100, 100, "NORMAL"),
        ("TP1", "RF_TX", "TP1", 700, 1500, 60, 60, "TEST"),
        ("TP2", "RF_HARM", "TP2", 700, 1440, 60, 60, "TEST"),
        ("TP3", "VBAT", "TP3", 1800, 1800, 80, 80, "TEST"),
        ("M1", "RF_TX", "M1", 1200, 1500, 40, 40, "NORMAL"),
        ("M2", "RF_HARM", "M2", 1200, 1440, 40, 40, "NORMAL"),
        ("GND1", "GND", "GND1", 200, 1350, 60, 60, "NORMAL"),
        ("GND2", "GND", "GND2", 200, 1650, 60, 60, "NORMAL"),
        ("PWR1", "VBAT", "PWR1", 200, 1800, 100, 100, "NORMAL"),
        ("PWR2", "VBAT", "PWR2", 3800, 1800, 100, 100, "NORMAL"),
    ]
    for pad_id, net, number, x, y, width, height, pad_type in pads:
        lines.append(
            _pad(
                ticket,
                pad_id,
                net,
                number,
                x,
                y,
                width,
                height,
                pad_type=pad_type,
            )
        )
        ticket += 1

    for via_id, x, y in (
        ("V_GND_J1_1", 150, 1400),
        ("V_GND_J1_2", 150, 1600),
    ):
        lines.append(_via(ticket, via_id, "GND", x, y))
        ticket += 1

    traces = [
        ("l_rf_tx", "RF_TX", 200, 1500, 1200, 1500, 8, 1),
        ("l_rf_harm", "RF_HARM", 700, 1440, 1200, 1440, 8, 1),
        ("l_vbat", "VBAT", 200, 1800, 3800, 1800, 50, 1),
        # Silkscreen manual-check item: deliberately close to RF_TX.
        ("SILK_RF_TX", "", 600, 1520, 1300, 1520, 6, 3),
    ]
    for line_id, net, x1, y1, x2, y2, width, layer in traces:
        lines.append(_line(ticket, line_id, net, x1, y1, x2, y2, width, layer=layer))
        ticket += 1

    pours = [
        ("GND_L2_LEFT", "GND", 15, "GND_L2_LEFT", 0, 0, 500, 2400, 0),
        ("GND_L2_RIGHT", "GND", 15, "GND_L2_RIGHT", 900, 0, 3100, 2400, 0),
        ("GND_L1_LEFT", "GND", 1, "GND_L1_LEFT", 0, 0, 300, 2400, 0),
        ("GND_L1_RIGHT", "GND", 1, "GND_L1_RIGHT", 1100, 0, 2900, 2400, 0),
        ("GND_L4_BOTTOM", "GND", 2, "GND_L4_BOTTOM", 0, 0, 4000, 2400, 0),
        ("VBAT_L3", "VBAT", 16, "VBAT_L3", 0, 0, 4000, 2400, 0),
    ]
    for pour_id, net, layer, name, x, y, width, height, priority in pours:
        lines.append(_pour(ticket, pour_id, net, layer, name, x, y, width, height, priority))
        ticket += 1

    # Manual-check keep-out region.  It is deliberately close to RF_TX, but
    # the fixed rule engine does not inspect silkscreen/keep-out geometry.
    lines.append(
        _region(
            ticket,
            "KEEPOUT_RF",
            14,
            ["R", 600, 1480, 700, 80, 0, 0],
            name="PROHIBIT",
            width=6,
        )
    )
    ticket += 1

    for primitive_id, body in (
        ('["PRIMITIVE","ALL",0]', {"display": True, "color": None}),
        ('["PRIMITIVE","DRC",0]', {"display": True, "color": "#FFCC00"}),
        ('["PRIMITIVE","PROHIBITEDREGION",0]', {"display": True, "color": "#9966FF"}),
        ('["PRIMITIVE","PARTITION",0]', {"display": True, "color": "#C0C0C0"}),
    ):
        lines.append(_record("PRIMITIVE", ticket, primitive_id, body))
        ticket += 1
    return "\n".join(lines) + "\n"


def _write_project(
    project_dir: Path,
    project_name: str,
    pcb_source: str,
    *,
    board_uuid: str,
    pcb_uuid: str,
) -> Path:
    entry = project_dir / f"{project_name}.eprj3"
    (project_dir / "pcb").mkdir(parents=True, exist_ok=True)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    metadata = {
        "name": project_name,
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
                board_uuid: {"uuid": board_uuid, "title": "Board1", "zIndex": 1}
            },
            "schematics": {},
            "sheets": {},
            "pcbs": {
                pcb_uuid: {
                    "uuid": pcb_uuid,
                    "title": "PCB1",
                    "board": board_uuid,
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
        handle.write(pcb_source)
    return entry


def build_project(project_root: str | Path, *, overwrite: bool = False) -> Path:
    """Build ``gsm_harmonic_fixture.eprj3`` and return its entry path."""

    root = Path(project_root).resolve()
    project_dir = root / "gsm_harmonic_fixture"
    entry = project_dir / "gsm_harmonic_fixture.eprj3"
    if entry.exists() and not overwrite:
        return entry
    return _write_project(
        project_dir,
        "gsm_harmonic_fixture",
        build_pcb_source(),
        board_uuid=BOARD_UUID,
        pcb_uuid=PCB_UUID,
    )


def build_fct_project(project_root: str | Path, *, overwrite: bool = False) -> Path:
    """Build ``fct_rf_probe_fixture_4l.eprj3`` and return its entry path."""

    root = Path(project_root).resolve()
    project_dir = root / FCT_PROJECT_NAME
    entry = project_dir / f"{FCT_PROJECT_NAME}.eprj3"
    if entry.exists() and not overwrite:
        return entry
    return _write_project(
        project_dir,
        FCT_PROJECT_NAME,
        build_fct_pcb_source(),
        board_uuid=FCT_BOARD_UUID,
        pcb_uuid=FCT_PCB_UUID,
    )


def ensure_demo_project(project_root: str | Path, *, overwrite: bool = False) -> Path:
    return build_project(project_root, overwrite=overwrite)


def ensure_fct_demo_project(project_root: str | Path, *, overwrite: bool = False) -> Path:
    return build_fct_project(project_root, overwrite=overwrite)
