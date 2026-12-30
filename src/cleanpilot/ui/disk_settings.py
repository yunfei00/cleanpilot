from __future__ import annotations

from PySide6.QtCore import QSettings, QThread, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QMessageBox, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from cleanpilot.services.disk_model import ModelConfig, chat, list_models, load_key, save_key


class Task(QThread):
    result = Signal(object)
    error = Signal(str)
    progress = Signal(str)

    def __init__(self, operation, parent=None):
        super().__init__(parent)
        self.operation = operation

    def run(self):
        try:
            self.result.emit(self.operation(self.progress.emit))
        except Exception as exc:
            self.error.emit(str(exc))


def read_model(settings: QSettings) -> ModelConfig:
    provider = settings.value("disk/model/provider", "off", type=str)
    try:
        key = load_key() if provider == "compatible" else ""
    except (ImportError, OSError):
        key = ""
    return ModelConfig(provider, settings.value("disk/model/address", "", type=str),
                       settings.value("disk/model/id", "", type=str), key)


class DiskSettings(QDialog):
    def __init__(self, settings: QSettings, config: ModelConfig, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.task: Task | None = None
        self.config = config
        self.setWindowTitle("CleanPilot 设置")
        self.setMinimumWidth(490)
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs)
        scanner = QWidget()
        scanner_form = QFormLayout(scanner)
        self.executable = QLineEdit(settings.value("disk/windirstat", "", type=str))
        self.executable.setPlaceholderText("自动查找已安装的 WinDirStat")
        browse = QPushButton("浏览…")
        browse.clicked.connect(self.pick_executable)
        row = QHBoxLayout()
        row.addWidget(self.executable, 1)
        row.addWidget(browse)
        scanner_form.addRow("WinDirStat", row)
        download = QPushButton("获取 WinDirStat")
        download.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://windirstat.net/")))
        scanner_form.addRow(download)
        tabs.addTab(scanner, "扫描")

        models = QWidget()
        self.form = QFormLayout(models)
        self.provider = QComboBox()
        for key, label in (("off", "关闭"), ("ollama", "Ollama（本机或局域网）"), ("compatible", "OpenAI 兼容接口")):
            self.provider.addItem(label, key)
        self.provider.setCurrentIndex(max(0, self.provider.findData(config.provider)))
        self.address = QLineEdit(config.address)
        self.key = QLineEdit(config.key)
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.setCurrentText(config.model)
        self.form.addRow("连接方式", self.provider)
        self.form.addRow("服务地址", self.address)
        self.form.addRow("API Key", self.key)
        self.form.addRow("模型", self.model)
        actions = QHBoxLayout()
        self.fetch_button = QPushButton("获取模型列表")
        self.test_button = QPushButton("测试模型")
        self.fetch_button.clicked.connect(lambda: self.request(False))
        self.test_button.clicked.connect(lambda: self.request(True))
        actions.addWidget(self.fetch_button)
        actions.addWidget(self.test_button)
        action_widget = QWidget()
        action_widget.setLayout(actions)
        self.form.addRow(action_widget)
        self.actions = action_widget
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.form.addRow(self.status)
        tabs.addTab(models, "模型")
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setText("保存")
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        self.buttons.accepted.connect(self.save)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.provider.currentIndexChanged.connect(self.provider_changed)
        self.provider_changed()

    def pick_executable(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择 WinDirStat.exe", self.executable.text(), "WinDirStat (WinDirStat.exe)")
        if path:
            self.executable.setText(path)

    def provider_changed(self):
        provider = self.provider.currentData()
        for widget in (self.address, self.model, self.actions, self.status):
            self.form.setRowVisible(widget, provider != "off")
        self.form.setRowVisible(self.key, provider == "compatible")
        self.address.setPlaceholderText("http://192.168.1.10:11434" if provider == "ollama" else "https://服务地址/v1")
        self.status.clear()

    def model_config(self):
        provider = self.provider.currentData()
        address = self.address.text().strip()
        if provider == "ollama" and not address:
            address = "http://127.0.0.1:11434"
        return ModelConfig(provider, address, self.model.currentText().strip(), self.key.text().strip() if provider == "compatible" else "")

    def request(self, test: bool):
        config = self.model_config()
        self.set_busy(True)
        self.status.setText("正在连接…")
        operation = (lambda _: chat(config, "请只回复 OK。", "连接测试")) if test else (lambda _: list_models(config))
        self.task = Task(operation, self)
        self.task.result.connect(self.request_done)
        self.task.error.connect(self.status.setText)
        self.task.finished.connect(self.request_finished)
        self.task.start()

    def request_done(self, result):
        if isinstance(result, list):
            selected = self.model.currentText()
            self.model.clear()
            self.model.addItems(result)
            if selected:
                self.model.setCurrentText(selected)
            self.status.setText(f"找到 {len(result)} 个模型")
        else:
            self.status.setText("模型调用成功")

    def request_finished(self):
        self.task.deleteLater()
        self.task = None
        self.set_busy(False)

    def set_busy(self, busy: bool):
        for widget in (self.provider, self.address, self.key, self.model, self.actions, self.buttons):
            widget.setEnabled(not busy)

    def reject(self):
        if self.task is None:
            super().reject()

    def save(self):
        if self.task is not None:
            return
        config = self.model_config()
        try:
            if config.provider != "off":
                config.base_url()
                if not config.model:
                    raise ValueError("请先选择或手动输入模型名称")
            if config.provider == "compatible" and config.key != self.config.key:
                save_key(config.key)
        except (ValueError, OSError, ImportError) as exc:
            QMessageBox.warning(self, "无法保存", str(exc))
            return
        self.settings.setValue("disk/windirstat", self.executable.text().strip())
        self.settings.setValue("disk/model/provider", config.provider)
        self.settings.setValue("disk/model/address", config.address)
        self.settings.setValue("disk/model/id", config.model)
        self.settings.sync()
        if self.settings.status() != QSettings.Status.NoError:
            QMessageBox.warning(self, "无法保存", "无法写入 CleanPilot 设置，请检查当前用户的设置写入权限。")
            return
        self.config = config
        self.accept()
