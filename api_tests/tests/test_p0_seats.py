"""test_p0_seats.py — P0 麦位边界场景：封麦 / 占位冲突 / 缩容踢人 / 踢人下麦 / 多人上麦 / 连击送礼。

每个用例都基于探针实测过的真实行为：
  - 封麦位上麦：接口返回 200，但**不会真的上麦**（状态断言才可靠）
  - 同一麦位第二人：抛业务异常，msg="There is already someone on this mic"
  - 30 麦切 20 麦：坐在 21-30 的人会被踢下麦
"""

from __future__ import annotations

import pytest

from clients import BusinessError
from domains import GiftDomain, MicDomain, RoomDomain, WalletDomain
from flows import RoomSession

COMBO_GIFT = "61145"   # combo=1，单价 200


@pytest.mark.mic
def test_blocked_seat_take_mic_has_no_effect(owner, guest):
    """封麦位上麦：接口 200 但状态不变。"""
    with RoomSession(owner) as s:
        s.join(guest)
        s.mic.block_seat(s.rid, 5, 1)
        try:
            MicDomain(guest).voice_up(s.rid, 5)   # 不抛异常
            assert s.seat_of(guest) is None, "封麦位竟然能上麦"
        finally:
            s.mic.block_seat(s.rid, 5, 0)


@pytest.mark.mic
def test_same_seat_conflict(owner, guest, third):
    """同一麦位第二人上麦被拒，先上的人不受影响。"""
    with RoomSession(owner) as s:
        s.join(guest)
        s.join(third)
        assert s.sit(guest, 6), "guest 未上 6 号麦"

        with pytest.raises(BusinessError) as exc:
            MicDomain(third).voice_up(s.rid, 6)
        assert "already someone" in str(exc.value.msg).lower()
        assert s.seat_of(guest) == "6", "冲突后 guest 的麦位被挤掉了"
        assert s.seat_of(third) is None


@pytest.mark.room
def test_switch_mode_kicks_out_of_range_users(owner, guest):
    """30 麦切 20 麦：坐在 25 号麦的人被踢下麦。"""
    with RoomSession(owner) as s:
        assert s.state().get("seatLayout") == "30" or int(s.state()["seatLayout"]) == 30
        s.join(guest)
        assert s.sit(guest, 25), "guest 未上 25 号麦"

        assert s.room.switch_mode(s.rid, 20), "切房型失败"
        assert s.wait_until(lambda: s.seat_of(guest) is None, timeout=5), \
            "缩容后 25 号麦的人仍在麦上"
        assert str(s.state().get("seatLayout")) == "20"


@pytest.mark.mic
def test_kick_user_off_mic(owner, guest):
    """房主把某人踢下麦。"""
    with RoomSession(owner) as s:
        s.join(guest)
        assert s.sit(guest, 1)
        MicDomain(owner).voice_down(s.rid, tuid=guest.uid)
        assert s.wait_until(lambda: s.seat_of(guest) is None, timeout=5), "踢人下麦未生效"


@pytest.mark.room
def test_multiple_users_on_seats(owner, guest, third, fourth):
    """多人同时在麦：各自麦位号正确。"""
    with RoomSession(owner) as s:
        for cli in (guest, third, fourth):
            s.join(cli)
        assert s.sit(guest, 1)
        assert s.sit(third, 2)
        assert s.sit(fourth, 3)

        state = s.state()
        assert RoomDomain.seat_of(state, guest.uid) == "1"
        assert RoomDomain.seat_of(state, third.uid) == "2"
        assert RoomDomain.seat_of(state, fourth.uid) == "3"
        assert len(state.get("soundList") or []) >= 3


@pytest.mark.room
def test_leave_room_decrements_online(owner, guest):
    """退房后在线人数 -1。"""
    with RoomSession(owner) as s:
        s.join(guest)
        before = s.online_num()
        assert RoomDomain(guest).leave(s.rid)
        assert s.wait_until(lambda: s.online_num() == before - 1, timeout=5), \
            f"在线人数未减少: {before} -> {s.online_num()}"


@pytest.mark.action
def test_combo_gift_multiple_sends(owner, guest):
    """连击礼物连续送 3 次：总扣减 = 单价 × 3，seq 递增。"""
    with RoomSession(owner) as s:
        s.join(guest)
        assert s.sit(guest, 1)
        assert s.sit(owner, 2)

        gift = GiftDomain(owner)
        wallet = WalletDomain(owner)
        before = wallet.diamond()

        seqs = []
        total_coin = 0
        total_reward = 0
        for _ in range(3):
            resp = gift.send(s.rid, COMBO_GIFT, 1, guest.uid, seat=2, to_seat=1)
            seqs.append(resp.get("seq"))
            total_coin += int(resp["screenMessageDto"]["gift"]["allCoin"])
            total_reward += sum(int(x.get("winDiamond") or 0) for x in (resp.get("reward") or []))

        after = wallet.diamond()
        # 61145 属于幸运礼物，可能中奖，扣减要扣掉中奖金额
        assert before - after == total_coin - total_reward, \
            f"扣减不符: {before} -> {after}, 消耗 {total_coin}, 中奖 {total_reward}"
        assert all(x is not None for x in seqs), seqs
        assert seqs == sorted(seqs), f"seq 未递增: {seqs}"
