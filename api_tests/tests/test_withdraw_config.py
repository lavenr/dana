"""test_withdraw_config.py — 提现限制配置解析（只读，不涉及资金操作）。

数据源：`partynow.attr_config` 的 `group='withdraw'`，与后台 attr-config 同一份数据。

规则（业务确认）：
    - 上限 = 次数上限，金额无上限
    - Week 周期下 withdraw_date 的 1~7 = 周一到周日；Month 周期下 = 几号
    - 区域语言 en/ar/tr/xy = 英语区/阿语区/土耳其区/西语区
    - 国家单独配置优先于区域默认
"""

from __future__ import annotations

import pytest

from support import WithdrawConfig


@pytest.fixture(scope="module")
def cfg() -> WithdrawConfig:
    return WithdrawConfig()


@pytest.mark.guild
@pytest.mark.parametrize("country,language", [
    ("PK", "en"),
    ("IN", "en"),
    ("SA", "ar"),
    ("TR", "tr"),
    ("ES", "xy"),
])
def test_language_mapping(cfg, country, language):
    """区域语言由用户国家映射而来。"""
    assert cfg.language_of(country) == language


@pytest.mark.guild
@pytest.mark.parametrize("settle,country,expected", [
    ("HALF_MONTH", "PK", 1),     # en 默认 1
    ("HALF_MONTH", "BD", 310),   # en 下 BD 单独配置
    ("MONTH", "US", 100),        # en 默认 33，US 单独 100
    ("MONTH", "IN", 33),         # en 默认 33
    ("MONTH", "SA", 1),          # ar 默认 1
])
def test_min_withdraw(cfg, settle, country, expected):
    """最小提现额：国家单独配置覆盖区域默认。"""
    assert cfg.min_withdraw(settle, country) == expected


@pytest.mark.guild
@pytest.mark.parametrize("settle,country,expected", [
    ("MONTH", "IN", 33),
    ("MONTH", "SA", 1),          # ar 组总次数 1
    ("HALF_MONTH", "IN", 33),
])
def test_count_limit(cfg, settle, country, expected):
    """提现次数上限（金额本身无上限）。"""
    assert cfg.count_limit(settle, country) == expected


@pytest.mark.guild
def test_coins_per_dollar(cfg):
    """提现 1 美金 = 20000 金币（独立于钻石兑换档位）。"""
    assert cfg.coins_per_dollar("HALF_MONTH") == 20000


@pytest.mark.guild
def test_date_limit_structure(cfg):
    """日期限制配置结构完整。"""
    limit = cfg.date_limit("HALF_MONTH", "PK")
    for key in ("withdraw_cycle", "withdraw_date", "withdraw_limit_type", "withdraw_limit_time"):
        assert key in limit, limit
    assert str(limit["withdraw_cycle"]).lower() in ("week", "month")


@pytest.mark.guild
def test_allow_weekday(cfg):
    """Week 周期下按 1~7（周一~周日）判断是否允许提现。"""
    limit = cfg.date_limit("HALF_MONTH", "PK")
    if str(limit.get("withdraw_cycle", "")).lower() != "week":
        pytest.skip("当前配置不是周周期")

    allowed = {int(x) for x in str(limit["withdraw_date"]).split(",") if x.strip().isdigit()}
    for weekday in range(1, 8):
        assert cfg.allow_weekday("HALF_MONTH", "PK", weekday) == (weekday in allowed)
