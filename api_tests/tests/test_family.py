"""test_family.py — 家族域用例（FM-01 ~ FM-16）。

只读用例随时可跑；创建家族会进入审批流程并污染环境，默认跳过（需 DANA_FAMILY_WRITE=1）。
"""

from __future__ import annotations

import os

import pytest

from domains import FamilyDomain

WRITE = os.environ.get("DANA_FAMILY_WRITE", "0") == "1"
need_write = pytest.mark.skipif(not WRITE, reason="写操作用例，需 DANA_FAMILY_WRITE=1")


@pytest.fixture(scope="module")
def family(owner) -> FamilyDomain:
    return FamilyDomain(owner)


@pytest.fixture(scope="module")
def my_family(family, owner):
    """当前账号所在家族，没有就跳过依赖它的用例。"""
    info = family.my_info(owner.uid)
    if not info or not info.get("familyId"):
        pytest.skip("当前账号不在任何家族，跳过家族内用例")
    return info


# ── 只读 ────────────────────────────────────────────────
@pytest.mark.family
def test_info_structure(family):
    """FM-02：家族信息结构完整（未加入时 family 为 null）。"""
    data = family.info()
    for key in ("createFamilyCoins", "pendingApplication", "family",
                "role", "memberCount", "memberLimit"):
        assert key in data, f"缺少字段 {key}"
    assert int(data["memberLimit"]) > 0


@pytest.mark.family
def test_create_fee_positive(family):
    """FM-02：创建门槛为正数。"""
    assert int(family.info()["createFamilyCoins"]) > 0


@pytest.mark.family
def test_my_info(family, my_family, owner):
    """FM-03：我的家族信息，role 在 1~3 之间。"""
    assert int(my_family["familyId"]) > 0
    assert int(my_family["role"]) in (1, 2, 3)
    assert int(my_family["memberCount"]) >= 1


@pytest.mark.family
def test_member_list(family, my_family):
    """FM-07：成员列表与统计一致。"""
    data = family.member_list(my_family["familyId"], page=1, page_size=50)
    assert "total" in data and isinstance(data["list"], list)
    assert int(data["total"]) == int(my_family["memberCount"])
    roles = {int(m["role"]) for m in data["list"]}
    assert roles <= {1, 2, 3}, roles


@pytest.mark.family
def test_room_list(family):
    """FM-04：家族房列表结构。"""
    data = family.room_list(page=1, page_size=10)
    assert "total" in data
    assert isinstance(data.get("list"), list)


@pytest.mark.family
@pytest.mark.parametrize("rank_type", ["send", "recv", "room"])
def test_star_rank_types(family, rank_type):
    """FM-05：三种星光榜都能返回。"""
    rows = family.star_rank(rank_type, "day")
    assert isinstance(rows, list)


@pytest.mark.family
def test_star_day_top(family):
    """FM-06：日榜前三字段齐全（无数据时均为 null）。"""
    data = family.star_day_top()
    for key in ("send", "recv", "room"):
        assert key in data


@pytest.mark.family
def test_month_rank(family):
    """FM-15：月榜按积分降序。"""
    rows = family.month_rank()
    assert isinstance(rows, list)
    scores = [int(r.get("score") or 0) for r in rows]
    assert scores == sorted(scores, reverse=True), scores


@pytest.mark.family
def test_top_reward(family):
    """FM-16：榜单奖励配置非空。"""
    rows = family.top_reward()
    assert rows, "奖励配置为空"
    assert int(rows[0]["family_rank"]) >= 1


@pytest.mark.family
def test_available_fans(family):
    """FM-11：可邀请粉丝列表（可能为空）。"""
    data = family.available_fans(page=1, page_size=20)
    assert "total" in data
    assert isinstance(data.get("list"), list)


# ── 写操作 ──────────────────────────────────────────────
@need_write
@pytest.mark.family
def test_create_family_enters_review(family):
    """FM-01：创建家族后进入审批（pendingApplication=true）。

    ⚠️ 会在环境里产生一条待审批申请，仅在明确开启写操作时执行。
    """
    before = family.info()
    if before.get("family"):
        pytest.skip("当前账号已在家族中，跳过创建")

    new_id = family.create("auto_test_family", "auto", "")
    assert new_id > 0

    after = family.info()
    assert after.get("pendingApplication") is True
    assert int(after.get("applicationId")) == new_id
