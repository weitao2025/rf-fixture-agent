from __future__ import annotations

import csv
import hashlib
import re
from pathlib import Path
from typing import Any

from ..domain.models import DesignSnapshot
from ..rules.base import ordered_copper_layers


_BOM_ALIASES = {
    "designator": {"designator", "designators", "ref", "reference", "位号", "器件位号", "器件编号"},
    "footprint": {"footprint", "package", "封装", "封装型号"},
    "value": {"value", "comment", "值", "参数"},
    "quantity": {"quantity", "qty", "数量"},
}

_POINT_ALIASES = {
    "name": {"name", "point", "testpoint", "test_point", "测试点", "点位", "名称"},
    "net": {"net", "network", "网络"},
    "x_mm": {"x_mm", "xmm", "x(mm)", "x毫米"},
    "y_mm": {"y_mm", "ymm", "y(mm)", "y毫米"},
    "x_mil": {"x_mil", "xmil", "x(mil)"},
    "y_mil": {"y_mil", "ymil", "y(mil)"},
    "diameter_mm": {"diameter_mm", "diameter", "直径", "直径mm", "焊盘直径"},
}

_GERBER_SUFFIXES = {
    ".gbr",
    ".ger",
    ".gtl",
    ".gbl",
    ".gts",
    ".gbs",
    ".gto",
    ".gbo",
    ".gko",
    ".gm1",
    ".drl",
    ".xln",
    ".nc",
}


def _norm_header(value: object) -> str:
    return re.sub(r"[\s_\-]+", "", str(value or "").strip().lower())


def _alias_map(aliases: dict[str, set[str]]) -> dict[str, str]:
    result: dict[str, str] = {}
    for canonical, names in aliases.items():
        for name in names:
            result[_norm_header(name)] = canonical
    return result


def _read_csv(path: str | Path) -> tuple[list[str], list[dict[str, str]], list[dict[str, Any]]]:
    source = Path(path).expanduser()
    errors: list[dict[str, Any]] = []
    if not source.is_file():
        return [], [], [{"code": "FILE_NOT_FOUND", "message": f"文件不存在: {source}"}]
    try:
        with source.open("r", encoding="utf-8-sig", newline="") as handle:
            sample = handle.read(4096)
            handle.seek(0)
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
            except csv.Error:
                dialect = csv.excel
            reader = csv.DictReader(handle, dialect=dialect)
            headers = list(reader.fieldnames or [])
            rows = [dict(row) for row in reader]
    except (OSError, UnicodeError, csv.Error) as exc:
        return [], [], [{"code": "CSV_READ_ERROR", "message": f"读取 CSV 失败: {source}: {exc}"}]
    if not rows:
        errors.append({"code": "CSV_EMPTY", "message": f"CSV 没有数据行: {source}"})
    return headers, rows, errors


def _value(row: dict[str, Any], header_map: dict[str, str], field: str) -> str:
    for raw_header, raw_value in row.items():
        if header_map.get(_norm_header(raw_header)) == field:
            return str(raw_value or "").strip()
    return ""


def read_bom_csv(path: str | Path) -> dict[str, Any]:
    """Read a BOM CSV with canonical or Chinese column aliases."""

    headers, rows, errors = _read_csv(path)
    header_map = _alias_map(_BOM_ALIASES)
    canonical_headers = {header_map.get(_norm_header(header)) for header in headers}
    if "designator" not in canonical_headers:
        errors.append(
            {
                "code": "BOM_MISSING_DESIGNATOR",
                "message": "BOM 缺少位号列（designator/位号）。",
            }
        )
    items: list[dict[str, Any]] = []
    for line_number, row in enumerate(rows, start=2):
        designator = _value(row, header_map, "designator")
        if not designator:
            errors.append(
                {
                    "code": "BOM_EMPTY_DESIGNATOR",
                    "message": f"BOM 第 {line_number} 行缺少位号。",
                }
            )
            continue
        items.append(
            {
                "designator": designator,
                "footprint": _value(row, header_map, "footprint"),
                "value": _value(row, header_map, "value"),
                "quantity": _value(row, header_map, "quantity"),
            }
        )
    return {"path": str(Path(path)), "row_count": len(rows), "items": items, "errors": errors}


