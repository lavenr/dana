"""test_guild_reconcile.py — 公会结算对账用例（只读）。

口径（2026-11-30 用户确认）：
  - cleanCoin      = 本周期钻石余额 ×100
  - giftFlowTotal  = 本周期累计收礼流水 ×100（只增不减）
  - 会长提成查档基数 = giftFlowTotal
  - 提成三数：total = withdrawn + remaining（库内 ×100）

只读，不触发任何资金操作。
"""

from __future__ import annotations

import pytest

from domains import GuildDomain
from support.guild_reconcile import GuildReconcile


@pytest.fixture(scope="module")
def guild(owner) -> GuildDomain:
    return GuildDomain(owner)


@pytest.fixture(scope="module")
def reconcile(guild):
    info = guild.info() or {}
    if not info.get("guildId"):
        pytest.skip("当前账号不在任何公会，跳过对账")
    rec = GuildReconcile(guild)
    rec.info = info
    return rec


@pytest.fixture(scope="module")
def result(reconcile):
    try:
        return reconcile.run()
    except Exception as exc:  # noqa: BLE001 - 库不可达时跳过而不是失败
        pytest.skip(f"对账取数失败（库表不可达？）：{exc}")


@pytest.mark.guild
def test_report_has_checks(result):
    """对账至少产出核心检查项。"""
    assert len(result.checks) >= 4, result.report()


@pytest.mark.guild
def test_commission_invariant(result):
    """提成三数自洽：total == withdrawn + remaining。"""
    checks = [c for c in result.checks if c.name.startswith("提成三数自洽")]
    if not checks:
        pytest.skip("该周期没有佣金台账行")
    assert checks[0].ok, checks[0]


@pytest.mark.guild
def test_anchor_salary_matches_clean_coin(result):
    """主播工资 = 档位(cleanCoin/100)。"""
    check = next(c for c in result.checks if c.name.startswith("主播工资"))
    assert check.ok, check


@pytest.mark.guild
def test_master_commission_matches_gift_flow(result):
    """会长提成 = 档位(giftFlowTotal/100)（用户确认口径）。"""
    check = next(c for c in result.checks if c.name.startswith("会长提成"))
    assert check.ok, check


@pytest.mark.guild
def test_total_salary_sum(result):
    """页面合计 = 主播工资 + 会长提成。"""
    check = next(c for c in result.checks if c.name.startswith("页面合计"))
    assert check.ok, check


@pytest.mark.guild
def test_page_master_matches_ledger(result):
    """页面 masterDeduct 应与台账总提成一致。

    历史观测：月结公会 432142696 页面给 63（按 cleanCoin 查档），
    台账却是 110（按 giftFlowTotal 查档）。若复现则说明页面口径回退。
    """
    check = next((c for c in result.checks if c.name.startswith("页面masterDeduct")), None)
    if check is None:
        pytest.skip("该周期没有佣金台账行")
    assert check.ok, f"{check} —— 页面口径可能又退回 cleanCoin"


@pytest.mark.guild
def test_print_report(result):
    """打印对账明细，便于人工核对。"""
    print("\n" + result.report())
    assert result.checks
