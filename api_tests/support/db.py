"""db.py — 只读数据库访问（用于断言和参照数据）。

连接信息默认取测试环境，可用环境变量覆盖：
    DANA_DB_HOST / DANA_DB_PORT / DANA_DB_USER / DANA_DB_PASSWORD / DANA_DB_NAME
"""

from __future__ import annotations

import os
from typing import Any

import pymysql

DEFAULTS = {
    "host": os.environ.get("DANA_DB_HOST", "192.168.0.233"),
    "port": int(os.environ.get("DANA_DB_PORT", "3306")),
    "user": os.environ.get("DANA_DB_USER", "tester"),
    "password": os.environ.get("DANA_DB_PASSWORD", "test123"),
    "database": os.environ.get("DANA_DB_NAME", "partynow"),
    "connect_timeout": 8,
}


def query(sql: str, params: tuple | list | None = None) -> list[tuple[Any, ...]]:
    """执行一条只读查询并返回全部行。"""
    conn = pymysql.connect(**DEFAULTS, charset="utf8mb4")
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params or ())
            return list(cur.fetchall())
    finally:
        conn.close()


def scalar(sql: str, params: tuple | list | None = None, default: Any = None) -> Any:
    rows = query(sql, params)
    return rows[0][0] if rows else default
