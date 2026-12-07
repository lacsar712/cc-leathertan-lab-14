#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""lt14 交付物 · 铬鼓回改试酸并发双请求脚本（双会话 + 真实 HTTP 服务）。

场景（工单 cc-leathertan-lab@14613）：
    定档七号鼓 DRUM-07（铬鞣正式封存、已挂出厂签）被工单详情触发“回试酸”，
    两名工艺 craft_a / craft_b 各持独立会话令牌，在同一屏障下并发提交
    「回改试酸」心愿。工程形态＝乙路旁路队列+影子草稿（主档零改）
    ＋甲路主档状态写口同事务拒写（定档锁 LT14-LOCK-01）。

本脚本：
  1. 用独立 --data 目录装配 lt14 世界（定档七号鼓 + 出厂签 + 定档册封存）；
  2. 在守护线程内启动真实 uvicorn + Litestar（backend/main.py）；
  3. craft_a / craft_b 双会话登录，Barrier 对齐后双发
     POST /api/trial-acid-dock/requests；
  4. 断言恰好 [201, 409]，败者码 LT14-GRAB-02，库内仅一条在途队列+一条影子；
  5. dispatcher 直打主档状态翻转 → 400 LT14-LOCK-01，主档仍“已签发”；
  6. 联查三榜徽码一致 + /api/gate/reconcile 账实对账 ok；
  7. 全部不变量成立退出码 0，否则 1。

用法：
    python scripts/lt14_acid_grab.py --data /tmp/lt14-script-data \
        --port 14699 --host 127.0.0.1
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"

# 必须在 import db 之前指定隔离数据目录（db.DATA/DB_PATH 在导入时按环境变量定型）。
parser = argparse.ArgumentParser(description="lt14 铬鼓回改试酸并发双请求脚本")
parser.add_argument("--data", default="/tmp/lt14-script-data", help="独立 SQLite 数据目录")
parser.add_argument("--host", default="127.0.0.1")
parser.add_argument("--port", type=int, default=14613)
args = parser.parse_args()

os.environ["LEATHERTAN_DATA"] = str(Path(args.data).resolve())
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

CODE_GRAB = "LT14-GRAB-02"
CODE_LOCK = "LT14-LOCK-01"
SEAL_CODE = "SEAL-LT14-CHROME-FORMAL"
DRUM_NO = "DRUM-07"

failures: list[str] = []
marks: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    flag = "PASS" if ok else "FAIL"
    print(f"[{flag}] {name} {detail}", flush=True)
    if not ok:
        failures.append(f"{name}: {detail}")


def http(method: str, url: str, body: dict | None = None, token: str | None = None):
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    if token:
        headers["X-Leathertan-Token"] = token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8", "replace")
            try:
                parsed = json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                # /login 等静态 HTML 响应不是 JSON；就绪探测只看状态码。
                parsed = {"_raw": raw}
            return resp.status, parsed
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(raw)
        except Exception:
            return exc.code, {"_raw": raw}
    except Exception as exc:  # 连接级错误
        return 0, {"_error": repr(exc)}


def wait_server(base: str, timeout: float = 25.0) -> bool:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        st, payload = http("GET", f"{base}/login")
        if st == 200:
            return True
        last = (st, payload)
        time.sleep(0.5)
    print(f"[WAIT] 服务器未就绪，最后探测结果：{last!r}", flush=True)
    return False


