# -*- coding: utf-8 -*-
"""lt14 · 定档七号鼓偷回试酸夹具（测试与 scripts/lt14_acid_grab.py 共用）。

装配的是**修复后应保持的正确世界**：
  * tan_drum DRUM-07「定档七号鼓」状态=已签发（铬鞣转鼓，刚挂出厂签）；
  * tan_cert CERT-LT14-07 已签发（出厂鞣制签签发链）；
  * drum_designation DRUM-07 铬鞣定档册，locked=1，同挂正式封存徽；
  * 可选 rogue_coach=True：复刻事故遗留面 ACID-COACH-07（鼓面被拨成试酸）。

所有写库都走 db.connect（测试可 monkeypatch db.DATA/DB_PATH 做隔离）。
"""
from __future__ import annotations

from db import audit, connect, ensure_db, now_iso
from auth import ensure_users
from services.lt14_contract import SEAL_BADGE, SEAL_CODE

DRUM_NO = "DRUM-07"
DRUM_LABEL = "定档七号鼓"
HIDE_LOT = "HIDE-07"
CERT_NO = "CERT-LT14-07"
COACH_NO = "ACID-COACH-07"
CRAFT_USERS = ("craft_a", "craft_b")


def _upsert_drum07(conn, ts: str, actor: str) -> int:
    row = conn.execute("SELECT id FROM tan_drum WHERE drum_no=?", (DRUM_NO,)).fetchone()
    note = "定档七号鼓·铬鞣正式档·刚挂出厂签"
    if row:
        drum_id = int(row["id"])
        conn.execute(
            "UPDATE tan_drum SET hide_lot=?, chrome_pct=?, status=?, note=?, actor=?, updated_at=? WHERE id=?",
            (HIDE_LOT, 14.5, "已签发", note, actor, ts, drum_id),
        )
        return drum_id
    cur = conn.execute(
        "INSERT INTO tan_drum(drum_no, hide_lot, chrome_pct, status, note, actor, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (DRUM_NO, HIDE_LOT, 14.5, "已签发", note, actor, ts, ts),
    )
    return int(cur.lastrowid)


def _upsert_cert07(conn, ts: str, drum_id: int) -> int:
    row = conn.execute("SELECT id FROM tan_cert WHERE cert_no=?", (CERT_NO,)).fetchone()
    note = "铬鞣出厂鞣制签·正式封存"
    if row:
        cert_id = int(row["id"])
        conn.execute(
            "UPDATE tan_cert SET drum_no=?, grade=?, status=?, note=?, actor=?, updated_at=? WHERE id=?",
            (DRUM_NO, 92.5, "已签发", note, "certs", ts, cert_id),
        )
        return cert_id
    cur = conn.execute(
        "INSERT INTO tan_cert(cert_no, drum_no, grade, status, note, actor, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (CERT_NO, DRUM_NO, 92.5, "已签发", note, "certs", ts, ts),
    )
    return int(cur.lastrowid)


def _upsert_designation07(conn, ts: str, drum_id: int, actor: str) -> int:
    row = conn.execute("SELECT id FROM drum_designation WHERE drum_no=?", (DRUM_NO,)).fetchone()
    if row:
        desig_id = int(row["id"])
        conn.execute(
            "UPDATE drum_designation SET drum_label=?, bloodline='铬鞣', designation='定档', "
            "seal_badge=?, seal_code=?, cert_no=?, master_drum_id=?, locked=1, "
            "lock_state='LOCKED_SEALED', formal_status='已签发', actor=?, sealed_at=?, updated_at=? WHERE id=?",
            (DRUM_LABEL, SEAL_BADGE, SEAL_CODE, CERT_NO, drum_id, actor, ts, ts, desig_id),
        )
        return desig_id
    cur = conn.execute(
        "INSERT INTO drum_designation(drum_no, drum_label, bloodline, designation, seal_badge, seal_code, "
        "cert_no, master_drum_id, locked, lock_state, formal_status, actor, sealed_at, created_at, updated_at) "
        "VALUES (?,?, '铬鞣', '定档', ?, ?, ?, ?, 1, 'LOCKED_SEALED', '已签发', ?, ?, ?, ?)",
        (DRUM_NO, DRUM_LABEL, SEAL_BADGE, SEAL_CODE, CERT_NO, drum_id, actor, ts, ts, ts),
    )
    return int(cur.lastrowid)


def _upsert_rogue_coach(conn, ts: str, actor: str) -> int:
    row = conn.execute("SELECT id FROM tan_drum WHERE drum_no=?", (COACH_NO,)).fetchone()
    note = "文控误拨：定档鼓回试酸教练槽（事故遗留鼓面，禁止挂靠）"
    if row:
        rid = int(row["id"])
        conn.execute(
            "UPDATE tan_drum SET status='试酸', chrome_pct=0.0, note=?, actor=?, updated_at=? WHERE id=?",
            (note, "wenkong", ts, rid),
        )
        return rid
    cur = conn.execute(
        "INSERT INTO tan_drum(drum_no, hide_lot, chrome_pct, status, note, actor, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (COACH_NO, HIDE_LOT, 0.0, "试酸", note, "wenkong", ts, ts),
    )
    return int(cur.lastrowid)


def bootstrap_lt14_world(rogue_coach: bool = False, actor: str = "seeder") -> dict:
    """幂等装配 lt14 世界，返回关键 id 与徽码。"""
    ensure_users()
    ensure_db()
    # 基础八册种子（seed_data 自带 raw_hide 非空判空）
    from seed import seed_data

    seed_data()
    ts = now_iso()
    with connect() as conn:
        for username in CRAFT_USERS:
            conn.execute(
                "INSERT OR IGNORE INTO users(username, password, role) VALUES (?,?,?)",
                (username, "leathertan", "dispatcher"),
            )
        drum_id = _upsert_drum07(conn, ts, actor)
        cert_id = _upsert_cert07(conn, ts, drum_id)
        desig_id = _upsert_designation07(conn, ts, drum_id, actor)
        rogue_id = _upsert_rogue_coach(conn, ts, "wenkong") if rogue_coach else None
        conn.commit()

    audit(
        "drum_designation", desig_id, "seal_designation",
        f"{DRUM_LABEL} 铬鞣定档正式封存 {SEAL_CODE}；出厂签 {CERT_NO}", actor,
    )
    audit(
        "tan_drum", drum_id, "seal_chrome_designation",
        f"{DRUM_NO} {DRUM_LABEL} 挂出厂签 {CERT_NO}，定档铬鼓正式态锁定 {SEAL_CODE}；"
        f"禁止倒回试酸", actor,
    )
    audit(
        "tan_cert", cert_id, "issuance",
        f"出厂鞣制签 {CERT_NO} 已签发；签发链只认铬鞣定档血缘 {SEAL_CODE}", "certs",
    )
    if rogue_id is not None:
        audit(
            "tan_drum", rogue_id, "rogue_rollback_to_trial_acid",
            f"文控误拨事故夹具：{COACH_NO} 被拨成试酸教练槽；"
            f"该鼓非定档册成员，中和/染色读集合一律拒绝挂靠", "wenkong",
        )
    return {
        "drum_no": DRUM_NO,
        "drum_label": DRUM_LABEL,
        "drum_id": drum_id,
        "cert_no": CERT_NO,
        "cert_id": cert_id,
        "designation_id": desig_id,
        "rogue_coach_no": COACH_NO if rogue_coach else None,
        "rogue_coach_id": rogue_id,
        "seal_badge": SEAL_BADGE,
        "seal_code": SEAL_CODE,
    }
