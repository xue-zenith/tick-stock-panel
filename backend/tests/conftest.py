"""Test isolation for the backend suite.

The application deliberately persists data under ``DATA_DIR`` in production.
Tests must never inherit that directory from a developer shell, otherwise a
local provider preference or cache can change the test path and may be mutated.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest

# 测试目录本身进入 sys.path: 契约种子/迁移助手 (signal_seeds 等) 与跨文件
# 复用的测试模块以兄弟模块导入 (与 upstream 测试布局一致, 无 tests 包)。
# 只挂 tests/conftest.py 一次即可覆盖全部子目录的收集范围。
_TESTS_DIR = Path(__file__).resolve().parent
for _p in (str(_TESTS_DIR), str(_TESTS_DIR / "backtest")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

_TEST_DATA_DIR = Path(tempfile.mkdtemp(prefix="tick-stock-panel-pytest-"))

os.environ["DATA_DIR"] = str(_TEST_DATA_DIR)

# Import after selecting the test directory so modules that capture the global
# settings object during collection already point at the isolated location.
from app.config import settings  # noqa: E402

settings.data_dir = _TEST_DATA_DIR


@pytest.fixture(autouse=True)
def isolate_runtime_data(monkeypatch: pytest.MonkeyPatch):
    """Prevent shell ``DATA_DIR`` from leaking into individual test cases.

    The environment variable is removed for each test so tests that construct
    ``Settings(_env_file=...)`` can exercise dotenv precedence as intended.
    The already-loaded application settings remain pinned to the temp folder.
    """
    monkeypatch.delenv("DATA_DIR", raising=False)
    monkeypatch.setattr(settings, "data_dir", _TEST_DATA_DIR)
    yield
