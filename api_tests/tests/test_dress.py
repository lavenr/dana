"""test_dress.py — 装扮域用例（AS-06 ~ AS-08）。

只读；购买装扮接口本次未抓到，暂不做写操作。
"""

from __future__ import annotations

import pytest

from domains import DressDomain


@pytest.fixture(scope="module")
def dress(owner) -> DressDomain:
    return DressDomain(owner)


@pytest.mark.asset
@pytest.mark.parametrize("get_type", [1, 2, 3])
def test_shop_categories(dress, get_type):
    """AS-06：装扮商城各分类可返回，价格与天数为正。"""
    rows = dress.shop(get_type)
    assert rows, f"getType={get_type} 商城为空"
    sample = rows[0]
    assert dress.price_of(sample) > 0, sample
    assert dress.days_of(sample) > 0, sample


@pytest.mark.asset
def test_my_dress(dress):
    """AS-07：已购装扮列表（可能为空）。"""
    rows = dress.my_dress(1)
    assert isinstance(rows, list)
    for item in rows:
        assert "did" in item
        assert item.get("endTime") is not None


@pytest.mark.asset
def test_config_incremental(dress):
    """AS-08：首次拉取返回版本号；用同版本再拉应无变更（各分类为 null）。"""
    first = dress.config("")
    assert first.get("dressConfigVersion"), first
    assert dress.version

    second = dress.config(dress.version)
    assert second.get("dressConfigVersion") == dress.version
    assert all(second.get(k) is None for k in
               ("avatars", "cars", "chatBubbles", "effects", "waves", "labels", "titles")), \
        "同版本拉取不应返回变更数据"
