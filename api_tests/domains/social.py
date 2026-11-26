"""social.py — 社交关系域（SR-01 ~ SR-13）。

覆盖：关注/粉丝/好友/访客、账号黑名单、关系链、支持者榜。

两个容易踩的点：
    - ``black/list`` 空态返回 ``data: null``，这里统一归一成 ``[]``
    - **账号黑名单 ≠ 房间黑名单**：前者只屏蔽私信，不影响进房
"""

from __future__ import annotations

from clients import DanaClient

# concern/getList 的 type
TYPE_CONCERN = "1"   # 关注
TYPE_FANS = "2"      # 粉丝
TYPE_FRIENDS = "3"   # 好友
TYPE_VISITOR = "4"   # 访客
LIST_TYPES = (TYPE_CONCERN, TYPE_FANS, TYPE_FRIENDS, TYPE_VISITOR)

# 关注状态
FOLLOW = "1"
UNFOLLOW = "2"

# 黑名单操作
BLACK_ADD = "1"
BLACK_REMOVE = "2"


class SocialDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    # ── 计数 / 列表 ─────────────────────────────────────
    def counts(self) -> dict:
        """SR-01：关注/粉丝/好友/访客四项计数。"""
        return self.c.get("/api/v1/account/concern/getCount").data or {}

    def relation_list(self, list_type: str = TYPE_CONCERN,
                      page: int = 1, page_size: int = 10, keyword: str = "") -> dict:
        """SR-02：关系列表（type 1 关注 / 2 粉丝 / 3 好友 / 4 访客）。"""
        if list_type not in LIST_TYPES:
            raise ValueError(f"list_type 只能是 {LIST_TYPES}，收到 {list_type}")
        return self.c.post("/api/v1/account/concern/getList", body={
            "page": page, "pageSize": page_size, "type": list_type, "keyword": keyword,
        }).data or {}

    # ── 关注 / 访客 ─────────────────────────────────────
    def follow(self, to_uid: str) -> None:
        """SR-03：关注。"""
        self.c.post("/api/v1/account/concern/update",
                    body={"toUid": str(to_uid), "status": FOLLOW})

    def unfollow(self, to_uid: str) -> None:
        """SR-03：取消关注。"""
        self.c.post("/api/v1/account/concern/update",
                    body={"toUid": str(to_uid), "status": UNFOLLOW})

    def visit(self, tuid: str) -> None:
        """SR-04：在对方主页上报一次访问。"""
        self.c.post("/api/v1/account/concern/visitor", body={"tuid": str(tuid)})

    def profile_count(self, uid: str) -> dict:
        """SR-05：主页计数（visitor/fans/send/recived，后两个是金额）。"""
        return self.c.get("/api/v1/account/concern/getUserProfileCount",
                          params={"uid": str(uid)}).data or {}

    def search_fans(self, page: int = 1, rid: str | None = None,
                    keyword: str = "") -> dict:
        """SR-06：粉丝搜索。``keyword`` 是必填参数（不传会 500）。"""
        params = {"page": page, "keyword": keyword}
        if rid:
            params["rid"] = str(rid)
        return self.c.get("/api/v1/account/user/searchForFans", params=params).data or {}

    # ── 黑名单 ──────────────────────────────────────────
    def black_list(self, page_num: int = 1, page_size: int = 20) -> list:
        """SR-07：黑名单列表。空态接口返回 null，这里归一成 []。"""
        data = self.c.get("/api/v1/account/black/list",
                          params={"pageNum": page_num, "pageSize": page_size}).data
        return data or []

    def black_add(self, tuid: str) -> None:
        """SR-08：拉黑（只屏蔽私信，不影响对方进房）。"""
        self.c.post("/api/v1/account/black/update",
                    body={"tuid": str(tuid), "type": BLACK_ADD})

    def black_remove(self, tuid: str) -> None:
        """SR-08：解除拉黑。"""
        self.c.post("/api/v1/account/black/update",
                    body={"tuid": str(tuid), "type": BLACK_REMOVE})

    def is_black(self, tuid: str) -> bool:
        return any(str(x.get("uid")) == str(tuid) for x in self.black_list(page_size=100))

    # ── 关系链 ──────────────────────────────────────────
    def bind_types(self) -> list:
        """SR-09：可绑定的关系种类（含绑定礼物与价格）。"""
        return self.c.post("/api/v1/account/userRelation/getBindUserRelationList",
                           body={}).data or []

    def relations_of(self, user_id: str) -> dict:
        """SR-10：某人的关系列表（含等级、天数）。"""
        return self.c.post("/api/v1/account/userRelation/getUserRelationPage",
                           body={"userId": str(user_id)}).data or {}

    # ── 用户资料 ────────────────────────────────────────
    def room_user(self, uid: str, rid: str) -> dict:
        """SR-11：房间内用户资料（角色随房间变化）。"""
        return self.c.post("/api/v1/account/user/getRoomUser",
                           body={"uid": str(uid), "rid": str(rid)}).data or {}

    def user_detail(self, tuid: str) -> dict:
        """SR-12：用户主页资料。"""
        return self.c.post("/api/v1/account/user/getRoomUserDetail",
                           body={"tuid": str(tuid)}).data or {}

    # ── 支持者榜 ────────────────────────────────────────
    def supporter_rank(self, uid: str, page_num: int = 1, page_size: int = 20) -> list:
        """SR-13：支持者榜（按送礼额降序）。"""
        return self.c.get("/api/v1/account/user/getSupporterRank",
                          params={"uid": str(uid), "pageNum": page_num,
                                  "pageSize": page_size}).data or []
