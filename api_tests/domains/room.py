"""room.py — 房间域（ROOM-01 ~ ROOM-11）。

统一约定：返回值一律是 ``data``；失败抛异常。

关键概念：
  - ``ruid`` = 房主 uid = 房间号（测试环境 rid == 房主 uid）
  - 进房后的所有状态（在线人数、麦上用户、封麦/静音位）都从 ``inRoom`` 取
"""

from __future__ import annotations

from clients import DanaClient

SEAT_LAYOUTS = (9, 10, 15, 20, 30)


class RoomDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    # ── 创建 / 查询 ─────────────────────────────────────
    def my_room(self) -> dict:
        """ROOM-01：我的房间信息（rid / 标题 / 封面 / 国家）。"""
        return self.c.post("/api/v1/room/action/myRoom", body={}).data or {}

    def room_list(self, page: int = 1, act: str = "", label_id: str = "") -> dict:
        """ROOM-02：房间列表。"""
        return self.c.get("/api/v1/room/app/roomList",
                          params={"page": page, "act": act, "labelId": label_id}).data or {}

    def room_modes(self) -> list:
        """ROOM-03：可选房型与麦位布局。"""
        return self.c.post("/api/v1/room/action/roomModeList", body={"ruid": ""}).data or []

    # ── 进出房 ──────────────────────────────────────────
    def enter(self, ruid: str) -> dict:
        """ROOM-04：进房，返回房间全量状态（断言主数据源）。"""
        return self.c.post("/api/v1/room/action/inRoom", body={"ruid": ruid}).data or {}

    def leave(self, ruid: str) -> bool:
        """ROOM-05：退房。"""
        return bool(self.c.post("/api/v1/room/action/leaveRoom", body={"ruid": ruid}).data)

    # ── 在线用户 ────────────────────────────────────────
    def online_num(self, ruid: str) -> int:
        """在线人数（从 inRoom 取，最简单可靠）。"""
        return int(self.enter(ruid).get("onlineUserNum") or 0)

    def sound_list(self, ruid: str) -> list[dict]:
        """麦上用户列表。"""
        return self.enter(ruid).get("soundList") or []

    def online_top5(self, ruid: str) -> dict:
        """ROOM-06：在线 Top5。"""
        return self.c.post("/api/v1/room/action/onlineTop5UserV2",
                           body={"ruid": ruid}).data or {}

    def online_users(self, ruid: str, page: int = 1, page_size: int = 10) -> dict:
        """ROOM-07：在线用户（分页）。"""
        return self.c.post("/api/v1/room/action/onlineUserV3", body={
            "ruid": ruid, "needPage": True, "pageSize": page_size,
            "page": page, "score": "",
        }).data or {}

    def users_not_on_mic(self, ruid: str, page: int = 1, page_size: int = 20) -> dict:
        """ROOM-08：麦下用户（分页）。"""
        return self.c.post("/api/v1/room/action/getOnlineUserNotOnMic", body={
            "ruid": ruid, "needPage": True, "pageSize": page_size, "page": page,
        }).data or {}

    # ── 房型 / 管理 ─────────────────────────────────────
    def switch_mode(self, rid: str, seat_num: int,
                    room_mode: str = "normal", background_id: int = 0) -> bool:
        """ROOM-09：切换房型（仅房主）。缩容会踢掉超范围麦上用户。"""
        if seat_num not in SEAT_LAYOUTS:
            raise ValueError(f"seat_num 只能是 {SEAT_LAYOUTS}，收到 {seat_num}")
        return bool(self.c.post("/api/v1/room/action/switchRoomMode", body={
            "rid": rid, "roomMode": room_mode,
            "seatNum": seat_num, "backgroundId": background_id,
        }).data)

    def set_admin(self, rid: str, uid: str, role: str) -> bool:
        """ROOM-10：设置房间管理员。

        role: 1=取消管理员, 2=设为管理员, 3=设为超级管理员（邀请制）
        注意：role=1/2 常返回 False 但实际已生效，**请用 auth.room_user().role 反查**。
        """
        return bool(self.c.post("/api/v1/room/roomAdmin/setRoomAdmin",
                                body={"rid": rid, "uid": uid, "role": role}).data)

    def switch_background(self, rid: str = "", operator: str = "FOREGROUND") -> None:
        """ROOM-11：前后台切换（影响心跳节律）。"""
        self.c.post("/api/v1/room/action/switchBackground",
                    body={"rid": rid, "operator": operator})

    # ── 房间属性 / 私密房 ───────────────────────────────
    def properties(self, ruid: str) -> dict:
        """ROOM-12：读取房间属性（公告/欢迎语/封面/密码/麦位布局）。

        注意：``password`` 返回的是**明文**，房主视角可读。
        """
        return self.c.get("/api/v1/room/action/getRoomProperty",
                          params={"ruid": ruid}).data or {}

    def set_property(self, ruid: str, key: str, val: str) -> bool:
        """ROOM-13：设置房间属性。key 可为 ``password`` / ``room_notice`` / ``poster`` 等。"""
        return bool(self.c.post("/api/v1/room/action/setRoomProperty",
                                body={"ruid": ruid, "key": key, "val": val}).data)

    def set_password(self, ruid: str, password: str = "") -> bool:
        """设置/清空房间密码（空串 = 取消私密房）。"""
        return self.set_property(ruid, "password", password)

    def check_password(self, ruid: str, pwd_hash: str) -> bool:
        """ROOM-14：校验房间密码。

        ⚠️ ``pwd`` 不是明文，是客户端算出来的**不可逆串**（算法在 App 内，属黑盒）。
        已知样本：明文 ``1234`` → ``876e15c4a74c94c04632fcf48e61864c``。
        自动化只能用"已知明文-摘要对"做正向校验，随机密码无法自行计算。
        """
        return bool(self.c.post("/api/v1/room/action/checkRoomPwd",
                                body={"ruid": ruid, "pwd": pwd_hash}).data)

    # ── 从 inRoom 里取状态的小工具 ──────────────────────
    @staticmethod
    def seat_status(room: dict, key: str = "wheatBlockade") -> dict[int, str]:
        """把 wheatBlockade / muteMicList 转成 {麦位号: status}。"""
        return {int(x["id"]): str(x["status"]) for x in room.get(key) or []}

    @staticmethod
    def is_on_mic(room: dict, uid: str) -> bool:
        return any(str(u.get("uid")) == str(uid) for u in room.get("soundList") or [])

    @staticmethod
    def seat_of(room: dict, uid: str) -> str | None:
        for u in room.get("soundList") or []:
            if str(u.get("uid")) == str(uid):
                return str(u.get("seat"))
        return None
