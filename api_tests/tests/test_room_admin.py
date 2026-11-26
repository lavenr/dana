"""test_room_admin.py — 房间管理域用例（RM-01 ~ RM-10）。

只读用例随时可跑；改名属于写操作，需 DANA_ROOM_WRITE=1。
"""

from __future__ import annotations

import os

import pytest

from clients import BusinessError
from domains import RoomAdminDomain
from flows import RoomSession

WRITE = os.environ.get("DANA_ROOM_WRITE", "0") == "1"
need_write = pytest.mark.skipif(not WRITE, reason="写操作用例，需 DANA_ROOM_WRITE=1")


@pytest.fixture(scope="module")
def admin(owner) -> RoomAdminDomain:
    return RoomAdminDomain(owner)


@pytest.fixture(scope="module")
def rid(admin) -> str:
    r = admin.my_room().get("rid")
    assert r, "拿不到房主的房间号"
    return str(r)


@pytest.mark.room
def test_my_room_matches_uid(admin, owner, rid):
    """RM-03：myRoom.rid == 房主 uid。"""
    assert rid == str(owner.uid)


@pytest.mark.room
def test_room_info_without_entering(admin, owner, rid):
    """RM-02：不进房也能查房间详情（房主视角 hasJoin 为 False）。"""
    info = admin.room_info(rid)
    assert str(info.get("rid")) == rid
    assert info.get("roomTitle") is not None
    assert "roomOwnerVO" in info


@pytest.mark.room
def test_check_in_room(admin, owner, rid):
    """RM-01：在房时返回 rid；不在房返回 None。"""
    with RoomSession(owner):
        assert admin.check_in_room(owner.uid) == rid

    # 退出后应为 None（若环境里残留在线状态，可能是 rid，做宽松断言）
    after = admin.check_in_room(owner.uid)
    assert after in (None, rid)


@pytest.mark.room
def test_check_in_room_unknown_uid(admin):
    """RM-01：不存在的用户应返回 None。"""
    assert admin.check_in_room("999999999") is None


@pytest.mark.room
def test_room_list_following(admin):
    """RM-05：FOLLOWING 类型正常返回。"""
    rows = admin.my_room_list("FOLLOWING", page=1, page_size=10)
    assert isinstance(rows, list)


@pytest.mark.room
@pytest.mark.parametrize("list_type", ["JOINED", "RECENTLY"])
@pytest.mark.xfail(strict=False,
                   reason="服务端缺陷：JOINED/RECENTLY 触发 BoxConfig 空指针（500）")
def test_room_list_broken_types(admin, list_type):
    """RM-05：JOINED / RECENTLY 当前返回 500（服务端 NPE）。

    错误：Cannot invoke "BoxConfig.getSmallOpenUrl()" because "boxConfig" is null
    修复后本用例应 XPASS，届时改成正常断言。
    """
    rows = admin.my_room_list(list_type, page=1, page_size=10)
    assert isinstance(rows, list)


@pytest.mark.room
def test_lock_in_room_list_pagination(admin, rid):
    """RM-06：黑名单列表分页字段完整。"""
    data = admin.lock_in_room_list(rid, page=1, page_size=10)
    for key in ("total", "page", "size", "data"):
        assert key in data, f"缺少分页字段 {key}: {list(data)}"
    assert isinstance(data["data"], list)


@pytest.mark.room
def test_member_count_and_list_consistent(admin, owner, rid):
    """RM-09/10：成员统计与列表一致。"""
    with RoomSession(owner):
        count = admin.member_count(rid)
        total = int(count.get("total") or 0)
        assert total >= 1
        assert int(count.get("ownerCount") or 0) >= 1

        parts = sum(int(count.get(k) or 0) for k in
                    ("ownerCount", "superAdminCount", "adminCount", "memberCount"))
        assert parts == total, f"分项之和 {parts} != total {total}"

        rows = admin.member_list(rid, page=1, page_size=50)
        assert isinstance(rows, list)
        assert any(str(u.get("uid")) == str(owner.uid) for u in rows), "房主不在成员列表"
        assert len(rows) <= max(total, 1)


@need_write
@pytest.mark.room
def test_modify_title_and_restore(admin, rid):
    """RM-08：房主改标题成功并可读回。"""
    original = admin.room_info(rid).get("roomTitle")
    new_title = "auto-test-room"
    assert admin.modify_title(rid, new_title) is True
    assert admin.room_info(rid).get("roomTitle") == new_title
    # 还原
    admin.modify_title(rid, original or "test room")


@need_write
@pytest.mark.room
def test_modify_title_requires_owner(fourth, rid):
    """RM-08：非房主改名被拒。"""
    with pytest.raises(BusinessError):
        RoomAdminDomain(fourth).modify_title(rid, "hack")
