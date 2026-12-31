from __future__ import annotations

import json
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..domain.models import DesignSnapshot
from ..errors import CliCommandError, ProjectOpenError
from ..utils.files import copy_project, hash_tree, project_root_of, resolve_project_file
from .cli import LcedaCli
from .session import LcedaSession


class SnapshotExtractor:
    """Extract a real ``DesignSnapshot`` through the lceda-pro JS bridge."""

    def __init__(self, cli: LcedaCli, js_dir: str | Path):
        self.cli = cli
        self.js_dir = Path(js_dir)
        self.script = self.js_dir / "extract_snapshot.js"
        if not self.script.exists():
            raise ProjectOpenError(f"缺少快照提取脚本: {self.script}")

    def extract(
        self,
        session: LcedaSession,
        project_file: str | Path,
        *,
        include_drc: bool = True,
    ) -> DesignSnapshot:
        entry = resolve_project_file(project_file)
        timeout_s = max(self.cli.invoke_timeout_ms / 1000.0, 300.0)
        # The CLI caps an invoke result at 8 MB; large boards (100 MB+ PCB
        # sources) exceed that with RESULT_TOO_LARGE.  Pass a temporary output
        # path so the bridge script can write the snapshot through the editor
        # file API and return only a small acknowledgement.  Small boards on
        # clients without the file API fall back to the inline return value.
        with tempfile.TemporaryDirectory(prefix="rf-snapshot-") as tmp:
            snapshot_file = Path(tmp) / "snapshot.json"
            response = session.invoke(
                code_file=self.script,
                args={"includeDrc": bool(include_drc), "outputFile": str(snapshot_file)},
                timeout_s=timeout_s,
            )
            value = response.get("value")
            if isinstance(value, dict) and value.get("snapshot_file") and snapshot_file.is_file():
                try:
                    value = json.loads(snapshot_file.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    raise ProjectOpenError(
                        "无法读取 CLI 快照临时文件",
                        details={"file": str(snapshot_file), "error": str(exc)},
                    ) from exc
        if not isinstance(value, dict):
            raise ProjectOpenError(
                "CLI 快照脚本未返回对象",
                details={"response": response},
            )
        if value.get("error"):
            raise ProjectOpenError(
                f"CLI 快照提取失败: {value['error']}",
                details={"response": value},
            )

        snapshot = DesignSnapshot.from_dict(value)
        root = project_root_of(entry)
        tree_hash = hash_tree(root)
        doctor = self.cli.doctor_info()
        meta = dict(snapshot.extraction_meta or {})
        meta.update(
            {
                "cli_version": doctor.get("bridgeVersion") or doctor.get("version"),
                "cli_endpoint": doctor.get("endpoint"),
                "cli_connected": doctor.get("connected"),
                "project_file": str(entry),
                "project_root": str(root),
                "project_hash": tree_hash["sha256"],
                "project_file_count": tree_hash["file_count"],
                "extracted_at": datetime.now(timezone.utc).isoformat(),
                "session_id": session.session_id,
                "entity_counts": snapshot.counts(),
            }
        )
        snapshot.extraction_meta = meta
        return snapshot


def extract_project_copy(
    agent: Any,
    entry: str | Path,
    *,
    include_drc: bool,
    temp_prefix: str,
    attempts: int = 2,
) -> DesignSnapshot:
    """Open a throwaway copy and extract, retrying once after a CLI timeout.

    ``lceda-pro`` occasionally stalls while opening/indexing a project (seen
    on both 100 MB motherboards and tiny CBB reuse modules) and a fresh
    session on the same project then succeeds.  One retry turns that flaky
    hang into a completed read-only analysis without touching the source.
    """

    source = Path(entry)
    last_error: CliCommandError | None = None
    for attempt in range(max(1, attempts)):
        try:
            with tempfile.TemporaryDirectory(prefix=temp_prefix) as tmp:
                work_entry = copy_project(source, tmp)
                with LcedaSession(agent.cli, work_entry) as session:
                    return agent.extractor.extract(session, work_entry, include_drc=include_drc)
        except CliCommandError as exc:
            last_error = exc
            timed_out = "timeout_s" in (exc.details or {})
            if attempt + 1 >= attempts or not timed_out:
                raise
    assert last_error is not None
    raise last_error


def extract_snapshot(
    cli: LcedaCli,
    session: LcedaSession,
    project_file: str | Path,
    js_dir: str | Path,
    *,
    include_drc: bool = True,
) -> DesignSnapshot:
    return SnapshotExtractor(cli, js_dir).extract(
        session, project_file, include_drc=include_drc
    )


def remap_snapshot_source(
    snapshot: DesignSnapshot,
    source_project: str | Path,
) -> DesignSnapshot:
    """Point snapshot metadata at the user's project, not the throwaway copy.

    Read-only commands open a temporary copy because ``lceda-pro open``
    rewrites the ``.eprj3`` entry.  The copy is deleted when the command
    returns, so reports must keep the original path and hash while preserving
    the copy hash as separate evidence.
    """

    source_entry = resolve_project_file(source_project)
    source_root = project_root_of(source_entry)
    source_hash = hash_tree(source_root)
    meta = dict(snapshot.extraction_meta or {})
    copy_hash = meta.get("project_hash")
    copy_root = meta.get("project_root")
    meta.update(
        {
            "project_file": str(source_entry),
            "project_root": str(source_root),
            "project_hash": source_hash["sha256"],
            "project_file_count": source_hash["file_count"],
            "opened_via_copy": True,
        }
    )
    if copy_hash:
        meta["copy_project_hash"] = copy_hash
    if copy_root:
        meta["copy_project_root"] = copy_root
    snapshot.extraction_meta = meta
    return snapshot
