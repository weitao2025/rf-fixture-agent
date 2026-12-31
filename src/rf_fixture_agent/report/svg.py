from __future__ import annotations

import html
import math
from typing import Any

from ..domain.models import DesignSnapshot
from ..rules.base import pour_polygons


NET_COLORS = {
    "rf": "#e5533d",
    "high_current": "#2f7ed8",
    "ground": "#2e9b62",
    "other": "#7a8494",
}


def _role(net: str) -> str:
    name = net.upper()
    if name.startswith(("GSM", "PA_", "HARM", "RF", "ANT", "TX", "RX")):
        return "rf"
    if name.startswith(("VBAT", "VCC", "VDD", "PWR", "+")):
        return "high_current"
    if name in {"GND", "AGND", "PGND", "DGND", "VSS"}:
        return "ground"
    return "other"


def _coordinate_mil(coordinate: dict[str, Any]) -> tuple[float, float] | None:
    if not isinstance(coordinate, dict):
        return None
    if "x_mm" in coordinate or "y_mm" in coordinate:
        return float(coordinate.get("x_mm") or 0.0) / 0.0254, float(coordinate.get("y_mm") or 0.0) / 0.0254
    x_value = coordinate.get("x", coordinate.get("x_mil"))
    y_value = coordinate.get("y", coordinate.get("y_mil"))
    if x_value is None or y_value is None:
        return None
    unit = str(coordinate.get("unit") or "mil").lower()
    factor = 1.0 / 0.0254 if unit == "mm" else 1.0
    return float(x_value) * factor, float(y_value) * factor


