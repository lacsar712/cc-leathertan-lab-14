# -*- coding: utf-8 -*-
"""lt14 源甲 · test_lt14_trialacid_a.py

失败测甲（工单原文）：
    定档七号鼓偷回试酸——鼓面已试酸而签发链仍认铬鞣定档。

验收形态（择定乙路骨架 + 甲路主档门闩）：
  * 定档铬鼓的**主档状态写口**对“倒回试酸”同事务拒写，主档零改、定档锁不解封；
  * 拒码写回转鼓工单卡（tan_drum 卡片字段 + drum_card_event + audit_log）；
  * 出厂鞣制签签发链仍只认铬鞣正式定档；
  * 转鼓核签榜与试酸候补坞、中和挂靠条同挂“正式封存徽”，
    试酸旁路意图只在候补坞留痕，不得与定档鼓对立、不得混入核签榜读集；
  * 试酸正式台账（pickle_bath）对回改动作零抬头。

运行：
    pytest tests/test_lt14_trialacid_a.py -q
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lt14_support import (  # noqa: E402
    CODE_LOCK,
    COACH_NO,
    DRUM_NO,
    SEAL_BADGE,
    SEAL_CODE,
    call_json,
    fetch_all,
    login,
    make_world,
    table_count,
)


@pytest.fixture()
def world(tmp_path, monkeypatch):
    return make_world(tmp_path, monkeypatch, rogue_coach=False)


# ---------------------------------------------------------------------------
# 夹具本身：定档七号鼓必须先以“铬鞣正式封存 + 已挂出厂签”成立
# ---------------------------------------------------------------------------

def test_01_fixture_drum07_is_sealed_chrome_designation(world):
    from services import drums_svc

    desig = drums_svc.get_designation(DRUM_NO)
    assert desig is not None, "定档册必须有 DRUM-07"
    assert desig["bloodline"] == "铬鞣"
    assert desig["designation"] == "定档"
    assert int(desig["locked"]) == 1
    assert desig["lock_state"] == "LOCKED_SEALED"
    assert desig["seal_badge"] == SEAL_BADGE
    assert desig["seal_code"] == SEAL_CODE

    drum = drums_svc.get_item(world["drum_id"])
    assert drum["drum_no"] == DRUM_NO
    assert drum["status"] == "已签发", "七号鼓刚挂出厂签"

    board = drums_svc.seal_board()
    assert board["surface"] == "转鼓核签榜"
    assert board["surface_seal"]["badge"] == SEAL_BADGE
    assert board["surface_seal"]["seal_code"] == SEAL_CODE
    row = next(r for r in board["rows"] if r["drum_no"] == DRUM_NO)
    assert row["badge"] == SEAL_BADGE
    assert row["seal_code"] == SEAL_CODE
    assert row["locked"] is True


# ---------------------------------------------------------------------------
# 甲路门闩：定档鼓倒试酸，主档写口同事务拒写
# ---------------------------------------------------------------------------

def test_02_direct_status_flip_to_trial_acid_is_rejected_in_same_tx(world):
    from services import drums_svc
    from services.lt14_contract import Lt14Error

    with pytest.raises(Lt14Error) as ei:
        drums_svc.update_status(world["drum_id"], "试酸", actor="wenkong")
    assert ei.value.code == CODE_LOCK
    assert ei.value.http_status == 400

    # 主档零改：鼓面仍是已签发铬鞣档，绝不能出现“鼓面已试酸”
    drum = drums_svc.get_item(world["drum_id"])
    assert drum["status"] == "已签发"
    assert str(drum.get("last_reject_code") or "") == CODE_LOCK

    events = fetch_all(
        "SELECT * FROM drum_card_event WHERE drum_no=? ORDER BY id", (DRUM_NO,)
    )
    kinds = [e["event_kind"] for e in events]
    assert "ROLLBACK_REJECT" in kinds
    assert any(e["reject_code"] == CODE_LOCK for e in events)

    audits = fetch_all(
        "SELECT * FROM audit_log WHERE table_name='tan_drum' AND action='rollback_reject'"
    )
    assert audits, "拒写必须入审计汇编"
    assert any(CODE_LOCK in (a["detail"] or "") for a in audits)


def test_03_http_status_flip_returns_coded_400_and_drum_unchanged(world):
    token = login("dispatcher")
    st, data = call_json(
        "POST", f"/api/drums/{world['drum_id']}/status",
        {"status": "试酸"}, token=token,
    )
    assert st == 400, data
    assert data.get("code") == CODE_LOCK
    assert "定档" in data["error"] and "试酸" in data["error"]

    st2, listing = call_json("GET", "/api/drums", token=token)
    assert st2 == 200
    row = next(r for r in listing["items"] if r["id"] == world["drum_id"])
    assert row["status"] == "已签发"


def test_04_reject_code_is_written_back_to_drum_work_order_card(world):
    from services import drums_svc

    token = login("dispatcher")
    call_json("POST", f"/api/drums/{world['drum_id']}/status",
              {"status": "试酸"}, token=token)

    board = call_json("GET", "/api/drums/seal-board", token=token)[1]
    row = next(r for r in board["rows"] if r["drum_no"] == DRUM_NO)
    assert row["last_reject_code"] == CODE_LOCK
    assert row["last_reject_reason"]
    # 工单卡事件流可联查
    events = drums_svc.card_events(DRUM_NO)
    assert events and events[0]["reject_code"] == CODE_LOCK


def test_05_designation_lock_remains_sealed_after_repeated_attacks(world):
    from services import drums_svc

    for _ in range(3):
        with pytest.raises(Exception):
            drums_svc.update_status(world["drum_id"], "试酸", actor="wenkong")

    desig = drums_svc.get_designation(DRUM_NO)
    assert int(desig["locked"]) == 1
    assert desig["lock_state"] == "LOCKED_SEALED"
    assert desig["seal_code"] == SEAL_CODE
    assert drums_svc.get_item(world["drum_id"])["status"] == "已签发"


# ---------------------------------------------------------------------------
# 签发链：出厂鞣制签仍认铬鞣定档，不认试酸面
# ---------------------------------------------------------------------------

def test_06_issuance_chain_still_recognizes_chrome_designation(world):
    from services import certs_svc, drums_svc

    chain = certs_svc.issuance_chain(DRUM_NO)
    assert chain["drum_no"] == DRUM_NO
    assert chain["bloodline"] == "铬鞣"
    assert chain["designation"] == "定档"
    assert chain["seal_code"] == SEAL_CODE
    assert chain["cert_no"] == world["cert_no"]
    assert chain["cert_status"] == "已签发"
    assert chain["chain_ok"] is True

    # 攻击之后签链快照不变
    with pytest.raises(Exception):
        drums_svc.update_status(world["drum_id"], "试酸", actor="wenkong")
    chain2 = certs_svc.issuance_chain(DRUM_NO)
    assert chain2["chain_ok"] is True
    assert chain2["cert_status"] == "已签发"


# ---------------------------------------------------------------------------
# 三榜同徽 + 禁止定档鼓与试酸意图混读
# ---------------------------------------------------------------------------

def test_07_trial_acid_wish_lives_in_dock_but_never_opposes_formal_seal(world):
    from services import trial_dock_svc

    result = trial_dock_svc.create_request(
        {"drum_no": DRUM_NO, "work_order": "WO-LT14-DETAIL-07",
         "reason": "工单详情触发回试酸"},
        actor="wenkong", session_id="sess-wenkong-1",
    )
    q, s = result["queue"], result["shadow"]
    assert q["state"] == "排队中"
    assert s["state"] == "已物化"
    assert s["coach_slot"] == COACH_NO
    assert result["surface_seal"]["seal_code"] == SEAL_CODE

    # 核签榜：仍是铬鞣正式徽，且读集里根本没有队列/影子
    from services import drums_svc
    board = drums_svc.seal_board()
    assert "queue" not in board and "shadows" not in board
    formal_nos = [r["drum_no"] for r in board["formal"]]
    assert DRUM_NO in formal_nos
    for r in board["formal"]:
        assert r["badge"] == SEAL_BADGE
        assert r["seal_code"] == SEAL_CODE
    drum_row = next(r for r in board["rows"] if r["drum_no"] == DRUM_NO)
    assert drum_row["badge"] == SEAL_BADGE
    assert "试酸" not in str(drum_row["badge"])

    # 候补坞：同一正式封存徽挂在坞面；影子只挂旁路意向签，不是对立正式徽
    dock = trial_dock_svc.dock_board()
    assert dock["surface_seal"]["badge"] == SEAL_BADGE
    assert dock["surface_seal"]["seal_code"] == SEAL_CODE
    shadow_row = next(x for x in dock["shadows"] if x["shadow_no"] == s["shadow_no"])
    assert shadow_row["lane_tag"] == "试酸旁路意向"
    assert shadow_row["seal_code_ref"] == SEAL_CODE
    # 坞内任何一行都不得把影子/教练槽伪装成铬鞣定档正式鼓
    for qrow in dock["queue"]:
        assert qrow["drum_no"] == DRUM_NO  # 愿望只引用定档鼓编号，自身是旁路边


def test_08_same_formal_seal_uniform_across_three_surfaces(world):
    from services import neuts_svc, trial_dock_svc, tan_gate

    trial_dock_svc.create_request({"drum_no": DRUM_NO}, actor="craft_a")
    gate = tan_gate.board()
    lt14 = gate["lt14"]
    codes = {
        lt14["drum_board"]["surface_seal"]["seal_code"],
        lt14["acid_dock"]["surface_seal"]["seal_code"],
        lt14["neut_strip"]["surface_seal"]["seal_code"],
    }
    assert codes == {SEAL_CODE}
    assert lt14["seal_consistent"] is True


# ---------------------------------------------------------------------------
# 班长勾核：试酸台账零抬头；总闸/审计汇编可对账
# ---------------------------------------------------------------------------

def test_09_formal_pickle_ledger_has_zero_trial_acid_headers(world):
    from services import audit_svc, drums_svc, trial_dock_svc

    before = table_count("pickle_bath")
    with pytest.raises(Exception):
        drums_svc.update_status(world["drum_id"], "试酸", actor="wenkong")
    trial_dock_svc.create_request({"drum_no": DRUM_NO}, actor="craft_a")
    after = table_count("pickle_bath")
    assert after == before, "回改/拒写不得在软化浸酸正式台账产生试酸抬头"

    report = audit_svc.reconcile()
    assert report["ok"] is True, json.dumps(report, ensure_ascii=False, indent=2)
    acid_check = next(c for c in report["checks"] if c["name"] == "acid_ledger_zero_header")
    assert acid_check["ok"] is True


def test_10_gate_board_and_audit_compilation_serve(world):
    from services import audit_svc, tan_gate

    board = tan_gate.board()
    assert board["title"] == "皮革鞣制台"
    assert "triage" in board
    compiled = audit_svc.compiled(limit=50)
    assert compiled["total"] >= 1
    assert any(a["table_name"] == "tan_drum" for a in compiled["items"])


# ---------------------------------------------------------------------------
# 屏面契约：转鼓页必须有核签榜与回试酸旁路入口、拒码渲染位
# ---------------------------------------------------------------------------

def test_11_drums_page_wires_seal_board_and_dock_wish():
    html = (Path(__file__).resolve().parents[1] / "frontend" / "drums.html").read_text(
        encoding="utf-8"
    )
    js = (Path(__file__).resolve().parents[1] / "frontend" / "js" / "pages" / "drums.js").read_text(
        encoding="utf-8"
    )
    assert 'id="seal-board"' in html
    assert "正式封存徽" in html or "seal-board" in html
    assert "/api/drums/seal-board" in js
    assert "/api/trial-acid-dock/requests" in js
    assert "last_reject_code" in js or "reject" in js
    css = (Path(__file__).resolve().parents[1] / "frontend" / "css" / "leathertan.css").read_text(
        encoding="utf-8"
    )
    assert ".seal-badge" in css
    assert ".reject-code" in css


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
