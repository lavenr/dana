"""activity_room.py — 房间自定义活动 / CP / 幸运池 / 首页活动位（AC-18 ~ AC-25）。

房间自定义活动是**写死在客户端的固定功能**，不需要创建，只做查询。
幸运池 ``totalNum`` 返回的是**字符串数字**。
"""

from __future__ import annotations

from clients import DanaClient


class RoomActivityDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    # ── 房间自定义活动 ──────────────────────────────────
    def in_room(self, rid: str, page: int = 1, page_size: int = 10) -> list:
        """AC-18：房间内活动列表。"""
        return self.c.post("/api/v1/activity/roomCustomActivity/getRoomCustomActivityInRoom",
                           body={"rid": str(rid), "page": page, "pageSize": page_size}).data or []

    def public_chat(self, rid: str):
        """AC-19：公屏活动条（无活动时返回 null）。"""
        return self.c.post(
            "/api/v1/activity/roomCustomActivity/getRoomCustomActivityInRoomPublicChat",
            body={"rid": str(rid)}).data

    def all_activities(self, page: int = 1, page_size: int = 10) -> list:
        """AC-20：活动总列表。"""
        return self.c.post("/api/v1/activity/roomCustomActivity/getRoomCustomActivityList",
                           body={"page": page, "pageSize": page_size}).data or []

    def rewards_display(self) -> dict:
        """AC-21：奖励展示开关。"""
        return self.c.post(
            "/api/v1/activity/roomCustomActivity/getRoomCustomActivityRewardsNeedDisplay",
            body={}).data or {}


class CpDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    def page(self, uid: str, type_: int = 1) -> dict:
        """AC-22：CP 页（type=1 看他人）。"""
        return self.c.post("/api/v1/activity/cp/getCPPageV2",
                           body={"type": type_, "uid": str(uid)}).data or {}

    def latest_apply(self):
        """AC-23：最近一次 CP 申请（无则 null）。"""
        return self.c.get("/api/v1/activity/cpApply/latest").data


class SevenDayDomain:
    """七日登录奖励（AC-10 / AC-11）。"""

    def __init__(self, client: DanaClient):
        self.c = client

    def info(self) -> dict:
        """AC-10：签到信息（activityOnline / canClaimToday / currentDay / days）。"""
        return self.c.post("/api/v1/activity/sevenDayLoginReward/info", body={}).data or {}

    def claim(self) -> list:
        """AC-11：领取今日奖励。"""
        data = self.c.post("/api/v1/activity/sevenDayLoginReward/claim", body={}).data or {}
        return data.get("rewards") or []


class ActivityHomeDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    def home_activity(self) -> dict:
        """AC-24：首页活动位。"""
        return self.c.post("/api/v1/activity/homePageActivity/getHomePageActivityVO",
                           body={}).data or {}

    def lucky_pool_total(self) -> int:
        """AC-25：幸运池总额（接口返回字符串，这里转成 int）。"""
        data = self.c.post("/api/v1/activity/luckyPool/getLuckyPoolTotalNum", body={}).data
        return int(data or 0)
