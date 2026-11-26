"""dress.py — 装扮域（AS-06 ~ AS-08）。

装扮按天售卖：``diamond`` 是价格、``days`` 是有效天数。

``getType`` 实测：1 / 2 / 3 有数据，4 为空（对应不同装扮类别）。
"""

from __future__ import annotations

from clients import DanaClient


class DressDomain:
    def __init__(self, client: DanaClient):
        self.c = client
        self._config_version: str | None = None

    # ── 商城 / 我的 ─────────────────────────────────────
    def shop(self, get_type: int = 1) -> list:
        """AS-06：装扮商城列表。"""
        return self.c.post("/api/v1/props/dress/get",
                           body={"getType": int(get_type)}).data or []

    def my_dress(self, type_: int = 1) -> list:
        """AS-07：我已购买的装扮。"""
        return self.c.post("/api/v1/props/dress/myDress",
                           body={"type": str(type_)}).data or []

    # ── 配置（增量）──────────────────────────────────────
    def config(self, version: str | None = None) -> dict:
        """AS-08：装扮配置增量拉取。

        ``version`` 是字符串（实测形如 ``secondary:4a0c7578-...``）；
        传空或传当前版本时各分类返回 ``null``（表示无变更）。
        """
        data = self.c.post("/api/v1/props/dress/getDressConfigLists/v3",
                           body={"version": version or ""}).data or {}
        if data.get("dressConfigVersion"):
            self._config_version = data["dressConfigVersion"]
        return data

    @property
    def version(self) -> str | None:
        return self._config_version

    # ── 工具 ────────────────────────────────────────────
    @staticmethod
    def price_of(item: dict) -> int:
        return int(item.get("diamond") or 0)

    @staticmethod
    def days_of(item: dict) -> int:
        return int(item.get("days") or 0)