def main() -> int:
    print("=" * 72, flush=True)
    print("lt14 · 定档七号鼓 DRUM-07 回改试酸 · 双工艺双会话并发争用演练", flush=True)
    print(f"数据目录={args.data} 监听={args.host}:{args.port}", flush=True)
    print("工程形态=乙路(旁路队列+影子草稿双写, 主档零改) + 甲路(主档写口同事务拒写)", flush=True)
    print("=" * 72, flush=True)

    # 演练脚本自带独立库：清掉旧库文件，保证单飞断言可重复执行。
    data_dir = Path(args.data)
    data_dir.mkdir(parents=True, exist_ok=True)
    for stale in data_dir.glob("leathertan.sqlite3*"):
        try:
            stale.unlink()
        except OSError:
            pass

    # 1) 装配世界（进程内服务层；服务器 boot 也会幂等建表/种子）。
    from services import lt14_world

    world = lt14_world.bootstrap_lt14_world(rogue_coach=False, actor="script-seeder")
    drum_id = world["drum_id"]
    check("夹具: DRUM-07 铬鞣定档封存+出厂签",
          world["seal_code"] == SEAL_CODE and world["drum_id"] > 0,
          f"drum_id={drum_id} cert={world['cert_no']}")

    # 2) 真实 uvicorn 服务（守护线程；脚本退出即收）。
    import uvicorn
    from main import create_app

    config = uvicorn.Config(create_app(), host=args.host, port=args.port, log_level="warning")
    server = uvicorn.Server(config)

    def _serve() -> None:
        try:
            server.run()
        except BaseException:
            import traceback
            print("[BOOT] uvicorn 线程异常：\n" + traceback.format_exc(), flush=True)

    srv_thread = threading.Thread(target=_serve, name="lt14-uvicorn", daemon=True)
    srv_thread.start()
    print(f"[BOOT] uvicorn 线程已启动 alive={srv_thread.is_alive()} "
          f"port={args.port}", flush=True)

    base = f"http://{args.host}:{args.port}"
    if not wait_server(base):
        print("FATAL: 服务器未在超时内就绪", flush=True)
        return 2
    print(f"[BOOT] uvicorn 已就绪 {base}", flush=True)

    try:
        # 3) 双会话登录 craft_a / craft_b（两枚独立令牌）。
        st_a, login_a = http("POST", f"{base}/api/login",
                             {"username": "craft_a", "password": "leathertan"})
        st_b, login_b = http("POST", f"{base}/api/login",
                             {"username": "craft_b", "password": "leathertan"})
        ta = login_a.get("token")
        tb = login_b.get("token")
        check("双会话: craft_a/craft_b 各自登录成功",
              st_a == 200 and st_b == 200 and bool(ta) and bool(tb) and ta != tb,
              f"status={st_a}/{st_b}")
        marks.append("双会话 craft_a + craft_b 两枚独立 X-Leathertan-Token")

        st_me_a, me_a = http("GET", f"{base}/api/me", token=ta)
        st_me_b, me_b = http("GET", f"{base}/api/me", token=tb)
        check("会话身份核对",
              st_me_a == 200 and me_a.get("user", {}).get("username") == "craft_a"
              and me_b.get("user", {}).get("username") == "craft_b",
              f"{me_a.get('user')} / {me_b.get('user')}")

        st_d, login_d = http("POST", f"{base}/api/login",
                             {"username": "dispatcher", "password": "leathertan"})
        td = login_d.get("token")
        check("班长 dispatcher 登录", st_d == 200 and bool(td), f"status={st_d}")

        # 4) 屏障对齐 + 并发双发回改心愿。
        barrier = threading.Barrier(2)

        def grab(token: str, wo: str):
            barrier.wait(timeout=15)
            return http("POST", f"{base}/api/trial-acid-dock/requests",
                        {"drum_no": DRUM_NO, "work_order": wo,
                         "reason": "工单详情触发回试酸(双工艺抢回)"},
                        token=token)

        t0 = time.time()
        with ThreadPoolExecutor(max_workers=2) as pool:
            fut_a = pool.submit(grab, ta, "WO-SCRIPT-A")
            fut_b = pool.submit(grab, tb, "WO-SCRIPT-B")
            res_a = fut_a.result(timeout=30)
            res_b = fut_b.result(timeout=30)
        elapsed = time.time() - t0
        results = [res_a, res_b]
        statuses = sorted(st for st, _ in results)
        check("并发争用: 恰好一路 201 受理 / 一路 409 拒绝",
              statuses == [201, 409], f"statuses={statuses} elapsed={elapsed:.2f}s")

        winner = next((d for st, d in results if st == 201), {})
        loser = next((d for st, d in results if st == 409), {})
        check("败者拒码 LT14-GRAB-02", loser.get("code") == CODE_GRAB,
              f"loser={json.dumps(loser, ensure_ascii=False)[:220]}")
        marks.append(f"争用单飞拒码 {CODE_GRAB}（至多一路被拒）")

        item = winner.get("item") or {}
        q = item.get("queue") or {}
        s = item.get("shadow") or {}
        check("胜者: 队列排队中 + 影子已物化（同事务双写）",
              q.get("state") == "排队中" and s.get("state") == "已物化"
              and s.get("queue_id") == q.get("id") and s.get("qno") == q.get("qno"),
              f"qno={q.get('qno')} shadow={s.get('shadow_no')} coach={s.get('coach_slot')}")

        # 5) 库内联查：仅一条在途队列、一条影子边；主档零改。
        sys.path.insert(0, str(BACKEND))
        from db import connect

        with connect() as conn:
            active_q = [dict(r) for r in conn.execute(
                "SELECT * FROM trial_acid_queue WHERE drum_no=? "
                "AND state IN ('排队中','已受理')", (DRUM_NO,)).fetchall()]
            shadows = [dict(r) for r in conn.execute(
                "SELECT * FROM trial_acid_shadow WHERE drum_no=?", (DRUM_NO,)).fetchall()]
            drum = dict(conn.execute("SELECT * FROM tan_drum WHERE id=?", (drum_id,)).fetchone())
            grab_events = [dict(r) for r in conn.execute(
                "SELECT * FROM drum_card_event WHERE drum_no=? AND event_kind='GRAB_REJECT'",
                (DRUM_NO,)).fetchall()]
            desig = dict(conn.execute(
                "SELECT * FROM drum_designation WHERE drum_no=?", (DRUM_NO,)).fetchone())
        check("跨表联查: 在途队列=1 / 影子边=1 且一一配对",
              len(active_q) == 1 and len(shadows) == 1
              and shadows[0]["queue_id"] == active_q[0]["id"],
              f"active={len(active_q)} shadows={len(shadows)}")
        check("主档零改: DRUM-07 仍=已签发；定档锁 locked=1",
              drum.get("status") == "已签发" and int(desig.get("locked") or 0) == 1,
              f"master_status={drum.get('status')} locked={desig.get('locked')}")
        check("拒码写回工单卡: 恰好 1 条 GRAB_REJECT / tan_drum.last_reject_code",
              len(grab_events) == 1 and grab_events[0]["reject_code"] == CODE_GRAB
              and drum.get("last_reject_code") == CODE_GRAB,
              f"events={len(grab_events)} last={drum.get('last_reject_code')}")

        # 6) 甲路：dispatcher 经 HTTP 直拨主档状态 → 必须 coded 400。
        st_flip, flip = http("POST", f"{base}/api/drums/{drum_id}/status",
                             {"status": "试酸"}, token=td)
        check("甲路门闩: 主档倒回试酸被同事务拒写 400 LT14-LOCK-01",
              st_flip == 400 and flip.get("code") == CODE_LOCK,
              f"status={st_flip} code={flip.get('code')}")
        with connect() as conn:
            drum2 = dict(conn.execute("SELECT status, last_reject_code FROM tan_drum WHERE id=?",
                                      (drum_id,)).fetchone())
        check("拒写后鼓面仍为已签发（绝无鼓面已试酸）",
              drum2.get("status") == "已签发" and drum2.get("last_reject_code") == CODE_LOCK,
              f"status={drum2.get('status')} last={drum2.get('last_reject_code')}")
        marks.append(f"定档锁拒码 {CODE_LOCK}；定档锁不解封、主档零改")

        # 7) 三榜同徽 + 审计对账。
        st_b1, board_drums = http("GET", f"{base}/api/drums/seal-board", token=td)
        st_b2, board_dock = http("GET", f"{base}/api/trial-acid-dock/board", token=td)
        st_b3, board_neut = http("GET", f"{base}/api/neuts/dock", token=td)
        codes = {
            board_drums.get("surface_seal", {}).get("seal_code"),
            board_dock.get("surface_seal", {}).get("seal_code"),
            board_neut.get("surface_seal", {}).get("seal_code"),
        }
        check("三榜同挂正式封存徽 (转鼓核签榜/试酸候补坞/中和挂靠条)",
              st_b1 == 200 and st_b2 == 200 and st_b3 == 200 and codes == {SEAL_CODE},
              f"codes={codes}")
        check("中和挂靠条读集合仅 DRUM-07，无 ACID-COACH-07 渗酸假绿",
              [r.get("drum_no") for r in board_neut.get("rows", [])] == [DRUM_NO]
              and "ACID-COACH-07" not in json.dumps(board_neut, ensure_ascii=False),
              f"rows={[r.get('drum_no') for r in board_neut.get('rows', [])]}")

        st_rec, report = http("GET", f"{base}/api/gate/reconcile", token=td)
        check("账实对账 /api/gate/reconcile ok=true",
              st_rec == 200 and report.get("ok") is True,
              json.dumps(report.get("checks", []), ensure_ascii=False)[:400])
        print("\n----- 对账汇编（reconcile checks）-----", flush=True)
        for c in report.get("checks", []):
            print(f"  - {'OK ' if c.get('ok') else 'BAD'} {c.get('name')}: {c.get('detail')}",
                  flush=True)
        marks.append("跨表双写联查账实对账 reconcile=ok（queue↔shadow↔主档↔血缘）")

        # 8) 签发链仍认铬鞣定档。
        st_chain, chain = http("GET", f"{base}/api/certs/chain?drum_no={DRUM_NO}", token=td)
        check("出厂鞣制签签发链仍认铬鞣定档 SEAL",
              st_chain == 200 and chain.get("chain_ok") is True
              and chain.get("bloodline") == "铬鞣" and chain.get("cert_status") == "已签发",
              f"chain={json.dumps(chain, ensure_ascii=False)[:240]}")

    finally:
        server.should_exit = True
        time.sleep(0.5)

    print("\n" + "=" * 72, flush=True)
    print("关键标记：", "；".join(marks), flush=True)
    if failures:
        print(f"RESULT: FAIL（{len(failures)} 项不变量未过）", flush=True)
        for f in failures:
            print("  - " + f, flush=True)
        return 1
    print("RESULT: PASS — 双会话争用单飞、定档锁拒写、三榜同徽、账实对账全部成立", flush=True)
    print("对账完成：主档零改，试酸意图仅沉候补坞/影子旁路，未入正式台账。", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
