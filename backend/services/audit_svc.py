# -*- coding: utf-8 -*-
"""皮革鞣制台 · 审计汇编与账实对账（lt14 鞣革总闸审计轨）。

把 audit_log 汇编成可读审计流，并对
  定档册主档 ↔ 试酸队列/影子边 ↔ 中和/染色血缘行 ↔ 三榜徽码
做跨表联查对账。对账只读取数，不做任何写修复（修复在各分服务）。
"""
from __future__ import annotations

from typing import Any

from db import connect, now_iso
from services.lt14_contract import SEAL_CODE


def compiled(limit: int = 200) -> dict[str, Any]:
    """审计汇编：最近审计流水 + 按动作计数。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        total = int(conn.execute("SELECT COUNT(*) AS c FROM audit_log").fetchone()["c"])
    items = [dict(r) for r in rows]
    by_action: dict[str, int] = {}
    by_table: dict[str, int] = {}
    for it in items:
        act = str(it.get("action") or "?")
        tbl = str(it.get("table_name") or "?")
        by_action[act] = by_action.get(act, 0) + 1
        by_table[tbl] = by_table.get(tbl, 0) + 1
    return {
        "title": "审计汇编",
        "total": total,
        "returned": len(items),
        "by_action": by_action,
        "by_table": by_table,
        "items": items,
    }


def _check(name: str, ok: bool, detail: str) -> dict[str, Any]:
    return {"name": name, "ok": bool(ok), "detail": detail}


def reconcile() -> dict[str, Any]:
    """账实对账：任一硬检查失败则 ok=False。"""
    with connect() as conn:
        desigs = [dict(r) for r in conn.execute("SELECT * FROM drum_designation").fetchall()]
        queues = [dict(r) for r in conn.execute("SELECT * FROM trial_acid_queue").fetchall()]
        shadows = [dict(r) for r in conn.execute("SELECT * FROM trial_acid_shadow").fetchall()]
        drums = {
            str(r["drum_no"]): dict(r)
            for r in conn.execute("SELECT * FROM tan_drum").fetchall()
        }
        neuts = [dict(r) for r in conn.execute("SELECT * FROM neutral_retan").fetchall()]
        dyes = [dict(r) for r in conn.execute("SELECT * FROM dye_fatliquor").fetchall()]
        pickle_count = int(
            conn.execute("SELECT COUNT(*) AS c FROM pickle_bath").fetchone()["c"]
        )
        acid_ledger_audit = int(
            conn.execute(
                "SELECT COUNT(*) AS c FROM audit_log WHERE table_name='pickle_bath' "
                "AND (action LIKE '%trial%' OR detail LIKE '%LT14%回改%' OR detail LIKE '%候补坞%')"
            ).fetchone()["c"]
        )

    checks: list[dict[str, Any]] = []
    formal_nos = {d["drum_no"] for d in desigs}

    # 1) 定档锁：在册定档鼓必须 locked=1 且徽码一致
    bad_lock = [
        d["drum_no"]
        for d in desigs
        if int(d.get("locked") or 0) != 1 or d.get("seal_code") != SEAL_CODE
    ]
    checks.append(_check(
        "designation_lock", not bad_lock,
        f"定档册 {len(desigs)} 条；未解封且徽码一致；异常={bad_lock or '无'}",
    ))

    # 2) 主档 ↔ 定档册：定档鼓主档必须保持正式态（主档零改）
    master_bad = []
    for d in desigs:
        m = drums.get(str(d["drum_no"]))
        if not m or str(m.get("status")) not in ("正式", "已封", "已签发"):
            master_bad.append(d["drum_no"])
    checks.append(_check(
        "master_shadow_ledger", not master_bad,
        f"定档主档正式态核对；异常={master_bad or '无'}（拒码回卡允许更新卡片字段）",
    ))

    # 3) 队列 ↔ 影子跨表双写配对 + 在途单飞
    qids = {q["id"] for q in queues}
    orphan_queue = [q["qno"] for q in queues if not any(s["queue_id"] == q["id"] for s in shadows)]
    orphan_shadow = [s["shadow_no"] for s in shadows if s["queue_id"] not in qids]
    pair_mismatch = []
    for s in shadows:
        q = next((q for q in queues if q["id"] == s["queue_id"]), None)
        if q and (q["qno"] != s["qno"] or q["drum_no"] != s["drum_no"]):
            pair_mismatch.append(s["shadow_no"])
    active_per_drum: dict[str, int] = {}
    for q in queues:
        if q.get("state") in ("排队中", "已受理"):
            active_per_drum[q["drum_no"]] = active_per_drum.get(q["drum_no"], 0) + 1
    double_active = {k: v for k, v in active_per_drum.items() if v > 1}
    pairing_ok = not (orphan_queue or orphan_shadow or pair_mismatch or double_active)
    checks.append(_check(
        "queue_shadow_pairing", pairing_ok,
        f"队列 {len(queues)} / 影子 {len(shadows)}；孤队={orphan_queue or '无'} "
        f"孤影={orphan_shadow or '无'} 错配={pair_mismatch or '无'} 双在途={double_active or '无'}",
    ))

    # 4) 中和血缘分离：带 lineage 的中和行必须挂铬鞣定档
    bad_neut = [
        n["neut_no"] for n in neuts
        if n.get("lineage") is not None and str(n.get("drum_no")) not in formal_nos
    ]
    checks.append(_check(
        "neut_lineage_separation", not bad_neut,
        f"中和复鞣 {len(neuts)} 行；越界血缘={bad_neut or '无'}",
    ))

    # 5) 染色血缘分离
    bad_dye = [
        d["dye_no"] for d in dyes
        if d.get("lineage") is not None and str(d.get("drum_no")) not in formal_nos
    ]
    checks.append(_check(
        "dye_lineage_separation", not bad_dye,
        f"染色加脂 {len(dyes)} 行；越界血缘={bad_dye or '无'}",
    ))

    # 6) 试酸正式台账零抬头：坞流程不得写 pickle_bath
    checks.append(_check(
        "acid_ledger_zero_header", acid_ledger_audit == 0,
        f"pickle_bath 共 {pickle_count} 行；坞/回改写入试酸台账审计={acid_ledger_audit} 条",
    ))

    # 7) 三榜同徽
    try:
        from services import drums_svc, neuts_svc, trial_dock_svc

        codes = [
            drums_svc.seal_board()["surface_seal"]["seal_code"],
            trial_dock_svc.dock_board()["surface_seal"]["seal_code"],
            neuts_svc.dock_strip()["surface_seal"]["seal_code"],
        ]
        uniform = all(c == SEAL_CODE for c in codes)
    except Exception as exc:  # 对账本身不应炸总闸
        uniform = False
        codes = [f"ERROR:{exc}"]
    checks.append(_check(
        "surface_seal_uniform", uniform,
        f"转鼓核签榜/试酸候补坞/中和挂靠条徽码={codes}",
    ))

    return {
        "ok": all(c["ok"] for c in checks),
        "generated_at": now_iso(),
        "checks": checks,
        "summary": {
            "designations": len(desigs),
            "queues": len(queues),
            "shadows": len(shadows),
            "neutral_retan": len(neuts),
            "dye_fatliquor": len(dyes),
            "pickle_bath": pickle_count,
        },
    }
