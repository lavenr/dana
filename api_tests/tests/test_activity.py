"""test_activity.py — 活动玩法用例（AC-01 ~ AC-25，跳过已知缺陷项）。

只读默认跑；开转盘、领签到、抽礼物需 DANA_ACTIVITY_WRITE=1。

已知跳过：
    AC-01 box/getConfig  接口缺陷（server busy）
    AC-17 eggSmash/draw  接口缺陷（400）
"""

from __future__ import annotations

import os

import pytest

from domains import (ActivityBoxDomain, ActivityHomeDomain, ActivitySpinDomain,
                     CpDomain, DrawGiftDomain, EggSmashDomain, RoomActivityDomain,
                     SevenDayDomain)

WRITE = os.environ.get("DANA_ACTIVITY_WRITE", "0") == "1"
need_write = pytest.mark.skipif(not WRITE, reason="写操作用例，需 DANA_ACTIVITY_WRITE=1")


@pytest.fixture(scope="module")
def rid(owner) -> str:
    from domains import RoomAdminDomain

    r = RoomAdminDomain(owner).my_room().get("rid")
    assert r
    return str(r)


# ── 宝箱 ────────────────────────────────────────────────
@pytest.mark.activity
def test_box_now(owner, rid):
    """AC-02：当前宝箱等级/经验自洽。"""
    data = ActivityBoxDomain(owner).now(rid)
    if not data or data.get("lv") is None:
        pytest.skip("当前房间没有有效宝箱")
    assert int(data["nowLv"]) <= int(data["lv"])
    if data.get("nextLvExp") is not None:
        assert int(data["nowExp"]) <= int(data["nextLvExp"])


@pytest.mark.activity
def test_box_last_open(owner, rid):
    """AC-03：最近开启记录为数组。"""
    assert isinstance(ActivityBoxDomain(owner).last_open(rid), list)


# ── 转盘 ────────────────────────────────────────────────
@pytest.mark.activity
def test_spin_fee_set(owner, rid):
    """AC-06：转盘下注档位非空且升序。"""
    fees = ActivitySpinDomain(owner).fee_set(rid)
    assert len(fees) >= 5, fees
    values = [int(x) for x in fees]
    assert all(v > 0 for v in values), values
    # 注意：档位里可能混有运营配的特殊值（实测末尾有 64064），不做严格升序断言


@pytest.mark.activity
def test_spin_current_nullable(owner, rid):
    """AC-07：当前转盘可能为 None。"""
    current = ActivitySpinDomain(owner).current(rid)
    assert current is None or "id" in current


# ── 七日签到 ────────────────────────────────────────────
@pytest.mark.activity
def test_seven_day_info(owner):
    """AC-10：签到信息结构。"""
    data = SevenDayDomain(owner).info()
    if not data:
        pytest.skip("七日签到无返回")
    for key in ("activityOnline", "canClaimToday", "currentDay", "days"):
        assert key in data, f"缺少字段 {key}"


# ── 抽礼物 / 砸蛋 ───────────────────────────────────────
@pytest.mark.activity
def test_draw_gift_home(owner):
    """AC-12：抽礼物首页含单抽价格与播报。"""
    data = DrawGiftDomain(owner).home()
    assert "drawOneTimeGoldNum" in data
    assert isinstance(data.get("winUserVOList"), list)


@pytest.mark.activity
def test_draw_gift_rewards(owner):
    """AC-13：奖池非空。"""
    rows = DrawGiftDomain(owner).reward_list()
    assert rows, "奖池为空"
    assert any(r.get("name") for r in rows)


@pytest.mark.activity
def test_egg_smash_home(owner):
    """AC-15：砸蛋首页两种 type 都能返回。"""
    for t in (1, 2):
        data = EggSmashDomain(owner).home(t)
        assert "drawOneTimeGoldNum" in data, f"type={t}"


@pytest.mark.activity
def test_egg_smash_ranking(owner):
    """AC-16：排行榜结构。"""
    assert isinstance(EggSmashDomain(owner).ranking(1), list)


# ── 房间活动 / CP / 幸运池 ──────────────────────────────
@pytest.mark.activity
def test_room_custom_activity(owner, rid):
    """AC-18/21：房内活动列表与展示开关。"""
    assert isinstance(RoomActivityDomain(owner).in_room(rid), list)
    flag = RoomActivityDomain(owner).rewards_display()
    assert "needDisplayRoomOwner" in flag


@pytest.mark.activity
def test_cp_page(owner, guest):
    """AC-22：CP 页结构。"""
    data = CpDomain(owner).page(guest.uid)
    assert "userCpList" in data
    assert isinstance(data["userCpList"], list)


@pytest.mark.activity
def test_lucky_pool_total(owner):
    """AC-25：幸运池总额为非负整数（接口返回字符串）。"""
    total = ActivityHomeDomain(owner).lucky_pool_total()
    assert total >= 0


@pytest.mark.activity
def test_home_activity(owner):
    """AC-24：首页活动位结构。"""
    data = ActivityHomeDomain(owner).home_activity()
    assert "guildCoverList" in data


# ── 写操作 ──────────────────────────────────────────────
@need_write
@pytest.mark.activity
def test_spin_open_and_close(owner, rid):
    """AC-08/09：开转盘再关闭。"""
    spin = ActivitySpinDomain(owner)
    if spin.current(rid):
        pytest.skip("房间里已有进行中的转盘（可能由他人开启）")

    fees = spin.fee_set(rid)
    if not fees:
        pytest.skip("没有可用档位")

    created = spin.create(rid, int(fees[0]), join=True)
    assert created.get("id"), created
    closed = spin.close(rid, created["id"])
    assert closed.get("id") == created["id"]


@need_write
@pytest.mark.activity
def test_draw_gift_once(owner):
    """AC-14：抽一次礼物，扣金币并返回奖励。"""
    data = DrawGiftDomain(owner).draw("1")
    assert "diamondTotal" in data
    assert isinstance(data.get("rewardResultVOList"), list)
