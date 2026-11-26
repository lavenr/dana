"""http_client.py — HTTP 传输层：一个账号一个客户端实例。

职责边界（不要越界）：
  - 只管"怎么把请求发出去、怎么把响应拆开"
  - 不管业务语义（进房/上麦/送礼都在 domains/ 里）

核心约定：
  - HTTP 200 ≠ 成功，必须看 body.code
  - code != 200 默认抛异常，需要原始响应时传 raise_on_error=False
  - 同一账号禁止并发登录：后登录会把前一个 token 顶掉（code=302）
"""

from __future__ import annotations

import json
import time
from typing import Any

import requests

from . import settings
from .errors import BusinessError, TransportError, raise_for_code
from .response import ApiResponse

# 测试环境偶发"server busy"（AOP 日志切面异常），属瞬时故障，可安全重试
TRANSIENT_MSG_MARKERS = ("server busy",)


def is_transient(resp: ApiResponse) -> bool:
    """判断是否属于可重试的瞬时失败。"""
    if resp.ok:
        return False
    msg = (resp.msg or "").lower()
    return any(marker in msg for marker in TRANSIENT_MSG_MARKERS)


class DanaClient:
    """单个账号的 API 客户端。

    用法::

        c = DanaClient("1001@qq.com")
        c.login()
        r = c.post("/api/v1/room/action/myRoom", body={})
        print(r.data["rid"])
    """

    def __init__(
        self,
        email: str,
        *,
        device_id: str | None = None,
        base_url: str | None = None,
        timeout: float | None = None,
        delay: float | None = None,
        session: requests.Session | None = None,
    ):
        self.email = email
        self.device_id = device_id or settings.device_id_for(email)
        self.base_url = (base_url or settings.BASE_URL).rstrip("/")
        self.timeout = timeout if timeout is not None else settings.REQUEST_TIMEOUT
        self.delay = delay if delay is not None else settings.REQUEST_DELAY

        self.token: str | None = None
        self.uid: str | None = None

        self._session = session or requests.Session()
        self._owns_session = session is None
        self.calls: list[dict[str, Any]] = []  # 调用记录，便于失败排查

    # ── 上下文管理 ──────────────────────────────────────
    def __enter__(self) -> "DanaClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        if self._owns_session:
            self._session.close()

    # ── 请求 ────────────────────────────────────────────
    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        body: Any = None,
        raise_on_error: bool = True,
        retries: int = 1,
        transient_retries: int = 3,
    ) -> ApiResponse:
        url = self.base_url + path
        headers = settings.build_headers(self.email, self.token)

        if self.delay:
            time.sleep(self.delay)

        attempt = 0
        while True:
            started = time.perf_counter()
            try:
                resp = self._session.request(
                    method,
                    url,
                    headers=headers,
                    params=params,
                    json=body,
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                if attempt >= retries:
                    raise TransportError(f"{method} {url} 失败: {exc!r}") from exc
                attempt += 1
                time.sleep(0.5 * attempt)
                continue

            elapsed_ms = round((time.perf_counter() - started) * 1000, 1)

            try:
                payload = resp.json()
            except ValueError as exc:
                self.calls.append({
                    "method": method, "path": path, "http": resp.status_code,
                    "code": "NONJSON", "elapsed_ms": elapsed_ms,
                })
                raise TransportError(
                    f"{method} {path} 返回非 JSON (http={resp.status_code}): {resp.text[:200]!r}"
                ) from exc

            result = ApiResponse(
                method=method,
                path=path,
                http_status=resp.status_code,
                raw=payload if isinstance(payload, dict) else {"data": payload},
                elapsed_ms=elapsed_ms,
            )
            self.calls.append({
                "method": method, "path": path, "http": resp.status_code,
                "code": result.code, "msg": result.msg, "elapsed_ms": elapsed_ms,
            })

            # 测试环境偶发 {"code": null, "msg": "server busy"}（AOP 日志切面异常），
            # 请求实际未执行，重试是安全的，且能显著降低 flaky。
            if is_transient(result) and attempt < transient_retries:
                attempt += 1
                time.sleep(0.8 * attempt)
                continue

            if raise_on_error and not result.ok:
                raise_for_code(result.code, result.msg, method, path, result.raw)
            return result

    def get(self, path: str, *, params: dict | None = None, **kw) -> ApiResponse:
        return self.request("GET", path, params=params, **kw)

    def post(self, path: str, *, body: Any = None, params: dict | None = None, **kw) -> ApiResponse:
        return self.request("POST", path, body=body, params=params, **kw)

    # ── 登录 ────────────────────────────────────────────
    def login(self, code: str | None = None) -> ApiResponse:
        """走"发验证码 + 验证码登录"。成功后会写入 self.token，并尽量取到 uid。"""
        verify_code = code or settings.LOGIN_CODE
        self.get(
            "/api/v1/account/session/captcha/emailapp/send",
            params={"username": self.email},
        )
        resp = self.get(
            "/api/v1/account/session/captcha/emailapp/login",
            params={"username": self.email, "code": verify_code},
        )
        if not isinstance(resp.data, str) or len(resp.data) < 20:
            raise TransportError(f"登录未返回 token: {resp!r}")
        self.token = resp.data
        self._load_uid()
        return resp

    def _load_uid(self) -> None:
        info = self.post("/api/v1/account/user/getUserInfo", body={}).data or {}
        self.uid = info.get("uid")
        self.nickname = info.get("nickname")

    @property
    def logged_in(self) -> bool:
        return bool(self.token)

    # ── 便于排错 ────────────────────────────────────────
    def dump_calls(self, limit: int = 20) -> str:
        rows = self.calls[-limit:]
        return "\n".join(
            f"{c['method']:5s} {c['path']:<55s} code={c.get('code')} {c.get('elapsed_ms')}ms"
            for c in rows
        )

    def __repr__(self) -> str:
        return f"<DanaClient {self.email} uid={self.uid} logged_in={self.logged_in}>"


__all__ = ["DanaClient", "ApiResponse", "BusinessError"]
