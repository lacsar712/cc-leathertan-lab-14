# -*- coding: utf-8 -*-
"""lt14 源乙 · test_lt14_neutdock_b.py

失败测乙（工单原文）：
    中和挂靠屏误标试酸鼓，可渗酸假绿。

验收：
  * 中和挂靠条读集合只认“铬鞣正式定档”（drum_designation 封存册），
    事故遗留的试酸教练槽 ACID-COACH-07 与试酸影子意图一律不得上挂靠条、
    不得挂出可渗酸的假绿；
  * 中和复鞣写入按 drum_no 强校验血缘，成功行落 lineage=铬鞣定档 + 封存徽码；
  * 染色加脂同守正式读集合，不预绑试酸槽；
  * 中和页/染色页屏面接线与徽标契约；
  * 跨表账实对账通过。

运行：
    pytest tests/test_lt14_neutdock_b.py -q
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lt14_support import (  # noqa: E402
    CODE_DYE,
    CODE_LINEAGE,
    COACH_NO,
    DRUM_NO,
    SEAL_BADGE,
    SEAL_CODE,
    call_json,
    fetch_all,
    login,
    make_world,
)


@pytest.fixture()
def world(tmp_path, monkeypatch):
    # rogue_coach=True：复刻事故现场——教练槽鼓面已被拨成“试酸”
    return make_world(tmp_path, monkeypatch, rogue_coach=True)


# ---------------------------------------------------------------------------
# 挂靠条读集合
# ---------------------------------------------------------------------------

def test_01_neut_dock_strip_only_lists_formal_chrome_drums(world):
    from services import neuts_svc

    strip = neuts_svc.dock_strip()
    assert strip["surface"] == "中和挂靠条"
    assert strip["surface_seal"]["badge"] == SEAL_BADGE
    assert strip["surface_seal"]["seal_code"] == SEAL_CODE

    nos = [r["drum_no"] for r in strip["rows"]]
    assert nos == [DRUM_NO], nos  # 定档册中仅七号鼓为铬鞣正式封存
    row = strip["rows"][0]
    assert row["drum_label"] == "定档七号鼓"
    assert row["bloodline"] == "铬鞣定档"
    assert row["badge"] == SEAL_BADGE
    assert row["seal_code"] == SEAL_CODE
    assert row["bindable"] is True
    assert row["acid_seepage"] is False


def test_02_rogue_acid_coach_drum_is_never_fake_green(world):
    from services import neuts_svc

    strip = neuts_svc.dock_strip()
    blob = json.dumps(strip, ensure_ascii=False)
    assert COACH_NO not in blob, "试酸教练槽不得出现在中和挂靠条"
    for r in strip["rows"]:
        assert r["drum_no"] != COACH_NO
        assert r["acid_seepage"] is False
        assert r["badge"] == SEAL_BADGE

    # HTTP 屏口同样干净
    token = login("dispatcher")
    st, data = call_json("GET", "/api/neuts/dock", token=token)
    assert st == 200
    assert [r["drum_no"] for r in data["rows"]] == [DRUM_NO]
    assert COACH_NO not in json.dumps(data, ensure_ascii=False)


def test_03_observer_can_read_strip_but_not_write(world):
    obs = login("observer")
    st, data = call_json("GET", "/api/neuts/dock", token=obs)
    assert st == 200 and data["rows"]

    st, data = call_json(
        "POST", "/api/neuts",
        {"neut_no": "NEUT-OBS-1", "drum_no": DRUM_NO, "retan_pct": 10,
         "status": "进行中"},
        token=obs,
    )
    assert st == 403
    assert "只读" in data["error"]


# ---------------------------------------------------------------------------
# 中和写入血缘强校验
# ---------------------------------------------------------------------------

def test_04_neut_create_rebinds_chrome_designation_lineage(world):
    from services import neuts_svc

    item = neuts_svc.create_item(
        {"neut_no": "NEUT-LT14-01", "drum_no": DRUM_NO,
         "retan_pct": 14.2, "status": "进行中", "note": "班长勾核挂靠"},
        actor="craft_a",
    )
    assert item["drum_no"] == DRUM_NO
    assert item["lineage"] == "铬鞣定档"
    assert item["seal_code"] == SEAL_CODE

    rows = fetch_all("SELECT lineage, seal_code, drum_no FROM neutral_retan WHERE neut_no=?",
                    ("NEUT-LT14-01",))
    assert rows[0]["lineage"] == "铬鞣定档"
    assert rows[0]["seal_code"] == SEAL_CODE

    token = login("dispatcher")
    st, data = call_json(
        "POST", "/api/neuts",
        {"neut_no": "NEUT-LT14-02", "drum_no": DRUM_NO, "retan_pct": 12,
         "status": "进行中"},
        token=token,
    )
    assert st == 200, data
    assert data["item"]["lineage"] == "铬鞣定档"


def test_05_neut_create_rejects_acid_coach_seepage_with_code(world):
    from services import neuts_svc
    from services.lt14_contract import Lt14Error

    with pytest.raises(Lt14Error) as ei:
        neuts_svc.create_item(
            {"neut_no": "NEUT-SEEP-1", "drum_no": COACH_NO,
             "retan_pct": 12, "status": "进行中"},
            actor="craft_a",
        )
    assert ei.value.code == CODE_LINEAGE
    assert ei.value.http_status == 400

    assert table_count_safe("neutral_retan", "neut_no=?", ("NEUT-SEEP-1",)) == 0
    audits = fetch_all(
        "SELECT * FROM audit_log WHERE table_name='neutral_retan' AND action='lineage_reject'"
    )
    assert audits and any(CODE_LINEAGE in (a["detail"] or "") for a in audits)
    # 拒码回写到事故鼓工单卡
    events = fetch_all(
        "SELECT * FROM drum_card_event WHERE drum_no=? AND reject_code=?",
        (COACH_NO, CODE_LINEAGE),
    )
    assert events, "渗酸拒码必须写回转鼓工单卡事件流"

    # HTTP 路径同样拒
    token = login("dispatcher")
    st, data = call_json(
        "POST", "/api/neuts",
        {"neut_no": "NEUT-SEEP-2", "drum_no": COACH_NO,
         "retan_pct": 12, "status": "进行中"},
        token=token,
    )
    assert st == 400
    assert data["code"] == CODE_LINEAGE


def test_06_neut_create_rejects_trial_acid_shadow_intent(world):
    from services import neuts_svc, trial_dock_svc
    from services.lt14_contract import Lt14Error

    dock = trial_dock_svc.create_request({"drum_no": DRUM_NO}, actor="craft_a")
    shadow_no = dock["shadow"]["shadow_no"]

    for bad_ref in (shadow_no, dock["shadow"]["coach_slot"], "TAQ-NOT-EXIST"):
        with pytest.raises(Lt14Error) as ei:
            neuts_svc.create_item(
                {"neut_no": f"NEUT-SHADOW-{bad_ref[:8]}", "drum_no": bad_ref,
                 "retan_pct": 10, "status": "进行中"},
                actor="craft_a",
            )
        assert ei.value.code == CODE_LINEAGE

    assert table_count_safe("neutral_retan", "drum_no IN (?,?,?)",
                            (shadow_no, COACH_NO, "TAQ-NOT-EXIST")) == 0


# ---------------------------------------------------------------------------
# 染色加脂：不预绑试酸槽
# ---------------------------------------------------------------------------

def test_07_dyes_bind_only_formal_and_never_prebind_acid(world):
    from services import drums_svc, dyes_svc
    from services.lt14_contract import Lt14Error

    options = drums_svc.formal_drum_options()
    assert [o["drum_no"] for o in options] == [DRUM_NO]
    assert all(o["badge"] == SEAL_BADGE for o in options)

    ok = dyes_svc.create_item(
        {"dye_no": "DYE-LT14-01", "drum_no": DRUM_NO, "fat_pct": 6.5,
         "status": "待染"},
        actor="craft_b",
    )
    assert ok["lineage"] == "铬鞣定档"
    assert ok["seal_code"] == SEAL_CODE

    with pytest.raises(Lt14Error) as ei:
        dyes_svc.create_item(
            {"dye_no": "DYE-ACID-1", "drum_no": COACH_NO, "fat_pct": 6,
             "status": "待染"},
            actor="craft_b",
        )
    assert ei.value.code == CODE_DYE
    assert table_count_safe("dye_fatliquor", "dye_no=?", ("DYE-ACID-1",)) == 0


def test_08_dyes_page_does_not_prebind_trial_acid_slot():
    html = (Path(__file__).resolve().parents[1] / "frontend" / "dyes.html").read_text(
        encoding="utf-8"
    )
    js = (Path(__file__).resolve().parents[1] / "frontend" / "js" / "pages" / "dyes.js").read_text(
        encoding="utf-8"
    )
    assert 'id="drum-options"' in html
    assert "formal-drums" in js
    assert "/api/trial-acid-dock" not in js, "染色加脂不得直连试酸候补坞取槽"
    assert "不预绑试酸槽" in html


# ---------------------------------------------------------------------------
# 屏面契约：中和挂靠条
# ---------------------------------------------------------------------------

def test_09_neuts_screen_renders_attachment_strip_with_formal_seal():
    html = (Path(__file__).resolve().parents[1] / "frontend" / "neuts.html").read_text(
        encoding="utf-8"
    )
    js = (Path(__file__).resolve().parents[1] / "frontend" / "js" / "pages" / "neuts.js").read_text(
        encoding="utf-8"
    )
    assert 'id="neut-dock"' in html
    assert 'id="drum-options"' in html
    assert "/api/neuts/dock" in js
    assert "surface_seal" in js and "badge" in js
    # 前端不得把候补坞数据并入挂靠条候选
    assert "/api/trial-acid-dock" not in js


# ---------------------------------------------------------------------------
# 对账
# ---------------------------------------------------------------------------

def test_10_reconcile_confirms_lineage_separation(world):
    from services import audit_svc, neuts_svc, trial_dock_svc

    neuts_svc.create_item(
        {"neut_no": "NEUT-LT14-OK", "drum_no": DRUM_NO, "retan_pct": 13,
         "status": "进行中"}, actor="craft_a",
    )
    trial_dock_svc.create_request({"drum_no": DRUM_NO}, actor="craft_b")
    with pytest.raises(Exception):
        neuts_svc.create_item(
            {"neut_no": "NEUT-BAD", "drum_no": COACH_NO, "retan_pct": 13,
             "status": "进行中"}, actor="craft_a",
        )

    report = audit_svc.reconcile()
    assert report["ok"] is True, json.dumps(report, ensure_ascii=False, indent=2)
    names = {c["name"]: c for c in report["checks"]}
    assert names["neut_lineage_separation"]["ok"] is True
    assert names["dye_lineage_separation"]["ok"] is True
    assert names["queue_shadow_pairing"]["ok"] is True


def table_count_safe(table: str, where: str, params) -> int:
    from lt14_support import table_count

    return table_count(table, where, params)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
