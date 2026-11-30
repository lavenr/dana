"""test_wallet_ledger.py — 提现 → 钱包账单 链路对账（口径见 support/wallet_ledger.py）。

默认只跑只读不变量校验；写操作需要显式开关::

    DANA_WITHDRAW_WRITE=1 pytest tests/test_wallet_ledger.py -k write

写用例会真实提现/兑换测试环境资金（每次 $1 或 240000 钻石），只允许在测试环境跑。
"""

from __future__ import annotations

import os
import time

import pytest

from clients import BusinessError
from domains import GuildDomain
from support.wallet_ledger import (
    OPERATE_EXPENSE,
    RECORD_FILTER_MASTER_COMMISSION,
    STATUS_SUCCESS,
    WalletLedger,
    day_of,
)

WRITE = os.getenv("DANA_WITHDRAW_WRITE") == "1"
write_only = pytest.mark.skipif(not WRITE, reason="写操作需 DANA_WITHDRAW_WRITE=1")

# 兑换一档：$6 = 240000 钻石
EXCHANGE_COINS = 240000
EXCHANGE_DOLLAR = 6
WITHDRAW_DOLLAR = 1


@pytest.fixture(scope="module")
def guild(owner) -> GuildDomain:
    return GuildDomain(owner)


@pytest.fixture(scope="module")
def ledger(owner, guild) -> WalletLedger:
    return WalletLedger(owner, guild)


def _newest_stamp(records) -> int:
    return max((r.created_at for r in records), default=0)


# ── 只读不变量 ──────────────────────────────────────
def test_diamond_balance_scale(ledger):
    """钻石余额在两个接口里差 100 倍（口径 1 / 3）。"""
    assert ledger.scale_errors() == []


def test_coin_bill_order_and_chain(ledger):
    """金币账单倒序，且余额链逐笔自洽。"""
    bills = ledger.coin_bill()
    if not bills:
        pytest.skip("当天金币账单为空（该账号今天没有金币收支）")
    assert ledger.order_errors(bills) == []
    assert ledger.chain_errors(bills) == []


def test_diamond_bill_order_and_chain(ledger):
    """钻石账单倒序，且余额链逐笔自洽（含兑换支出 operate=2）。"""
    bills = ledger.diamond_bill()
    if not bills:
        pytest.skip("当天钻石账单为空（该账号今天没有钻石收支）")
    assert ledger.order_errors(bills) == []
    assert ledger.chain_errors(bills) == []
    assert all(b.operate in (1, 2) for b in bills), "operate 只能是 1 收入 / 2 支出"
    assert all(b.amount > 0 for b in bills), "账单 amount 恒为正（口径 9）"


def test_official_records_match_coin_bills(ledger):
    """官方提现必须在金币账单里按 createdAt + amount×汇率 命中（口径 5 / 10）。"""
    bills = ledger.coin_bill()
    if not bills:
        pytest.skip("当天金币账单为空")
    official = [r for r in ledger.records(date=day_of(bills[0].created_at))
                if r.is_official]
    if not official:
        pytest.skip("当天没有官方提现记录")
    assert ledger.official_bill_errors(official, bills) == []


def test_agent_records_have_no_bill(ledger):
    """提代理不产生任何钱包账单（口径 6）。"""
    bills = ledger.coin_bill() + ledger.diamond_bill()
    if not bills:
        pytest.skip("当天没有账单，无法校验")
    date = day_of(bills[0].created_at)
    agent = [r for r in ledger.records(date=date) if not r.is_official]
    if not agent:
        pytest.skip("当天没有代理提现记录")
    assert ledger.agent_bill_errors(agent, bills) == []


def test_record_filter_semantics(ledger):
    """入参 sourceType：1 只回钻石美金（1/3），2 只回会长提成（2）。"""
    assert ledger.filter_errors() == []