def _bbox(snapshot: DesignSnapshot) -> tuple[float, float, float, float]:
    points: list[tuple[float, float]] = []
    for polygon in snapshot.board_outline:
        points.extend((float(item["x"]), float(item["y"])) for item in polygon)
    if not points:
        points = [(float(pad["x"]), float(pad["y"])) for pad in snapshot.pads]
    if not points:
        return (0.0, 0.0, 1000.0, 600.0)
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def render_board_svg(snapshot: DesignSnapshot, findings: list[dict[str, Any]], width: int = 1000, height: int = 620) -> str:
    x1, y1, x2, y2 = _bbox(snapshot)
    board_w = max(x2 - x1, 1.0)
    board_h = max(y2 - y1, 1.0)
    margin = 24
    scale = min((width - margin * 2) / board_w, (height - margin * 2) / board_h)
    offset_x = (width - board_w * scale) / 2.0
    offset_y = (height - board_h * scale) / 2.0

    def sx(value: float) -> float:
        return offset_x + (value - x1) * scale

    def sy(value: float) -> float:
        # PCB Y axis points up; SVG Y axis points down.
        return height - (offset_y + (value - y1) * scale)

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-label="PCB 板图">',
        "<defs><filter id=\"glow\"><feGaussianBlur stdDeviation=\"2.2\" result=\"b\"/><feMerge><feMergeNode in=\"b\"/><feMergeNode in=\"SourceGraphic\"/></feMerge></filter></defs>",
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="16" fill="#0d1117"/>',
    ]
    # Board substrate
    for polygon in snapshot.board_outline:
        pts = " ".join(f"{sx(float(p['x'])):.2f},{sy(float(p['y'])):.2f}" for p in polygon)
        parts.append(f'<polygon points="{pts}" fill="#182431" stroke="#5b7185" stroke-width="1.5"/>')
    # Copper pours
    for pour in snapshot.pours:
        if str(pour.get("net", "")).upper() not in {"GND", "AGND", "PGND", "DGND", "VSS"}:
            continue
        polygons, _ = pour_polygons(pour)
        for polygon in polygons:
            pts = " ".join(
                f"{sx(point[0] / 0.0254):.2f},{sy(point[1] / 0.0254):.2f}"
                for point in polygon
            )
            parts.append(
                f'<polygon class="layer-{int(pour.get("layer") or 1)} pour" points="{pts}" '
                f'fill="#2e9b62" fill-opacity="0.10" stroke="#2e9b62" stroke-opacity="0.35" stroke-width="0.8"/>'
            )
    # Tracks
    for line in snapshot.lines:
        net = str(line.get("net", ""))
        color = NET_COLORS[_role(net)]
        stroke_w = max(1.4, float(line.get("width") or 1) * scale)
        parts.append(
            f'<line class="layer-{int(line.get("layer") or 1)} track" '
            f'x1="{sx(float(line["x1"])):.2f}" y1="{sy(float(line["y1"])):.2f}" '
            f'x2="{sx(float(line["x2"])):.2f}" y2="{sy(float(line["y2"])):.2f}" '
            f'stroke="{color}" stroke-width="{stroke_w:.2f}" stroke-linecap="round" '
            f'data-net="{html.escape(net)}"><title>{html.escape(net)} · {float(line.get("width") or 0):.1f} mil</title></line>'
        )
    # Pads
    for pad in snapshot.pads:
        x = sx(float(pad["x"]))
        y = sy(float(pad["y"]))
        r = max(2.2, max(float(pad.get("width") or 10), float(pad.get("height") or 10)) / 2.0 * scale)
        fill = NET_COLORS[_role(str(pad.get("net", "")))]
        if str(pad.get("pad_type", "")).upper() == "TEST":
            fill = "#f5b642"
        parts.append(
            f'<circle class="layer-{int(pad.get("layer") or 1)} pad" cx="{x:.2f}" cy="{y:.2f}" r="{r:.2f}" '
            f'fill="{fill}" fill-opacity="0.9" stroke="#f0f6fc" stroke-width="0.7">'
            f'<title>{html.escape(str(pad.get("number", "")))} · {html.escape(str(pad.get("net", "")))}</title></circle>'
        )
        if str(pad.get("pad_type", "")).upper() == "TEST":
            parts.append(f'<text x="{x:.2f}" y="{y - r - 4:.2f}" fill="#f5b642" font-size="9" text-anchor="middle">{html.escape(str(pad.get("number", "")))}</text>')
    # Vias
    for via in snapshot.vias:
        parts.append(
            f'<circle class="via" cx="{sx(float(via["x"])):.2f}" cy="{sy(float(via["y"])):.2f}" '
            f'r="2.2" fill="#c9d1d9" fill-opacity="0.8"/>'
        )
    # Risk markers
    for index, finding in enumerate(findings, start=1):
        marker_label = str(finding.get("marker_label") or index)
        marker_source = str(finding.get("source") or "fixed_rule")
        layer_classes = " ".join(
            f"layer-{int(layer)}" for layer in (finding.get("layer_ids") or []) if layer
        )
        for coordinate in finding.get("coordinates", []):
            converted = _coordinate_mil(coordinate)
            if converted is None:
                continue
            x = sx(converted[0])
            y = sy(converted[1])
            severity = str(finding.get("severity", "INFO")).lower()
            color = {
                "critical": "#ff3b30",
                "high": "#ff8c42",
                "medium": "#ffd166",
                "low": "#6fb3ff",
                "info": "#9aa7b5",
            }.get(severity, "#9aa7b5")
            title = html.escape(f"{finding.get('rule_id')} · {finding.get('severity')} · {finding.get('reason', '')}")
            parts.append(
                f'<g class="risk-marker risk-source-{html.escape(marker_source)} {layer_classes}" filter="url(#glow)" '
                f'data-risk-index="{html.escape(marker_label)}" data-rule-id="{html.escape(str(finding.get("rule_id", "")))}" '
                f'data-severity="{html.escape(str(finding.get("severity", "INFO")))}" '
                f'data-risk-source="{html.escape(marker_source)}" '
                f'data-x="{converted[0]:.2f}" data-y="{converted[1]:.2f}">'
                f'<circle cx="{x:.2f}" cy="{y:.2f}" r="11" fill="none" stroke="{color}" stroke-width="2.5" opacity="0.95"><title>{title}</title></circle>'
                f'<line x1="{x - 6:.2f}" y1="{y:.2f}" x2="{x + 6:.2f}" y2="{y:.2f}" stroke="{color}" stroke-width="1" opacity="0.85"/>'
                f'<line x1="{x:.2f}" y1="{y - 6:.2f}" x2="{x:.2f}" y2="{y + 6:.2f}" stroke="{color}" stroke-width="1" opacity="0.85"/>'
                f'<text x="{x:.2f}" y="{y + 3.5:.2f}" fill="{color}" font-size="10" font-weight="700" text-anchor="middle">{html.escape(marker_label)}</text>'
                f"</g>"
            )
    # Coordinate scale hint; the actual numbers are in the risk table.
    parts.append(
        f'<text x="{margin:.1f}" y="{height - 8:.1f}" fill="#8b949e" font-size="10">'
        f'板框坐标：X {x1:.0f}…{x2:.0f} mil / Y {y1:.0f}…{y2:.0f} mil</text>'
    )
    parts.append("</svg>")
    return "\n".join(parts)
