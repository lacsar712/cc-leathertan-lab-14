# -*- coding: utf-8 -*-
"""联读门闩 · 皮革鞣制台。"""
from __future__ import annotations
from typing import Any
from db import connect


def snapshot(ref: str = "") -> dict[str, Any]:
    with connect() as conn:
        packs = {
        "hides": conn.execute("SELECT * FROM raw_hide ORDER BY id DESC LIMIT 8").fetchall(),
        "limes": conn.execute("SELECT * FROM lime_unhair ORDER BY id DESC LIMIT 8").fetchall(),
        "pickles": conn.execute("SELECT * FROM pickle_bath ORDER BY id DESC LIMIT 8").fetchall(),
        "drums": conn.execute("SELECT * FROM tan_drum ORDER BY id DESC LIMIT 8").fetchall(),
        "neuts": conn.execute("SELECT * FROM neutral_retan ORDER BY id DESC LIMIT 8").fetchall(),
        "dyes": conn.execute("SELECT * FROM dye_fatliquor ORDER BY id DESC LIMIT 8").fetchall(),
        "dries": conn.execute("SELECT * FROM dry_set ORDER BY id DESC LIMIT 8").fetchall(),
        "certs": conn.execute("SELECT * FROM tan_cert ORDER BY id DESC LIMIT 8").fetchall(),
        }
    out = {k: [dict(r) for r in rows] for k, rows in packs.items()}
    checks = []
    for k, rows in out.items():
        ok = bool(rows)
        checks.append({
            "title": k,
            "ok": ok,
            "detail": ("已有记录" if ok else "尚无记录") + (f" · 引用={ref}" if ref else ""),
        })
    from services.rules import rules_bundle
    return {
        "ref": ref,
        "pages": out,
        "rules": rules_bundle(),
        "readiness": {
            "summary_zh": "联读齐套概览（基线占位，功能题再钉门闩）",
            "checks": checks,
        },
    }


def triage() -> dict[str, Any]:
    items = []
    snap = snapshot()
    for c in snap["readiness"]["checks"]:
        if not c["ok"]:
            items.append({"kind": "缺册", "ref": c["title"], "text": c["detail"]})
    from services.rules import all_rule_entries
    for e in all_rule_entries():
        if e.get("status") in {"草稿", "试硫", "试排", "试压", "试灰", "试酸", "失败"}:
            items.append({"kind": "规则提示", "ref": e["slug"], "text": e["hint"]})
    return {"count": len(items), "items": items}


def lt14_surface_bundle() -> dict[str, Any]:
    """lt14 三红分服务的总闸聚合：转鼓核签榜 / 试酸候补坞 / 中和挂靠条同挂正式封存徽。

    只做聚合与一致性核对，不替代各服务自己的读集合与写门闩。
    """
    from services import audit_svc, drums_svc, neuts_svc, trial_dock_svc
    from services.lt14_contract import SEAL_CODE

    drum_board = drums_svc.seal_board()
    acid_dock = trial_dock_svc.dock_board()
    neut_strip = neuts_svc.dock_strip()
    codes = {
        drum_board["surface_seal"]["seal_code"],
        acid_dock["surface_seal"]["seal_code"],
        neut_strip["surface_seal"]["seal_code"],
    }
    drum07 = next((r for r in drum_board["formal"] if r["drum_no"] == "DRUM-07"), None)
    seal_consistent = (
        codes == {SEAL_CODE}
        and drum07 is not None
        and drum07.get("badge") == "正式封存徽"
        and all(r.get("acid_seepage") is False for r in neut_strip["rows"])
    )
    return {
        "surface_seal": drum_board["surface_seal"],
        "seal_code": SEAL_CODE,
        "seal_consistent": seal_consistent,
        "drum_board": {
            "surface": drum_board["surface"],
            "surface_seal": drum_board["surface_seal"],
            "formal_count": len(drum_board["formal"]),
            "rows": drum_board["rows"],
            "card_events": drum_board.get("card_events", []),
        },
        "acid_dock": {
            "surface": acid_dock["surface"],
            "surface_seal": acid_dock["surface_seal"],
            "active_count": acid_dock["active_count"],
            "queue": acid_dock["queue"],
            "shadows": acid_dock["shadows"],
            "read_boundary": acid_dock["read_boundary"],
        },
        "neut_strip": neut_strip,
        "reconcile": audit_svc.reconcile(),
    }


def board() -> dict[str, Any]:
    t = triage()
    from services.rules import rules_bundle
    return {
        "title": '皮革鞣制台',
        "triage": t,
        "chain": '生皮点收 → 浸灰脱毛 → 软化浸酸 → 鞣制转鼓 → 中和复鞣 → 染色加脂 → 干燥定型 → 出厂鞣制签',
        "rules": rules_bundle(),
        "lt14": lt14_surface_bundle(),
    }
