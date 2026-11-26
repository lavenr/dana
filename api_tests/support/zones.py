"""zones.py — 国家/地区分组（数据源：``partynow.zone_config.group_name``）。

分组取值：``en``（英语区）/ ``ar``（阿语区）/ ``tr``（土耳其区），个别国家为空串。

**关键点**：代理转账时的分组判断，比的是
    ``user_coin_merchant.country``（代理注册国家）所在的组
  与
    收方 ``user_info.country``（用户国家）所在的组
两者是否一致，而不是代理用户本人的国家。

实测佐证：代理 1007（用户国家 TR，但 merchant.country=AG→en）可以转给 PK、IN（en），
不能转给 SA（ar）。
"""

from __future__ import annotations

from functools import lru_cache

from . import db


class ZoneDirectory:
    """国家 → 分组 的只读目录，进程内缓存。"""

    def __init__(self) -> None:
        self._groups: dict[str, str] | None = None

    # ── 基础映射 ────────────────────────────────────────
    @property
    def groups(self) -> dict[str, str]:
        if self._groups is None:
            rows = db.query("select code, group_name from zone_config")
            self._groups = {str(code): (gname or "") for code, gname in rows}
        return self._groups

    def group_of(self, country_code: str | None) -> str:
        """国家码 → 分组；未知国家返回空串。"""
        if not country_code:
            return ""
        return self.groups.get(str(country_code).upper(), "")

    def same_group(self, country_a: str | None, country_b: str | None) -> bool:
        a, b = self.group_of(country_a), self.group_of(country_b)
        return bool(a) and a == b

    def countries_in(self, group: str) -> list[str]:
        return sorted(c for c, g in self.groups.items() if g == group)

    def summary(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for g in self.groups.values():
            counts[g] = counts.get(g, 0) + 1
        return counts

    # ── 用户 / 代理 视角 ────────────────────────────────
    @staticmethod
    def user_country(uid: str) -> str | None:
        """从 user_info.country 里提取国家码（该字段存的是图片 URL）。"""
        row = db.query("select country from user_info where user_id=%s", (str(uid),))
        if not row or not row[0][0]:
            return None
        return _code_from_country_field(row[0][0])

    @staticmethod
    def merchant_country(uid: str) -> str | None:
        row = db.query("select country from user_coin_merchant where uid=%s", (str(uid),))
        return row[0][0] if row and row[0][0] else None

    def merchant_group(self, uid: str) -> str:
        return self.group_of(self.merchant_country(uid))

    def can_transfer(self, agent_uid: str, target_uid: str) -> bool:
        """按分组规则预判代理能否转账（不含"目标是代理/自己"这类规则）。"""
        return self.same_group(self.merchant_country(agent_uid), self.user_country(target_uid))


def _code_from_country_field(value: str) -> str | None:
    """``https://img.../zone/zone_SA.png`` → ``SA``。"""
    if not value:
        return None
    if "zone_" in value:
        part = value.rsplit("zone_", 1)[-1]
        return part.split(".")[0].upper() or None
    return value.strip().upper() or None


@lru_cache(maxsize=1)
def zones() -> ZoneDirectory:
    """全局单例。"""
    return ZoneDirectory()