def read_points_csv(path: str | Path) -> dict[str, Any]:
    """Read a test-point CSV; coordinates must state their unit explicitly."""

    headers, rows, errors = _read_csv(path)
    header_map = _alias_map(_POINT_ALIASES)
    canonical_headers = {header_map.get(_norm_header(header)) for header in headers}
    if "name" not in canonical_headers or "net" not in canonical_headers:
        errors.append(
            {
                "code": "POINT_MISSING_COLUMNS",
                "message": "点位文件必须包含 name/点位 与 net/网络 列。",
            }
        )
    has_mm = {"x_mm", "y_mm"} <= canonical_headers
    has_mil = {"x_mil", "y_mil"} <= canonical_headers
    if not has_mm and not has_mil:
        errors.append(
            {
                "code": "POINT_AMBIGUOUS_UNIT",
                "message": "点位坐标必须显式标注单位：x_mm/y_mm 或 x_mil/y_mil。",
            }
        )
    points: list[dict[str, Any]] = []
    for line_number, row in enumerate(rows, start=2):
        name = _value(row, header_map, "name")
        net = _value(row, header_map, "net")
        if not name or not net:
            errors.append(
                {
                    "code": "POINT_MISSING_NAME_OR_NET",
                    "message": f"点位文件第 {line_number} 行缺少名称或网络。",
                }
            )
            continue
        point: dict[str, Any] = {"name": name, "net": net}
        try:
            if has_mm:
                x_mm = float(_value(row, header_map, "x_mm"))
                y_mm = float(_value(row, header_map, "y_mm"))
                point.update({"x_mm": x_mm, "y_mm": y_mm, "x_mil": x_mm / 0.0254, "y_mil": y_mm / 0.0254})
            else:
                x_mil = float(_value(row, header_map, "x_mil"))
                y_mil = float(_value(row, header_map, "y_mil"))
                point.update({"x_mil": x_mil, "y_mil": y_mil, "x_mm": x_mil * 0.0254, "y_mm": y_mil * 0.0254})
            diameter_text = _value(row, header_map, "diameter_mm")
            if diameter_text:
                point["diameter_mm"] = float(diameter_text)
        except (TypeError, ValueError):
            errors.append(
                {
                    "code": "POINT_INVALID_NUMBER",
                    "message": f"点位文件第 {line_number} 行坐标或直径不是合法数值。",
                }
            )
            continue
        points.append(point)
    return {"path": str(Path(path)), "row_count": len(rows), "points": points, "errors": errors}


def inspect_gerber_directory(path: str | Path) -> dict[str, Any]:
    """Inspect a Gerber folder as a file manifest (not a full Gerber parser)."""

    root = Path(path).expanduser()
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    if not root.is_dir():
        return {
            "path": str(root),
            "files": [],
            "errors": [{"code": "GERBER_DIR_NOT_FOUND", "message": f"Gerber 目录不存在: {root}"}],
            "warnings": [],
        }
    files = sorted(
        item
        for item in root.rglob("*")
        if item.is_file() and item.suffix.lower() in _GERBER_SUFFIXES
    )
    if not files:
        errors.append(
            {
                "code": "GERBER_NO_FILES",
                "message": "Gerber 目录中没有识别到 .gbr/.gtl/.gbl/.drl 等制造文件。",
            }
        )
    manifest: list[dict[str, Any]] = []
    for file_path in files:
        content = file_path.read_bytes()
        header = content[:4096].decode("latin-1", errors="replace")
        unit = "mm" if "%MOMM*%" in header else ("inch" if "%MOIN*%" in header else None)
        format_match = re.search(r"%FSLAX(\d)(\d)Y(\d)(\d)\*%", header)
        if unit is None:
            warnings.append(
                {
                    "code": "GERBER_UNIT_NOT_FOUND",
                    "message": f"{file_path.name} 未找到 %MOMM*% 或 %MOIN*% 单位声明。",
                }
            )
        manifest.append(
            {
                "name": file_path.name,
                "relative_path": str(file_path.relative_to(root)),
                "size_bytes": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
                "unit": unit,
                "coordinate_format": format_match.group(0) if format_match else None,
            }
        )
    return {"path": str(root), "files": manifest, "errors": errors, "warnings": warnings}


