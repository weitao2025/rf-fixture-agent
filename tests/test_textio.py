from __future__ import annotations

from rf_fixture_agent.utils.textio import decode_cli_bytes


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
