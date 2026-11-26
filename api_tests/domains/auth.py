"""auth.py — 认证与用户信息（AUTH-01 ~ AUTH-04）。"""

from __future__ import annotations

from clients import DanaClient


class AuthDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    def login(self, code: str | None = None) -> str:
        """AUTH-01/02：发验证码 + 登录，返回 token。"""
        self.c.login(code)
        return self.c.token or ""

    def user_info(self) -> dict:
        """AUTH-03：当前登录用户资料。"""
        return self.c.post("/api/v1/account/user/getUserInfo", body={}).data or {}

    def is_new_user(self) -> dict:
        return self.c.post("/api/v1/account/user/isNewUser", body={}).data or {}

    def room_user(self, uid: str, rid: str) -> dict:
        """WALLET-02 的同类接口：查某人在某房间里的资料（含角色）。"""
        return self.c.post("/api/v1/account/user/getRoomUser",
                           body={"uid": uid, "rid": rid}).data or {}

    @property
    def uid(self) -> str | None:
        return self.c.uid
