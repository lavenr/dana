"""test_p0_private_room.py — P0 私密房场景：设密码 / 访客视角 / 密码校验。

来自抓包（Untitled111.har）的真实行为：
  - 设密码：``setRoomProperty {key:"password", val:"1234"}``
  - 读属性：``getRoomProperty`` 返回**明文**密码（房主视角）
  - 校验密码：``checkRoomPwd {ruid, pwd:<客户端算出的不可逆串>}``

⚠️ 服务端只给 ``hasPwd`` 标记，**不阻断 inRoom**——"私密房进不去"是客户端弹窗行为，
接口层可以直接进。所以断言只能落在"标记 + 校验结果"上。

⚠️ ``pwd`` 的算法在 App 内（黑盒），已知样本：
      明文 ``1234`` → ``876e15c4a74c94c04632fcf48e61864c``
   随机密码无法自行计算，因此正向用例固定用这对样本。
"""

from __future__ import annotations

import pytest

from domains import RoomDomain

PWD_PLAIN = "1234"
PWD_HASH = "876e15c4a74c94c04632fcf48e61864c"
WRONG_HASH = "00000000000000000000000000000000"


@pytest.fixture()
def private_room(owner):
    """把房主房间设成密码房，用例结束后无论成败都清空。"""
    room = RoomDomain(owner)
    rid = room.my_room()["rid"]
    room.set_password(rid, PWD_PLAIN)
    try:
        yield rid
    finally:
        room.set_password(rid, "")


@pytest.mark.room
def test_guest_sees_password_flag(owner, guest, private_room):
    """设密码后，访客进房看到 hasPwd=1；房主自己看到 0。"""
    rid = private_room
    guest_state = RoomDomain(guest).enter(rid)
    assert str(guest_state.get("hasPwd")) == "1", "访客未看到密码标记"
    owner_state = RoomDomain(owner).enter(rid)
    assert str(owner_state.get("hasPwd")) == "0", "房主视角不应有密码标记"


@pytest.mark.room
def test_clear_password_removes_flag(owner, guest):
    """清空密码后，访客看到 hasPwd=0。"""
    room = RoomDomain(owner)
    rid = room.my_room()["rid"]
    room.set_password(rid, PWD_PLAIN)
    assert str(RoomDomain(guest).enter(rid).get("hasPwd")) == "1"

    room.set_password(rid, "")
    assert str(RoomDomain(guest).enter(rid).get("hasPwd")) == "0", "清空后密码标记未消失"


@pytest.mark.room
def test_check_password(owner, private_room):
    """错误密码返回 False，正确密码返回 True。"""
    rid = private_room
    room = RoomDomain(owner)
    assert room.check_password(rid, WRONG_HASH) is False
    assert room.check_password(rid, PWD_HASH) is True


@pytest.mark.room
def test_property_password_is_plaintext(owner, private_room):
    """房主读属性时，密码是明文（可用于核对设置是否生效）。"""
    props = RoomDomain(owner).properties(private_room)
    assert props.get("password") == PWD_PLAIN, props.get("password")


@pytest.mark.room
def test_password_does_not_block_enter(owner, guest, private_room):
    """服务端不阻断进房：密码房里 inRoom 仍然成功（拦截在客户端）。"""
    rid = private_room
    state = RoomDomain(guest).enter(rid)
    assert state, "inRoom 未返回数据"
    assert str(state.get("hasPwd")) == "1"