# ── 写操作（需 DANA_WITHDRAW_WRITE=1）────────────────
@write_only
def test_write_official_withdraw_ledger(guild, ledger):
    """提官方 $1：美元 -1、金币 +20000、落成功记录 + 金币账单（账单有延迟）。"""
    rate = ledger.coins_per_dollar()
    before = ledger.snapshot()
    if before.usd < WITHDRAW_DOLLAR:
        pytest.skip(f"美元余额不足：{before.usd}")
    stamp = _newest_stamp(ledger.records())

    guild.withdraw_official(WITHDRAW_DOLLAR)
    after = ledger.snapshot()

    new_records = [r for r in ledger.records() if r.created_at > stamp]
    assert new_records, "提现后没有新增提现记录"
    assert any(r.status == STATUS_SUCCESS for r in new_records)

    # 口径 8：账单写入有延迟，最多等 15s
    stamps = {r.created_at for r in new_records if r.is_official}
    bills = ledger.wait(lambda: [b for b in ledger.coin_bill() if b.created_at in stamps])
    assert bills, f"15s 内未看到对应金币账单（记录时间戳 {stamps}）"

    errors = ledger.official_withdraw_errors(
        before, after, WITHDRAW_DOLLAR, rate, new_records, bills
    )
    assert errors == [], "；".join(errors)


@write_only
def test_write_exchange_ledger(guild, ledger):
    """兑换 240000 钻石 → $6：钻石 -240000、美元 +6、落 DIAMOND 支出账单。"""
    before = ledger.snapshot()
    if before.diamonds < EXCHANGE_COINS:
        pytest.skip(f"钻石余额不足：{before.diamonds}")
    stamp = _newest_stamp(ledger.diamond_bill())

    guild.exchange_coin_dollar(EXCHANGE_COINS, str(EXCHANGE_DOLLAR))
    after = ledger.snapshot()

    new_bills = ledger.wait(lambda: [
        b for b in ledger.diamond_bill()
        if b.created_at > stamp and b.operate == OPERATE_EXPENSE
        and int(b.amount) == EXCHANGE_COINS
    ])
    assert new_bills, "15s 内未看到兑换支出账单"
    errors = ledger.exchange_errors(before, after, EXCHANGE_COINS,
                                    EXCHANGE_DOLLAR, new_bills)
    assert errors == [], "；".join(errors)


@write_only
@pytest.mark.parametrize("kind,source_type", [
    ("commission", RECORD_FILTER_MASTER_COMMISSION),
    ("coin_dollar", 1),
])
def test_write_agent_withdraw_no_ledger(guild, ledger, kind, source_type):
    """提代理 $1：只扣对应余额、不产生任何钱包账单（可能被日期配置拦下）。"""
    agents = guild.agent_candidates()
    if not agents:
        pytest.skip("当前公会没有可选的代理")
    before = ledger.snapshot()
    if kind == "commission" and before.commission < 1:
        pytest.skip(f"会长提成余额不足：{before.commission}")
    if kind == "coin_dollar" and before.usd < 1:
        pytest.skip(f"美元余额不足：{before.usd}")

    stamp = _newest_stamp(ledger.records())
    coin_stamp = _newest_stamp(ledger.coin_bill())
    diamond_stamp = _newest_stamp(ledger.diamond_bill())

    try:
        if kind == "commission":
            guild.withdraw_to_agent_commission(1, agents[0]["userId"])
        else:
            guild.withdraw_to_agent_coin_dollar(1, agents[0]["userId"])
    except BusinessError as exc:
        # 口径 9：代理提现受配置控制
        #   500820 = 今天不在允许的星期几；600060 = 低于最小提现额（$33）
        if exc.code in (500820, 600060):
            after = ledger.snapshot()
            assert ledger.delta(before, after) == {
                "diamonds": 0, "coins": 0, "usd": 0, "commission": 0,
            }, "被拒的代理提现不应改变任何余额"
            pytest.skip(f"代理提现被配置拦下（{exc.code}）：{exc.msg}")
        raise

    after = ledger.snapshot()
    new_records = [r for r in ledger.records() if r.created_at > stamp]
    assert new_records, "代理提现后没有新增记录"

    # 代理提现不应产生账单；等 3s 给延迟写入留窗口再确认
    time.sleep(3)
    new_bills = ([b for b in ledger.coin_bill() if b.created_at > coin_stamp]
                 + [b for b in ledger.diamond_bill() if b.created_at > diamond_stamp])

    errors = ledger.agent_withdraw_errors(
        before, after, 1, source_type, new_records, new_bills
    )
    assert errors == [], "；".join(errors)
