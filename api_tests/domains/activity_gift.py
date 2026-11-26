"""activity_gift.py — 抽礼物 / 砸蛋 两个常驻玩法（AC-12 ~ AC-17）。

抽礼物：``drawNum`` 是**字符串**，取值 1 / 10 / 50 / 100；扣金币（``diamondTotal``）。
砸蛋：``draw`` 接口当前有缺陷（400），本模块只封装首页与榜单。
"""

from __future__ import annotations

from clients import DanaClient

DRAW_NUMS = ("1", "10", "50", "100")
EGG_TYPES = (1, 2)


class DrawGiftDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    def home(self) -> dict:
        """AC-12：玩法首页（单抽价格、中奖播报）。"""
        return self.c.post("/api/v1/activity/drawGift/drawGiftHomePage", body={}).data or {}

    def reward_list(self) -> list:
        """AC-13：奖池列表。"""
        return self.c.post("/api/v1/activity/drawGift/getRewardInfoList", body={}).data or []

    def draw(self, num: str | int = "1") -> dict:
        """AC-14：抽奖（扣金币）。``num`` 只能是 1/10/50/100。"""
        num = str(num)
        if num not in DRAW_NUMS:
            raise ValueError(f"drawNum 只能是 {DRAW_NUMS}，收到 {num}")
        return self.c.post("/api/v1/activity/drawGift/draw",
                           body={"drawNum": num}).data or {}


class EggSmashDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    def home(self, type_: int = 1) -> dict:
        """AC-15：砸蛋首页（type 1/2）。"""
        if type_ not in EGG_TYPES:
            raise ValueError(f"type 只能是 {EGG_TYPES}")
        return self.c.post("/api/v1/activity/eggSmash/eggSmashHomePage",
                           body={"type": type_}).data or {}

    def ranking(self, type_: int = 1, page: int = 1, page_size: int = 10) -> list:
        """AC-16：砸蛋排行榜。"""
        return self.c.post("/api/v1/activity/eggSmash/getRankingList", body={
            "type": type_, "page": page, "pageSize": page_size,
        }).data or []

    # AC-17 draw：接口缺陷（400），暂不封装
