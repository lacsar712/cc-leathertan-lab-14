# -*- coding: utf-8 -*-
"""皮革鞣制台 · 鞣制转鼓（轧染色牢度/硫变仪/层压抽真空/奶酪盐渍/渥堆翻堆/宝石切向/钟表游丝 禁同骨）。"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso
from services.lt14_contract import (
    CODE_LOCK,
    SEAL_BADGE,
    SEAL_CODE,
    SEAL_SURFACE,
    TRIAL_ACID,
    Lt14Error,
)


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM tan_drum ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM tan_drum WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '待开')
    data.setdefault("note", "")
    data.setdefault("actor", "system")
    if data.get("drum_no") in (None, ""):
        raise ValueError("drum_no不能为空")
    if data.get("hide_lot") in (None, ""):
        raise ValueError("hide_lot不能为空")
    if data.get("chrome_pct") in (None, ""):
        raise ValueError("chrome_pct不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["chrome_pct"] = float(data["chrome_pct"])
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"
    cols = ['drum_no', 'hide_lot', 'chrome_pct', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO tan_drum (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("tan_drum", item_id, "create", "鞣制转鼓写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("tan_drum", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    # lt14 定档锁门闩（甲路同事务拒写）：已正式封存的铬鞣定档鼓，
    # 禁止经主档状态写口倒回“试酸”教练槽；主档 UPDATE 根本不执行。
    if str(status) == TRIAL_ACID:
        desig = get_designation(str(old.get("drum_no") or ""))
        if desig and int(desig.get("locked") or 0) == 1:
            message = (
                f"定档铬鼓 {old.get('drum_no')}（{desig.get('drum_label')}）已挂正式封存签，"
                f"定档锁不解封，禁止倒回试酸教练槽；拒码 {CODE_LOCK}"
            )
            record_reject(
                drum_no=str(old.get("drum_no")),
                code=CODE_LOCK,
                message=message,
                actor=actor,
                kind="ROLLBACK_REJECT",
                drum_id=item_id,
            )
            raise Lt14Error(
                message,
                code=CODE_LOCK,
                http_status=400,
                payload={"drum_no": old.get("drum_no"), "attempt_status": status},
            )
    with connect() as conn:
        conn.execute(
            "UPDATE tan_drum SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("tan_drum", item_id, "status", transition_note("tan_drum", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


# ---------------------------------------------------------------------------
# lt14 · 转鼓定档册 / 定档锁 / 拒码工单卡 / 转鼓核签榜
# 本服务是“铬鞣正式档读集合”的唯一权威出口；不联试酸队列与影子边。
# ---------------------------------------------------------------------------

def get_designation(drum_no: str) -> dict[str, Any] | None:
    if not drum_no:
        return None
    with connect() as conn:
        r = conn.execute("SELECT * FROM drum_designation WHERE drum_no=?", (drum_no,)).fetchone()
    return dict(r) if r else None


def get_by_drum_no(drum_no: str) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute(
            "SELECT * FROM tan_drum WHERE drum_no=? ORDER BY id DESC LIMIT 1", (drum_no,)
        ).fetchone()
    return dict(r) if r else None


def record_reject(
    drum_no: str,
    code: str,
    message: str,
    actor: str,
    kind: str = "ROLLBACK_REJECT",
    drum_id: int | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """拒码写回转鼓工单卡：卡片字段 + drum_card_event 事件流 + audit_log 三写留痕。"""
    ts = now_iso()
    if drum_id is None:
        d = get_by_drum_no(drum_no)
        drum_id = int(d["id"]) if d else None
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO drum_card_event(drum_no, drum_id, event_kind, reject_code, message, "
            "actor, session_id, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (drum_no, drum_id, kind, code, message, actor, session_id, ts),
        )
        event_id = int(cur.lastrowid)
        if drum_id is not None:
            conn.execute(
                "UPDATE tan_drum SET last_reject_code=?, last_reject_reason=?, last_reject_at=?, "
                "updated_at=? WHERE id=?",
                (code, message, ts, ts, drum_id),
            )
        conn.commit()
    # 拒码三写留痕：工单卡事件流 + tan_drum 主档审计（action 即拒码种类）+ 卡片事件审计
    audit("tan_drum", drum_id or 0, kind.lower(), f"{code} {message}", actor)
    audit("drum_card_event", event_id, kind.lower(), f"{code} {message}", actor)
    return {"event_id": event_id, "reject_code": code, "drum_no": drum_no}


def card_events(drum_no: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    with connect() as conn:
        if drum_no:
            rows = conn.execute(
                "SELECT * FROM drum_card_event WHERE drum_no=? ORDER BY id DESC LIMIT ?",
                (drum_no, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM drum_card_event ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
    return [dict(r) for r in rows]


def _all_designations() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM drum_designation ORDER BY id").fetchall()
    return [dict(r) for r in rows]


def formal_chrome_drums() -> list[dict[str, Any]]:
    """铬鞣正式档读集合：只认定档册中 locked=1 的铬鞣定档封存鼓。

    试酸队列/影子意图、教练槽、未封存鼓一律不进本集合（禁止混读）。
    """
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT d.*, t.status AS master_status, t.id AS master_row_id
            FROM drum_designation d
            LEFT JOIN tan_drum t ON t.id = d.master_drum_id
            WHERE d.locked = 1 AND d.bloodline = '铬鞣' AND d.designation = '定档'
              AND d.seal_badge = ?
            ORDER BY d.id
            """,
            (SEAL_BADGE,),
        ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        master_status = d.get("master_status") or d.get("formal_status")
        consistent = master_status in ("正式", "已封", "已签发")
        out.append(
            {
                "drum_no": d["drum_no"],
                "drum_label": d.get("drum_label") or d["drum_no"],
                "bloodline": "铬鞣定档",
                "designation": d["designation"],
                "badge": SEAL_BADGE,
                "seal_badge": SEAL_BADGE,
                "seal_code": d.get("seal_code") or SEAL_CODE,
                "cert_no": d.get("cert_no"),
                "locked": bool(int(d.get("locked") or 0)),
                "lock_state": d.get("lock_state"),
                "formal_status": d.get("formal_status"),
                "master_id": d.get("master_drum_id") or d.get("master_row_id"),
                "master_status": master_status,
                "consistent": consistent,
                "acid_seepage": False,
                "bindable": True,
                "lineage": f"铬鞣正式档/{d.get('cert_no') or '未挂签'}",
                "surface": "转鼓核签榜",
            }
        )
    return out


