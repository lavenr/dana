"""red_packet.py — 房间红包域（RM-17 ~ RM-21）。

要点：
    - 类型：``ROOM``（房内）/ ``WORLD``（全服，会产生一条全服横幅）
    - 发送扣 **coin**；返回字段叫 ``diamondTotal``，但实际是**金币余额**（命名坑）
    - 领取金额是**有边界的随机函数**，不做精确断言
    - 重复领取会报错
"""

from __future__ import annotations

from clients import DanaClient

PACKET_TYPES = ("ROOM", "WORLD")


class RedPacketDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    # ── 发送 ────────────────────────────────────────────
    def desc(self, packet_type: str = "ROOM") -> dict:
        """RM-17：可选档位 ``redPacketCoinsList`` / ``redPacketNumList``。"""
        self._check_type(packet_type)
        return self.c.post("/api/v1/room/redPacket/getSendRedPacketDesc",
                           body={"redPacketType": packet_type}).data or {}

    def send(self, rid: str, coins: int, num: int,
             packet_type: str = "ROOM", blessing: str = "") -> dict:
        """RM-18：发红包，返回 ``{diamondTotal}``（实际是金币余额）。"""
        self._check_type(packet_type)
        return self.c.post("/api/v1/room/redPacket/sendRedPacket", body={
            "rid": str(rid), "redPacketCoins": int(coins), "redPacketNum": int(num),
            "blessing": blessing, "redPacketType": packet_type,
        }).data or {}

    # ── 列表 / 领取 ─────────────────────────────────────
    def list(self, rid: str) -> list:
        """RM-19：房间红包列表（含倒计时、已领人）。"""
        return self.c.post("/api/v1/room/redPacket/getRedPacketList",
                           body={"rid": str(rid)}).data or []

    def take(self, rid: str, packet_id: str) -> dict:
        """RM-20：领红包，返回我领到的金额与领取人列表。"""
        return self.c.post("/api/v1/room/redPacket/takeRedPacket", body={
            "rid": str(rid), "redPacketId": str(packet_id),
        }).data or {}

    def take_result(self, rid: str, packet_id: str) -> dict:
        """RM-21：查看某红包的领取结果。"""
        return self.c.post("/api/v1/room/redPacket/getTakeRedPacketResultVO", body={
            "rid": str(rid), "redPacketId": str(packet_id),
        }).data or {}

    # ── 工具 ────────────────────────────────────────────
    @staticmethod
    def _check_type(packet_type: str) -> None:
        if packet_type not in PACKET_TYPES:
            raise ValueError(f"packet_type 只能是 {PACKET_TYPES}，收到 {packet_type}")

    @staticmethod
    def my_coins(result: dict) -> int:
        """从领取结果里取我领到的金额。"""
        return int(((result.get("myTakeRedPacketUserInfoVO") or {}).get("coins")) or 0)
