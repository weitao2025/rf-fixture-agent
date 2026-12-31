from __future__ import annotations

import html
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QAction, QColor, QDesktopServices, QFont, QTextCursor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .cli_bridge import CliBridge, CliCancelledError, CliError
from .dialogs import SettingsDialog
from .paths import application_icon_path, runtime_root
from .settings import GuiSettings, load_settings, save_settings
from .view_models import (
    change_rows,
    format_coordinate_list,
    risk_rows,
    severity_label,
    severity_rank,
    summarize_snapshot,
)
from .worker import AiStreamWorker, CliWorker


SEVERITY_COLORS = {
    "CRITICAL": "#b42318",
    "HIGH": "#d92d20",
    "MEDIUM": "#b54708",
    "LOW": "#027a48",
    "INFO": "#475467",
}


class MainWindow(QMainWindow):
    """Main desktop shell.

    All engineering work is delegated to :class:`CliBridge`; this class only
    owns presentation, user input validation and worker-thread lifecycle.
    """

    def __init__(
        self,
        project_root: str | Path | None = None,
        settings: GuiSettings | None = None,
    ):
        super().__init__()
        self.root = Path(project_root).resolve() if project_root else runtime_root()
        self.settings = settings or load_settings()
        self.current_project: Path | None = None
        self.preview_bundle: dict[str, Any] | None = None
        self.last_result: dict[str, Any] | None = None
        self.preview_worker: CliWorker | None = None
        self.run_worker: CliWorker | None = None
        self.ai_worker: AiStreamWorker | None = None
        self.ai_answer: str = ""
        self.ai_last_answer: str = ""
        self._ai_error_message: str = ""
        self._ai_error_code: str = ""
        self._build_ui()
        self._apply_style()
        self._refresh_ai_model_label()
        self._update_buttons()
        self.statusBar().showMessage("就绪")

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        self.setWindowTitle("射频测试工装 AI 改版与风险评估")
        self.setMinimumSize(QSize(1180, 820))
        icon_path = application_icon_path()
        if icon_path:
            self.setWindowIcon(self._icon_from_path(icon_path))

        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(10, 10, 10, 10)
        root_layout.setSpacing(8)

        root_layout.addWidget(self._build_project_group())

        top_splitter = QSplitter(Qt.Orientation.Horizontal)
        top_splitter.addWidget(self._build_preview_group())
        top_splitter.addWidget(self._build_input_group())
        top_splitter.setStretchFactor(0, 3)
        top_splitter.setStretchFactor(1, 2)
        top_splitter.setSizes([720, 460])

        bottom_splitter = QSplitter(Qt.Orientation.Vertical)
        bottom_splitter.addWidget(self._build_log_group())
        bottom_splitter.addWidget(self._build_result_group())
        bottom_splitter.setStretchFactor(0, 1)
        bottom_splitter.setStretchFactor(1, 2)
        bottom_splitter.setSizes([220, 380])

        main_splitter = QSplitter(Qt.Orientation.Vertical)
        main_splitter.addWidget(top_splitter)
        main_splitter.addWidget(bottom_splitter)
        main_splitter.setStretchFactor(0, 3)
        main_splitter.setStretchFactor(1, 3)
        main_splitter.setSizes([430, 360])
        root_layout.addWidget(main_splitter, 1)

        self._build_menu()

    def _build_menu(self) -> None:
        file_menu = self.menuBar().addMenu("文件")
        choose_action = QAction("选择 .eprj3 工程", self)
        choose_action.triggered.connect(self.choose_project)
        file_menu.addAction(choose_action)
        sample_action = QAction("加载 GSM 谐波示例工程", self)
        sample_action.triggered.connect(self.load_sample_project)
        file_menu.addAction(sample_action)
        file_menu.addSeparator()
        quit_action = QAction("退出", self)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        tools_menu = self.menuBar().addMenu("工具")
        settings_action = QAction("设置...", self)
        settings_action.triggered.connect(self.open_settings)
        tools_menu.addAction(settings_action)
        open_runs_action = QAction("打开运行输出目录", self)
        open_runs_action.triggered.connect(self.open_runs_directory)
        tools_menu.addAction(open_runs_action)

        help_menu = self.menuBar().addMenu("帮助")
        about_action = QAction("关于", self)
        about_action.triggered.connect(self.show_about)
        help_menu.addAction(about_action)

    def _build_project_group(self) -> QGroupBox:
        group = QGroupBox("1. 工程选择")
        layout = QHBoxLayout(group)
        self.project_edit = QLineEdit()
        self.project_edit.setReadOnly(True)
        self.project_edit.setPlaceholderText("请选择 .eprj3 工程文件")
        layout.addWidget(QLabel("工程文件："))
        layout.addWidget(self.project_edit, 1)
        self.project_browse_button = QPushButton("浏览 .eprj3")
        self.project_browse_button.clicked.connect(self.choose_project)
        layout.addWidget(self.project_browse_button)
        self.preview_button = QPushButton("刷新预览")
        self.preview_button.clicked.connect(self.refresh_preview)
        layout.addWidget(self.preview_button)
        self.settings_button = QPushButton("设置")
        self.settings_button.clicked.connect(self.open_settings)
        layout.addWidget(self.settings_button)
        return group

    def _build_preview_group(self) -> QGroupBox:
        group = QGroupBox("2. 工程预览与改版前风险预扫描")
        layout = QVBoxLayout(group)
        self.preview_tabs = QTabWidget()

        overview_tab = QWidget()
        overview_layout = QVBoxLayout(overview_tab)
        self.overview_view = QTextBrowser()
        self.overview_view.setOpenExternalLinks(False)
        self.overview_view.setMinimumHeight(160)
        overview_layout.addWidget(self.overview_view, 1)
        self.nets_table = self._make_table(
            ["网络", "焊盘数", "走线数", "覆铜数", "走线长度 (mm)"]
        )
        overview_layout.addWidget(self.nets_table, 1)
        self.preview_tabs.addTab(overview_tab, "工程概览")

        risk_tab = QWidget()
        risk_layout = QVBoxLayout(risk_tab)
        self.risk_table = self._make_table(
            ["等级", "规则", "网络", "坐标", "原因", "工程建议"]
        )
        self.risk_table.setWordWrap(False)
        risk_layout.addWidget(self.risk_table)
        self.preview_tabs.addTab(risk_tab, "风险预扫描（0）")
        self.preview_tabs.addTab(self._build_ai_tab(), "AI 实时分析")
        layout.addWidget(self.preview_tabs)
        return group

    def _build_ai_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        self.ai_model_label = QLabel("")
        self.ai_model_label.setWordWrap(True)
        self.ai_model_label.setStyleSheet("color: #344054;")
        layout.addWidget(self.ai_model_label)
        self.ai_stage_label = QLabel("尚未开始 AI 实时分析。")
        self.ai_stage_label.setWordWrap(True)
        self.ai_stage_label.setStyleSheet("color: #475467;")
        layout.addWidget(self.ai_stage_label)
        self.ai_progress_bar = QProgressBar()
        self.ai_progress_bar.setRange(0, 100)
        self.ai_progress_bar.setValue(0)
        layout.addWidget(self.ai_progress_bar)
        self.ai_view = QPlainTextEdit()
        self.ai_view.setReadOnly(True)
        self.ai_view.setPlaceholderText(
            "点击“开始 AI 实时分析”，AI 将边分析边输出风险解读与工程建议；"
            "也可在下方输入追问，结合本次分析上下文继续对话。"
        )
        layout.addWidget(self.ai_view, 1)
        question_row = QHBoxLayout()
        self.ai_question_edit = QLineEdit()
        self.ai_question_edit.setPlaceholderText(
            "追问（可选）：例如“RF_TX 的平行耦合风险应该怎么改？”"
        )
        self.ai_question_edit.returnPressed.connect(self.ask_ai_question)
        question_row.addWidget(self.ai_question_edit, 1)
        self.ai_start_button = QPushButton("开始 AI 实时分析")
        self.ai_start_button.setObjectName("primaryButton")
        self.ai_start_button.clicked.connect(self.start_ai_analysis)
        question_row.addWidget(self.ai_start_button)
        self.ai_ask_button = QPushButton("发送追问")
        self.ai_ask_button.clicked.connect(self.ask_ai_question)
        question_row.addWidget(self.ai_ask_button)
        self.ai_stop_button = QPushButton("停止")
        self.ai_stop_button.clicked.connect(self.stop_ai_analysis)
        question_row.addWidget(self.ai_stop_button)
        layout.addLayout(question_row)
        disclaimer = QLabel(
            "AI 输出为辅助解读，固定规则引擎是主评估；不等同 SI/PI 仿真，"
            "不能替代 HFSS/ADS/CST 或实测，结论需工程师复核。"
        )
        disclaimer.setWordWrap(True)
        disclaimer.setStyleSheet("color: #667085;")
        layout.addWidget(disclaimer)
        return tab

    def _build_input_group(self) -> QGroupBox:
        group = QGroupBox("3. 改版需求与运行控制")
        layout = QVBoxLayout(group)
        hint = QLabel(
            "用自然语言描述要改什么。仅支持：新增测试点、修改走线宽度、"
            "增加隔离地铜皮、调整端口周边布局。"
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #475467;")
        layout.addWidget(hint)
        self.instruction_edit = QPlainTextEdit()
        self.instruction_edit.setPlaceholderText(
            "例如：在 J1 的 GSM_TX 网络附近、连接器右侧 4 mm 处新增一个"
            "直径 2 mm 的测试点，放到顶层。"
        )
        self.instruction_edit.setMinimumHeight(130)
        layout.addWidget(self.instruction_edit, 1)
        instruction_row = QHBoxLayout()
        self.sample_button = QPushButton("填入示例指令")
        self.sample_button.clicked.connect(self.fill_sample_instruction)
        instruction_row.addWidget(self.sample_button)
        self.instruction_count = QLabel("0 字")
        self.instruction_count.setStyleSheet("color: #667085;")
        instruction_row.addWidget(self.instruction_count, 1)
        self.instruction_edit.textChanged.connect(self._update_instruction_count)
        layout.addLayout(instruction_row)

        run_group = QGroupBox("运行")
        run_layout = QVBoxLayout(run_group)
        self.dry_run_check = QCheckBox("仅预检，不写入工程（dry-run）")
        run_layout.addWidget(self.dry_run_check)
        run_buttons = QHBoxLayout()
        self.start_button = QPushButton("开始 AI 改版评估")
        self.start_button.setObjectName("primaryButton")
        self.start_button.clicked.connect(self.start_revision)
        self.cancel_button = QPushButton("取消")
        self.cancel_button.clicked.connect(self.cancel_current_task)
        self.cancel_button.setEnabled(False)
        run_buttons.addWidget(self.start_button, 2)
        run_buttons.addWidget(self.cancel_button, 1)
        run_layout.addLayout(run_buttons)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        run_layout.addWidget(self.progress_bar)
        self.run_status_label = QLabel("就绪")
        self.run_status_label.setWordWrap(True)
        self.run_status_label.setStyleSheet("color: #475467;")
        run_layout.addWidget(self.run_status_label)
        layout.addWidget(run_group)
        return group

    def _build_log_group(self) -> QGroupBox:
        group = QGroupBox("4. 实时日志")
        layout = QVBoxLayout(group)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(5000)
        self.log_view.setFont(QFont("Consolas", 9))
        self.log_view.setPlaceholderText("CLI 输出、错误信息和验证过程会显示在这里。")
        layout.addWidget(self.log_view)
        return group

    def _build_result_group(self) -> QGroupBox:
        group = QGroupBox("5. 改版结果")
        layout = QVBoxLayout(group)
        self.result_summary = QLabel("尚未执行改版。")
        self.result_summary.setWordWrap(True)
        self.result_summary.setStyleSheet("color: #344054;")
        layout.addWidget(self.result_summary)
        self.change_table = self._make_table(
            ["#", "变更位置", "变更内容", "是否合规"]
        )
        layout.addWidget(self.change_table, 1)
        button_row = QHBoxLayout()
        self.open_report_button = QPushButton("打开 HTML 风险报告")
        self.open_report_button.clicked.connect(self.open_report)
        self.open_project_button = QPushButton("打开新版 .eprj3")
        self.open_project_button.clicked.connect(self.open_modified_project)
        self.export_changes_button = QPushButton("导出变更记录")
        self.export_changes_button.clicked.connect(self.export_changes)
        self.export_risk_csv_button = QPushButton("导出风险 CSV")
        self.export_risk_csv_button.clicked.connect(self.export_risk_csv)
        button_row.addWidget(self.open_report_button)
        button_row.addWidget(self.open_project_button)
        button_row.addWidget(self.export_changes_button)
        button_row.addWidget(self.export_risk_csv_button)
        button_row.addStretch(1)
        layout.addLayout(button_row)
        self.open_report_button.setEnabled(False)
        self.open_project_button.setEnabled(False)
        self.export_changes_button.setEnabled(False)
        self.export_risk_csv_button.setEnabled(False)
        return group

    @staticmethod
    def _make_table(headers: list[str]) -> QTableWidget:
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setAlternatingRowColors(True)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        table.horizontalHeader().setStretchLastSection(True)
        return table

    def _apply_style(self) -> None:
        self.setStyleSheet(
            """
            QGroupBox {
                font-weight: 600;
                border: 1px solid #d0d5dd;
                border-radius: 6px;
                margin-top: 8px;
                padding-top: 8px;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 4px;
            }
            QPushButton {
                padding: 5px 12px;
            }
            QPushButton#primaryButton {
                background: #175cd3;
                color: white;
                font-weight: 600;
                padding: 7px 16px;
                border-radius: 4px;
            }
            QPushButton#primaryButton:disabled {
                background: #b2ccff;
            }
            QLineEdit, QPlainTextEdit, QTableWidget, QTextBrowser {
                selection-background-color: #d1e9ff;
            }
            """
        )

    # ------------------------------------------------------------------
    # Project loading and preview
    # ------------------------------------------------------------------
    def choose_project(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "选择嘉立创 EDA 工程",
            str(self.current_project.parent if self.current_project else Path.home()),
            "嘉立创 EDA 工程 (*.eprj3);;所有文件 (*.*)",
        )
        if selected:
            self.load_project(selected)

    def load_sample_project(self) -> None:
        sample = self.root / "sample" / "gsm_harmonic_fixture" / "gsm_harmonic_fixture.eprj3"
        if not sample.exists():
            sample = (
                self.root
                / "examples"
                / "gsm_harmonic_fixture"
                / "gsm_harmonic_fixture.eprj3"
            )
        if not sample.exists():
            QMessageBox.information(
                self,
                "示例工程不存在",
                f"未找到示例工程：\n{sample}\n\n请先运行 build-demo 或手动选择工程。",
            )
            return
        self.load_project(sample)

    def load_project(self, path: str | Path) -> None:
        candidate = Path(path).expanduser().resolve()
        if not candidate.exists():
            QMessageBox.critical(self, "工程不存在", f"文件不存在：\n{candidate}")
            return
        if candidate.suffix.lower() != ".eprj3":
            QMessageBox.warning(self, "文件类型错误", "请选择 .eprj3 工程文件。")
            return
        if not os.access(candidate, os.R_OK):
            QMessageBox.critical(self, "无法读取工程", f"没有读取权限：\n{candidate}")
            return
        self.current_project = candidate
        self.project_edit.setText(str(candidate))
        self.preview_bundle = None
        self.last_result = None
        self.overview_view.clear()
        self.nets_table.setRowCount(0)
        self.risk_table.setRowCount(0)
        self.preview_tabs.setTabText(1, "风险预扫描（0）")
        self.ai_view.clear()
        self.ai_answer = ""
        self.ai_last_answer = ""
        self.ai_progress_bar.setValue(0)
        self.ai_stage_label.setText("尚未开始 AI 实时分析。")
        self._refresh_ai_model_label()
        self._clear_results()
        self.statusBar().showMessage(f"已选择工程：{candidate.name}")
        self.refresh_preview()

    def refresh_preview(self) -> None:
        if not self.current_project:
            QMessageBox.information(self, "未选择工程", "请先选择一个 .eprj3 工程。")
            return
        if self.preview_worker is not None and self.preview_worker.isRunning():
            return
        bridge = self._new_bridge()
        project = self.current_project
        worker = CliWorker(
            bridge,
            lambda log_callback, progress_callback: bridge.preview_project(
                project,
                log_callback=log_callback,
                progress_callback=progress_callback,
            ),
            self,
        )
        worker.log_line.connect(self.append_log)
        worker.progress.connect(self._on_progress)
        worker.succeeded.connect(self._on_preview_succeeded)
        worker.failed.connect(self._on_preview_failed)
        self.preview_worker = worker
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.run_status_label.setText("正在读取工程预览...")
        self.append_log(f"[GUI] 开始预览：{project}")
        self._update_buttons()
        worker.start()

    def _on_preview_succeeded(self, bundle: object) -> None:
        data = bundle if isinstance(bundle, dict) else {}
        self.preview_bundle = data
        snapshot = dict(data.get("snapshot") or {})
        assessment = dict(data.get("assessment") or {})
        self._populate_overview(snapshot)
        rows = risk_rows(assessment)
        self._populate_risk_table(rows)
        self.preview_tabs.setTabText(1, f"风险预扫描（{len(rows)}）")
        self.export_risk_csv_button.setEnabled(bool(assessment))
        self.append_log(
            f"[GUI] 预览完成：识别到 {len(rows)} 条风险，"
            f"{len(snapshot.get('nets') or [])} 个网络。"
        )
        self.run_status_label.setText(
            f"预览完成：{len(rows)} 条风险线索，可输入需求开始改版。"
        )
        self.progress_bar.setValue(100)
        self._finish_preview_worker()

    def _on_preview_failed(self, error: object) -> None:
        self.append_log(f"[GUI] 预览失败：{self._format_exception(error)}")
        self.run_status_label.setText("工程预览失败，请检查 CLI 路径和工程文件。")
        self.progress_bar.setValue(0)
        self._finish_preview_worker()
        QMessageBox.warning(
            self,
            "工程预览失败",
            self._format_exception(error, include_details=True),
        )

    def _finish_preview_worker(self) -> None:
        if self.preview_worker is not None:
            self.preview_worker.deleteLater()
            self.preview_worker = None
        self._update_buttons()

    def _populate_overview(self, snapshot: dict[str, Any]) -> None:
        summary = summarize_snapshot(snapshot)
        stackup_rows = summary.get("stackup_rows") or []
        stackup_html = "".join(
            "<tr>"
            f"<td>{html.escape(str(row['name']))}</td>"
            f"<td>{html.escape(str(row['type']))}</td>"
            f"<td>{html.escape(str(row['material']))}</td>"
            f"<td align='right'>{html.escape(str(row['thickness_mm']))}</td>"
            f"<td align='right'>{html.escape(str(row['permittivity']))}</td>"
            "</tr>"
            for row in stackup_rows
        )
        warning_html = ""
        if summary.get("warnings"):
            warning_html = (
                "<p style='color:#b54708'><b>数据警告：</b>"
                + html.escape("；".join(str(item) for item in summary["warnings"]))
                + "</p>"
            )
        stackup_empty_row = '<tr><td colspan="5">暂无叠层数据</td></tr>'
        self.overview_view.setHtml(
            f"<h3>{html.escape(str(summary['project_name']))}</h3>"
            f"<p><b>工程文件：</b>{html.escape(str(summary['project_file']))}</p>"
            f"<p><b>PCB 数：</b>{summary['pcb_count']}　"
            f"<b>图层数：</b>{summary['layer_count']}　"
            f"<b>铜层数：</b>{summary['copper_layer_count']}　"
            f"<b>总厚：</b>{summary['total_thickness_mm']} mm</p>"
            "<h4>叠层（铜层/介质层）</h4>"
            "<table border='0' cellspacing='0' cellpadding='3' width='100%'>"
            "<tr><th align='left'>名称</th><th align='left'>类型</th>"
            "<th align='left'>材料</th><th align='right'>厚度 mm</th>"
            "<th align='right'>介电常数</th></tr>"
            f"{stackup_html or stackup_empty_row}"
            "</table>"
            f"{warning_html}"
        )
        nets = summary.get("nets") or []
        self.nets_table.setRowCount(len(nets))
        for row_index, net in enumerate(nets):
            values = [
                str(net.get("name") or ""),
                str(net.get("pads", 0)),
                str(net.get("tracks", 0)),
                str(net.get("pours", 0)),
                (
                    f"{float(net['length_mm']):.2f}"
                    if net.get("length_mm") is not None
                    else "—"
                ),
            ]
            for column, value in enumerate(values):
                self.nets_table.setItem(row_index, column, QTableWidgetItem(value))

    def _populate_risk_table(self, rows: list[dict[str, Any]]) -> None:
        self.risk_table.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            severity = str(row.get("severity") or "").upper()
            severity_item = QTableWidgetItem(
                f"{row.get('severity_label') or severity_label(severity)}"
            )
            severity_item.setForeground(QColor(SEVERITY_COLORS.get(severity, "#475467")))
            severity_item.setToolTip(row.get("basis_label", "【硬规则】"))
            self.risk_table.setItem(row_index, 0, severity_item)
            values = [
                row.get("rule_id", ""),
                row.get("nets", ""),
                row.get("coordinates", ""),
                row.get("reason", ""),
                row.get("recommendation", ""),
            ]
            for column, value in enumerate(values, start=1):
                item = QTableWidgetItem(str(value))
                item.setToolTip(str(value))
                self.risk_table.setItem(row_index, column, item)

    # ------------------------------------------------------------------
    # Revision execution
    # ------------------------------------------------------------------
    def start_revision(self) -> None:
        if not self.current_project:
            QMessageBox.information(self, "未选择工程", "请先选择一个 .eprj3 工程。")
            return
        instruction = self.instruction_edit.toPlainText().strip()
        if not instruction:
            QMessageBox.information(
                self,
                "缺少改版需求",
                "请输入自然语言改版指令，例如：把 GSM_TX 顶层走线宽度从 12 mil 改成 20 mil。",
            )
            return
        if len(instruction) > 4000:
            QMessageBox.warning(
                self,
                "指令过长",
                "单次自然语言指令请控制在 4000 字以内，避免超出解析器的适用范围。",
            )
            return
        if self.run_worker is not None and self.run_worker.isRunning():
            return
        self._clear_results()
        bridge = self._new_bridge()
        project = self.current_project
        dry_run = self.dry_run_check.isChecked()
        worker = CliWorker(
            bridge,
            lambda log_callback, progress_callback: bridge.run_revision(
                project,
                instruction,
                dry_run=dry_run,
                log_callback=log_callback,
                progress_callback=progress_callback,
            ),
            self,
        )
        worker.log_line.connect(self.append_log)
        worker.progress.connect(self._on_progress)
        worker.succeeded.connect(self._on_run_succeeded)
        worker.failed.connect(self._on_run_failed)
        self.run_worker = worker
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.run_status_label.setText(
            "正在执行改版预检..." if dry_run else "正在执行 AI 改版与风险评估..."
        )
        self.append_log(
            f"[GUI] 开始改版{'（dry-run）' if dry_run else ''}：{self.current_project}"
        )
        self._update_buttons()
        worker.start()

    def _on_run_succeeded(self, bundle: object) -> None:
        data = bundle if isinstance(bundle, dict) else {}
        self.last_result = data
        result = dict(data.get("result") or {})
        manifest = dict(data.get("manifest") or {})
        change_log = dict(data.get("change_log") or {})
        rows = change_rows(change_log, manifest)
        self._populate_change_table(rows)
        self._populate_result_summary(result, manifest, len(rows))
        report_path = result.get("report_path")
        modified_project = result.get("modified_project")
        self.open_report_button.setEnabled(bool(report_path and Path(str(report_path)).exists()))
        self.open_project_button.setEnabled(
            bool(modified_project and Path(str(modified_project)).exists())
        )
        self.export_changes_button.setEnabled(bool(change_log))
        assessment = dict(data.get("assessment") or {})
        if assessment:
            self.export_risk_csv_button.setEnabled(True)
        self.progress_bar.setValue(100)
        status = str(result.get("status") or "")
        self.run_status_label.setText(
            "预检完成，未写入工程。" if status == "dry_run" else "改版完成。"
        )
        self.statusBar().showMessage(self.run_status_label.text())
        self._finish_run_worker()

    def _on_run_failed(self, error: object) -> None:
        self.append_log(f"[GUI] 改版失败：{self._format_exception(error)}")
        self.run_status_label.setText("改版失败，请查看日志与错误详情。")
        self.progress_bar.setValue(0)
        self._finish_run_worker()
        if isinstance(error, CliCancelledError):
            QMessageBox.information(self, "已取消", "当前改版任务已取消。")
        else:
            QMessageBox.critical(
                self,
                "改版失败",
                self._format_exception(error, include_details=True),
            )

    def _finish_run_worker(self) -> None:
        if self.run_worker is not None:
            self.run_worker.deleteLater()
            self.run_worker = None
        self._update_buttons()

    # ------------------------------------------------------------------
    # Real-time AI analysis
    # ------------------------------------------------------------------
    def _refresh_ai_model_label(self, model: str | None = None) -> None:
        if not hasattr(self, "ai_model_label"):
            return
        model_name = model or self.settings.llm_model or "未配置"
        base_url = self.settings.llm_base_url or "—"
        state = "已启用" if self.settings.llm_enabled else "未启用"
        self.ai_model_label.setText(f"AI 模型：{model_name} @ {base_url}（{state}）")

    def start_ai_analysis(self) -> None:
        self._start_ai(None)

    def ask_ai_question(self) -> None:
        question = self.ai_question_edit.text().strip()
        if not self.current_project:
            QMessageBox.information(self, "未选择工程", "请先选择一个 .eprj3 工程。")
            return
        if not question:
            QMessageBox.information(self, "缺少问题", "请输入要追问的问题。")
            return
        self.ai_question_edit.clear()
        self._start_ai(question)

    def _start_ai(self, question: str | None) -> None:
        if not self.current_project:
            QMessageBox.information(self, "未选择工程", "请先选择一个 .eprj3 工程。")
            return
        if self.ai_worker is not None and self.ai_worker.isRunning():
            return
        if not self.settings.llm_enabled:
            answer = QMessageBox.question(
                self,
                "尚未启用 AI",
                "当前未启用大模型。是否现在打开设置配置模型服务？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if answer == QMessageBox.StandardButton.Yes:
                self.open_settings()
            return
        fresh = not question
        self._ai_error_message = ""
        self._ai_error_code = ""
        if fresh:
            self.ai_view.clear()
            self.ai_answer = ""
            self.ai_last_answer = ""
            self.ai_progress_bar.setValue(0)
            self.ai_stage_label.setText("正在启动 AI 实时分析...")
        else:
            self.ai_view.appendPlainText(f"\n\n——— 追问：{question} ———\n")
            self.ai_stage_label.setText("正在回答追问...")
        self._refresh_ai_model_label()
        bridge = self._new_bridge()
        worker = AiStreamWorker(
            bridge,
            str(self.current_project),
            question=question,
            previous_answer=self.ai_last_answer if question else "",
            parent=self,
        )
        worker.event.connect(self._on_ai_event)
        worker.succeeded.connect(self._on_ai_succeeded)
        worker.failed.connect(self._on_ai_failed)
        self.ai_worker = worker
        self.append_log(
            f"[GUI] 开始 AI 实时分析：{self.current_project}"
            + ("（追问）" if question else "")
        )
        self._update_buttons()
        worker.start()

    def stop_ai_analysis(self) -> None:
        if self.ai_worker is not None and self.ai_worker.isRunning():
            self.append_log("[GUI] 正在停止 AI 实时分析...")
            self.ai_stage_label.setText("正在停止...")
            self.ai_worker.cancel()

    def _on_ai_event(self, event: object) -> None:
        if not isinstance(event, dict):
            return
        kind = str(event.get("event") or "")
        if kind == "stage":
            progress = event.get("progress")
            if isinstance(progress, (int, float)):
                self.ai_progress_bar.setValue(max(0, min(100, int(progress))))
            message = str(event.get("message") or "")
            if message:
                self.ai_stage_label.setText(message)
        elif kind == "meta":
            parts: list[str] = []
            if event.get("model"):
                parts.append(f"模型：{event['model']}")
            if event.get("findings") is not None:
                parts.append(f"固定规则发现 {event['findings']} 条")
            if event.get("highest_severity"):
                parts.append(f"最高等级：{severity_label(event['highest_severity'])}")
            if parts:
                self.ai_model_label.setText("　|　".join(parts))
        elif kind == "delta":
            text = str(event.get("text") or "")
            if text:
                self.ai_answer += text
                self.ai_last_answer += text
                cursor = self.ai_view.textCursor()
                cursor.movePosition(QTextCursor.MoveOperation.End)
                self.ai_view.setTextCursor(cursor)
                self.ai_view.insertPlainText(text)
                self.ai_view.ensureCursorVisible()
        elif kind == "error":
            message = str(event.get("message") or "AI 分析失败")
            self._ai_error_message = message
            self._ai_error_code = str(event.get("code") or "")
            self.ai_stage_label.setText("AI 分析失败")
            self.append_log(f"[GUI] AI 分析错误（{self._ai_error_code}）：{message}")
            self.ai_view.appendPlainText(f"\n\n[错误] {message}")
        elif kind == "done":
            final_text = str(event.get("text") or "")
            if final_text:
                self.ai_last_answer = final_text
            if event.get("model"):
                self._refresh_ai_model_label(model=str(event["model"]))
            self.ai_progress_bar.setValue(100)
            if not self._ai_error_message:
                self.ai_stage_label.setText("AI 实时分析完成，可继续追问。")

    def _on_ai_succeeded(self, result: object) -> None:
        if self._ai_error_message:
            message = self._ai_error_message
            code = self._ai_error_code
            self._ai_error_message = ""
            self._ai_error_code = ""
            self._finish_ai_worker()
            if code == "LLM_NOT_CONFIGURED":
                QMessageBox.warning(
                    self,
                    "AI 未就绪",
                    message + "\n\n请在“设置”中启用并配置大模型后重试。",
                )
            else:
                QMessageBox.warning(self, "AI 分析未完成", message)
            return
        self._finish_ai_worker()

    def _on_ai_failed(self, error: object) -> None:
        self.append_log(f"[GUI] AI 实时分析中断：{self._format_exception(error)}")
        if isinstance(error, CliCancelledError):
            self.ai_stage_label.setText("AI 分析已取消。")
        else:
            self.ai_stage_label.setText("AI 分析失败。")
            QMessageBox.critical(
                self,
                "AI 分析失败",
                self._format_exception(error, include_details=True),
            )
        self._finish_ai_worker()

    def _finish_ai_worker(self) -> None:
        if self.ai_worker is not None:
            self.ai_worker.deleteLater()
            self.ai_worker = None
        self._update_buttons()

    def _populate_change_table(self, rows: list[dict[str, Any]]) -> None:
        self.change_table.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            values = [
                str(row.get("index", row_index + 1)),
                str(row.get("location", "")),
                str(row.get("content", "")),
                str(row.get("compliant", "")),
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 3:
                    item.setForeground(
                        QColor("#027a48" if value == "通过" else "#b54708")
                    )
                self.change_table.setItem(row_index, column, item)

    def _populate_result_summary(
        self,
        result: dict[str, Any],
        manifest: dict[str, Any],
        change_count: int,
    ) -> None:
        summary = dict(result.get("summary") or {})
        verification = dict(manifest.get("verification") or {})
        drc_compare = dict(manifest.get("drc_compare") or {})
        parts = [
            f"状态：{result.get('status', 'unknown')}",
            f"变更记录：{change_count} 条",
            f"风险发现：{summary.get('findings', '—')} 条",
            f"最高等级：{severity_label(summary.get('highest_severity'))}",
            f"回读校验：{verification.get('status', '—')}",
            f"DRC：{drc_compare.get('before_total', '—')} → {drc_compare.get('after_total', '—')}",
        ]
        if result.get("run_id"):
            parts.append(f"Run ID：{result['run_id']}")
        self.result_summary.setText("　|　".join(parts))

    # ------------------------------------------------------------------
    # Result actions and settings
    # ------------------------------------------------------------------
    def open_report(self) -> None:
        if not self.last_result:
            return
        result = dict(self.last_result.get("result") or {})
        report_path = result.get("report_path")
        self._open_local_path(report_path, "HTML 风险报告")

    def open_modified_project(self) -> None:
        if not self.last_result:
            return
        result = dict(self.last_result.get("result") or {})
        modified_project = result.get("modified_project")
        self._open_local_path(modified_project, "新版 .eprj3")

    def export_changes(self) -> None:
        if not self.last_result:
            return
        change_log = self.last_result.get("change_log") or {}
        if not change_log:
            QMessageBox.information(self, "无变更记录", "本次运行没有可导出的变更记录。")
            return
        default_name = "change_log.json"
        result = dict(self.last_result.get("result") or {})
        if result.get("run_id"):
            default_name = f"change_log_{result['run_id']}.json"
        selected, _ = QFileDialog.getSaveFileName(
            self,
            "导出变更记录",
            str(Path.home() / default_name),
            "JSON 文件 (*.json);;所有文件 (*.*)",
        )
        if not selected:
            return
        try:
            Path(selected).write_text(
                json.dumps(change_log, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except OSError as exc:
            QMessageBox.critical(self, "导出失败", f"无法写入文件：\n{exc}")
            return
        self.append_log(f"[GUI] 变更记录已导出：{selected}")
        self.statusBar().showMessage(f"已导出变更记录：{selected}")

    def export_risk_csv(self) -> None:
        """Export the current assessment through the core CLI.

        The GUI never formats CSV itself; it delegates to
        ``export-risk-csv`` so column order and the UTF-8 BOM stay defined in
        one place.
        """

        assessment: dict[str, Any] = {}
        if self.last_result:
            assessment = dict(self.last_result.get("assessment") or {})
        if not assessment and self.preview_bundle:
            assessment = dict(self.preview_bundle.get("assessment") or {})
        if not assessment:
            QMessageBox.information(
                self,
                "无风险数据",
                "当前没有可导出的风险评估结果，请先执行预览或改版评估。",
            )
            return
        default_name = "risk_assessment.csv"
        result = dict((self.last_result or {}).get("result") or {})
        if result.get("run_id"):
            default_name = f"risk_assessment_{result['run_id']}.csv"
        selected, _ = QFileDialog.getSaveFileName(
            self,
            "导出风险 CSV",
            str(Path.home() / default_name),
            "CSV 文件 (*.csv);;所有文件 (*.*)",
        )
        if not selected:
            return
        bridge = self._new_bridge()
        try:
            info = bridge.export_risk_csv(
                assessment,
                selected,
                log_callback=self.append_log,
            )
        except (CliError, OSError) as exc:
            QMessageBox.critical(
                self,
                "导出失败",
                self._format_exception(exc, include_details=True),
            )
            return
        self.append_log(
            f"[GUI] 风险 CSV 已导出：{info.get('output')}（{info.get('rows')} 行）"
        )
        self.statusBar().showMessage(f"已导出风险 CSV：{selected}")

    def open_settings(self) -> None:
        dialog = SettingsDialog(self.settings, self.root, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.settings = dialog.settings()
            try:
                saved_path = save_settings(self.settings)
            except OSError as exc:
                QMessageBox.warning(self, "设置保存失败", f"无法保存设置：\n{exc}")
            else:
                self.append_log(f"[GUI] 设置已保存：{saved_path}")
            self._refresh_ai_model_label()
            self._update_buttons()

    def open_runs_directory(self) -> None:
        runs = self.root / "runs"
        runs.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(runs)))

    def show_about(self) -> None:
        QMessageBox.about(
            self,
            "关于",
            "射频测试工装 AI 改版与风险评估\n\n"
            "外部独立桌面工作流：PySide6 GUI 仅负责交互，"
            "所有 PCB 解析、改版、回读和风险评估均通过 rf_fixture_agent CLI 执行。\n\n"
            "AI 实时分析：在“AI 实时分析”页签中调用 OpenAI 兼容大模型，"
            "流式输出风险解读与工程建议，并支持对本次分析继续追问。\n\n"
            "本工具为前置设计自查，不能替代 HFSS/ADS/CST 仿真或实验室实测；"
            "仿真与 TDR 实测属于后续落地验证，不属于当前交付范围。",
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _new_bridge(self) -> CliBridge:
        return CliBridge(self.root, self.settings)

    def _icon_from_path(self, path: Path):
        from PySide6.QtGui import QIcon

        return QIcon(str(path))

    def _update_buttons(self) -> None:
        preview_running = self.preview_worker is not None and self.preview_worker.isRunning()
        run_running = self.run_worker is not None and self.run_worker.isRunning()
        ai_running = self.ai_worker is not None and self.ai_worker.isRunning()
        busy = preview_running or run_running or ai_running
        self.start_button.setEnabled(bool(self.current_project) and not busy)
        self.cancel_button.setEnabled(run_running)
        self.project_browse_button.setEnabled(not busy)
        self.preview_button.setEnabled(bool(self.current_project) and not busy)
        self.settings_button.setEnabled(not busy)
        self.ai_start_button.setEnabled(bool(self.current_project) and not busy)
        self.ai_ask_button.setEnabled(bool(self.current_project) and not busy)
        self.ai_stop_button.setEnabled(ai_running)

    def _on_progress(self, value: int, message: str) -> None:
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(max(0, min(100, int(value))))
        if message:
            self.run_status_label.setText(message)

    def append_log(self, message: str) -> None:
        text = str(message)
        if not text:
            return
        timestamp = datetime.now().strftime("%H:%M:%S")
        for line in text.splitlines():
            self.log_view.appendPlainText(f"[{timestamp}] {line}")

    def _update_instruction_count(self) -> None:
        count = len(self.instruction_edit.toPlainText())
        self.instruction_count.setText(f"{count} 字")

    def fill_sample_instruction(self) -> None:
        self.instruction_edit.setPlainText(
            "在 J1 的 GSM_TX 网络附近、连接器右侧 4 mm 处新增一个"
            "直径 2 mm 的测试点，放到顶层。"
        )

    def _clear_results(self) -> None:
        self.change_table.setRowCount(0)
        self.result_summary.setText("尚未执行改版。")
        self.open_report_button.setEnabled(False)
        self.open_project_button.setEnabled(False)
        self.export_changes_button.setEnabled(False)
        self.export_risk_csv_button.setEnabled(False)

    def cancel_current_task(self) -> None:
        if self.run_worker is not None and self.run_worker.isRunning():
            self.append_log("[GUI] 正在取消运行中的 CLI 任务...")
            self.run_status_label.setText("正在取消...")
            self.run_worker.cancel()

    def _open_local_path(self, path_value: Any, label: str) -> None:
        if not path_value:
            QMessageBox.information(self, "路径缺失", f"没有可打开的{label}。")
            return
        target = Path(str(path_value))
        if not target.exists():
            QMessageBox.warning(self, "文件不存在", f"{label}不存在：\n{target}")
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(target))):
            QMessageBox.information(
                self,
                "无法打开",
                f"系统没有关联的打开方式：\n{target}",
            )

    def _format_exception(self, error: object, *, include_details: bool = False) -> str:
        if isinstance(error, CliError):
            text = str(error)
            if include_details and error.details:
                details = json.dumps(error.details, ensure_ascii=False, indent=2)
                text += f"\n\n详细信息：\n{details[:3000]}"
            return text
        if isinstance(error, CliCancelledError):
            return str(error)
        return f"{type(error).__name__}: {error}"

    def closeEvent(self, event) -> None:
        if self.run_worker is not None and self.run_worker.isRunning():
            answer = QMessageBox.question(
                self,
                "任务仍在运行",
                "当前改版任务尚未完成。退出会终止 CLI 子进程，是否继续？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.run_worker.cancel()
            self.run_worker.wait(3000)
        if self.preview_worker is not None and self.preview_worker.isRunning():
            self.preview_worker.cancel()
            self.preview_worker.wait(3000)
        if self.ai_worker is not None and self.ai_worker.isRunning():
            self.ai_worker.cancel()
            self.ai_worker.wait(3000)
        event.accept()


def main(argv: list[str] | None = None) -> int:
    """GUI entry point."""

    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("RFFixtureAgent")
    app.setOrganizationName("RF-Fixture-Agent")
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 9))
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
