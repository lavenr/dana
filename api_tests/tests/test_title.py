"""test_title.py — 头衔域用例（PR-10 ~ PR-12）。

只读默认跑；佩戴需 DANA_PROFILE_WRITE=1。
"""

from __future__ import annotations

import os

import pytest

from domains import TitleDomain

WRITE = os.environ.get("DANA_PROFILE_WRITE", "0") == "1"
need_write = pytest.mark.skipif(not WRITE, reason="写操作用例，需 DANA_PROFILE_WRITE=1")


@pytest.fixture(scope="module")
def title(owner) -> TitleDomain:
    return TitleDomain(owner)


@pytest.mark.profile
def test_catalog(owner):
    """PR-10：头衔图鉴结构完整。"""
    data = TitleDomain(owner).catalog(page=1, page_size=10)
    for key in ("tabList", "configList", "obtainNum"):
        assert key in data, f"缺少字段 {key}"
    assert isinstance(data["configList"], list)


@pytest.mark.profile
def test_worn(title, owner):
    """PR-11：佩戴中的头衔（可能为空）。"""
    rows = title.worn(owner.uid)
    assert isinstance(rows, list)


@need_write
@pytest.mark.profile
def test_wear_titles(title, owner):
    """PR-12：佩戴头衔，顺序即展示顺序。"""
    ids = title.wearable_ids()[:2]
    if not ids:
        pytest.skip("没有可佩戴的头衔")

    title.wear(ids)
    worn = title.worn(owner.uid)
    worn_ids = [int(x["groupId"]) for x in worn if x.get("groupId")]
    assert worn_ids[: len(ids)] == ids, f"佩戴顺序不符: {worn_ids} vs {ids}"
