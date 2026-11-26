"""room_background.py — 房间背景域（RM-11 ~ RM-16）。

背景是**付费**的，按天售卖，扣 **coin**（注意：接口返回字段可能叫 diamond，但实际是金币余额）。

流程：
    getBackgroundPriceList 取档位（7/15/30 天）
    → party/oss/upload 上传图片拿 URL
    → upLoadBackground 付币购买
    → setBackground 设为当前生效
"""

from __future__ import annotations

from clients import DanaClient


class RoomBackgroundDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    # ── 购买相关 ────────────────────────────────────────
    def price_list(self, rid: str) -> list:
        """RM-11：价格档位 ``[{day, coins}]``。"""
        return self.c.post("/api/v1/room/background/getBackgroundPriceList",
                           body={"rid": str(rid)}).data or []

    def official_list(self, rid: str) -> list:
        """RM-12：官方背景库。"""
        return self.c.post("/api/v1/room/background/getOfficialBackgroundList",
                           body={"rid": str(rid)}).data or []

    def my_list(self, rid: str) -> list:
        """RM-13：我的背景（已购买）。"""
        return self.c.post("/api/v1/room/background/getMyBackgroundList",
                           body={"rid": str(rid)}).data or []

    def history_list(self, rid: str) -> list:
        """RM-14：使用历史（type 1=官方 2=自定义）。"""
        return self.c.post("/api/v1/room/background/getBackgroundHistoryList",
                           body={"rid": str(rid)}).data or []

    # ── 设置 / 上传 ─────────────────────────────────────
    def set_background(self, rid: str, type_: int, id_: int | str) -> None:
        """RM-15：设置当前背景。type 1=官方，2=自定义。"""
        self.c.post("/api/v1/room/background/setBackground",
                    body={"rid": str(rid), "type": int(type_), "id": id_})

    def upload_background(self, rid: str, name: str, url: str,
                          coins: int, day: int) -> None:
        """RM-16：上传自定义背景并付费购买（扣 coin）。

        余额不足会返回 ``500299``，``data.needDiamondNum`` 为所需数量。
        """
        self.c.post("/api/v1/room/background/upLoadBackground", body={
            "rid": str(rid), "name": name, "url": url,
            "coins": str(coins), "day": str(day),
        })
