"""test_diwali.py — 排灯节活动（India Diwali 2026）用例。

活动只在 IN/BD/PK 开放，这里用 ``1004@qq.com``（PK 区）作为活动账号。

写操作（送礼加分、抽奖、签到、领奖）会真实改变数据，默认跳过；
需要执行时设置环境变量：

    DANA_DIWALI_WRITE=1

只读用例（活动信息 / 礼物配置 / 奖励池 / 榜单 / Redis 一致性）随时可跑。
"""

from __future__ import annotations

import os

import pytest

from clients import BusinessError
from domains import DiwaliDomain, GiftDomain
from flows import RoomSession
from support import DiwaliRedis, user_profile

WRITE = os.environ.get("DANA_DIWALI_WRITE", "0") == "1"
need_write = pytest.mark.skipif(not WRITE, reason="写操作用例，需 DANA_DIWALI_WRITE=1")

ACTIVE_ACCOUNT = "1004@qq.com"   # PK 区
GUEST = "1002@qq.com"
NORMAL_GIFT = "61504"            # 普通 3999
LUCKY_GIFT = "61515"             # 幸运 50


@pytest.fixture(scope="module")
def diwali(fourth) -> DiwaliDomain:
    """活动账号用 conftest 里的 1004（PK 区），避免重复登录把 token 顶掉。"""
    return DiwaliDomain(fourth)


@pytest.fixture(scope="module")
def redis_state() -> DiwaliRedis:
    return DiwaliRedis()


# ── 只读 ────────────────────────────────────────────────
@pytest.mark.activity
def test_info_fields(diwali):
    """活动信息：倒计时、签到天数、签到奖励四档。"""
    info = diwali.info()
    assert int(info["countdown"]) > 0, info
    assert isinstance(info["signed"], bool)
    targets = [int(x["target"]) for x in info["signRewards"]]
    assert targets == [5, 10, 15, 20], targets
    for item in info["signRewards"]:
        assert int(item["status"]) in (0, 1, 2)
        assert item["rewardIds"]


@pytest.mark.activity
def test_gift_config(diwali):
    """活动礼物配置：5 个普通 + 3 个幸运，价格与分组正确。"""
    gifts = diwali.gift_config()
    assert len(gifts) == 8, len(gifts)

    by_id = {int(g["id"]): g for g in gifts}
    assert {61504, 61505, 61506, 61507, 61508, 61515, 61516, 61517} == set(by_id)

    normal = [g for g in gifts if int(g["cid"]) == 1]
    lucky = [g for g in gifts if int(g["cid"]) == 7]
    assert len(normal) == 5 and len(lucky) == 3

    assert by_id[61504]["price"] == 3999
    assert by_id[61508]["price"] == 99999
    assert by_id[61515]["price"] == 50


@pytest.mark.activity
def test_draw_info_fields(diwali):
    """抽奖信息：积分 / 次数 / 充值额 / 两条奖励线。"""
    info = diwali.draw_info()
    assert int(info["points"]) >= 0
    assert int(info["drawCount"]) >= 0
    assert float(info["rechargeAmount"]) >= 0

    draw_targets = [int(x["target"]) for x in info["drawRewards"]]
    extra_targets = [int(x["target"]) for x in info["extraRewards"]]
    assert draw_targets == [77, 177, 277, 577, 777], draw_targets
    assert extra_targets == [77, 177, 277, 577, 777], extra_targets


@pytest.mark.activity
def test_reward_pool_config(diwali):
    """奖励池概率配置：累计概率必须收敛到 10000。"""
    pool = diwali.reward_config(1)
    assert pool, "奖励池为空"
    ps = [int(x["p"]) for x in pool]
    assert ps == sorted(ps), f"概率未按累计递增: {ps}"
    assert ps[-1] == 10000, f"累计概率未收敛到 10000: {ps[-1]}"


@pytest.mark.activity
def test_rank_sorted_and_matches_redis(diwali, redis_state):
    """榜单按积分降序，rank 连续，且与 Redis points_rank 一致。"""
    rows = diwali.rank_list()
    assert rows, "榜单为空"

    scores = [int(r["score"]) for r in rows]
    assert scores == sorted(scores, reverse=True), "榜单未按积分降序"

    ranks = [int(r["rank"]) for r in rows]
    assert ranks == list(range(1, len(rows) + 1)), f"rank 不连续: {ranks[:10]}"

    top_uid, top_score = redis_state.points_rank(top=1)[0]
    assert str(rows[0]["uid"]) == str(top_uid)
    assert int(rows[0]["score"]) == int(top_score)


@pytest.mark.activity
def test_sign_count_consistent(diwali, redis_state, fourth):
    """接口返回的签到天数与 Redis sign_count 一致。"""
    assert diwali.sign_days() == redis_state.sign_count(fourth.uid)


