"""profile.py — 账号资料域（PR-01 ~ PR-04、PR-16/17）。

包含：资料修改、图片上传、图片墙、扩展属性。

坑：
    - ``ext/updateUserExt`` 的 ``key`` / ``value`` 在 **query** 上，不是 body
    - 图片墙是**逗号拼接**的字符串，最多 6 张（``maxCount``）
"""

from __future__ import annotations

from clients import DanaClient

MAX_WALL_IMAGES = 6


class ProfileDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    # ── 资料 ────────────────────────────────────────────
    def update_info(self, **fields) -> None:
        """PR-01：修改资料（昵称/简介/头像/国家码/日期）。"""
        allowed = {"nickname", "desc", "avatar", "countryCode", "birthday"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"不支持的字段: {unknown}")
        self.c.post("/api/v1/account/user/updateUserInfo", body=fields)

    def info(self) -> dict:
        """当前用户资料。"""
        return self.c.post("/api/v1/account/user/getUserInfo", body={}).data or {}

    # ── 图片墙 ──────────────────────────────────────────
    def upload_image(self, path: str) -> str:
        """PR-02：上传本地图片，返回线上 URL。

        走 multipart，直接复用底层 session（DanaClient 只封装了 JSON）。
        """
        from clients import settings

        headers = settings.build_headers(self.c.email, self.c.token)
        headers.pop("content-type", None)      # multipart 由 requests 生成边界
        with open(path, "rb") as fh:
            resp = self.c._session.post(
                self.c.base_url + "/api/v1/party/oss/upload",
                headers=headers,
                files={"file": fh},
                timeout=self.c.timeout,
            )
        payload = resp.json()
        if payload.get("code") != 200:
            raise RuntimeError(f"上传失败: {payload.get('code')} {payload.get('msg')}")
        return payload["data"]

    def set_images(self, urls: list[str]) -> None:
        """PR-03：设置图片墙（逗号拼接，最多 6 张）。"""
        if len(urls) > MAX_WALL_IMAGES:
            raise ValueError(f"最多 {MAX_WALL_IMAGES} 张，收到 {len(urls)}")
        self.c.post("/api/v1/account/user/addImgs", body={"imgUrl": ",".join(urls)})

    def images(self) -> dict:
        """PR-04：查图片墙。"""
        return self.c.post("/api/v1/account/user/getImgs", body={}).data or {}

    # ── 扩展属性 ────────────────────────────────────────
    def ext(self, uid: str | None = None) -> list:
        """PR-16：读扩展属性（language / forbid_follow 等）。"""
        params = {"uid": str(uid)} if uid else None
        return self.c.get("/api/v1/account/ext/getAll", params=params).data or []

    def set_ext(self, key: str, value: str) -> None:
        """PR-17：写扩展属性。注意参数在 query 上。"""
        self.c.post("/api/v1/account/ext/updateUserExt",
                    params={"key": key, "value": str(value)})
