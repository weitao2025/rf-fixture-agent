"""End-to-end GUI walkthrough demo driven by a local SSE model server.

The script opens the real desktop window, loads the GSM sample project, runs
the streaming AI analysis and a follow-up question through the real
``ai-analyze`` CLI path (backed by a local OpenAI-compatible SSE server), then
executes one real trace-width revision and exports the risk CSV.  Screenshots
and artifacts are written to ``build/demo_walkthrough/``.

Usage:
    .venv-gui/Scripts/python.exe -X utf8 scripts/demo_walkthrough.py
"""

from __future__ import annotations

import json
import shutil
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import rf_fixture_gui.main as gui_main  # noqa: E402
from rf_fixture_gui.dialogs import SettingsDialog  # noqa: E402
from rf_fixture_gui.main import MainWindow  # noqa: E402
from rf_fixture_gui.settings import GuiSettings  # noqa: E402


OUT_DIR = ROOT / "build" / "demo_walkthrough"


# ----------------------------------------------------------------------
# Local OpenAI-compatible streaming model
# ----------------------------------------------------------------------
def _findings_reply(prompt: str) -> str:
    if "工程师追问：" in prompt:
        question = prompt.split("工程师追问：", 1)[1].split("\n", 1)[0].strip()
        return (
            "## 针对追问的回答\n\n"
            f"- 问题：{question}\n"
            "- 建议优先处理 CRITICAL / HIGH 等级的平行耦合与地回流问题：先把 RF_TX 走线加宽到目标线宽并保持与 VBAT 的 3W 间距，"
            "再在两者平行段之间增加 GND 隔离铜皮并打过孔缝合到参考地。\n"
            "- 改版请在“改版需求”里输入受控指令自动执行；完成后复跑固定规则与 DRC，并做实验室验证。\n"
        )
    context: dict[str, Any] | None = None
    start = prompt.find('{"project"')
    if start < 0:
        start = prompt.find("{")
    if start >= 0:
        try:
            context, _ = json.JSONDecoder().raw_decode(prompt[start:])
        except json.JSONDecodeError:
            context = None
    if not isinstance(context, dict):
        return "## 总体判断\n未能解析工程上下文，请检查工程数据。"
    summary = context.get("rule_summary") or {}
    findings = context.get("rule_findings") or []
    order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4}
    ordered = sorted(findings, key=lambda item: order.get(str(item.get("severity")), 9))
    lines = [
        "## 总体判断",
        f"固定规则共发现 {len(findings)} 条风险线索，最高等级为 "
        f"{summary.get('highest_severity') or '—'}；以下解读按等级排序，仅供参考，固定规则仍是主评估。",
        "",
        "## 关键风险解读",
    ]
    for item in ordered[:5]:
        coords = item.get("coordinates") or []
        coord = f"({coords[0].get('x')}, {coords[0].get('y')})" if coords else "—"
        nets = "、".join(item.get("nets") or []) or "—"
        lines.append(
            f"- **{item.get('severity')} · {item.get('rule_id')}**（网络：{nets}，坐标：{coord}）："
            f"{item.get('reason', '')}"
        )
    lines += ["", "## 改版与验证建议"]
    for item in ordered[:3]:
        recommendation = str(item.get("recommendation") or "").strip()
        if recommendation:
            lines.append(f"- {recommendation}")
    lines += [
        "- 改版后复跑固定规则与 DRC 对比，并做实验室验证；AI 建议不会自动执行。",
        "",
        "## 待人工复核项",
        "- 本解读未做电磁场求解，不等同 SI/PI 仿真。",
        "- 丝印、阻焊开窗、禁布区与探针压力等制造细节需人工核验。",
    ]
    return "\n".join(lines) + "\n"


