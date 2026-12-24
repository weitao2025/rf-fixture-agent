from __future__ import annotations

from types import SimpleNamespace

import pytest

from rf_fixture_agent.cli import _instruction_from_args
from rf_fixture_agent.errors import ParameterValidationError


def test_instruction_file_preserves_utf8_text(tmp_path):
    instruction = "把 GSM_TX 顶层走线宽度从 12 mil 改成 20 mil。"
    path = tmp_path / "instruction.txt"
    path.write_text(instruction, encoding="utf-8")
    args = SimpleNamespace(instruction=None, instruction_file=str(path))
    assert _instruction_from_args(args) == instruction


def test_instruction_and_instruction_file_are_mutually_exclusive(tmp_path):
    path = tmp_path / "instruction.txt"
    path.write_text("test", encoding="utf-8")
    args = SimpleNamespace(instruction="test", instruction_file=str(path))
    with pytest.raises(ParameterValidationError):
        _instruction_from_args(args)
