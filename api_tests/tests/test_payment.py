"""test_payment.py — 充值档位域用例（AS-09 ~ AS-11）。

只读；下单走渠道支付，不在接口自动化范围。
"""

from __future__ import annotations

import pytest

from domains import PaymentDomain


@pytest.fixture(scope="module")
def pay(owner) -> PaymentDomain:
    return PaymentDomain(owner)


@pytest.mark.asset
@pytest.mark.parametrize("channel", ["apple", "google"])
def test_product_tiers(pay, channel):
    """AS-09/10：两个渠道的档位都能返回，价格与钻石数为正。"""
    rows = pay.apple_products() if channel == "apple" else pay.google_products()
    assert rows, f"{channel} 档位为空"

    prices = [pay.price_of(x) for x in rows]
    assert all(p > 0 for p in prices), prices[:5]
    assert all(pay.diamond_of(x) > 0 for x in rows)

    # 档位按价格升序（渠道返回一般是升序，若不稳定可放宽）
    assert prices == sorted(prices), f"{channel} 档位未按价格升序"


@pytest.mark.asset
def test_first_recharge_rewards(pay):
    """AS-11：首充奖励列表结构（可能为空）。"""
    rows = pay.first_recharge_rewards()
    assert isinstance(rows, list)
    for item in rows:
        assert "paymentProduct" in item
        assert "rewards" in item
