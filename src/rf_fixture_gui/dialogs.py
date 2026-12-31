from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .cli_bridge import CliBridge, CliError
from .settings import GuiSettings, load_llm_presets


class SettingsDialog(QDialog):
    """Side-panel style settings dialog for external CLI integration."""

    def __init__(
        self,
        settings: GuiSettings,
        project_root: Path,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.setMinimumWidth(640)
        self._project_root = project_root
        self._settings = replace(settings)
        self._build_ui()

    def _build_ui(self) -> None:
        root_layout = QVBoxLayout(self)

        cli_group = QGroupBox("嘉立创 EDA CLI")
        cli_layout = QFormLayout(cli_group)
        self.lceda_edit = QLineEdit(self._settings.lceda_pro_path)
        self.lceda_edit.setPlaceholderText(
            "留空则使用 config/app.yaml 的 eda.executable 或系统 PATH"
        )
        lceda_row = QHBoxLayout()
        lceda_row.addWidget(self.lceda_edit, 1)
        lceda_browse = QPushButton("浏览...")
        lceda_browse.clicked.connect(self._browse_lceda)
        lceda_row.addWidget(lceda_browse)
        cli_layout.addRow("lceda-pro 路径：", lceda_row)
        default_js_dir = self._project_root / "scripts"
        if not (default_js_dir / "extract_snapshot.js").is_file():
            default_js_dir = self._project_root / "js"
        self.js_edit = QLineEdit(self._settings.js_dir or str(default_js_dir))
        self.js_edit.setPlaceholderText("包含 extract_snapshot.js 与 apply_action.js 的目录")
        js_row = QHBoxLayout()
        js_row.addWidget(self.js_edit, 1)
        js_browse = QPushButton("浏览...")
        js_browse.clicked.connect(self._browse_js_dir)
        js_row.addWidget(js_browse)
        cli_layout.addRow("桥接 JS 目录：", js_row)
        self.test_button = QPushButton("测试 CLI 连接")
        self.test_button.clicked.connect(self._test_cli)
        cli_layout.addRow("", self.test_button)
        root_layout.addWidget(cli_group)

        llm_group = QGroupBox("AI 大模型（实时风险解读）")
        llm_layout = QFormLayout(llm_group)
        self.llm_enabled = QCheckBox("启用 AI 实时分析与 LLM 辅助推理（推荐）")
        self.llm_enabled.setChecked(self._settings.llm_enabled)
        llm_layout.addRow(self.llm_enabled)
        self._presets = load_llm_presets(self._project_root)
        self.preset_combo = QComboBox()
        for preset in self._presets:
            self.preset_combo.addItem(str(preset.get("name") or preset.get("id")), preset)
        llm_layout.addRow("模型服务预设：", self.preset_combo)
        self.preset_note = QLabel("")
        self.preset_note.setWordWrap(True)
        self.preset_note.setStyleSheet("color: #667085;")
        llm_layout.addRow("", self.preset_note)
        self._select_initial_preset()
        self.base_url_edit = QLineEdit(self._settings.llm_base_url)
        llm_layout.addRow("Base URL：", self.base_url_edit)
        self.model_edit = QLineEdit(self._settings.llm_model)
        llm_layout.addRow("模型名称：", self.model_edit)
        self.api_key_edit = QLineEdit(self._settings.llm_api_key)
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("仅通过环境变量传给 CLI，不写入命令行；本地 Ollama 可留空")
        llm_layout.addRow("API Key：", self.api_key_edit)
        self.save_api_key = QCheckBox("将 API Key 保存到本机设置文件")
        self.save_api_key.setChecked(self._settings.save_api_key)
        llm_layout.addRow("", self.save_api_key)
        self.timeout_spin = QDoubleSpinBox()
        self.timeout_spin.setRange(5.0, 600.0)
        self.timeout_spin.setDecimals(1)
        self.timeout_spin.setSuffix(" 秒")
        self.timeout_spin.setValue(float(self._settings.llm_timeout_s))
        llm_layout.addRow("请求超时：", self.timeout_spin)
        self.model_test_button = QPushButton("测试模型连接")
        self.model_test_button.clicked.connect(self._test_model)
        llm_layout.addRow("", self.model_test_button)
        note = QLabel(
            "提示：AI 实时解读仅做辅助分析，固定规则仍是主评估；"
            "所有 AI 结论必须由工程师复核，不能替代 HFSS/ADS/CST 或实测；"
            "仿真/实测属于后续落地验证，不是本工具运行前提。"
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: #666666;")
        llm_layout.addRow(note)
        self.preset_combo.currentIndexChanged.connect(self._apply_preset)
        self.llm_enabled.toggled.connect(self._update_llm_enabled)
        self._update_llm_enabled(self.llm_enabled.isChecked())
        root_layout.addWidget(llm_group)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root_layout.addWidget(buttons)

    def _select_initial_preset(self) -> None:
        target_id = str(self._settings.llm_preset or "custom")
        selected = -1
        for index, preset in enumerate(self._presets):
            if str(preset.get("id")) == target_id:
                selected = index
                break
        if selected < 0:
            for index, preset in enumerate(self._presets):
                if (
                    str(preset.get("base_url") or "").rstrip("/")
                    == str(self._settings.llm_base_url or "").rstrip("/")
                    and str(preset.get("model") or "") == str(self._settings.llm_model or "")
                ):
                    selected = index
                    break
        if selected < 0:
            for index, preset in enumerate(self._presets):
                if str(preset.get("id")) == "custom":
                    selected = index
                    break
        if selected < 0 and self._presets:
            selected = 0
        if selected >= 0:
            self.preset_combo.blockSignals(True)
            self.preset_combo.setCurrentIndex(selected)
            self.preset_combo.blockSignals(False)
        self._update_preset_note(self.preset_combo.currentData() or {})

    def _update_preset_note(self, preset: dict) -> None:
        note = str(preset.get("note") or "")
        if preset.get("requires_api_key") is False:
            note = (note + "（本地模型无需 API Key）").strip()
        self.preset_note.setText(note)

    def _apply_preset(self, index: int) -> None:
        preset = self.preset_combo.itemData(index) or {}
        base_url = str(preset.get("base_url") or "")
        model = str(preset.get("model") or "")
        if base_url:
            self.base_url_edit.setText(base_url)
        if model:
            self.model_edit.setText(model)
        self._update_preset_note(preset)

    def _test_model(self) -> None:
        settings = replace(self._collect_settings(), llm_enabled=True)
        bridge = CliBridge(self._project_root, settings)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            info = bridge.ai_check()
        except CliError as exc:
            QMessageBox.critical(self, "模型连接失败", str(exc))
            return
        finally:
            QApplication.restoreOverrideCursor()
        QMessageBox.information(
            self,
            "模型连接成功",
            "模型: {}\nBase URL: {}\n延迟: {} 秒\n回复: {}".format(
                info.get("model", ""),
                info.get("base_url", ""),
                info.get("latency_s", "—"),
                info.get("reply", ""),
            ),
        )

    def _update_llm_enabled(self, enabled: bool) -> None:
        for widget in (
            self.preset_combo,
            self.base_url_edit,
            self.model_edit,
            self.api_key_edit,
            self.save_api_key,
            self.timeout_spin,
        ):
            widget.setEnabled(enabled)

    def _browse_lceda(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "选择 lceda-pro 可执行文件",
            str(self._project_root),
            "可执行文件 (*.exe);;所有文件 (*.*)",
        )
        if selected:
            self.lceda_edit.setText(selected)

    def _browse_js_dir(self) -> None:
        selected = QFileDialog.getExistingDirectory(
            self,
            "选择桥接 JS 脚本目录",
            self.js_edit.text() or str(self._project_root / "js"),
        )
        if selected:
            self.js_edit.setText(selected)

    def _test_cli(self) -> None:
        settings = self._collect_settings()
        bridge = CliBridge(self._project_root, settings)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = bridge.doctor()
        except CliError as exc:
            QMessageBox.critical(self, "CLI 连接失败", str(exc))
            return
        finally:
            QApplication.restoreOverrideCursor()
        cli_info = result.get("cli") or {}
        QMessageBox.information(
            self,
            "CLI 连接成功",
            "lceda-pro: {}\n版本: {}\nEndpoint: {}".format(
                result.get("executable", ""),
                cli_info.get("version", "unknown"),
                cli_info.get("endpoint", "unknown"),
            ),
        )

    def _collect_settings(self) -> GuiSettings:
        preset = self.preset_combo.currentData() or {}
        return GuiSettings(
            lceda_pro_path=self.lceda_edit.text().strip(),
            js_dir=self.js_edit.text().strip(),
            llm_enabled=self.llm_enabled.isChecked(),
            llm_preset=str(preset.get("id") or "custom"),
            llm_base_url=self.base_url_edit.text().strip(),
            llm_model=self.model_edit.text().strip(),
            llm_api_key=self.api_key_edit.text(),
            llm_timeout_s=float(self.timeout_spin.value()),
            save_api_key=self.save_api_key.isChecked(),
        )

    def settings(self) -> GuiSettings:
        return self._collect_settings()
