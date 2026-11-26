"""activity_spin.py — 房内转盘（AC-06 ~ AC-09）。

参数坑：``create`` / ``close`` 的入参在 **query** 上，不是 JSON body。
语义：``coin`` 是下注金额，``join`` 表示是否加入（true/false）。
"""

from __future__ import annotations

from clients import DanaClient


class ActivitySpinDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    def fee_set(self, rid: str) -> list:
        """AC-06：下注档位。"""
        data = self.c.get("/api/v1/activity/turntable/config",
                          params={"rid": str(rid)}).data or {}
        return data.get("feeSet") or []

    def current(self, rid: str) -> dict | None:
        """AC-07：当前转盘，没有进行中的返回 None。"""
        data = self.c.get("/api/v1/activity/turntable/result",
                          params={"rid": str(rid)}).data
        return data or None

    def create(self, rid: str, coin: int, join: bool = True) -> dict:
        """AC-08：开转盘。coin=下注金额，join=是否加入。"""
        return self.c.post("/api/v1/activity/turntable/create",
                           params={"rid": str(rid), "coin": int(coin),
                                   "join": "true" if join else "false"}).data or {}

    def close(self, rid: str, spin_id: int | str) -> dict:
        """AC-09：关闭转盘。"""
        return self.c.post("/api/v1/activity/turntable/close",
                           params={"rid": str(rid), "id": spin_id}).data or {}
