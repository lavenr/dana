"""withdraw_config.py — 提现限制配置读取与解析。

数据源：``partynow.attr_config`` 里 ``group='withdraw'`` 的 17 条配置
（与后台 ``/api/admin/attr-config?group=withdraw`` 是同一份数据，读库即可，无需登录后台）。

配置结构（两种形态）：

1. 带国家覆盖（如最小提现额、日期限制）::

       {"MONTH": {"en": {"default": 33, "countries": {"US": 100}}}}

2. 扁平结构（如次数上限、汇率）::

       {"MONTH": {"en": 33}}

匹配顺序：``结算类型 → 区域语言 → 国家单独配置 → default``

区域语言（en/ar/tr/xy）由用户国家在 ``zone_config.group_name`` 里映射得到：
    en=英语区  ar=阿语区  tr=土耳其区  xy=西语区
"""

from __future__ import annotations

import json
from typing import Any

from . import db
from .zones import ZoneDirectory

GROUP = "withdraw"

SETTLE_ALIASES = {
    "HALF_MONTH": "HALF_MONTH", "HALFMONTH": "HALF_MONTH", "HALF-MONTH": "HALF_MONTH",
    "MONTH": "MONTH",
}

DEFAULT_LANGUAGE = "en"


class WithdrawConfig:
    """提现相关配置的只读视图。"""

    def __init__(self) -> None:
        self._raw: dict[str, Any] | None = None

    # ── 基础 ────────────────────────────────────────────
    @property
    def raw(self) -> dict[str, Any]:
        if self._raw is None:
            rows = db.query("select `key`, value from attr_config where `group`=%s", (GROUP,))
            parsed: dict[str, Any] = {}
            for key, value in rows:
                try:
                    parsed[key] = json.loads(value)
                except (TypeError, ValueError):
                    parsed[key] = value
            self._raw = parsed
        return self._raw

    def value(self, key: str) -> Any:
        return self.raw.get(key)

    # ── 解析 ────────────────────────────────────────────
    @staticmethod
    def settle(settle_type: str) -> str:
        normalized = SETTLE_ALIASES.get(str(settle_type).upper().replace(" ", "_"))
        if not normalized:
            raise ValueError(f"未知结算类型: {settle_type}")
        return normalized

    @staticmethod
    def language_of(country_code: str | None) -> str:
        """国家码 → 区域语言（en/ar/tr/xy），未知回落 en。"""
        group = ZoneDirectory().group_of(country_code)
        return group or DEFAULT_LANGUAGE

    def language_config(self, key: str, settle_type: str, language: str) -> Any:
        data = self.value(key) or {}
        settle = data.get(self.settle(settle_type)) or {}
        return settle.get(language)

    def resolve(self, key: str, settle_type: str, country_code: str | None) -> Any:
        """按「国家单独配置 > 区域默认」取值。"""
        language = self.language_of(country_code)
        section = self.language_config(key, settle_type, language)
        if section is None:
            return None
        if isinstance(section, dict) and "default" in section:
            countries = section.get("countries") or {}
            country = (country_code or "").upper()
            return countries.get(country, section["default"])
        return section

    # ── 业务方法 ────────────────────────────────────────
    def min_withdraw(self, settle_type: str, country_code: str | None) -> int:
        """钻石美金最小提现数量（美元）。"""
        value = self.resolve("withdraw_to_agent_diamond_dollar_min_v2", settle_type, country_code)
        return int(value or 0)

    def count_limit(self, settle_type: str, country_code: str | None = None) -> int:
        """提现总次数上限（金额无上限，只有次数限制）。"""
        language = self.language_of(country_code)
        value = self.language_config("withdraw_to_agent_count_limit", settle_type, language)
        return int(value or 0)

    def date_limit(self, settle_type: str, country_code: str | None) -> dict:
        """提现日期与次数限制。

        返回 ``{withdraw_cycle, withdraw_date, withdraw_limit_type, withdraw_limit_time}``。
        ``Week`` 时 ``withdraw_date`` 的 1~7 表示周一~周日；``Month`` 时表示几号。
        """
        value = self.resolve("withdraw_to_agent_date_limit_v2", settle_type, country_code)
        return value or {}

    def coins_per_dollar(self, settle_type: str, language: str = DEFAULT_LANGUAGE) -> int:
        """提现 1 美金对应的金币数（当前所有组合都是 20000）。"""
        value = self.value("withdraw_to_official_coins_ratio")
        if isinstance(value, (int, str)) and str(value).isdigit():
            return int(value)
        fallback = self.language_config("coin_dollar_withdraw_to_official_ratio",
                                        settle_type, language)
        return int(fallback or 0)

    def allow_weekday(self, settle_type: str, country_code: str | None, weekday: int) -> bool:
        """``weekday`` 用 1~7 表示周一~周日，判断当天是否允许提现。"""
        limit = self.date_limit(settle_type, country_code)
        if str(limit.get("withdraw_cycle", "")).lower() != "week":
            return True
        days = {int(x) for x in str(limit.get("withdraw_date", "")).split(",") if x.strip().isdigit()}
        return int(weekday) in days
