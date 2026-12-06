"""Shared pytest fixtures for Amber Computer test modules."""
import os
import sys
import pytest

from amber import dataset, state

_TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setenv("AMBER_WORK", str(tmp_path))
    dataset.reset_workspace()
    state.init()
    return tmp_path