def _geometry_advisory_json(prompt: str) -> str:
    """Return a strict-JSON geometry advisory citing real primitive IDs."""

    digest: dict[str, Any] = {}
    marker = "几何摘要："
    if marker in prompt:
        try:
            digest = json.loads(prompt.split(marker, 1)[1].strip())
        except json.JSONDecodeError:
            digest = {}
    lines = digest.get("lines") or []
    pours = digest.get("pours") or []

    def line_ids(nets: set[str], limit: int = 3) -> list[str]:
        result: list[str] = []
        for item in lines:
            if str(item.get("net") or "") in nets and item.get("id"):
                result.append(str(item["id"]))
                if len(result) >= limit:
                    break
        return result

    rf_ids = line_ids({"RF_TX", "GSM_TX", "PA_OUT", "RF_HARM"})
    power_ids = line_ids({"VBAT", "VCC", "VDD", "PWR"})
    ground_ids = [
        str(item.get("id"))
        for item in pours
        if str(item.get("net") or "").upper() in {"GND", "AGND", "PGND", "DGND"} and item.get("id")
    ][:2]
    risks: list[dict[str, Any]] = []
    if rf_ids and power_ids:
        risks.append(
            {
                "category": "rf_power_parallel_coupling",
                "severity": "HIGH",
                "confidence": "B",
                "explanation": "射频走线与电源/电池网络走线距离较近，存在电源噪声耦合到射频链路的隐患。",
                "recommendation": "在平行段之间增加 GND 隔离铜皮或拉大间距，改版后复跑固定规则与 DRC。",
                "primitive_ids": (rf_ids + power_ids)[:4],
            }
        )
    if ground_ids or rf_ids:
        risks.append(
            {
                "category": "rf_port_ground_continuity",
                "severity": "MEDIUM",
                "confidence": "B",
                "explanation": "射频端口附近的地铜与回流过孔需要人工确认连续性，避免回流路径过长。",
                "recommendation": "检查射频端口周围地铜覆盖与地过孔密度，必要时补充缝合地孔。",
                "primitive_ids": (ground_ids or rf_ids)[:3],
            }
        )
    return json.dumps(
        {
            "risks": risks,
            "notes": ["AI 几何推理仅基于几何摘要，未做电磁场求解，需工程师复核。"],
        },
        ensure_ascii=False,
    )


class _DemoModelServer:
    def __init__(self) -> None:
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                return

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                messages = body.get("messages") or []
                prompt = str(messages[-1].get("content") if messages else "")
                if not body.get("stream"):
                    if "辅助风险评估器" in prompt:
                        content = _geometry_advisory_json(prompt)
                    else:
                        content = "pong"
                    payload = json.dumps(
                        {"choices": [{"message": {"content": content}}]},
                        ensure_ascii=False,
                    ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return
                reply = _findings_reply(prompt)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                step = 14
                for index in range(0, len(reply), step):
                    chunk = reply[index : index + step]
                    line = "data: " + json.dumps(
                        {"choices": [{"delta": {"content": chunk}}]},
                        ensure_ascii=False,
                    )
                    self.wfile.write((line + "\n\n").encode("utf-8"))
                    self.wfile.flush()
                    time.sleep(0.03)
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    @property
    def base_url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/v1"

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


# ----------------------------------------------------------------------
# Automation helpers
# ----------------------------------------------------------------------
class _SilentBox:
    StandardButton = QMessageBox.StandardButton

    @staticmethod
    def information(parent, title, text, *args, **kwargs):
        print(f"[dialog:info] {title}: {text}", flush=True)
        return QMessageBox.StandardButton.Ok

    warning = information
    critical = information

    @staticmethod
    def question(parent, title, text, *args, **kwargs):
        print(f"[dialog:question] {title}: {text}", flush=True)
        return QMessageBox.StandardButton.Yes


def _pump(app: QApplication, seconds: float) -> None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        app.processEvents()
        time.sleep(0.02)


def _wait_for(app: QApplication, predicate, timeout: float, label: str) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.05)
    print(f"[timeout] {label}", flush=True)
    return False


