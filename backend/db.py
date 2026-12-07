# -*- coding: utf-8 -*-
from __future__ import annotations
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DATA = Path(os.environ.get("LEATHERTAN_DATA") or "/data")
DB_PATH = DATA / "leathertan.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS raw_hide(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  hide_lot TEXT NOT NULL,
  species TEXT NOT NULL,
  wet_kg REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS lime_unhair(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lime_no TEXT NOT NULL,
  hide_lot TEXT NOT NULL,
  lime_pct REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS pickle_bath(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pickle_no TEXT NOT NULL,
  hide_lot TEXT NOT NULL,
  ph REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS tan_drum(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  drum_no TEXT NOT NULL,
  hide_lot TEXT NOT NULL,
  chrome_pct REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS neutral_retan(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  neut_no TEXT NOT NULL,
  drum_no TEXT NOT NULL,
  retan_pct REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS dye_fatliquor(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  dye_no TEXT NOT NULL,
  drum_no TEXT NOT NULL,
  fat_pct REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS dry_set(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  dry_no TEXT NOT NULL,
  drum_no TEXT NOT NULL,
  moisture_pct REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS tan_cert(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  cert_no TEXT NOT NULL,
  drum_no TEXT NOT NULL,
  grade REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  password TEXT NOT NULL,
  role TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  table_name TEXT, row_id INTEGER, action TEXT, detail TEXT, actor TEXT, created_at TEXT
);
-- lt14 · 转鼓定档册（铬鞣正式档唯一权威，定档锁）
CREATE TABLE IF NOT EXISTS drum_designation(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  drum_no TEXT NOT NULL UNIQUE,
  drum_label TEXT NOT NULL,
  bloodline TEXT NOT NULL DEFAULT '铬鞣',
  designation TEXT NOT NULL DEFAULT '定档',
  seal_badge TEXT NOT NULL DEFAULT '正式封存徽',
  seal_code TEXT NOT NULL,
  cert_no TEXT,
  master_drum_id INTEGER,
  locked INTEGER NOT NULL DEFAULT 1,
  lock_state TEXT NOT NULL DEFAULT 'LOCKED_SEALED',
  formal_status TEXT NOT NULL DEFAULT '已签发',
  actor TEXT,
  sealed_at TEXT,
  created_at TEXT,
  updated_at TEXT
);
-- lt14 · 转鼓工单卡事件流（拒码写回卡片）
CREATE TABLE IF NOT EXISTS drum_card_event(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  drum_no TEXT NOT NULL,
  drum_id INTEGER,
  event_kind TEXT NOT NULL,
  reject_code TEXT,
  message TEXT,
  actor TEXT,
  session_id TEXT,
  created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_dce_drum ON drum_card_event(drum_no);
-- lt14 · 试酸候补坞旁路队列（回改心愿）
CREATE TABLE IF NOT EXISTS trial_acid_queue(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  qno TEXT NOT NULL UNIQUE,
  drum_no TEXT NOT NULL,
  work_order TEXT,
  reason TEXT,
  actor TEXT NOT NULL,
  session_id TEXT,
  state TEXT NOT NULL DEFAULT '排队中',
  reject_code TEXT,
  created_at TEXT,
  updated_at TEXT,
  closed_at TEXT
);
-- lt14 · 试酸影子草稿边（意图物化，只读历史轨）
CREATE TABLE IF NOT EXISTS trial_acid_shadow(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  shadow_no TEXT NOT NULL UNIQUE,
  queue_id INTEGER NOT NULL,
  qno TEXT NOT NULL,
  drum_no TEXT NOT NULL,
  coach_slot TEXT NOT NULL,
  intent_kind TEXT NOT NULL DEFAULT 'TRIAL_ACID_INTENT',
  lineage TEXT NOT NULL DEFAULT '试酸意向-旁路影子(只读)',
  draft_json TEXT,
  state TEXT NOT NULL DEFAULT '已物化',
  created_at TEXT,
  updated_at TEXT,
  closed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_tas_drum ON trial_acid_shadow(drum_no);
-- 同一铬鼓至多一条在途回改心愿（争用单飞的数据库兜底）
CREATE UNIQUE INDEX IF NOT EXISTS ux_taq_active_drum
  ON trial_acid_queue(drum_no) WHERE state IN ('排队中','已受理');
"""

# 既有业务表的 lt14 卡片/血缘列（SQLite 仅支持 ADD COLUMN 的轻量迁移）
_EXTRA_COLUMNS: dict[str, list[tuple[str, str]]] = {
    "tan_drum": [
        ("last_reject_code", "TEXT"),
        ("last_reject_reason", "TEXT"),
        ("last_reject_at", "TEXT"),
    ],
    "neutral_retan": [("lineage", "TEXT"), ("seal_code", "TEXT")],
    "dye_fatliquor": [("lineage", "TEXT"), ("seal_code", "TEXT")],
}


def _migrate_columns(conn: sqlite3.Connection) -> None:
    for table, cols in _EXTRA_COLUMNS.items():
        existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        for name, decl in cols:
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    DATA.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def ensure_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        _migrate_columns(conn)
        conn.commit()


def audit(table: str, row_id: int, action: str, detail: str, actor: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at) VALUES (?,?,?,?,?,?)",
            (table, row_id, action, detail, actor, now_iso()),
        )
        conn.commit()