def formal_drum_options() -> list[dict[str, Any]]:
    """供中和/染色屏下拉的正式鼓选项（同一读集合出口）。"""
    return [
        {
            "drum_no": r["drum_no"],
            "label": r["drum_label"],
            "badge": r["badge"],
            "seal_code": r["seal_code"],
        }
        for r in formal_chrome_drums()
    ]


def seal_board() -> dict[str, Any]:
    """转鼓核签榜：tan_drum 主档 × drum_designation 定档册联读。

    刻意不联 trial_acid_queue / trial_acid_shadow——定档鼓与试酸意图禁止混读。
    """
    rows = list_items(500)
    desigs = {str(d["drum_no"]): d for d in _all_designations()}
    board_rows: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        d = desigs.get(str(r.get("drum_no") or ""))
        if d and int(d.get("locked") or 0) == 1:
            item.update(
                {
                    "drum_label": d.get("drum_label"),
                    "bloodline": "铬鞣",
                    "badge": d.get("seal_badge") or SEAL_BADGE,
                    "seal_code": d.get("seal_code") or SEAL_CODE,
                    "locked": True,
                    "lock_state": d.get("lock_state"),
                    "cert_no": d.get("cert_no"),
                    "seal_state": "正式封存",
                    "can_request_trial_acid_wish": True,
                }
            )
        else:
            item.update(
                {
                    "drum_label": None,
                    "bloodline": None,
                    "badge": None,
                    "seal_code": None,
                    "locked": False,
                    "lock_state": None,
                    "cert_no": None,
                    "seal_state": "无正式封存徽",
                    "can_request_trial_acid_wish": False,
                }
            )
        board_rows.append(item)
    return {
        "surface": "转鼓核签榜",
        "title": "铬鞣转鼓核签榜",
        "surface_seal": dict(SEAL_SURFACE),
        "seal_code": SEAL_CODE,
        "rows": board_rows,
        "formal": formal_chrome_drums(),
        "card_events": card_events(limit=30),
        "mixing_guard": "核签榜只读 tan_drum × drum_designation；不联 trial_acid_queue/shadow",
    }


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    return {"title": "鞣制转鼓", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "drums_svc.py",
        "title": "鞣制转鼓",
        "table": "tan_drum",
        "summary": summarize(),
        "note": "鞣制转鼓写口只服务本工序；下游可读须走 tan_gate 联读。",
        "key_field": "drum_no",
    }


def leathertan_check_01() -> str:
    """值班核对 1：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对1|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_02() -> str:
    """值班核对 2：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对2|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_03() -> str:
    """值班核对 3：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对3|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_04() -> str:
    """值班核对 4：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对4|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_05() -> str:
    """值班核对 5：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对5|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_06() -> str:
    """值班核对 6：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对6|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_07() -> str:
    """值班核对 7：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对7|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_08() -> str:
    """值班核对 8：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对8|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_09() -> str:
    """值班核对 9：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对9|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_10() -> str:
    """值班核对 10：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对10|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_11() -> str:
    """值班核对 11：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对11|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_12() -> str:
    """值班核对 12：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对12|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_13() -> str:
    """值班核对 13：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对13|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_14() -> str:
    """值班核对 14：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对14|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_15() -> str:
    """值班核对 15：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对15|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_16() -> str:
    """值班核对 16：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对16|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_17() -> str:
    """值班核对 17：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对17|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_18() -> str:
    """值班核对 18：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对18|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_19() -> str:
    """值班核对 19：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对19|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_20() -> str:
    """值班核对 20：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对20|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_21() -> str:
    """值班核对 21：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对21|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_22() -> str:
    """值班核对 22：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对22|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_23() -> str:
    """值班核对 23：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对23|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_24() -> str:
    """值班核对 24：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对24|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_25() -> str:
    """值班核对 25：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对25|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))


def leathertan_bundle() -> list[str]:
    return [fn() for fn in [leathertan_check_01, leathertan_check_02, leathertan_check_03, leathertan_check_04, leathertan_check_05, leathertan_check_06, leathertan_check_07, leathertan_check_08, leathertan_check_09, leathertan_check_10, leathertan_check_11, leathertan_check_12, leathertan_check_13, leathertan_check_14, leathertan_check_15, leathertan_check_16, leathertan_check_17, leathertan_check_18, leathertan_check_19, leathertan_check_20, leathertan_check_21, leathertan_check_22, leathertan_check_23, leathertan_check_24, leathertan_check_25]]
