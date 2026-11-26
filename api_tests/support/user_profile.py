"""user_profile.py — 测试账号资料的可塑性工具。

用于需要临时改变用户国家/地区来验证区域规则的场景：
    with temporary_country("1101235", "SA"):
        ...  # 此时该账号属于阿语区

改完会同步清掉 ``user_info:<uid>`` 缓存，避免读到旧值。
"""

from __future__ import annotations

import contextlib

import pymysql
import redis

from .db import DEFAULTS, query

ZONE_URL = "https://img.danachatapp.com/zone/zone_{code}.png"


def country_url(code: str) -> str:
    return ZONE_URL.format(code=code.upper())


def get_country(uid: str) -> str | None:
    rows = query("select country from user_info where user_id=%s", (str(uid),))
    return rows[0][0] if rows else None


def get_country_code(uid: str) -> str | None:
    value = get_country(uid)
    if not value:
        return None
    if "zone_" in value:
        return value.rsplit("zone_", 1)[-1].split(".")[0].upper()
    return value.strip().upper()


def set_country(uid: str, code: str) -> None:
    """直接改库里的国家，并清缓存。"""
    conn = pymysql.connect(**DEFAULTS, charset="utf8mb4")
    try:
        with conn.cursor() as cur:
            cur.execute("update user_info set country=%s where user_id=%s",
                        (country_url(code), str(uid)))
        conn.commit()
    finally:
        conn.close()
    flush_user_cache(uid)


def flush_user_cache(uid: str) -> None:
    r = redis.Redis(host=DEFAULTS["host"], port=6379, decode_responses=True,
                    socket_connect_timeout=5)
    r.delete(f"user_info:{uid}")


@contextlib.contextmanager
def temporary_country(uid: str, code: str):
    """临时把用户改到某个国家，退出时还原。"""
    original = get_country(uid)
    set_country(uid, code)
    try:
        yield
    finally:
        if original:
            conn = pymysql.connect(**DEFAULTS, charset="utf8mb4")
            try:
                with conn.cursor() as cur:
                    cur.execute("update user_info set country=%s where user_id=%s",
                                (original, str(uid)))
                conn.commit()
            finally:
                conn.close()
        flush_user_cache(uid)
