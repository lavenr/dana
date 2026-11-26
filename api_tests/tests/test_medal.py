"""test_medal.py — 勋章域用例（PR-05 ~ PR-09）。

只读默认跑；佩戴需 DANA_PROFILE_WRITE=1。
"""

from __future__ import annotations

import os

import pytest

from domains import MedalDomain

WRITE = os.environ.get("DANA_PROFILE_WRITE", "0") == "1"
need_write = pytest.mark.skipif(not WRITE, reason="写操作用例，需 DANA_PROFILE_WRITE=1")


@pytest.fixture(scope="module")
def medal(owner) -> MedalDomain:
    return MedalDomain(owner)


@pytest.mark.profile
def test_tabs(medal):
    """PR-07：勋章分类为 Honor / Activity。"""
    tabs = medal.tabs()
    assert tabs, "分类为空"
    names = {t.get("name") for t in tabs}
    assert "Honor" in names


@pytest.mark.profile
def test_catalog(medal):
    """PR-06：图鉴返回 tabList / configList / obtainNum。"""
    data = medal.catalog(page=1, page_size=10)
    for key in ("tabList", "configList", "obtainNum"):
        assert key in data, f"缺少字段 {key}"
    assert isinstance(data["configList"], list)


@pytest.mark.profile
def test_owned_and_worn(medal, owner):
    """PR-05/08：某人的勋章与佩戴列表。"""
    owned = medal.owned(owner.uid)
    assert isinstance(owned, list)
    for item in owned:
        assert item.get("id") is not None
        assert item.get("pic")

    worn = medal.worn(owner.uid)
    assert isinstance(worn, list)


@need_write
@pytest.mark.profile
def test_wear_medals(medal, owner):
    """PR-09：佩戴勋章，顺序即展示顺序。"""
    ids = medal.wearable_ids(owner.uid)[:3]
    if not ids:
        pytest.skip("该账号没有可佩戴的勋章")

    medal.wear(ids)

    # worn 返回的是勋章记录 id，需要借 owned 映射回 groupId 再比顺序
    id_to_group = {int(m["id"]): int(m["groupId"]) for m in medal.owned(owner.uid) if m.get("groupId")}
    worn = medal.worn(owner.uid)
    worn_groups = [id_to_group.get(int(x["id"])) for x in worn]
    assert worn_groups[: len(ids)] == ids, f"佩戴顺序不符: {worn_groups} vs {ids}"
