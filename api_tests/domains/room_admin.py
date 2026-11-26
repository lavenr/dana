"""room_admin.py — 房间管理域（RM-01 ~ RM-10）。

覆盖：查在房、房间详情、四种房间列表、黑名单、改名、成员统计与列表。

约定：
    - ``ruid`` = 房主 uid = 房间号（测试环境 rid == 房主 uid）
    - 所有方法返回 ``data``，失败抛异常
    - 黑名单接口叫 ``lockInRoomList``，是历史命名，与"锁房"无关
"""

from __future__ import annotations

from clients import DanaClient

LIST_TYPES = ("FOLLOWING", "JOINED", "RECENTLY")


class RoomAdminDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    # ── 状态查询 ────────────────────────────────────────
    def check_in_room(self, uid: str) -> str | None:
        """RM-01：查某人在哪个房间。不在房间返回 None。"""
        data = self.c.get("/api/v1/room/action/checkInRoom",
                          params={"uid": str(uid)}).data
        return data if isinstance(data, str) and data else None

    def room_info(self, rid: str) -> dict:
        """RM-02：房间详情（不需要进房）。"""
        return self.c.post("/api/v1/room/action/roomInfo",
                           body={"rid": str(rid)}).data or {}

    def my_room(self) -> dict:
        """RM-03：我的房间。"""
        return self.c.post("/api/v1/room/action/myRoom", body={}).data or {}

    # ── 列表 ────────────────────────────────────────────
    def my_room_list(self, list_type: str = "FOLLOWING",
                     page: int = 1, page_size: int = 10) -> list:
        """RM-05：我的房间列表。

        :param list_type: FOLLOWING（关注）/ JOINED（已加入）/ RECENTLY（最近）
        """
        if list_type not in LIST_TYPES:
            raise ValueError(f"list_type 只能是 {LIST_TYPES}，收到 {list_type}")
        return self.c.post("/api/v1/room/action/getRoomList", body={
            "page": page, "type": list_type, "pageSize": page_size,
        }).data or []

    def lock_in_room_list(self, rid: str, page: int = 1, page_size: int = 10) -> dict:
        """RM-06：房间黑名单列表（接口名里的 lock 是历史命名）。"""
        return self.c.get("/api/v1/room/action/lockInRoomList",
                          params={"rid": str(rid), "page": page, "pageSize": page_size}).data or {}

    def index_room_list(self, page: int = 1, country: str | None = None) -> dict:
        """RM-04：首页房间列表。"""
        params = {"page": page}
        if country:
            params["country"] = country
        return self.c.get("/api/v1/room/app/roomList", params=params).data or {}

    # ── 信息维护 ────────────────────────────────────────
    def modify_title(self, room_id: str, title: str) -> bool:
        """RM-08：修改房间标题（仅房主）。"""
        return bool(self.c.post("/api/v1/room/action/modifyTitle",
                                body={"roomId": str(room_id), "title": title}).data)

    # ── 成员 ────────────────────────────────────────────
    def member_count(self, rid: str, keyword: str = "") -> dict:
        """RM-09：成员统计（房主/超管/管理员/成员）。"""
        return self.c.post("/api/v1/room/roomAdmin/roomMemberCount",
                           body={"rid": str(rid), "keyword": keyword}).data or {}

    def member_list(self, rid: str, page: int = 1, page_size: int = 10,
                    keyword: str = "") -> list:
        """RM-10：成员列表。"""
        return self.c.post("/api/v1/room/roomAdmin/getRoomMemberList", body={
            "rid": str(rid), "page": page, "pageSize": page_size, "keyword": keyword,
        }).data or []
