"""test_room_background.py — 房间背景域用例（RM-11 ~ RM-16）。

背景是付费能力（扣 coin），购买类用例需 DANA_ROOM_WRITE=1。
"""

from __future__ import annotations

import os

import pytest

from clients import BusinessError
from domains import RoomBackgroundDomain

WRITE = os.environ.get("DANA_ROOM_WRITE", "0") == "1"
need_write = pytest.mark.skipif(not WRITE, reason="写操作用例，需 DANA_ROOM_WRITE=1")


@pytest.fixture(scope="module")
def bg(owner) -> RoomBackgroundDomain:
    return RoomBackgroundDomain(owner)


@pytest.fixture(scope="module")
def rid(owner) -> str:
    from domains import RoomAdminDomain

    r = RoomAdminDomain(owner).my_room().get("rid")
    assert r
    return str(r)


@pytest.mark.room
def test_price_list(bg, rid):
    """RM-11：三个价格档位（7/15/30 天）。"""
    tiers = bg.price_list(rid)
    assert tiers, "价格档位为空"
    days = sorted(int(t["day"]) for t in tiers)
    assert days == [7, 15, 30], days
    for t in tiers:
        assert int(t["coins"]) > 0


@pytest.mark.room
def test_official_background_list(bg, rid):
    """RM-12：官方背景库非空，字段完整。"""
    rows = bg.official_list(rid)
    assert rows, "官方背景库为空"
    sample = rows[0]
    for key in ("id", "name", "url"):
        assert key in sample, f"缺少字段 {key}"


@pytest.mark.room
def test_my_and_history_lists(bg, rid):
    """RM-13/14：我的背景与使用历史都是列表。"""
    assert isinstance(bg.my_list(rid), list)
    history = bg.history_list(rid)
    assert isinstance(history, list)
    for item in history:
        assert int(item["type"]) in (1, 2), item


@need_write
@pytest.mark.room
def test_set_official_background(bg, rid):
    """RM-15：设置为官方背景（type=1）。"""
    official = bg.official_list(rid)
    assert official, "没有可设置的官方背景"
    bg.set_background(rid, 1, official[0]["id"])


@need_write
@pytest.mark.room
def test_upload_background_insufficient(bg, owner, rid):
    """RM-16：余额不足时返回 500299，并给出所需数量。"""
    from domains import WalletDomain

    coins_needed = int(bg.price_list(rid)[0]["coins"])
    if WalletDomain(owner).diamond() >= coins_needed:
        pytest.skip(f"当前余额足够（{WalletDomain(owner).diamond()} > {coins_needed}），无法触发余额不足")

    with pytest.raises(BusinessError) as exc:
        bg.upload_background(rid, "auto-test", "https://example.com/x.jpg",
                             coins_needed, day=7)
    assert exc.value.code == 500299
    assert "needDiamondNum" in str(exc.value.raw.get("data"))
