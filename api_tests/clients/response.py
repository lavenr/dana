"""response.py — 响应包装：把 {code, msg, data, traceId} 变成可断言的对象。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ApiResponse:
    """一次接口调用的结果。

    断言约定（与 docs/02-P0接口契约表.md 一致）：
      - HTTP 状态恒为 200，业务成败只看 ``code``
      - ``code == 200`` 才算成功
    """

    method: str
    path: str
    http_status: int
    raw: dict[str, Any] = field(default_factory=dict)
    elapsed_ms: float = 0.0

    # ── 信封字段 ──
    @property
    def code(self) -> int | None:
        return self.raw.get("code")

    @property
    def msg(self) -> str:
        return self.raw.get("msg") or ""

    @property
    def data(self) -> Any:
        return self.raw.get("data")

    @property
    def trace_id(self) -> str | None:
        return self.raw.get("traceId") or self.raw.get("trace_id")

    @property
    def error(self) -> str | None:
        return self.raw.get("error")

    # ── 判定 ──
    @property
    def ok(self) -> bool:
        return self.code == 200

    def __bool__(self) -> bool:
        return self.ok

    def __repr__(self) -> str:
        body = json.dumps(self.raw, ensure_ascii=False)
        if len(body) > 400:
            body = body[:400] + "..."
        return f"<{self.method} {self.path} http={self.http_status} code={self.code} {body}>"
