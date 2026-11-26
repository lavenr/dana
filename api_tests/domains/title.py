"""title.py — 头衔域（PR-10 ~ PR-12）。

与勋章是两套独立体系，接口结构几乎一致但不可混用。
佩戴上限：6 个；``list`` 顺序即展示顺序。
"""

from __future__ import annotations

from clients import DanaClient

MAX_WEAR = 6


class TitleDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    def catalog(self, page: int = 1, page_size: int = 20,
                tab_id: int = 1, user_state: int = 1,
                visitor: int = 0) -> dict:
        """PR-10：头衔图鉴（1=Achievement、2=Activity）。

        ⚠️ ``tabId`` 必填，不传会 500。
        """
        params = {"page": page, "pageSize": page_size, "tabId": int(tab_id),
                  "userState": user_state, "visitor": visitor}
        return self.c.get("/api/v1/account/title/getPageList", params=params).data or {}

    def worn(self, user_id: str, limit: int = MAX_WEAR) -> list:
        """PR-11：佩戴中的头衔。"""
        return self.c.get("/api/v1/account/title/getWearGroup",
                          params={"userId": str(user_id), "limit": limit}).data or []

    def wearable_ids(self) -> list[int]:
        """从图鉴里取可佩戴的 **groupId**（不是 item id）。"""
        rows = self.catalog(page=1, page_size=50).get("configList") or []
        return [int(x["groupId"]) for x in rows if x.get("groupId")]

    def wear(self, group_ids: list[int]) -> None:
        """PR-12：佩戴头衔。传的是 **groupId**；顺序即展示顺序，最多 6 个。"""
        if len(group_ids) > MAX_WEAR:
            raise ValueError(f"最多佩戴 {MAX_WEAR} 个，收到 {len(group_ids)}")
        self.c.post("/api/v1/account/title/wearGroup",
                    body={"list": [int(x) for x in group_ids]})
