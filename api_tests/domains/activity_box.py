"""activity_box.py — 房间宝箱（AC-01 ~ AC-05）。

注意：``box/getConfig`` 接口有缺陷（长期 server busy），本模块不封装它。
"""

from __future__ import annotations

from clients import DanaClient


class ActivityBoxDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    def now(self, rid: str) -> dict:
        """AC-02：当前宝箱（等级/经验/进度）。"""
        return self.c.get("/api/v1/activity/box/getNow", params={"rid": str(rid)}).data or {}

    def last_open(self, rid: str) -> list:
        """AC-03：最近开启记录（空为 []）。"""
        return self.c.get("/api/v1/activity/box/getLastOpen",
                          params={"rid": str(rid)}).data or []

    def detail(self, rid: str, lv: int, time_: str | int) -> dict:
        """AC-04：指定等级/时间的宝箱详情。"""
        return self.c.get("/api/v1/activity/box/getDetail",
                          params={"rid": str(rid), "lv": lv, "time": time_}).data or {}

    def rewards(self, rid: str, lv: int, time_: str | int) -> list:
        """AC-05：某等级的宝箱奖励。"""
        return self.c.get("/api/v1/activity/box/getReward",
                          params={"rid": str(rid), "lv": lv, "time": time_}).data or []
