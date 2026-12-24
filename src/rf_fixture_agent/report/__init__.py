"""Self-contained HTML report rendering and external report generation."""

from .builder import build_html, write_report
from .csv_export import risk_csv_rows, write_risk_csv
from .generator import generate_report, load_snapshot_file, normalize_assessment

__all__ = [
    "build_html",
    "generate_report",
    "load_snapshot_file",
    "normalize_assessment",
    "risk_csv_rows",
    "write_report",
    "write_risk_csv",
]
