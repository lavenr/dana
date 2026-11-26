"""wallet.py — 资产域（WALLET-01 ~ WALLET-04）。

coin 与 diamond 的区别（已实测）：
  - ``coinTotal``  累计充值，只增不减，送礼不变
  - ``diamondTotal`` 可用余额，送礼扣这个
"""

from __future__ import annotations

from clients import DanaClient


class WalletDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    def gold(self) -> dict:
        """WALLET-01：余额快照。"""
        return self.c.get("/api/v1/props/userWall/getGoldInfo").data or {}

    def diamond(self) -> int:
        return int(self.gold().get("diamondTotal") or 0)

    def coin(self) -> int:
        return int(self.gold().get("coinTotal") or 0)

    def level(self) -> int:
        return int(self.gold().get("thisLevel") or 0)

    def is_proxy(self) -> bool:
        """是否代理身份（代理充值造数用）。"""
        return bool(self.gold().get("proxyUser"))

    def exchange_ratio(self) -> str | None:
        """WALLET-04：币钻汇率，如 ``"2:1"``。"""
        data = self.c.get("/api/v1/party/version/getPublicConfig").data or {}
        return data.get("diamondExchangeCoinsRatio")
