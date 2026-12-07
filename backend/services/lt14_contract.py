# -*- coding: utf-8 -*-
"""lt14 工单 · 三榜同徽契约（共享最小常量与错误类型）。

三个红面分属三个服务，只共享本契约里的徽码/拒码/错误类型，
业务逻辑各自落在 drums_svc / trial_dock_svc / neuts_svc（dyes_svc 同守）。
"""
from __future__ import annotations

# 三榜（转鼓核签榜 / 试酸候补坞 / 中和挂靠条）同挂的正式封存徽
SEAL_BADGE = "正式封存徽"
SEAL_CODE = "SEAL-LT14-CHROME-FORMAL"
SEAL_SURFACE = {
    "badge": SEAL_BADGE,
    "seal_code": SEAL_CODE,
    "sealed_by": "班长勾核",
    "kind": "FORMAL_SEAL",
}

# 拒码（写回转鼓工单卡 / 审计汇编 / HTTP code 字段）
CODE_LOCK = "LT14-LOCK-01"      # 定档铬鼓禁倒回试酸：定档锁不解封
CODE_GRAB = "LT14-GRAB-02"      # 同一铬鼓双工艺抢回：单飞，重复路被拒（409）
CODE_LINEAGE = "LT14-LINEAGE-03"  # 中和挂靠只认铬鞣正式定档，渗酸拦截
CODE_DYE = "LT14-DYE-04"        # 染色加脂不预绑试酸槽

TRIAL_ACID = "试酸"
FORMAL_STATUSES = ("正式", "已封", "已签发")

QUEUE_ACTIVE_STATES = ("排队中", "已受理")
QUEUE_CLOSED_STATES = ("已沉档", "已驳回")
SHADOW_HISTORY_STATE = "已沉只读历史"


class Lt14Error(ValueError):
    """带拒码与 HTTP 状态的领域拒绝；http_core 据此回 code。"""

    def __init__(
        self,
        message: str,
        code: str = "LT14-ERROR",
        http_status: int = 400,
        payload: dict | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.http_status = http_status
        self.payload = payload or {}
