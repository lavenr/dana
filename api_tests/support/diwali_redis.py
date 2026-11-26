"""diwali_redis.py — 排灯节活动的 Redis 断言工具。

活动缓存前缀：``activity:rank:diwali_india_2026:``

结构（实测）：
    points_rank                      zset  uid → 累计积分（排行榜数据源）
    sign_count                       zset  uid → 累计签到天数
    sign:<yyyy-mm-dd>                hash  uid → 祝福类型(1/2/3)，当天签到记录
    first_enter                      hash  uid → 首次进入时间戳
    receive:DrawCountReward:<uid>    hash  target → 领取时间戳
    receive:DrawExtraReward:<uid>    hash  target → 领取时间戳
    receive:receive:<uid>            hash  target → 领取时间戳（签到奖励）
    sign_marquee                     list  签到走马灯
    rank_reward_test_lock            string 榜单结算测试锁
"""

from __future__ import annotations

import os

import redis

PREFIX = "activity:rank:diwali_india_2026:"


def _conn() -> redis.Redis:
    return redis.Redis(
        host=os.environ.get("DANA_REDIS_HOST", "192.168.0.233"),
        port=int(os.environ.get("DANA_REDIS_PORT", "6379")),
        db=int(os.environ.get("DANA_REDIS_DB", "0")),
        decode_responses=True,
        socket_connect_timeout=5,
    )


class DiwaliRedis:
    def __init__(self, prefix: str = PREFIX):
        self.r = _conn()
        self.prefix = prefix

    def key(self, name: str) -> str:
        return f"{self.prefix}{name}"

    # ── 榜单 / 签到 ─────────────────────────────────────
    def points_rank(self, top: int = 30) -> list[tuple[str, float]]:
        return self.r.zrevrange(self.key("points_rank"), 0, top - 1, withscores=True)

    def points_of(self, uid: str) -> float:
        return float(self.r.zscore(self.key("points_rank"), str(uid)) or 0)

    def sign_count(self, uid: str) -> int:
        return int(self.r.zscore(self.key("sign_count"), str(uid)) or 0)

    def signed_on(self, uid: str, date: str) -> int | None:
        """某天是否签到，返回祝福类型；未签到返回 None。"""
        v = self.r.hget(self.key(f"sign:{date}"), str(uid))
        return int(v) if v is not None else None

    def first_enter_at(self, uid: str) -> int | None:
        v = self.r.hget(self.key("first_enter"), str(uid))
        return int(v) if v else None

    # ── 领奖记录 ────────────────────────────────────────
    def received(self, uid: str, kind: str) -> dict[str, str]:
        """kind: DrawCountReward / DrawExtraReward / receive"""
        return self.r.hgetall(self.key(f"receive:{kind}:{uid}"))

    def has_received(self, uid: str, kind: str, target) -> bool:
        return str(target) in self.received(uid, kind)

    # ── 走马灯 ──────────────────────────────────────────
    def sign_marquee(self, limit: int = 50) -> list[str]:
        return self.r.lrange(self.key("sign_marquee"), 0, limit - 1)

    # ── 测试锁 ──────────────────────────────────────────
    def rank_reward_lock(self) -> str | None:
        return self.r.get(self.key("rank_reward_test_lock"))
