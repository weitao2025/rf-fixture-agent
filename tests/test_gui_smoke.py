from __future__ import annotations

import os
from pathlib import Path

import pytest


def test_main_window_can_be_constructed_offscreen(tmp_path: Path):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    from PySide6.QtWidgets import QApplication

    from rf_fixture_gui.main import MainWindow
    from rf_fixture_gui.settings import GuiSettings

    application = QApplication.instance() or QApplication([])
    window = MainWindow(tmp_path, GuiSettings())
    try:
        assert "射频测试工装" in window.windowTitle()
        assert window.preview_tabs.count() == 3
        assert window.preview_tabs.tabText(2) == "AI 实时分析"
        assert window.start_button.text() == "开始 AI 改版评估"
        assert window.ai_start_button.text() == "开始 AI 实时分析"
        assert window.ai_model_label.text().startswith("AI 模型")
        assert window.ai_start_button.isEnabled() is False
        assert window.export_risk_csv_button.text() == "导出风险 CSV"
        assert window.export_risk_csv_button.isEnabled() is False
    finally:
        window.close()
        application.processEvents()
