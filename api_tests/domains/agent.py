"""agent.py — 代理充值域（WALLET-03）。

已实测（2026-11-11，来自 agent.har + 探针）：
  - 接口：``POST /api/v1/account/coinMerchant/sellDiamond``，body ``{diamond, obtainId}``
  - 效果：代理 diamond -N，目标用户 diamond +N，并生成一笔充值订单
  - 汇率：**23000 金币 = 1 美金**
  - 限制：
      * 只能转给**同一国家组**的用户（跨组报 `600185`）
      * 不能转给代理（含自己，报 `600019`）
  - 失败不扣款

国家组实测（用 1007 这个代理验证）：
  - 可转：PK、IN（同组）
  - 不可转：SA（`600185`）
"""

from __future__ import annotations

from clients import DanaClient
from support import ZoneDirectory

COIN_PER_USD = 23000

ERR_DIFFERENT_GROUP = 600185
ERR_TARGET_IS_AGENT = 600019


class AgentDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    # ── 查询 ────────────────────────────────────────────
    def user_by_dana_id(self, dana_id: str) -> dict:
        """按 danaId 查用户（转账前定位目标）。"""
        return self.c.get("/api/v1/account/user/getUserByDanaId",
                          params={"danaId": str(dana_id)}).data or {}

    def my_gold_total(self) -> dict:
        return self.c.get("/api/v1/props/species/getMyGoldCoinTotal").data or {}

    def diamond(self) -> int:
        return int(self.my_gold_total().get("diamondTotal") or 0)

    def coin(self) -> int:
        return int(self.my_gold_total().get("coinTotal") or 0)

    # ── 转账（代理充值）──────────────────────────────────
    def sell_diamond(self, diamond: int, obtain_id: str) -> bool:
        """代理把钻石转给普通用户，形成一笔充值订单。

        :param diamond: 数量，23000 = 1 美金
        :param obtain_id: 收方 uid
        """
        return bool(self.c.post("/api/v1/account/coinMerchant/sellDiamond",
                                body={"diamond": int(diamond), "obtainId": str(obtain_id)}).data)

    def recharge_usd(self, usd: float, obtain_id: str) -> bool:
        """按美金金额充值（自动换算成金币数）。"""
        return self.sell_diamond(int(usd * COIN_PER_USD), obtain_id)

    # ── 国家组（数据源 zone_config）────────────────────────
    def merchant_country(self) -> str | None:
        return ZoneDirectory.merchant_country(self.c.uid)

    def merchant_group(self) -> str:
        return ZoneDirectory().group_of(self.merchant_country())

    def can_transfer_to(self, target_uid: str) -> bool:
        """按国家组规则预判能否转账（不含"对方是代理"这类规则）。"""
        return ZoneDirectory().can_transfer(self.c.uid, target_uid)

    def target_country(self, target_uid: str) -> str | None:
        return ZoneDirectory.user_country(target_uid)
