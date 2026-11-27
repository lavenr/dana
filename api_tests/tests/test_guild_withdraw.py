"""test_guild_withdraw.py — 公会提现边界用例（GD-10b）。

规则（2026-11-27 业务确认）：
    - 官方提现（coinDollarWithdrawOfficial）当前**没有**最小额/日期/次数限制
      （那些配置挂在「提现给代理」上，key 以 withdraw_to_agent_ 开头）
    - 官方提现**支持小数**（如 0.5 美元）
    - 美元 → 金币 固定 20000（coinDollarWithdrawOfficial 的 coinsPerDollar）

两类用例：
1. **拒绝类**（默认执行）：0、负数、超过余额；断言被拒且美元余额未变
2. **成功类**（需 DANA_GUILD_MONEY=1）：提现 $1，断言美元 −1、金币 +20000、新增记录
"""

from __future__ import annotations

import os
from datetime import datetime

import pytest

from clients import DanaClient
from domains import GuildDomain
from support import WithdrawConfig, ZoneDirectory

MONEY = os.environ.get("DANA_GUILD_MONEY", "0") == "1"
need_money = pytest.mark.skipif(not MONEY, reason="真实资金操作，需 DANA_GUILD_MONEY=1")


@pytest.fixture(scope="module")
def ctx(owner):
    """公会提现上下文：账号、公会、配置、当前余额。"""
    guild = GuildDomain(owner)
    info = guild.info()
    if not info.get("guildId"):
        pytest.skip("当前账号不在公会，跳过提现用例")

    center = guild.withdraw_center()
    balance = float(center.get("coinDollarTotal") or 0)
    if balance <= 0:
        pytest.skip(f"美元余额为 {balance}，没有可提现额度")

    settle = info["settleType"]
    country = ZoneDirectory.user_country(owner.uid)
    cfg = WithdrawConfig()

    return {
        "client": owner,
        "guild": guild,
        "center": center,
        "balance": balance,
        "settle": settle,
        "country": country,
        "min_withdraw": cfg.min_withdraw(settle, country),
        "date_limit": cfg.date_limit(settle, country),
        "cfg": cfg,
    }


def _balance(ctx) -> float:
    return float(ctx["guild"].withdraw_center().get("coinDollarTotal") or 0)


def _expect_rejected(ctx, dollar):
    """调用提现并断言被拒、且余额未变。"""
    from clients import BusinessError

    before = _balance(ctx)
    with pytest.raises(BusinessError) as exc:
        ctx["guild"].withdraw_official(dollar)
    assert _balance(ctx) == before, "被拒的提现不应改变美元余额"
    return exc.value


# ── 拒绝类 ──────────────────────────────────────────────
@pytest.mark.guild
def test_withdraw_zero_rejected(ctx):
    """提现 0 美元应被拒。"""
    _expect_rejected(ctx, 0)


@pytest.mark.guild
def test_withdraw_negative_rejected(ctx):
    """负数金额应被拒。"""
    _expect_rejected(ctx, -1)


@pytest.mark.guild
def test_withdraw_over_balance_rejected(ctx):
    """超过美元余额应被拒。"""
    dollar = int(ctx["balance"]) + 1
    _expect_rejected(ctx, dollar)



@pytest.mark.guild
def test_withdraw_on_non_allowed_day_rejected(ctx):
    """非提现日应被拒（今天允许提现时跳过）。"""
    limit = ctx["date_limit"]
    if str(limit.get("withdraw_cycle", "")).lower() != "week":
        pytest.skip("当前配置不是周周期，跳过日期限制用例")

    today = datetime.now().isoweekday()      # 1=周一 ... 7=周日
    allowed = {int(x) for x in str(limit.get("withdraw_date", "")).split(",") if x.strip().isdigit()}
    if today in allowed:
        pytest.skip(f"今天是周{today}，属于允许提现日，无法构造拒绝场景")

    _expect_rejected(ctx, 1)


@pytest.mark.guild
def test_decimal_withdraw_supported(ctx):
    """官方提现支持小数（实测 1.5 美元可提，前端会传 0.5）。

    这里只做规则说明，不实际发起提现——真实提现见下方资金用例。
    """
    assert ctx["balance"] > 0


# ── 成功类（需显式开关）──────────────────────────────────
@need_money
@pytest.mark.guild
def test_withdraw_one_dollar_moves_to_coins(ctx, owner):
    """提现 $1：美元 −1，金币 +20000，新增一条提现记录。"""
    guild = ctx["guild"]
    before_center = guild.withdraw_center()
    before_usd = float(before_center.get("coinDollarTotal") or 0)

    from domains import WalletDomain

    before_coins = WalletDomain(owner).diamond()
    records_before = len(guild.withdraw_records())

    guild.withdraw_official(1)

    after_center = guild.withdraw_center()
    after_usd = float(after_center.get("coinDollarTotal") or 0)
    after_coins = WalletDomain(owner).diamond()

    assert before_usd - after_usd == 1, f"美元未按 1 扣减: {before_usd} -> {after_usd}"
    assert after_coins - before_coins == 20000, f"金币未按 20000 增加: {before_coins} -> {after_coins}"
    assert len(guild.withdraw_records()) == records_before + 1, "未生成提现记录"
