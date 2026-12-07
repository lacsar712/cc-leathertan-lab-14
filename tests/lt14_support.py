# -*- coding: utf-8 -*-
"""lt14 三红复现/验收共用夹具。

只依赖既有骨架（db/seed/auth/http_core）与测试进程内的隔离库；
LT14 领域装配由 ``services.lt14_world`` 在修复阶段提供，
红阶段其缺失会让目标用例直接报错——这正是“先复现挂红”。
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
TESTS_DIR = Path(__file__).resolve().parent
for _p in (str(BACKEND), str(TESTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import db  # noqa: E402
from db import connect, now_iso  # noqa: E402

SEAL_BADGE = "正式封存徽"
SEAL_CODE = "SEAL-LT14-CHROME-FORMAL"
DRUM_NO = "DRUM-07"
DRUM_LABEL = "定档七号鼓"
CERT_NO = "CERT-LT14-07"
COACH_NO = "ACID-COACH-07"

CODE_LOCK = "LT14-LOCK-01"
CODE_GRAB = "LT14-GRAB-02"
CODE_LINEAGE = "LT14-LINEAGE-03"
CODE_DYE = "LT14-DYE-04"


def isolate_db(tmp_path, monkeypatch) -> Path:
    """把 db 模块的库路径重定向到 pytest 临时目录（服务函数运行时按模块全局查找）。"""
    tmp = Path(tmp_path)
    tmp.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("LEATHERTAN_DATA", str(tmp))
    monkeypatch.setattr(db, "DATA", tmp)
    monkeypatch.setattr(db, "DB_PATH", tmp / "leathertan.sqlite3")
    return db.DB_PATH


def prepare_base(tmp_path, monkeypatch) -> None:
    """隔离库 + 既有种子 + 两名工艺账号（双会话用）。"""
    isolate_db(tmp_path, monkeypatch)
    import auth
    import seed
    db.ensure_db()
    auth.ensure_users()
    seed.seed_data()
    with connect() as conn:
        for username in ("craft_a", "craft_b"):
            conn.execute(
                "INSERT OR IGNORE INTO users(username,password,role) VALUES (?,?,?)",
                (username, "leathertan", "dispatcher"),
            )
        conn.commit()


def make_world(tmp_path, monkeypatch, rogue_coach: bool = False) -> dict:
    """装配 lt14 工单世界：定档七号鼓刚挂出厂签 + 定档册封存。"""
    prepare_base(tmp_path, monkeypatch)
    from services import lt14_world

    return lt14_world.bootstrap_lt14_world(rogue_coach=rogue_coach)


def http_call(method: str, path: str, body=None, token: str | None = None):
    from http_core import handle

    headers = {}
    if token:
        headers["X-Leathertan-Token"] = token
    return handle(method, path, body if body is not None else {}, {}, headers)


def call_json(method: str, path: str, body=None, token: str | None = None):
    st, raw, _ct, _set_c, _del_c, _redir = http_call(method, path, body, token)
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        data = {"_raw": raw.decode("utf-8", "replace")}
    return st, data


def login(username: str = "dispatcher", password: str = "leathertan") -> str:
    _st, data = call_json("POST", "/api/login", {"username": username, "password": password})
    return data["token"]


def login_two_crafts() -> tuple[str, str]:
    return login("craft_a"), login("craft_b")


def table_count(table: str, where: str = "", params=()) -> int:
    sql = f"SELECT COUNT(*) AS c FROM {table}"
    if where:
        sql += f" WHERE {where}"
    with connect() as conn:
        return int(conn.execute(sql, params).fetchone()["c"])


def fetch_all(sql: str, params=()):
    with connect() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def temp_dir() -> Path:
    return Path(tempfile.mkdtemp(prefix="lt14_"))
