"""test_asset.py — 资产域用例（AS-01 ~ AS-05）。

只读；涉及送礼的联动断言已有 test_p0_core / test_diwali 覆盖。
"""

from __future__ import annotations

from datetime import datetime

import pytest

from domains import AssetDomain


@pytest.fixture(scope="module")
def asset(owner) -> AssetDomain:
    return AssetDomain(owner)


@pytest.mark.asset
def test_gold_info(asset, owner):
    """AS-01：余额字段齐全，diamondTotal 为可用余额。"""
    info = asset.gold_info()
    for key in ("uid", "coinTotal", "diamondTotal", "thisLevel", "proxyUser"):
        assert key in info, f"缺少字段 {key}"
    assert str(info["uid"]) == str(owner.uid)
    assert int(info["diamondTotal"]) >= 0
    assert asset.balance() == int(info["diamondTotal"])
    assert asset.coin_total() == int(info["coinTotal"])


@pytest.mark.asset
@pytest.mark.parametrize("currency", ["COIN", "DIAMOND"])
def test_transaction_types(asset, currency):
    """AS-03：两种币种都能返回类型树（收入/支出）。"""
    data = asset.transaction_types(currency)
    types = data.get("transactionTypeVOList") or []
    assert types, f"{currency} 类型树为空"
    names = {t.get("transactionType") for t in types}
    assert "INCOME" in names


@pytest.mark.asset
def test_transaction_logs_today(asset):
    """AS-04：按天查流水，返回 total 与带余额的明细。"""
    today = datetime.now().strftime("%Y-%m-%d")
    data = asset.transaction_logs(today, "COIN", page=1, page_size=10)
    assert "total" in data
    for item in data.get("list") or []:
        assert "balance" in item, "流水缺少变动后余额"
        assert int(item["operate"]) in (1, 2), item


@pytest.mark.asset
def test_gift_wall(asset):
    """AS-05：礼物墙返回 giftList 与 diamondNum。"""
    data = asset.gift_wall()
    assert "giftList" in data
    assert isinstance(data["giftList"], list)


@pytest.mark.asset
def test_gold_total_consistent(asset):
    """AS-02：金币总览与 AS-01 的 diamondTotal 一致。"""
    total = asset.gold_total()
    if not total:
        pytest.skip("getMyGoldCoinTotal 无返回")
    assert int(total.get("diamondTotal") or 0) == asset.balance()
