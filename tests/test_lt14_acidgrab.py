# -*- coding: utf-8 -*-
"""lt14 源争用 · test_lt14_acidgrab.py

争用失败测（工单原文）：
    同一铬鼓双工艺抢回试酸；两名工艺抢回改试酸至多一路被拒。

验收：
  * 双会话（craft_a / craft_b 两枚独立 token）经 HTTP 同发回改心愿，
    并发屏障下恰好一路受理（旁路队列 + 影子草稿双写），
    至多一路被拒（409 LT14-GRAB-02），绝无两条在途意图；
  * 定档鼓主档零改、定档锁不解封；争用拒码写回工单卡；
  * 多轮抢回 + 抬正沉档后可再抢，影子沉入只读历史轨；
  * 服务层线程直打同样单飞；
  * 主档 ↔ 影子边跨表双写联查账实一致；
  * scripts/lt14_acid_grab.py 双会话并发脚本端到端退出码 0。

运行：
    pytest tests/test_lt14_acidgrab.py -q
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lt14_support import (  # noqa: E402
    CODE_GRAB,
    DRUM_NO,
    ROOT,
    call_json,
    fetch_all,
    login_two_crafts,
    make_world,
    table_count,
)


@pytest.fixture()
def world(tmp_path, monkeypatch):
    return make_world(tmp_path, monkeypatch, rogue_coach=False)


def _grab_http(token, barrier, work_order):
    barrier.wait(timeout=10)
    return call_json(
        "POST", "/api/trial-acid-dock/requests",
        {"drum_no": DRUM_NO, "work_order": work_order,
         "reason": "两名工艺抢回改试酸"},
        token=token,
    )


def test_01_two_sessions_are_distinct(world):
    ta, tb = login_two_crafts()
    assert ta and tb and ta != tb
    st_a, me_a = call_json("GET", "/api/me", token=ta)
    st_b, me_b = call_json("GET", "/api/me", token=tb)
    assert st_a == 200 and st_b == 200
    assert me_a["user"]["username"] == "craft_a"
    assert me_b["user"]["username"] == "craft_b"
    assert me_a["user"]["role"] == "dispatcher"


def test_02_concurrent_http_grab_single_flight_one_accepted_one_rejected(world):
    ta, tb = login_two_crafts()
    barrier = threading.Barrier(2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futs = [
            pool.submit(_grab_http, ta, barrier, "WO-GRAB-A"),
            pool.submit(_grab_http, tb, barrier, "WO-GRAB-B"),
        ]
        results = [f.result(timeout=30) for f in futs]

    statuses = sorted(st for st, _ in results)
    assert statuses == [201, 409], results

    winner = next(data for st, data in results if st == 201)
    loser = next(data for st, data in results if st == 409)
    assert loser["code"] == CODE_GRAB
    assert winner["item"]["queue"]["drum_no"] == DRUM_NO
    assert winner["item"]["queue"]["state"] == "排队中"
    assert winner["item"]["shadow"]["state"] == "已物化"

    # 同一铬鼓只有一条在途队列 + 一条影子边（跨表双写一一对应）
    active_q = fetch_all(
        "SELECT * FROM trial_acid_queue WHERE drum_no=? AND state IN ('排队中','已受理')",
        (DRUM_NO,),
    )
    assert len(active_q) == 1
    shadows = fetch_all("SELECT * FROM trial_acid_shadow WHERE drum_no=?", (DRUM_NO,))
    assert len(shadows) == 1
    assert shadows[0]["queue_id"] == active_q[0]["id"]
    assert shadows[0]["qno"] == active_q[0]["qno"]

    # 定档鼓主档零改、锁不解封
    from services import drums_svc
    drum = drums_svc.get_item(world["drum_id"])
    assert drum["status"] == "已签发"
    desig = drums_svc.get_designation(DRUM_NO)
    assert int(desig["locked"]) == 1

    # 争用拒码写回转鼓工单卡（恰好一路被拒 → 恰好一条 GRAB_REJECT）
    events = fetch_all(
        "SELECT * FROM drum_card_event WHERE drum_no=? AND event_kind='GRAB_REJECT'",
        (DRUM_NO,),
    )
    assert len(events) == 1
    assert events[0]["reject_code"] == CODE_GRAB
    assert drum["last_reject_code"] == CODE_GRAB


def test_03_repeated_grab_rounds_archive_then_regrab(world):
    from services import trial_dock_svc

    for round_no in range(3):
        barrier = threading.Barrier(2)
        ta, tb = login_two_crafts()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(
                lambda t: _grab_http(t, barrier, f"WO-ROUND-{round_no}"),
                (ta, tb),
            ))
        statuses = sorted(st for st, _ in results)
        assert statuses == [201, 409], (round_no, results)

        q = trial_dock_svc.active_request(DRUM_NO)
        assert q is not None
        # 班长抬正：在途心愿沉只读历史轨
        archived = trial_dock_svc.archive_request(q["id"], actor="dispatcher", decision="沉档")
        assert archived["queue"]["state"] == "已沉档"
        assert archived["shadow"]["state"] == "已沉只读历史"

        assert trial_dock_svc.active_request(DRUM_NO) is None
        hist = trial_dock_svc.history(DRUM_NO)
        assert len(hist["queue"]) == round_no + 1
        assert all(qrow["state"] == "已沉档" for qrow in hist["queue"])

    # 三轮共 3 条队列/影子，全部只读沉档；主档始终未动
    assert table_count("trial_acid_queue") == 3
    assert table_count("trial_acid_shadow") == 3
    from services import drums_svc
    assert drums_svc.get_item(world["drum_id"])["status"] == "已签发"


def test_04_service_layer_thread_race_also_single_flight(world):
    from services import trial_dock_svc
    from services.lt14_contract import Lt14Error

    barrier = threading.Barrier(2)
    outcomes = []

    def worker(actor):
        barrier.wait(timeout=10)
        try:
            r = trial_dock_svc.create_request(
                {"drum_no": DRUM_NO, "reason": "服务层直打争用"}, actor=actor
            )
            outcomes.append(("ok", r["queue"]["qno"]))
        except Lt14Error as e:
            outcomes.append(("err", e.code))

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(worker, ("craft_a", "craft_b")))

    kinds = sorted(k for k, _ in outcomes)
    assert kinds == ["err", "ok"], outcomes
    assert dict(outcomes)["err"] == CODE_GRAB
    assert table_count("trial_acid_queue",
                       "state IN ('排队中','已受理')") == 1


def test_05_master_shadow_joint_reconciliation_matches(world):
    from services import audit_svc, trial_dock_svc

    trial_dock_svc.create_request({"drum_no": DRUM_NO}, actor="craft_a")
    joint = trial_dock_svc.joint_ledger()
    assert len(joint["pairs"]) == 1
    pair = joint["pairs"][0]
    assert pair["drum_no"] == DRUM_NO
    assert pair["master_status"] == "已签发"
    assert pair["queue_state"] == "排队中"
    assert pair["shadow_state"] == "已物化"
    assert pair["pair_ok"] is True
    assert joint["orphan_queue"] == []
    assert joint["orphan_shadow"] == []

    report = audit_svc.reconcile()
    assert report["ok"] is True, json.dumps(report, ensure_ascii=False, indent=2)
    names = {c["name"]: c for c in report["checks"]}
    assert names["queue_shadow_pairing"]["ok"] is True
    assert names["designation_lock"]["ok"] is True
    assert names["master_shadow_ledger"]["ok"] is True


def test_06_concurrency_script_dual_session_e2e(tmp_path):
    script = ROOT / "scripts" / "lt14_acid_grab.py"
    assert script.is_file(), "必须交付铬鼓回改试酸并发双请求脚本"
    proc = subprocess.run(
        [sys.executable, str(script),
         "--data", str(tmp_path / "script-data"),
         "--port", "14699",
         "--host", "127.0.0.1"],
        capture_output=True, text=True, timeout=90,
    )
    assert proc.returncode == 0, (
        f"script failed rc={proc.returncode}\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    )
    assert "双会话" in proc.stdout or "craft_a" in proc.stdout
    assert CODE_GRAB in proc.stdout
    assert "对账" in proc.stdout or "reconcile" in proc.stdout.lower()


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
