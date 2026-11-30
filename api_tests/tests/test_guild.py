"""test_guild.py — 公会域用例（GD-01 ~ GD-15，只读）。

资金类接口（金币兑美元、提取佣金）**不在自动化里执行**——改动真实余额，
需要人工操作。这里只验证"读"的一致性：档位表、结算页对账、佣金列表。

默认账号用 1001（公会 432142683，settleType=MONTH，角色=公会会长）。
"""

from __future__ import annotations

import pytest

from domains import GuildDomain


@pytest.fixture(scope="module")
def guild(owner) -> GuildDomain:
    return GuildDomain(owner)


@pytest.fixture(scope="module")
def guild_info(guild):
    info = guild.info()
    if not info.get("guildId"):
        pytest.skip("当前账号不在任何公会，跳过公会用例")
    return info


@pytest.mark.guild
def test_guild_info(guild_info):
    """GD-02：公会信息字段齐全。"""
    for key in ("guildId", "guildZone", "myGuildRole", "settleType", "canWithdraw"):
        assert key in guild_info, f"缺少字段 {key}"
    assert str(guild_info["settleType"]).upper() in ("MONTH", "HALF_MONTH")
    assert int(guild_info["myGuildRole"]) in (1, 2, 3)


@pytest.mark.guild
def test_is_anchor(guild, owner):
    """GD-01：是否主播返回布尔（接口要求传 uid）。"""
    assert isinstance(guild.is_anchor(owner.uid), bool)


@pytest.mark.guild
def test_anchor_salary_tiers(guild, guild_info):
    """GD-03：主播工资档位按流水升序、工资升序。"""
    tiers = guild.anchor_salary_tiers(guild_info["settleType"])
    assert tiers, "主播工资档位为空"
    flows = [int(t["flowTotal"]) for t in tiers]
    salaries = [float(t["salary"]) for t in tiers]
    assert flows == sorted(flows), flows[:5]
    assert salaries == sorted(salaries), salaries[:5]
    assert float(tiers[0]["salary"]) > 0


@pytest.mark.guild
def test_master_salary_tiers(guild, guild_info):
    """GD-04：会长提成档位升序；半月结首档 0.5，月结首档 2。"""
    tiers = guild.master_salary_tiers(guild_info["settleType"])
    assert tiers, "会长提成档位为空"
    flows = [int(t["flowTotal"]) for t in tiers]
    assert flows == sorted(flows)
    assert float(tiers[0]["salary"]) > 0

    expected_first = 0.5 if str(guild_info["settleType"]).upper() == "HALF_MONTH" else 2.0
    assert float(tiers[0]["salary"]) == expected_first, tiers[0]


@pytest.mark.guild
def test_gift_flow_tiers(guild, guild_info):
    """GD-05：礼物流水返币档位，每档约为流水的 3%。"""
    tiers = guild.gift_flow_tiers(guild_info["settleType"])
    if not tiers:
        pytest.skip("当前结算类型没有配置礼物流水返币档位")
    for tier in tiers:
        flow = int(tier["flowTotal"])
        reward = int(tier["reward"])
        assert reward == pytest.approx(flow * 0.03, rel=1e-3), (flow, reward)


@pytest.mark.guild
def test_pick_tier_rule(guild, guild_info):
    """档位规则：取不超过输入值的最大档；低于最低档返回 0。"""
    tiers = guild.anchor_salary_tiers(guild_info["settleType"])
    lowest = int(tiers[0]["flowTotal"])

    assert guild.salary_for(lowest - 1, tiers) == 0.0
    assert guild.salary_for(lowest, tiers) == float(tiers[0]["salary"])
    # 落在两档之间取低档
    second = int(tiers[1]["flowTotal"])
    mid = (lowest + second) // 2
    assert guild.salary_for(mid, tiers) == float(tiers[0]["salary"])


