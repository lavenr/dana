"""medal.py — 勋章域（PR-05 ~ PR-09）。

佩戴规则：``wearGroup`` 的 ``list`` 是**自定义顺序**，顺序即展示顺序，最多 10 个。
"""

from __future__ import annotations

from clients import DanaClient

MAX_WEAR = 10


class MedalDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    def tabs(self) -> list:
        """PR-07：勋章分类（1=Honor、2=Activity）。"""
        return self.c.get("/api/v1/account/medal/getTabList").data or []

    def catalog(self, page: int = 1, page_size: int = 20,
                tab_id: int = 1, user_state: int = 1,
                visitor: int = 0) -> dict:
        """PR-06：勋章图鉴（分页 + 已获得数）。

        ⚠️ ``tabId`` 是**必填**，不传会返回 ``500 Required request parameter 'tabId'``。
        """
        params = {"page": page, "pageSize": page_size, "tabId": int(tab_id),
                  "userState": user_state, "visitor": visitor}
        return self.c.get("/api/v1/account/medal/getPageList", params=params).data or {}

    def owned(self, user_id: str) -> list:
        """PR-05：某人拥有的勋章。"""
        return self.c.get("/api/v1/account/medal/getByUserId",
                          params={"userId": str(user_id)}).data or []

    def worn(self, user_id: str, limit: int = MAX_WEAR) -> list:
        """PR-08：某人佩戴中的勋章（顺序即展示顺序）。"""
        return self.c.get("/api/v1/account/medal/getWearGroup",
                          params={"userId": str(user_id), "limit": limit}).data or []

    def wearable_ids(self, user_id: str) -> list[int]:
        """可取来佩戴的 id：注意是 **groupId**，不是勋章记录 id。"""
        return [int(m["groupId"]) for m in self.owned(user_id) if m.get("groupId")]

    def wear(self, group_ids: list[int]) -> None:
        """PR-09：佩戴勋章。传的是 **groupId**，不是 ``id``；顺序即展示顺序，最多 10 个。"""
        if len(group_ids) > MAX_WEAR:
            raise ValueError(f"最多佩戴 {MAX_WEAR} 个，收到 {len(group_ids)}")
        self.c.post("/api/v1/account/medal/wearGroup",
                    body={"list": [int(x) for x in group_ids]})
