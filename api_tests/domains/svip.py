"""svip.py — SVIP 域（PR-13 ~ PR-15）。

等级门槛来自 ``svipConfig``；``level=0`` 表示未开通。
低于 SVIP5 发弹幕会返回 ``600166``。
"""

from __future__ import annotations

from clients import DanaClient

BULLET_MIN_LEVEL = 5
ERR_LEVEL_NOT_ENOUGH = 600166


class SvipDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    def config(self) -> list:
        """PR-13：SVIP 等级与权益配置。"""
        return self.c.get("/api/v1/account/svip/svipConfig").data or []

    def detail(self) -> dict:
        """PR-14：我的 SVIP（level/remainingDays/monthlyRechargeAmount）。"""
        return self.c.get("/api/v1/account/svip/userSvipDetail").data or {}

    def level(self) -> int:
        return int(self.detail().get("level") or 0)

    def can_send_bullet(self) -> tuple[bool, int | None]:
        """PR-15：能否发弹幕。返回 ``(是否可以, 错误码)``。"""
        resp = self.c.get("/api/v1/account/svip/canSendBulletScreen",
                          raise_on_error=False)
        if resp.code == 200:
            return bool(resp.data), None
        return False, resp.code
