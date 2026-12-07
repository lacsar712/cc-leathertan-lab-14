# -*- coding: utf-8 -*-
"""皮革鞣制台 · 试酸候补坞（lt14 乙路工程形态）。

职责边界（三红分服务之一，对应“试酸候补坞”假绿红面）：
  * 工单详情触发的“回改试酸”心愿只落旁路队列 ``trial_acid_queue``，
    并在**同一事务**物化影子草稿边 ``trial_acid_shadow``（跨表双写）；
  * 转鼓正式主档 ``tan_drum`` 与定档册 ``drum_designation`` 零改；
  * 同一铬鼓在途心愿单飞：进程锁 + 部分唯一索引双保险，
    双工艺并发抢回时恰好一路受理、至多一路被拒（LT14-GRAB-02 / 409）；
  * 班长抬正后，队列与影子同沉“只读历史轨”；
  * 本服务不向中和/染色读集合提供候选——定档鼓与试酸意图禁止混读。
"""
from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime
from typing import Any

from db import audit, connect, now_iso
from services.lt14_contract import (
    CODE_GRAB,
    QUEUE_ACTIVE_STATES,
    SEAL_CODE,
    SEAL_SURFACE,
    Lt14Error,
)

# 进程内单飞锁：同进程并发线程（含 pytest 双会话线程）串行化抢回判定
_GRAB_LOCK = threading.Lock()


def _new_no(prefix: str) -> str:
    return f"{prefix}-{datetime.now().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6].upper()}"


def _coach_slot(drum_no: str) -> str:
    digits = "".join(ch for ch in str(drum_no) if ch.isdigit())
    return f"ACID-COACH-{digits or '00'}"


