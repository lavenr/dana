"""test_p0_mic_mode.py — P0 麦位模式：自由上麦 / 仅邀请上麦。

抓包确认（`priv_freeSeat`）：
    status=1 → 自由上麦
    status=2 → 仅邀请上麦（此时普通用户 voice_up 抛 "Invitation only"）

``inRoom.freeSeatSwitch`` 会同步反映这个开关。
"""

from __future__ import annotations

import pytest

from clients import BusinessError
from domains import MicDomain, RoomDomain
from flows import RoomSession


@pytest.fixture()
def invite_only(owner):
    """设为"仅邀请上麦"，用例结束后恢复自由上麦。"""
    rid = RoomDomain(owner).my_room()["rid"]
    MicDomain(owner).free_seat(rid, 2)
    try:
        yield rid
    finally:
        MicDomain(owner).free_seat(rid, 1)


@pytest.mark.mic
def test_invite_only_blocks_take_mic(owner, guest, invite_only):
    """仅邀请模式下，普通用户直接上麦被拒。"""
    rid = invite_only
    with RoomSession(owner) as s:
        s.join(guest)
        state = s.state()
        assert str(state.get("freeSeatSwitch")) == "2", state.get("freeSeatSwitch")

        with pytest.raises(BusinessError) as exc:
            MicDomain(guest).voice_up(rid, 5)
        assert "invitation" in str(exc.value.msg).lower(), exc.value.msg
        assert s.seat_of(guest) is None


@pytest.mark.mic
def test_free_seat_allows_take_mic(owner, guest):
    """自由上麦模式下，普通用户可以直接上麦。"""
    rid = RoomDomain(owner).my_room()["rid"]
    MicDomain(owner).free_seat(rid, 1)
    with RoomSession(owner) as s:
        s.join(guest)
        assert str(s.state().get("freeSeatSwitch")) == "1"
        assert s.sit(guest, 5), "自由麦位模式下上麦失败"
        assert s.seat_of(guest) == "5"
