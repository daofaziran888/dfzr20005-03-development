"""测试隔离：每个用例都从示例数据重新开始，避免状态流转互相污染。"""
from __future__ import annotations

import copy

import pytest

from app.seed import SEED_ROWS
from app.store import store


def _fresh_tables():
    return copy.deepcopy({name: rows for name, rows in SEED_ROWS.items()})


@pytest.fixture(autouse=True)
def reset_store():
    store._tables = _fresh_tables()
    yield
    store._tables = _fresh_tables()
