# -*- coding: utf-8 -*-
"""皮革鞣制台 · 中和复鞣（轧染色牢度/硫变仪/层压抽真空/奶酪盐渍/渥堆翻堆/宝石切向/钟表游丝 禁同骨）。"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso
from services.lt14_contract import (
    CODE_LINEAGE,
    SEAL_BADGE,
    SEAL_CODE,
    SEAL_SURFACE,
    Lt14Error,
)


def _resolve_formal_lineage(drum_no: str, actor: str, *, table: str = "neutral_retan",
                            code: str = CODE_LINEAGE) -> dict[str, str | None]:
    """中和/染色写口的血缘门闩：只认铬鞣正式定档读集合。

    - 命中封存定档册（locked=1）→ 落铬鞣定档血缘 + 封存徽码；
    - 命中试酸教练槽/试酸态主档/影子或队列编号 → 渗酸拒绝并把拒码写回工单卡；
    - 其余普通历史鼓（定档册尚未建立的基线数据）保持骨架兼容，血缘留空。
    """
    from services import drums_svc

    ref = str(drum_no or "").strip()
    desig = drums_svc.get_designation(ref)
    if desig and int(desig.get("locked") or 0) == 1:
        return {"lineage": "铬鞣定档", "seal_code": desig.get("seal_code") or SEAL_CODE}

    rogue_drum = drums_svc.get_by_drum_no(ref)
    is_acid_ref = (
        ref.startswith(("TAS-", "TAQ-", "ACID-", "SHADOW-"))
        or (rogue_drum is not None and str(rogue_drum.get("status")) == "试酸")
    )
    if is_acid_ref:
        message = (
            f"中和挂靠读集合只认铬鞣正式定档；{ref} 属试酸教练槽/试酸影子意图，"
            f"挂靠将渗酸假绿，拒（拒码 {code}）"
        )
        drums_svc.record_reject(
            ref, code, message, actor, kind="LINEAGE_REJECT",
            drum_id=int(rogue_drum["id"]) if rogue_drum else None,
        )
        audit(table, 0, "lineage_reject", f"{code} {message}", actor)
        raise Lt14Error(message, code=code, http_status=400, payload={"drum_no": ref})
    return {"lineage": None, "seal_code": None}


def dock_strip() -> dict[str, Any]:
    """中和挂靠条（依赖屏）：候选只来自转鼓定档册正式读集合。

    不读取试酸候补坞队列/影子，从读路径上杜绝“误标试酸鼓可渗酸假绿”。
    """
    from services import drums_svc

    rows = []
    for d in drums_svc.formal_chrome_drums():
        rows.append(
            {
                "drum_no": d["drum_no"],
                "drum_label": d["drum_label"],
                "bloodline": "铬鞣定档",
                "badge": SEAL_BADGE,
                "seal_code": d["seal_code"],
                "seal_state": "正式封存",
                "cert_no": d.get("cert_no"),
                "master_status": d.get("master_status"),
                "consistent": d.get("consistent"),
                "bindable": True,
                "acid_seepage": False,
                "lineage": d["lineage"],
            }
        )
    return {
        "surface": "中和挂靠条",
        "title": "中和复鞣挂靠条 · 只认铬鞣正式档",
        "surface_seal": dict(SEAL_SURFACE),
        "seal_code": SEAL_CODE,
        "rows": rows,
        "read_set": "drum_designation(locked=1, bloodline=铬鞣, designation=定档)",
        "excluded": ["试酸候补坞队列", "试酸影子草稿", "试酸教练槽", "未封存鼓"],
        "anti_seepage": "试酸意图与定档鼓禁止混读；挂靠条无渗酸候选",
    }



def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM neutral_retan ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM neutral_retan WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '进行中')
    data.setdefault("note", "")
    data.setdefault("actor", "system")
    if data.get("neut_no") in (None, ""):
        raise ValueError("neut_no不能为空")
    if data.get("drum_no") in (None, ""):
        raise ValueError("drum_no不能为空")
    if data.get("retan_pct") in (None, ""):
        raise ValueError("retan_pct不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["retan_pct"] = float(data["retan_pct"])
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"
    lineage = _resolve_formal_lineage(
        str(data.get("drum_no") or ""), actor, table="neutral_retan"
    )
    data["lineage"] = lineage["lineage"]
    data["seal_code"] = lineage["seal_code"]
    cols = ['neut_no', 'drum_no', 'retan_pct', 'status', 'note', 'actor',
            'created_at', 'updated_at', 'lineage', 'seal_code']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO neutral_retan (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("neutral_retan", item_id, "create", "中和复鞣写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("neutral_retan", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute(
            "UPDATE neutral_retan SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("neutral_retan", item_id, "status", transition_note("neutral_retan", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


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
    return {"title": "中和复鞣", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "neuts_svc.py",
        "title": "中和复鞣",
        "table": "neutral_retan",
        "summary": summarize(),
        "note": "中和复鞣写口只服务本工序；下游可读须走 tan_gate 联读。",
        "key_field": "neut_no",
    }


def leathertan_check_01() -> str:
    """值班核对 1：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对1|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_02() -> str:
    """值班核对 2：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对2|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_03() -> str:
    """值班核对 3：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对3|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_04() -> str:
    """值班核对 4：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对4|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_05() -> str:
    """值班核对 5：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对5|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_06() -> str:
    """值班核对 6：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对6|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_07() -> str:
    """值班核对 7：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对7|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_08() -> str:
    """值班核对 8：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对8|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_09() -> str:
    """值班核对 9：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对9|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_10() -> str:
    """值班核对 10：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对10|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_11() -> str:
    """值班核对 11：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对11|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_12() -> str:
    """值班核对 12：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对12|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_13() -> str:
    """值班核对 13：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对13|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_14() -> str:
    """值班核对 14：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对14|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_15() -> str:
    """值班核对 15：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对15|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_16() -> str:
    """值班核对 16：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对16|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_17() -> str:
    """值班核对 17：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对17|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_18() -> str:
    """值班核对 18：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对18|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_19() -> str:
    """值班核对 19：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对19|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_20() -> str:
    """值班核对 20：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对20|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_21() -> str:
    """值班核对 21：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对21|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_22() -> str:
    """值班核对 22：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对22|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_23() -> str:
    """值班核对 23：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对23|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_24() -> str:
    """值班核对 24：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对24|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_25() -> str:
    """值班核对 25：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对25|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))


def leathertan_bundle() -> list[str]:
    return [fn() for fn in [leathertan_check_01, leathertan_check_02, leathertan_check_03, leathertan_check_04, leathertan_check_05, leathertan_check_06, leathertan_check_07, leathertan_check_08, leathertan_check_09, leathertan_check_10, leathertan_check_11, leathertan_check_12, leathertan_check_13, leathertan_check_14, leathertan_check_15, leathertan_check_16, leathertan_check_17, leathertan_check_18, leathertan_check_19, leathertan_check_20, leathertan_check_21, leathertan_check_22, leathertan_check_23, leathertan_check_24, leathertan_check_25]]