def validate_auxiliary_inputs(
    snapshot: DesignSnapshot,
    *,
    bom_path: str | Path | None = None,
    points_path: str | Path | None = None,
    gerber_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Cross-check optional BOM/point/Gerber inputs against the real snapshot."""

    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    checks: list[dict[str, Any]] = []

    if bom_path:
        bom = read_bom_csv(bom_path)
        errors.extend(bom["errors"])
        component_designators = {
            str(component.get("designator") or "").upper()
            for component in snapshot.components
            if component.get("designator")
        }
        if not component_designators:
            warnings.append(
                {
                    "code": "COMPONENTS_NOT_EXTRACTED",
                    "message": "快照未包含元件位号，BOM 只能做文件格式校验，不能做位号比对。",
                }
            )
        else:
            bom_designators = {item["designator"].upper() for item in bom["items"]}
            missing = sorted(bom_designators - component_designators)
            extra = sorted(component_designators - bom_designators)
            if missing:
                warnings.append(
                    {
                        "code": "BOM_DESIGNATORS_NOT_IN_SNAPSHOT",
                        "message": f"BOM 中有 {len(missing)} 个位号未出现在快照元件中。",
                        "designators": missing[:20],
                    }
                )
            if extra:
                warnings.append(
                    {
                        "code": "SNAPSHOT_DESIGNATORS_NOT_IN_BOM",
                        "message": f"快照中有 {len(extra)} 个元件位号未出现在 BOM 中。",
                        "designators": extra[:20],
                    }
                )
        checks.append(
            {
                "name": "bom",
                "path": bom["path"],
                "row_count": bom["row_count"],
                "item_count": len(bom["items"]),
            }
        )

    if points_path:
        points = read_points_csv(points_path)
        errors.extend(points["errors"])
        known_nets = snapshot.net_names
        bbox = snapshot.board_bbox_mil
        pad_by_number = {
            str(pad.get("number") or "").upper(): pad
            for pad in snapshot.pads
            if pad.get("number")
        }
        for point in points["points"]:
            if point["net"] not in known_nets:
                errors.append(
                    {
                        "code": "POINT_NET_NOT_FOUND",
                        "message": f"点位 {point['name']} 的网络 {point['net']} 不在工程中。",
                    }
                )
            if bbox is not None:
                x_mil, y_mil = float(point["x_mil"]), float(point["y_mil"])
                if not (bbox[0] <= x_mil <= bbox[2] and bbox[1] <= y_mil <= bbox[3]):
                    errors.append(
                        {
                            "code": "POINT_OUTSIDE_BOARD",
                            "message": f"点位 {point['name']} 超出板框范围。",
                            "x_mil": x_mil,
                            "y_mil": y_mil,
                        }
                    )
            existing = pad_by_number.get(point["name"].upper())
            if existing is not None and str(existing.get("net") or "") != point["net"]:
                errors.append(
                    {
                        "code": "POINT_NET_MISMATCH",
                        "message": (
                            f"点位 {point['name']} 的网络 {point['net']} 与工程焊盘网络 "
                            f"{existing.get('net')} 不一致。"
                        ),
                    }
                )
        checks.append(
            {
                "name": "points",
                "path": points["path"],
                "row_count": points["row_count"],
                "point_count": len(points["points"]),
            }
        )

    if gerber_dir:
        gerber = inspect_gerber_directory(gerber_dir)
        errors.extend(gerber["errors"])
        warnings.extend(gerber["warnings"])
        copper_count = len(ordered_copper_layers(snapshot))
        if gerber["files"] and copper_count and len(gerber["files"]) < copper_count:
            warnings.append(
                {
                    "code": "GERBER_FEWER_FILES_THAN_COPPER_LAYERS",
                    "message": (
                        f"Gerber 文件数 {len(gerber['files'])} 少于工程铜层数 {copper_count}，"
                        "请确认是否缺少层文件。"
                    ),
                }
            )
        checks.append(
            {
                "name": "gerber",
                "path": gerber["path"],
                "file_count": len(gerber["files"]),
            }
        )

    if not checks:
        warnings.append(
            {
                "code": "NO_AUXILIARY_INPUT",
                "message": "未提供 BOM、点位或 Gerber 辅助输入；仅校验了 .eprj3 快照本身。",
            }
        )

    return {
        "status": "ok" if not errors else "failed",
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
    }
