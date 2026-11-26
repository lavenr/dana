"""errors.py — 异常体系。"""

from __future__ import annotations


class DanaError(Exception):
    """本框架所有异常的基类。"""


class TransportError(DanaError):
    """网络层失败：连接不上、超时、返回非 JSON。"""


class BusinessError(DanaError):
    """业务失败：HTTP 200 但 body.code != 200。"""

    def __init__(self, *, code, msg: str, method: str, path: str, raw: dict | None = None):
        self.code = code
        self.msg = msg
        self.method = method
        self.path = path
        self.raw = raw or {}
        super().__init__(f"[{code}] {msg}  ({method} {path})")


class TokenExpired(BusinessError):
    """token 失效（code=302），需要重新登录。"""


class InsufficientBalance(BusinessError):
    """余额不足（code=500299）。"""


# 业务码 → 异常类
ERROR_MAP: dict[int, type[BusinessError]] = {
    302: TokenExpired,
    500299: InsufficientBalance,
}


def raise_for_code(code, msg: str, method: str, path: str, raw: dict) -> None:
    """code != 200 时抛出对应的异常。"""
    cls = ERROR_MAP.get(code, BusinessError)
    raise cls(code=code, msg=msg, method=method, path=path, raw=raw)