def _get_queue(qid: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM trial_acid_queue WHERE id=?", (qid,)).fetchone()
    return dict(r) if r else None


def _get_shadow_by_queue(qid: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM trial_acid_shadow WHERE queue_id=?", (qid,)).fetchone()
    return dict(r) if r else None


def active_request(drum_no: str) -> dict[str, Any] | None:
    """该铬鼓当前在途（排队中/已受理）的回改心愿。"""
    placeholders = ",".join("?" for _ in QUEUE_ACTIVE_STATES)
    with connect() as conn:
        r = conn.execute(
            f"SELECT * FROM trial_acid_queue WHERE drum_no=? AND state IN ({placeholders}) "
            "ORDER BY id DESC LIMIT 1",
            (drum_no, *QUEUE_ACTIVE_STATES),
        ).fetchone()
    return dict(r) if r else None


def create_request(
    payload: dict[str, Any], actor: str, session_id: str | None = None
) -> dict[str, Any]:
    """受理一条回改试酸心愿：队列 + 影子同事务双写；重复抢回单飞拒绝。"""
    data = dict(payload or {})
    drum_no = str(data.get("drum_no") or "").strip()
    if not drum_no:
        raise ValueError("drum_no不能为空")
    reason = str(data.get("reason") or "工单详情触发回试酸")
    work_order = str(data.get("work_order") or "WO-LT14-DETAIL")

    # 候补坞只服务“已正式封存的铬鞣定档鼓”的回改心愿；其余引用不受理
    from services import drums_svc

    desig = drums_svc.get_designation(drum_no)
    if not desig or int(desig.get("locked") or 0) != 1:
        raise ValueError(f"试酸候补坞只受理已正式封存的铬鞣定档鼓：{drum_no}")

    with _GRAB_LOCK:
        existing = active_request(drum_no)
        if existing:
            message = (
                f"铬鼓 {drum_no} 已有在途试酸回改心愿 {existing['qno']}；"
                f"双工艺抢回单飞，重复请求拒（拒码 {CODE_GRAB}）"
            )
            drums_svc.record_reject(
                drum_no, CODE_GRAB, message, actor,
                kind="GRAB_REJECT", session_id=session_id,
            )
            audit("trial_acid_queue", int(existing["id"]), "grab_reject", message, actor)
            raise Lt14Error(
                message,
                code=CODE_GRAB,
                http_status=409,
                payload={"drum_no": drum_no, "existing_qno": existing["qno"]},
            )

        qno = _new_no("TAQ")
        shadow_no = _new_no("TAS")
        coach_slot = _coach_slot(drum_no)
        ts = now_iso()
        draft = {
            "wish": "return_to_trial_acid",
            "drum_no": drum_no,
            "work_order": work_order,
            "reason": reason,
            "actor": actor,
            "session_id": session_id,
            "mode": "BYPASS_QUEUE_SHADOW",
            "master_mutation": False,
            "coach_slot": coach_slot,
        }
        qid: int
        try:
            with connect() as conn:
                cur = conn.execute(
                    "INSERT INTO trial_acid_queue("
                    "qno, drum_no, work_order, reason, actor, session_id, state, created_at, updated_at"
                    ") VALUES (?,?,?,?,?,?, '排队中', ?, ?)",
                    (qno, drum_no, work_order, reason, actor, session_id, ts, ts),
                )
                qid = int(cur.lastrowid)
                conn.execute(
                    "INSERT INTO trial_acid_shadow("
                    "shadow_no, queue_id, qno, drum_no, coach_slot, intent_kind, lineage, "
                    "draft_json, state, created_at, updated_at"
                    ") VALUES (?,?,?,?,?, 'TRIAL_ACID_INTENT', '试酸意向-旁路影子(只读)', ?, "
                    "'已物化', ?, ?)",
                    (
                        shadow_no, qid, qno, drum_no, coach_slot,
                        json.dumps(draft, ensure_ascii=False), ts, ts,
                    ),
                )
                conn.commit()
        except Exception as exc:  # 部分唯一索引兜底跨连接/跨进程争用
            if "UNIQUE" in str(exc).upper():
                existing = active_request(drum_no)
                message = (
                    f"铬鼓 {drum_no} 并发抢回触发单飞约束，重复请求拒（拒码 {CODE_GRAB}）"
                )
                drums_svc.record_reject(
                    drum_no, CODE_GRAB, message, actor,
                    kind="GRAB_REJECT", session_id=session_id,
                )
                raise Lt14Error(
                    message,
                    code=CODE_GRAB,
                    http_status=409,
                    payload={
                        "drum_no": drum_no,
                        "existing_qno": existing["qno"] if existing else None,
                    },
                ) from exc
            raise

    audit(
        "trial_acid_queue", qid, "queue_request",
        f"回改心愿落旁路队列 {qno}（转鼓正式主档零改）", actor,
    )
    audit(
        "trial_acid_shadow", qid, "shadow_materialize",
        f"影子草稿物化 {shadow_no} → 教练槽 {coach_slot}（只读意图边）", actor,
    )
    q = _get_queue(qid)
    s = _get_shadow_by_queue(qid)
    assert q is not None and s is not None
    return {"queue": q, "shadow": s, "surface_seal": dict(SEAL_SURFACE)}


def dock_board(limit: int = 200) -> dict[str, Any]:
    """试酸候补坞面：队列 + 影子；坞面同挂正式封存徽（治理徽），影子另挂旁路意向签。"""
    from services import drums_svc

    with connect() as conn:
        qrows = conn.execute(
            "SELECT * FROM trial_acid_queue ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        srows = conn.execute(
            "SELECT * FROM trial_acid_shadow ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    queues = [dict(r) for r in qrows]
    shadows = [dict(r) for r in srows]
    for q in queues:
        d = drums_svc.get_designation(str(q.get("drum_no") or ""))
        q["seal_code_ref"] = d["seal_code"] if d else SEAL_CODE
        q["lane_tag"] = "试酸旁路心愿"
    for s in shadows:
        d = drums_svc.get_designation(str(s.get("drum_no") or ""))
        s["seal_code_ref"] = d["seal_code"] if d else SEAL_CODE
        s["lane_tag"] = "试酸旁路意向"
    active = [q for q in queues if q.get("state") in QUEUE_ACTIVE_STATES]
    return {
        "surface": "试酸候补坞",
        "title": "试酸候补坞 · 旁路队列 + 影子草稿",
        "surface_seal": dict(SEAL_SURFACE),
        "seal_code": SEAL_CODE,
        "queue": queues,
        "shadows": shadows,
        "active_count": len(active),
        "zero_formal_headers": True,
        "read_boundary": "本坞队列/影子不得进入中和挂靠与染色加脂正式读集合；转鼓主档零改",
    }


def archive_request(qid: int | str, actor: str, decision: str = "沉档") -> dict[str, Any]:
    """班长抬正：在途心愿闭环，队列与影子同沉只读历史轨。"""
    try:
        qid_int = int(qid)
    except (TypeError, ValueError):
        with connect() as conn:
            r = conn.execute("SELECT id FROM trial_acid_queue WHERE qno=?", (str(qid),)).fetchone()
        if not r:
            raise ValueError("队列请求不存在")
        qid_int = int(r["id"])
    q = _get_queue(qid_int)
    if not q:
        raise ValueError("队列请求不存在")
    if q["state"] not in QUEUE_ACTIVE_STATES:
        raise ValueError(f"请求已闭环：{q['state']}")
    if str(decision) == "驳回":
        new_q, new_s = "已驳回", "已驳回影子"
    else:
        new_q, new_s = "已沉档", "已沉只读历史"
    ts = now_iso()
    with connect() as conn:
        conn.execute(
            "UPDATE trial_acid_queue SET state=?, updated_at=?, closed_at=? WHERE id=?",
            (new_q, ts, ts, qid_int),
        )
        conn.execute(
            "UPDATE trial_acid_shadow SET state=?, updated_at=?, closed_at=? WHERE queue_id=?",
            (new_s, ts, ts, qid_int),
        )
        conn.commit()
    audit(
        "trial_acid_queue", qid_int, "archive",
        f"班长抬正闭环 {q['qno']} -> {new_q}；试酸意图沉只读历史轨", actor,
    )
    return {"queue": _get_queue(qid_int), "shadow": _get_shadow_by_queue(qid_int)}


def history(drum_no: str | None = None) -> dict[str, Any]:
    """只读历史轨（已沉档/已驳回）。"""
    closed = ("已沉档", "已驳回")
    ph = ",".join("?" for _ in closed)
    with connect() as conn:
        if drum_no:
            qrows = conn.execute(
                f"SELECT * FROM trial_acid_queue WHERE drum_no=? AND state IN ({ph}) ORDER BY id",
                (drum_no, *closed),
            ).fetchall()
            srows = conn.execute(
                f"SELECT * FROM trial_acid_shadow WHERE drum_no=? AND state IN ('已沉只读历史','已驳回影子') "
                "ORDER BY id",
                (drum_no,),
            ).fetchall()
        else:
            qrows = conn.execute(
                f"SELECT * FROM trial_acid_queue WHERE state IN ({ph}) ORDER BY id", closed
            ).fetchall()
            srows = conn.execute(
                "SELECT * FROM trial_acid_shadow WHERE state IN ('已沉只读历史','已驳回影子') ORDER BY id"
            ).fetchall()
    return {"queue": [dict(r) for r in qrows], "shadows": [dict(r) for r in srows]}


def joint_ledger() -> dict[str, Any]:
    """定档鼓主档 × 试酸影子边跨表联查：账实对账原始配对。"""
    with connect() as conn:
        qs = [dict(r) for r in conn.execute("SELECT * FROM trial_acid_queue ORDER BY id").fetchall()]
        ss = [dict(r) for r in conn.execute("SELECT * FROM trial_acid_shadow ORDER BY id").fetchall()]
        drums = {
            str(r["drum_no"]): dict(r)
            for r in conn.execute("SELECT * FROM tan_drum").fetchall()
        }
    qids = {q["id"] for q in qs}
    pairs: list[dict[str, Any]] = []
    orphan_queue: list[dict[str, Any]] = []
    for q in qs:
        s = next((x for x in ss if x["queue_id"] == q["id"]), None)
        if s is None:
            orphan_queue.append(q)
            continue
        m = drums.get(str(q["drum_no"]))
        pairs.append(
            {
                "qno": q["qno"],
                "shadow_no": s["shadow_no"],
                "drum_no": q["drum_no"],
                "queue_state": q["state"],
                "shadow_state": s["state"],
                "coach_slot": s["coach_slot"],
                "master_status": (m or {}).get("status"),
                "master_last_reject_code": (m or {}).get("last_reject_code"),
                "pair_ok": bool(
                    s["qno"] == q["qno"]
                    and s["drum_no"] == q["drum_no"]
                    and m is not None
                ),
            }
        )
    orphan_shadow = [s for s in ss if s["queue_id"] not in qids]
    return {"pairs": pairs, "orphan_queue": orphan_queue, "orphan_shadow": orphan_shadow}
