"""gift.py — 送礼域（GIFT-01 ~ GIFT-03）。

余额模型（已实测）：
    Δdiamond = -(price × num) + ΣwinDiamond
    coinTotal 是累计充值，送礼不变；diamondTotal 才是可用余额。

数量只允许 1 / 7 / 77 / 177 / 777。
"""

from __future__ import annotations

from clients import DanaClient

ALLOWED_NUM = (1, 7, 77, 177, 777)


class GiftDomain:
    def __init__(self, client: DanaClient):
        self.c = client
        self._config_cache: dict[str, dict] = {}

    # ── 送礼 ────────────────────────────────────────────
    def send(
        self,
        rid: str,
        propid: str,
        num: int = 1,
        to_uid: str | list[str] | None = None,
        *,
        seat: int | str = "",
        to_seat: int | str = "",
        to_seats: list | None = None,
        isall: int = 1,
        backpack: bool = False,
    ) -> dict:
        """GIFT-01：送礼。

        :param rid: 房间号（= 房主 uid）
        :param propid: 礼物 ID
        :param num: 数量，仅 1/7/77/177/777
        :param to_uid: 收礼人 uid，可传单个或列表
        :param seat: 送礼人所在麦位
        :param to_seat: 收礼人麦位（单人）
        :param to_seats: 收礼人麦位列表（多人）
        :param isall: 1=全麦, 0=指定人
        :return: 送礼回包 data，含 ``diamondTotal`` / ``reward`` / ``screenMessageDto``
        """
        if num not in ALLOWED_NUM:
            raise ValueError(f"num 只能是 {ALLOWED_NUM}，收到 {num}")

        if to_uid is None:
            tid_list: list[str] = []
        elif isinstance(to_uid, (list, tuple, set)):
            tid_list = [str(u) for u in to_uid]
        else:
            tid_list = [str(to_uid)]

        if to_seats is not None:
            seat_list = [str(s) for s in to_seats]
        elif to_seat != "":
            seat_list = [str(to_seat)]
        else:
            seat_list = []

        return self.c.post("/api/v1/props/gift/multiSend", body={
            "rid": rid,
            "fuid": self.c.uid,
            "ip": "",
            "content": {
                "seat": str(seat),
                "propid": str(propid),
                "num": num,
                "tidList": tid_list,
                "seatList": seat_list,
                "isall": isall,
            },
            "backpack": backpack,
        }).data or {}

    # ── 礼物配置 ────────────────────────────────────────
    def config(self, version: str = "0") -> dict:
        """GIFT-02：礼物配置（增量接口，传 0 拿全量）。"""
        data = self.c.post("/api/v1/props/giftConfig/update/v4",
                           body={"giftConfigVersion": str(version)}).data or {}
        if data.get("configs"):
            self._config_cache = {str(g["id"]): g for g in data["configs"]}
        return data

    def all_config(self, version: str = "0") -> dict:
        """GIFT-03：礼物配置（全量接口）。"""
        data = self.c.post("/api/v1/props/giftConfig/getAllGiftConfig",
                           body={"giftConfigVersion": str(version)}).data or {}
        if data.get("configs"):
            self._config_cache = {str(g["id"]): g for g in data["configs"]}
        return data

    def gift(self, propid: str) -> dict | None:
        """从本地缓存里取一个礼物配置（先调 config()/all_config() 填充）。"""
        return self._config_cache.get(str(propid))

    def price_of(self, propid: str) -> int | None:
        g = self.gift(propid)
        return int(g["price"]) if g and g.get("price") is not None else None

    @staticmethod
    def expected_cost(price: int, num: int) -> int:
        """应扣金额（不含中奖）。"""
        return price * num
