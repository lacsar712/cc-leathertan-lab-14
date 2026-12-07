# -*- coding: utf-8 -*-
"""pytest 全局夹具：进程内每个用例独立 SQLite 库。

背景：db.DATA / db.DB_PATH 在 db 模块导入时按 LEATHERTAN_DATA 定型，
而部分旧用例只 monkeypatch 环境变量、不重定向模块全局；本夹具统一把
db 模块的两个全局指到当前用例 tmp_path 下的 labdb，保证全套件
（含 test_seed / test_main_chain）互不串库、不写 /data。

lt14 三个验收文件内的 lt14_support.isolate_db 会用同一个 monkeypatch
再做一次等价重定向（指向 tmp_path 根），互不冲突。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


@pytest.fixture(autouse=True)
def _isolate_db_per_test(tmp_path, monkeypatch):
    import db

    data_dir = Path(tmp_path) / "labdb"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("LEATHERTAN_DATA", str(data_dir))
    monkeypatch.setattr(db, "DATA", data_dir)
    monkeypatch.setattr(db, "DB_PATH", data_dir / "leathertan.sqlite3")
    yield
