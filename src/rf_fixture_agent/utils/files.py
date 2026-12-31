from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from ..errors import ProjectValidationError


PROJECT_ENTRY_SUFFIX = ".eprj3"


def resolve_project_file(path: str | Path) -> Path:
    """Resolve a user supplied path to the ``*.eprj3`` entry file.

    ``.eprj3`` folder projects are stored as a directory that contains a
    small JSON entry file with the same base name.  For convenience the CLI
    accepts either the entry file or its containing directory.
    """

    candidate = Path(path).expanduser().resolve()
    if candidate.is_file() and candidate.suffix.lower() == PROJECT_ENTRY_SUFFIX:
        return candidate
    if candidate.is_dir():
        entries = sorted(candidate.glob(f"*{PROJECT_ENTRY_SUFFIX}"))
        if len(entries) == 1:
            return entries[0]
        if not entries:
            raise ProjectValidationError(
                f"目录中未找到 {PROJECT_ENTRY_SUFFIX} 工程入口: {candidate}",
                details={"hint": "请直接选择 .eprj3 文件或其所在目录"},
            )
        raise ProjectValidationError(
            f"目录中存在多个 {PROJECT_ENTRY_SUFFIX} 文件，请明确指定: {candidate}",
            details={"candidates": [str(p) for p in entries]},
        )
    raise ProjectValidationError(f"工程路径不存在或不是 .eprj3: {candidate}")


def project_root_of(entry_file: str | Path) -> Path:
    return resolve_project_file(entry_file).parent


def _iter_files(root: Path) -> Iterable[Path]:
    for path in sorted(root.rglob("*")):
        if path.is_file():
            yield path


def hash_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def hash_tree(root: str | Path) -> dict[str, Any]:
    """Hash every file in a folder project, including relative paths."""

    root_path = Path(root).resolve()
    digest = hashlib.sha256()
    files: list[dict[str, Any]] = []
    for path in _iter_files(root_path):
        rel = path.relative_to(root_path).as_posix()
        file_hash = hash_file(path)
        stat = path.stat()
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(file_hash.encode("ascii"))
        digest.update(b"\0")
        files.append({"path": rel, "sha256": file_hash, "size": stat.st_size})
    return {
        "root": str(root_path),
        "sha256": digest.hexdigest(),
        "files": files,
        "file_count": len(files),
    }


def copy_project(entry_file: str | Path, destination_parent: str | Path, *, suffix: str = "_rev") -> Path:
    """Copy a whole folder project and return the copied entry file path."""

    source = resolve_project_file(entry_file)
    source_root = source.parent
    destination_parent = Path(destination_parent).resolve()
    destination_parent.mkdir(parents=True, exist_ok=True)
    destination_root = destination_parent / f"{source_root.name}{suffix}"
    if destination_root.exists():
        shutil.rmtree(destination_root)
    shutil.copytree(source_root, destination_root)
    return destination_root / source.name


def write_json(path: str | Path, value: Any) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    try:
        with tmp.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp, target)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    return target


def read_json(path: str | Path, default: Any = None) -> Any:
    target = Path(path)
    if not target.exists():
        return default
    with target.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def new_run_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8]


def ensure_relative_inside(base: Path, target: Path) -> Path:
    """Guard against accidentally deleting/moving outside the run folder."""

    resolved_base = base.resolve()
    resolved_target = target.resolve()
    try:
        resolved_target.relative_to(resolved_base)
    except ValueError as exc:
        raise ProjectValidationError(
            "目标路径不在允许的工作目录内",
            details={"base": str(resolved_base), "target": str(resolved_target)},
        ) from exc
    return resolved_target
