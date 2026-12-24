from __future__ import annotations

import io
import os
import subprocess
import sys

from rf_fixture_agent.utils import textio
from rf_fixture_agent.utils.textio import configure_standard_streams, decode_cli_bytes


def test_decode_utf8_chinese_console_output():
    text, encoding = decode_cli_bytes("EDA 输出：网络 GSM_TX 已加载".encode("utf-8"))
    assert text == "EDA 输出：网络 GSM_TX 已加载"
    assert encoding == "utf-8"


def test_decode_utf8_bom_console_output():
    text, encoding = decode_cli_bytes("阻抗检查完成".encode("utf-8-sig"))
    assert text == "阻抗检查完成"
    assert encoding == "utf-8-sig"


def test_decode_gbk_console_output():
    text, encoding = decode_cli_bytes("加载工程失败：路径不存在".encode("gb18030"))
    assert text == "加载工程失败：路径不存在"
    assert encoding == "gb18030"


def test_decode_utf16_console_output():
    text, encoding = decode_cli_bytes("回流路径检查".encode("utf-16"))
    assert text == "回流路径检查"
    assert encoding == "utf-16"


def test_decode_empty_or_missing_payload():
    assert decode_cli_bytes(b"") == ("", "empty")
    assert decode_cli_bytes(None) == ("", "empty")


class _RecordingStream:
    def __init__(self) -> None:
        self.kwargs: dict[str, str] = {}

    def reconfigure(self, **kwargs: str) -> None:
        self.kwargs.update(kwargs)


def test_configure_standard_streams_forces_utf8(monkeypatch):
    stdout, stderr = _RecordingStream(), _RecordingStream()
    monkeypatch.setattr(textio.sys, "stdout", stdout)
    monkeypatch.setattr(textio.sys, "stderr", stderr)

    configure_standard_streams()

    expected = {"encoding": "utf-8", "errors": "replace"}
    assert stdout.kwargs == expected
    assert stderr.kwargs == expected


def test_configure_standard_streams_ignores_streams_without_reconfigure(monkeypatch):
    monkeypatch.setattr(textio.sys, "stdout", io.StringIO())
    monkeypatch.setattr(textio.sys, "stderr", io.StringIO())

    configure_standard_streams()  # must not raise


def test_cli_help_is_utf8_when_stdout_is_piped(project_root):
    environment = os.environ.copy()
    environment.pop("PYTHONIOENCODING", None)
    # Emulate a plain pipe on Chinese Windows, where Python defaults to cp936.
    environment["PYTHONUTF8"] = "0"

    completed = subprocess.run(
        [sys.executable, str(project_root / "run_cli.py"), "--help"],
        cwd=str(project_root),
        capture_output=True,
        env=environment,
        check=True,
    )

    text = completed.stdout.decode("utf-8")
    assert "射频" in text


def test_cli_help_redirected_to_file_is_utf8(project_root, tmp_path):
    # Shell redirection attaches a real file descriptor instead of a pipe; the
    # reconfigure call must make that handle emit UTF-8 as well, not GBK.
    environment = os.environ.copy()
    environment.pop("PYTHONIOENCODING", None)
    environment["PYTHONUTF8"] = "0"
    target = tmp_path / "help.txt"

    with target.open("wb") as handle:
        subprocess.run(
            [sys.executable, str(project_root / "run_cli.py"), "--help"],
            cwd=str(project_root),
            stdout=handle,
            stderr=subprocess.STDOUT,
            env=environment,
            check=True,
        )

    text = target.read_bytes().decode("utf-8")
    assert "射频" in text
