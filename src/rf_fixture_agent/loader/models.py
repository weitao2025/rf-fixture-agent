from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


SCHEMA_ID = "rf-fixture-agent/project-loader"
SCHEMA_VERSION = "1.0.0"


@dataclass
class LoadOptions:
    """Options for a single ``.eprj3`` load.

    ``validate_format`` runs ``lceda-pro format validate`` against every
    PCB/schematic/panel source document before opening the project.  This is
    intentionally enabled by default: opening a damaged project in a GUI
    process can leave an unusable session behind, while the format validator
    gives a deterministic, machine-readable error first.
    """

    validate_format: bool = True
    include_drc: bool = False
    max_validation_problems: int = 100
    isolate_source: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class LoadedProject:
    """A structured project payload returned by :class:`ProjectLoader`."""

    data: dict[str, Any]

    @property
    def counts(self) -> dict[str, int]:
        return dict(self.data.get("counts") or {})

    @property
    def warnings(self) -> list[str]:
        return list(self.data.get("warnings") or [])

    def to_dict(self) -> dict[str, Any]:
        return self.data
