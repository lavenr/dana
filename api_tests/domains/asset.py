"""asset.py — 资产域（AS-01 ~ AS-05）。

核心概念（务必区分）：
    ``coinTotal``    累计充值金币，只增不减
    ``diamondTotal`` 可用余额，送礼/抽奖/发红包实际扣的就是它

流水 ``operate``：1=收入、2=支出。
"""

from __future__ import annotations

from clients import DanaClient

TYPE_COIN = "COIN"
TYPE_DIAMOND = "DIAMOND"

OPERATE_INCOME = 1
OPERATE_EXPENSE = 2


class AssetDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    # ── 余额 ────────────────────────────────────────────
    def gold_info(self) -> dict:
        """AS-01：余额快照（uid/coinTotal/diamondTotal/thisLevel/isAuth/proxyUser）。"""
        return self.c.get("/api/v1/props/userWall/getGoldInfo").data or {}

    def balance(self) -> int:
        """可用余额（diamondTotal）。"""
        return int(self.gold_info().get("diamondTotal") or 0)

    def coin_total(self) -> int:
        """累计充值金币（只增不减）。"""
        return int(self.gold_info().get("coinTotal") or 0)

    def gold_total(self) -> dict:
        """AS-02：金币总览（含 dollarTotal / coinDollarTotal）。"""
        return self.c.get("/api/v1/props/species/getMyGoldCoinTotal").data or {}

    # ── 流水 ────────────────────────────────────────────
    def transaction_types(self, currency: str = TYPE_COIN) -> dict:
        """AS-03：流水类型树（收入/支出 + 分组）。"""
        self._check_currency(currency)
        return self.c.post("/api/v1/props/userWall/getTransactionTypeListVO",
                           body={"type": currency}).data or {}

    def transaction_logs(self, date: str, currency: str = TYPE_COIN,
                         page: int = 1, page_size: int = 10) -> dict:
        """AS-04：按天查流水明细。``date`` 格式 ``2026-11-18``。"""
        self._check_currency(currency)
        return self.c.post("/api/v1/props/userWall/getUserSpeciesLogListVO", body={
            "type": currency, "date": date, "page": page, "pageSize": page_size,
        }).data or {}

    # ── 礼物墙 ──────────────────────────────────────────
    def gift_wall(self) -> dict:
        """AS-05：当前用户的礼物墙（giftList + diamondNum）。"""
        return self.c.get("/api/v1/props/giftWall/v2/getGiftWallByUser").data or {}

    # ── 工具 ────────────────────────────────────────────
    @staticmethod
    def _check_currency(currency: str) -> None:
        if currency not in (TYPE_COIN, TYPE_DIAMOND):
            raise ValueError(f"currency 只能是 {TYPE_COIN}/{TYPE_DIAMOND}，收到 {currency}")
