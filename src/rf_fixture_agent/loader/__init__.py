"""Project loading and parsing for JLCEDA Pro ``.eprj3`` folder projects."""

from .auxiliary import (
    inspect_gerber_directory,
    read_bom_csv,
    read_points_csv,
    validate_auxiliary_inputs,
)
from .models import LoadOptions, SCHEMA_ID, SCHEMA_VERSION
from .normalizer import normalize_snapshot
from .project_loader import ProjectLoader, load_project

__all__ = [
    "LoadOptions",
    "ProjectLoader",
    "SCHEMA_ID",
    "SCHEMA_VERSION",
    "inspect_gerber_directory",
    "load_project",
    "normalize_snapshot",
    "read_bom_csv",
    "read_points_csv",
    "validate_auxiliary_inputs",
]