def main() -> int:
    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    OUT_DIR.mkdir(parents=True)

    server = _DemoModelServer()
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 9))
    gui_main.QMessageBox = _SilentBox  # keep blocking dialogs out of automation

    settings = GuiSettings(
        llm_enabled=True,
        llm_preset="custom",
        llm_model="demo-local-model",
        llm_base_url=server.base_url,
        llm_api_key="",
        llm_timeout_s=120.0,
    )
    window = MainWindow(ROOT, settings)
    window.resize(1280, 900)
    window.show()
    _pump(app, 1.2)
    shots: list[str] = []

    def snap(name: str) -> None:
        path = OUT_DIR / name
        window.grab().save(str(path))
        shots.append(path.name)
        print(f"[shot] {name}", flush=True)

    # 0. Settings dialog: model presets
    dialog = SettingsDialog(settings, ROOT, window)
    dialog.show()
    index = next(i for i, preset in enumerate(dialog._presets) if preset.get("id") == "deepseek")
    dialog.preset_combo.setCurrentIndex(index)
    _pump(app, 0.5)
    dialog.grab().save(str(OUT_DIR / "00_settings_presets.png"))
    shots.append("00_settings_presets.png")
    print("[shot] 00_settings_presets.png", flush=True)
    dialog.close()

    # 1. Load sample project and wait for preview + baseline risk scan
    entry = ROOT / "sample" / "gsm_harmonic_fixture" / "gsm_harmonic_fixture.eprj3"
    print(f"[step] load project: {entry}", flush=True)
    window.load_project(entry)
    ok_preview = _wait_for(
        app,
        lambda: window.preview_bundle is not None and window.preview_worker is None,
        180,
        "preview",
    )
    print(f"[step] preview ok={ok_preview}", flush=True)
    window.preview_tabs.setCurrentIndex(0)
    _pump(app, 0.4)
    snap("01_project_overview.png")
    window.preview_tabs.setCurrentIndex(1)
    _pump(app, 0.4)
    snap("02_risk_preview.png")

    # 2. AI real-time analysis (streaming)
    window.preview_tabs.setCurrentIndex(2)
    print("[step] start AI analysis", flush=True)
    window.start_ai_analysis()
    _wait_for(app, lambda: len(window.ai_answer) > 60, 90, "ai stream start")
    snap("03_ai_streaming.png")
    ok_ai = _wait_for(
        app,
        lambda: window.ai_worker is None and not window._ai_error_message,
        120,
        "ai done",
    )
    print(f"[step] ai done ok={ok_ai} chars={len(window.ai_answer)}", flush=True)
    _pump(app, 0.3)
    snap("04_ai_done.png")

    # 3. Follow-up question
    window.ai_question_edit.setText("RF_TX 与 VBAT 的平行耦合应该怎么处理？")
    print("[step] ask follow-up", flush=True)
    window.ask_ai_question()
    _wait_for(
        app,
        lambda: window.ai_worker is None and window.ai_progress_bar.value() == 100,
        120,
        "ai follow-up",
    )
    print(f"[step] follow-up done chars={len(window.ai_answer)}", flush=True)
    _pump(app, 0.3)
    snap("05_ai_followup.png")

    # 4. Real controlled revision
    instruction = "把 GSM_TX 顶层走线宽度从 12 mil 改成 20 mil。"
    window.instruction_edit.setPlainText(instruction)
    print("[step] start revision", flush=True)
    window.start_revision()
    ok_run = _wait_for(
        app,
        lambda: window.run_worker is None and window.last_result is not None,
        240,
        "revision",
    )
    print(f"[step] revision ok={ok_run}", flush=True)
    _pump(app, 0.5)
    snap("06_revision_result.png")

    summary: dict[str, Any] = {
        "preview_ok": ok_preview,
        "ai_ok": ok_ai,
        "revision_ok": ok_run,
        "screenshots": shots,
    }
    if window.preview_bundle:
        assessment = window.preview_bundle.get("assessment") or {}
        summary["preview_risk_count"] = len(assessment.get("risk_list") or [])
    if window.last_result:
        result = dict(window.last_result.get("result") or {})
        summary["revision"] = {
            "status": result.get("status"),
            "run_id": result.get("run_id"),
            "summary": result.get("summary"),
            "report_path": result.get("report_path"),
            "modified_project": result.get("modified_project"),
        }
        report_path = result.get("report_path")
        if report_path and Path(str(report_path)).is_file():
            shutil.copy2(report_path, OUT_DIR / "report.html")
            summary["report_copied"] = True
        assessment = dict(window.last_result.get("assessment") or {})
        if assessment:
            try:
                info = window._new_bridge().export_risk_csv(
                    assessment,
                    OUT_DIR / "risk_assessment.csv",
                )
                summary["csv"] = info
            except Exception as exc:  # keep the walkthrough moving
                summary["csv_error"] = f"{type(exc).__name__}: {exc}"

    server.close()
    window.close()
    _pump(app, 0.5)
    (OUT_DIR / "walkthrough_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    return 0 if (ok_preview and ok_ai and ok_run) else 2


if __name__ == "__main__":
    raise SystemExit(main())
