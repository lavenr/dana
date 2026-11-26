"""family.py — 家族域（FM-01 ~ FM-16）。

家族 = 类似群聊的组织，与公会（工资/提现）是两套体系。

业务规则：
    - 一人只能加入一个家族
    - 家族长不能退出，成员可以退出
    - 创建家族需要审批（``info.pendingApplication=true``）
    - role：1=家族长、2=管理员、3=成员
"""

from __future__ import annotations

from clients import DanaClient

ROLE_LEADER = 1
ROLE_ADMIN = 2
ROLE_MEMBER = 3


class FamilyDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    # ── 创建 / 信息 ─────────────────────────────────────
    def create(self, name: str, description: str = "", cover_url: str = "") -> int:
        """FM-01：创建家族，返回 familyId（需审批）。"""
        return int(self.c.post("/api/v1/account/family/create", body={
            "name": name, "description": description, "coverUrl": cover_url,
        }).data)

    def info(self) -> dict:
        """FM-02：我的家族状态（未加入时 family=null）。"""
        return self.c.post("/api/v1/account/family/info", body={}).data or {}

    def my_info(self, uid: str) -> dict | None:
        """FM-03：查某人的家族；不在家族时返回 None。"""
        return self.c.post("/api/v1/account/family/myInfo",
                           body={"uid": str(uid)}).data or None

    # ── 成员 ────────────────────────────────────────────
    def member_list(self, family_id: int | str, page: int = 1, page_size: int = 10) -> dict:
        """FM-07：家族成员列表。"""
        return self.c.post("/api/v1/account/family/memberList", body={
            "familyId": str(family_id), "page": page, "pageSize": page_size,
        }).data or {}

    def set_member_role(self, family_id: int | str, member_uid: str, role: int) -> None:
        """FM-08：设置成员角色（2=管理员、3=成员）。"""
        self.c.post("/api/v1/account/family/setMemberRole", body={
            "familyId": str(family_id), "memberUid": str(member_uid), "role": int(role),
        })

    def kick_member(self, family_id: int | str, member_uid: str) -> None:
        """FM-09：踢出成员。"""
        self.c.post("/api/v1/account/family/kickMember", body={
            "familyId": str(family_id), "memberUid": str(member_uid),
        })

    def leave(self, family_id: int | str) -> None:
        """FM-10：退出家族（家族长不可退出）。"""
        self.c.post("/api/v1/account/family/leave", body={"familyId": str(family_id)})

    # ── 邀请 ────────────────────────────────────────────
    def available_fans(self, page: int = 1, page_size: int = 20,
                       keyword: str = "") -> dict:
        """FM-11：可邀请的粉丝。"""
        return self.c.post("/api/v1/account/family/availableFans", body={
            "page": page, "pageSize": page_size, "keyword": keyword,
        }).data or {}

    def invite_fan(self, invitee_uid: str) -> dict:
        """FM-12：邀请粉丝入族，返回邀请信息。"""
        return self.c.post("/api/v1/account/family/inviteFan",
                           body={"inviteeUid": str(invitee_uid)}).data or {}

    def invitation_info(self, invitation_id: str | int) -> dict:
        """FM-13：邀请详情（action=CAN_ACCEPT 表示可接受）。"""
        return self.c.post("/api/v1/account/family/invitationInfo",
                           body={"invitationId": str(invitation_id)}).data or {}

    def accept_invitation(self, invitation_id: str | int) -> dict:
        """FM-14：接受邀请。"""
        return self.c.post("/api/v1/account/family/acceptInvitation",
                           body={"invitationId": str(invitation_id)}).data or {}

    # ── 榜单 / 房间 ─────────────────────────────────────
    def month_rank(self) -> list:
        """FM-15：家族月榜。"""
        return (self.c.post("/api/v1/account/family/monthRank", body={}).data or {}).get("list") or []

    def top_reward(self) -> list:
        """FM-16：榜单奖励配置。"""
        return self.c.post("/api/v1/account/family/getTopReward", body={}).data or []

    def star_rank(self, type_: str = "send", period: str = "day") -> list:
        """FM-05：星光榜（type：send/recv/room）。"""
        if type_ not in ("send", "recv", "room"):
            raise ValueError("type 只能是 send/recv/room")
        return self.c.post("/api/v1/account/family/starRank",
                           body={"type": type_, "period": period}).data or []

    def star_day_top(self) -> dict:
        """FM-06：日榜前三（send/recv/room）。"""
        return self.c.post("/api/v1/account/family/starDayTop", body={}).data or {}

    def room_list(self, page: int = 1, page_size: int = 10) -> dict:
        """FM-04：家族房列表。"""
        return self.c.post("/api/v1/account/family/roomList", body={
            "page": page, "pageSize": page_size,
        }).data or {}
