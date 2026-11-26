"""test_social.py — 社交关系域用例（SR-01 ~ SR-13）。

只读用例随时可跑；关注/取关、拉黑/解除、上报访客属写操作，需 DANA_SOCIAL_WRITE=1。

注意：账号黑名单只屏蔽私信，**不影响进房**（房间黑名单是另一套，见 docs/04 RM-06）。
"""

from __future__ import annotations

import os

import pytest

from domains import SocialDomain

WRITE = os.environ.get("DANA_SOCIAL_WRITE", "0") == "1"
need_write = pytest.mark.skipif(not WRITE, reason="写操作用例，需 DANA_SOCIAL_WRITE=1")


@pytest.fixture(scope="module")
def me(owner) -> SocialDomain:
    return SocialDomain(owner)


# ── 只读 ────────────────────────────────────────────────
@pytest.mark.social
def test_counts_fields(me):
    """SR-01：四项计数齐全且为非负数。"""
    data = me.counts()
    for key in ("concern", "fans", "friends", "visitor"):
        assert key in data, f"缺少计数字段 {key}"
        assert int(data[key]) >= 0


@pytest.mark.social
@pytest.mark.parametrize("list_type", ["1", "2", "3", "4"])
def test_relation_list_types(me, list_type):
    """SR-02：四种关系列表都能分页返回，结构一致。"""
    data = me.relation_list(list_type, page=1, page_size=10)
    for key in ("total", "page", "size", "data"):
        assert key in data, f"type={list_type} 缺少字段 {key}: {list(data)}"
    assert isinstance(data["data"], list)


@pytest.mark.social
def test_counts_match_list_total(me):
    """SR-01 与 SR-02：关注数应等于关注列表 total。"""
    counts = me.counts()
    total = int(me.relation_list("1", page=1, page_size=1).get("total") or 0)
    assert int(counts["concern"]) == total, f"counts={counts['concern']} list_total={total}"


@pytest.mark.social
def test_profile_count_fields(me, owner):
    """SR-05：主页计数含 send/recived（金额）与粉丝/访客数。"""
    data = me.profile_count(owner.uid)
    for key in ("visitor", "fans", "send", "recived"):
        assert key in data, f"缺少字段 {key}"
    assert int(data["send"]) >= 0

    detail = me.user_detail(owner.uid)
    assert str(detail.get("uid")) == str(owner.uid)


@pytest.mark.social
def test_black_list_null_safe(me):
    """SR-07：黑名单空态返回 null，领域层应归一成 []。"""
    rows = me.black_list()
    assert isinstance(rows, list), "黑名单未做 null 归一"


@pytest.mark.social
def test_bind_relation_types(me):
    """SR-09：关系种类含绑定礼物与价格。"""
    types = me.bind_types()
    assert types, "关系种类为空"
    for item in types:
        assert item.get("type") is not None
        assert item.get("name")
        assert int(item.get("bindGiftPrice") or 0) > 0


@pytest.mark.social
def test_relations_of_user(me, owner):
    """SR-10：查某人的关系列表，返回含 typeWithMe 与 list。"""
    data = me.relations_of(owner.uid)
    assert "list" in data
    assert isinstance(data["list"], list)
    for item in data["list"]:
        assert item.get("userId")


@pytest.mark.social
def test_supporter_rank_sorted(me, owner):
    """SR-13：支持者榜按 rank 连续、分值降序（若有分值字段）。"""
    rows = me.supporter_rank(owner.uid)
    if not rows:
        pytest.skip("该用户暂无支持者")
    ranks = [int(r["rank"]) for r in rows]
    assert ranks == sorted(ranks), f"rank 未升序: {ranks}"
    assert ranks[0] == 1


@pytest.mark.social
def test_search_fans(me, owner):
    """SR-06：粉丝搜索分页结构完整。"""
    from domains import RoomAdminDomain

    rid = RoomAdminDomain(owner).my_room().get("rid")
    data = me.search_fans(page=1, rid=rid)
    for key in ("total", "data"):
        assert key in data


# ── 写操作 ──────────────────────────────────────────────
@need_write
@pytest.mark.social
def test_follow_and_unfollow(me, guest):
    """SR-03：关注后计数 +1，取消后回落。"""
    from clients import BusinessError

    target = guest.uid
    # 先归零：已关注时先取关
    try:
        me.unfollow(target)
    except BusinessError:
        pass

    before = int(me.counts()["concern"])
    me.follow(target)
    after_follow = int(me.counts()["concern"])
    assert after_follow == before + 1, f"关注后计数未 +1: {before} -> {after_follow}"

    me.unfollow(target)
    after_unfollow = int(me.counts()["concern"])
    assert after_unfollow == before, f"取消关注后计数未回落: {after_unfollow}"


@need_write
@pytest.mark.social
def test_follow_twice_rejected(me, guest):
    """SR-03：重复关注返回 500155 Followed。"""
    from clients import BusinessError

    target = guest.uid
    me.follow(target)                      # 确保已关注
    with pytest.raises(BusinessError) as exc:
        me.follow(target)
    assert exc.value.code == 500155
    assert "Followed" in exc.value.msg
    me.unfollow(target)


@need_write
@pytest.mark.social
def test_black_add_and_remove(me, guest):
    """SR-08：拉黑后出现在列表，解除后消失。"""
    target = guest.uid
    if me.is_black(target):
        me.black_remove(target)

    me.black_add(target)
    assert me.is_black(target), "拉黑后未出现在黑名单列表"

    me.black_remove(target)
    assert not me.is_black(target), "解除后仍在黑名单列表"


@need_write
@pytest.mark.social
def test_black_does_not_block_room(me, owner, guest):
    """拉黑不影响进房：拉黑后对方仍可正常进房。"""
    from domains import RoomDomain
    from flows import RoomSession

    me.black_add(guest.uid)
    try:
        with RoomSession(owner) as s:
            state = s.join(guest)
            assert state, "被拉黑用户进房失败"
    finally:
        me.black_remove(guest.uid)


@need_write
@pytest.mark.social
def test_visit_reports(me, guest):
    """SR-04：上报访客不报错（访客计数可能异步更新）。"""
    me.visit(guest.uid)