# ── 写操作（需 DANA_DIWALI_WRITE=1）──────────────────────
@need_write
@pytest.mark.activity
def test_gift_adds_points_normal(fourth, guest, diwali):
    """普通礼物 1:1 加分。"""
    before = diwali.points()
    with RoomSession(fourth) as s:
        s.join(guest)
        assert s.sit(guest, 1)
        assert s.sit(fourth, 2)
        GiftDomain(fourth).send(s.rid, NORMAL_GIFT, 1, guest.uid, seat=2, to_seat=1)
    after = diwali.points()
    assert after - before == 3999, f"普通礼物加分不符: {before} -> {after}"


@need_write
@pytest.mark.activity
def test_gift_adds_points_lucky(fourth, guest, diwali):
    """幸运礼物 1:0.1 加分。"""
    before = diwali.points()
    with RoomSession(fourth) as s:
        s.join(guest)
        assert s.sit(guest, 1)
        assert s.sit(fourth, 2)
        GiftDomain(fourth).send(s.rid, LUCKY_GIFT, 1, guest.uid, seat=2, to_seat=1)
    after = diwali.points()
    assert after - before == 5, f"幸运礼物加分不符: {before} -> {after}"


@need_write
@pytest.mark.activity
def test_draw_single(diwali):
    """单抽：扣 5000 分，返回 1 个奖励。"""
    before = diwali.points()
    assert before >= 5000, f"积分不足，当前 {before}"

    result = diwali.draw(1)
    assert len(result["rewardIds"]) == 1
    assert int(result["points"]) == before - 5000


@need_write
@pytest.mark.activity
def test_draw_ten(diwali):
    """十连抽：扣 50000 分，返回 10 个奖励。"""
    before = diwali.points()
    assert before >= 50000, f"积分不足，当前 {before}"

    result = diwali.draw(10)
    assert len(result["rewardIds"]) == 10, result.get("rewardIds")
    assert int(result["points"]) == before - 50000


@need_write
@pytest.mark.activity
def test_draw_invalid_num(fourth, diwali):
    """非法抽奖次数：领域层拦截 + 服务端也拒绝，且都不扣分。"""
    before = diwali.points()

    # 1) 领域层直接拦截
    with pytest.raises(ValueError):
        diwali.draw(2)

    # 2) 绕过领域层，验证服务端
    with pytest.raises(BusinessError) as exc:
        fourth.post("/api/v1/activity/diwaliIndia/draw", body={"num": 2})
    assert "1 or 10" in str(exc.value.msg)

    assert diwali.points() == before, "失败不应扣分"


@need_write
@pytest.mark.activity
def test_sign_twice_same_day(diwali):
    """同一天重复签到应失败（不可补签、一天一次）。"""
    if not diwali.signed_today():
        diwali.sign(1)          # 先签到
    with pytest.raises(BusinessError):
        diwali.sign(2)


@need_write
@pytest.mark.activity
def test_receive_sign_reward(diwali, redis_state, fourth):
    """领取累计签到奖励后，status 变 2 且 Redis 有记录。"""
    info = diwali.info()
    claimable = [x for x in info["signRewards"] if int(x["status"]) == 1]
    if not claimable:
        pytest.skip("当前没有可领取的签到奖励")

    target = int(claimable[0]["target"])
    diwali.receive_sign_reward(target)

    after = diwali.info()
    assert DiwaliDomain.status_of(after["signRewards"], target) == 2
    assert redis_state.has_received(fourth.uid, "receive", target), "Redis 未记录领取"


# ── 区域限制 ────────────────────────────────────────────
@need_write
@pytest.mark.activity
@pytest.mark.xfail(strict=False, reason="服务端当前不做区域拦截，属已知风险；若后端补上拦截会 XPASS")
def test_region_not_enforced_server_side(fourth, diwali):
    """把活动账号改到非目标区域（SA）后，活动接口是否仍可用。

    需求：活动只对 IN/BD/PK 开放。
    实测：改国家 + 清缓存 + 重新登录后，info/giftConfig 仍返回 200，说明**拦截在客户端**。
    本用例用于把这个风险显性化：后端一旦补上拦截，这里会 XPASS，需要改成期望被拒。
    """
    original = user_profile.get_country_code(fourth.uid)
    assert original not in ("IN", "BD", "PK"), f"当前国家 {original} 已在活动区，用例前提不成立"

    with user_profile.temporary_country(fourth.uid, "SA"):
        info = diwali.info()
        gifts = diwali.gift_config()
        assert info.get("countdown") is not None
        assert len(gifts) == 8


# ── 榜单结算（留白）──────────────────────────────────────
@pytest.mark.skip(reason="榜单结算接口待业务方提供，接口到位后补：结算 → 发奖 → Redis 记录")
@pytest.mark.activity
def test_rank_settlement(diwali, redis_state):
    """榜单结算：结算后 TOP 用户应收到奖励，并落 Redis 记录。"""
    result = diwali.settle_rank()
    assert result
    assert redis_state.rank_reward_lock() is not None