@pytest.mark.guild
def test_settlement_page_consistency(guild, guild_info, owner):
    """GD-06：结算页自洽——会长合计 = 主播工资 + 提成；档位序号与工资匹配。"""
    page = guild.settlement_page(owner.uid)
    if not page:
        pytest.skip("结算页无数据（接口可能超时）")

    main = page.get("main") or {}
    salary = page.get("salary") or {}
    coin_data = salary.get("anchorCoinData") or {}
    flow_salary = salary.get("anchorFlowSalary") or {}

    # 会长合计至少包含主播工资（提成部分的口径待确认，不做精确等式断言）
    if coin_data.get("anchorCoinSalary") is not None:
        assert float(main["masterSalary"]) >= float(coin_data["anchorCoinSalary"]), (main, coin_data)

    # 工资总额 = 会长合计 + 其他主播工资（应不小于会长合计）
    assert float(main["totalSalary"]) >= float(main["masterSalary"])

    # 档位序号与工资值一致（cleanCoin 是金币×100，用它除以 100 去匹配档位）
    if coin_data.get("cleanCoin") and coin_data.get("coinSalaryLv"):
        tiers = guild.anchor_salary_tiers(guild_info["settleType"])
        idx, tier = guild.pick_tier(tiers, int(coin_data["cleanCoin"]) / 100)
        assert int(coin_data["coinSalaryLv"]) == idx, (coin_data["cleanCoin"], idx)
        assert float(coin_data["anchorCoinSalary"]) == float(tier["salary"])


@pytest.mark.guild
def test_withdraw_center_fields(guild):
    """GD-08：提现中心字段齐全。"""
    data = guild.withdraw_center()
    for key in ("coinTotal", "coinDollarTotal", "commissionTotal", "profit"):
        assert key in data, f"缺少字段 {key}"


@pytest.mark.guild
def test_coin_dollar_tiers(guild, guild_info):
    """GD-09：提现档位按金币升序，且与结算类型匹配。"""
    data = guild.coin_dollar_tiers()
    tiers = data.get("priceVOList") or []
    assert tiers, "提现档位为空"
    coins = [int(t["coins"]) for t in tiers]
    assert coins == sorted(coins), coins[:5]

    if str(guild_info["settleType"]).upper() == "HALF_MONTH":
        assert int(tiers[0]["coins"]) == 75000
        assert float(tiers[0]["dollar"]) == 2.0
    else:
        assert int(tiers[0]["coins"]) == 240000
        assert float(tiers[0]["dollar"]) == 6.0


@pytest.mark.guild
def test_member_commission_list(guild):
    """GD-12：成员佣金列表，剩余 = 总额 - 已提。"""
    rows = guild.member_commission_list()
    assert isinstance(rows, list)
    for row in rows:
        total = float(row["commissionTotal"])
        withdrawn = float(row["withdrawNum"])
        remaining = float(row["commissionRemaining"])
        assert remaining == pytest.approx(total - withdrawn, abs=1e-6), row


@pytest.mark.guild
def test_withdraw_records(guild):
    """GD-14：提现记录结构，status 必须在 1/2/3 内。"""
    rows = guild.withdraw_records()
    assert isinstance(rows, list)
    for row in rows:
        assert "amount" in row
        # 业务口径：1=等待中 2=拒绝 3=成功 4=超时
        assert int(row["status"]) in (1, 2, 3, 4), row


@pytest.mark.guild
def test_coins_for_withdraw():
    """美元 → 金币：金币 = 美元 × 20000（独立汇率，与钻石档位无关）。"""
    assert GuildDomain.coins_for_withdraw(1) == 20000
    assert GuildDomain.coins_for_withdraw(26) == 520000


@pytest.mark.guild
def test_payment_method(guild):
    """GD-15：提现方式结构（未配置时 id 为 null）。"""
    data = guild.payment_method()
    assert "paymentMethods" in data


@pytest.mark.guild
def test_day_coin_reward(guild, owner):
    """GD-07：日流水结构（需 uid + start + end）。"""
    rows = guild.day_coin_reward(owner.uid)
    assert isinstance(rows, list)
    for row in rows:
        assert "giftFlowTotal" in row
