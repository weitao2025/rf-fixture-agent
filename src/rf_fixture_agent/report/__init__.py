"""Self-contained HTML report rendering and external report generation."""

from .builder import build_html, write_report
from .generator import generate_report, load_snapshot_file, normalize_assessment

__all__ = ["build_html", "generate_report", "load_snapshot_file", "normalize_assessment", "write_report"]
