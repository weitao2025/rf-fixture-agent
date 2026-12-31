from __future__ import annotations

from pathlib import Path
from typing import Any

from ..errors import ProjectOpenError
from .cli import LcedaCli, SessionInfo


class LcedaSession:
    """Context manager that always destroys the CLI-created editor session."""

    def __init__(self, cli: LcedaCli, project_file: str | Path, *, headless: bool | None = None):
        self.cli = cli
        self.project_file = Path(project_file)
        self.headless = headless
        self.info: SessionInfo | None = None

    @property
    def session_id(self) -> str:
        if not self.info:
            raise ProjectOpenError("会话尚未打开")
        return self.info.session_id

    def __enter__(self) -> "LcedaSession":
        self.info = self.cli.open_project(self.project_file, headless=self.headless)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self.info:
            session_id = self.info.session_id
            try:
                self.cli.close_session(session_id, destroy=True, timeout_s=30.0)
            except Exception:
                # A timed-out or stuck CLI session can reject close; abort it
                # so it never lingers as an "alive" session that slows later
                # EDA launches.
                try:
                    self.cli.abort_session(session_id)
                except Exception:
                    pass
            finally:
                self.info = None

    def invoke(self, code_file: str | Path | None = None, *, code: str | None = None, args: dict[str, Any] | None = None, timeout_s: float | None = None) -> dict[str, Any]:
        return self.cli.invoke(self.session_id, code_file=code_file, code=code, args=args, timeout_s=timeout_s)

    def open_pcb(self, pcb_uuid: str | None = None) -> dict[str, Any]:
        args = {"pcbUuid": pcb_uuid} if pcb_uuid else {}
        response = self.invoke(code=OPEN_PCB_JS, args=args)
        value = response.get("value") or {}
        if not value.get("ok", False):
            raise ProjectOpenError("PCB 文档未就绪", details=value)
        return value


OPEN_PCB_JS = r"""
const args = (typeof __CLI__ !== 'undefined' && __CLI__.args) || {};
try {
  await eda.dmt_Project.waitForReady();
} catch (error) {
  // Older builds may not expose waitForReady; the retry loop below still helps.
}
let pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const pcbWaitDeadline = Date.now() + 120000;
while ((!pcbs || !pcbs.length) && Date.now() < pcbWaitDeadline) {
  await new Promise(resolve => setTimeout(resolve, 500));
  pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
}
if (!pcbs || !pcbs.length) throw new Error('NO_PCB');
const target = args.pcbUuid ? pcbs.find(p => p.uuid === args.pcbUuid) : pcbs[0];
if (!target) throw new Error('PCB_NOT_FOUND');
const tabId = await eda.dmt_EditorControl.openDocument(target.uuid);
const ready = await eda.dmt_EditorControl.waitForDocumentReady(tabId);
return {ok: !!ready, pcb: target, tabId};
"""
