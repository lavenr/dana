"""test_p0_core.py — P0 核心链路用例：进房 / 上麦 / 送礼 / 负向。

运行：
    cd api_tests && ../.venv/bin/python -m pytest tests/test_p0_core.py -v

约定：
  - 每个用例自己造现场、自己清理（RoomSession 负责）
  - 断言只看业务码和状态，不看 HTTP 状态
"""

from __future__ import annotations

import pytest

from clients import BusinessError, DanaClient, InsufficientBalance
from domains import GiftDomain, WalletDomain
from flows import RoomSession

LOW_BALANCE = "1099@qq.com"   # 1090 账号已损坏（所有接口 server busy），改用 1099
SCRATCH = "1006@qq.com"

GIFT_ID = "61297"          # 单价 200
GIFT_PRICE = 200


# ── 正向链路 ────────────────────────────────────────────
@pytest.mark.smoke
def test_enter_room_increases_online(owner, guest):
    """进房后在线人数 +1。"""
    with RoomSession(owner) as s:
        before = s.online_num()
        s.join(guest)
        assert s.wait_until(lambda: s.online_num() >= before + 1, timeout=5), \
            f"在线人数未增加: {before} -> {s.online_num()}"


@pytest.mark.smoke
def test_take_seat_appears_in_sound_list(owner, guest):
    """上麦后自己出现在麦上列表，且麦位号正确；下麦后消失。"""
    with RoomSession(owner) as s:
        s.join(guest)
        assert s.sit(guest, 1), "上麦后未在 soundList 中看到 1 号麦"
        assert s.seat_of(guest) == "1"
        assert s.stand(guest), "下麦后仍在麦上"
        assert s.seat_of(guest) is None


@pytest.mark.smoke
def test_send_gift_deducts_balance(owner, guest):
    """送礼扣减 diamond = 单价 × 数量；allCoin 与扣减一致。"""
    with RoomSession(owner) as s:
        s.join(guest)
        assert s.sit(guest, 1)
        assert s.sit(owner, 2)

        gift = GiftDomain(owner)
        wallet = WalletDomain(owner)
        before = wallet.diamond()

        resp = gift.send(s.rid, GIFT_ID, 1, guest.uid, seat=2, to_seat=1)
        after = int(resp["diamondTotal"])

        assert before - after == GIFT_PRICE, f"扣减不符: {before} -> {after}"
        all_coin = resp["screenMessageDto"]["gift"]["allCoin"]
        assert str(all_coin) == str(GIFT_PRICE), f"allCoin={all_coin}"
        assert wallet.diamond() == after, "余额接口与送礼回包不一致"


@pytest.mark.smoke
def test_mic_state_is_visible_in_room(owner, guest):
    """心跳带麦位 + inRoom 麦位状态一致（服务端确实记了状态）。"""
    with RoomSession(owner) as s:
        s.join(guest)
        assert s.sit(guest, 2)
        from domains import MicDomain
        MicDomain(guest).heartbeat(s.rid, mic=2)   # 不抛异常即成功
        assert s.seat_of(guest) == "2"


# ── 负向链路 ────────────────────────────────────────────
@pytest.mark.negative
def test_insufficient_balance(owner, guest):
    """余额不足：code=500299，且失败不扣款。

    做法：用正常账号 guest，挑「最贵礼物 × 777」，让总价必然超过余额。
    不依赖特定的"穷账号"——测试环境已出现多个账号数据损坏（getUserInfo 恒 server busy）。
    """
    with RoomSession(owner) as s:
        s.join(guest)
        gift = GiftDomain(guest)
        gift.config("0")
        wallet = WalletDomain(guest)
        remaining = wallet.diamond()

        expensive = max(
            (g for g in gift._config_cache.values() if g.get("price")),
            key=lambda g: int(g["price"]),
        )
        price = int(expensive["price"])
        num = 777
        if price * num <= remaining:
            pytest.skip(f"最贵礼物 {price}×{num} 未超过余额 {remaining}，无法构造余额不足")

        with pytest.raises(InsufficientBalance) as exc:
            gift.send(s.rid, str(expensive["id"]), num, owner.uid, isall=0, to_seat=1)
        assert exc.value.code == 500299
        assert "Insufficient" in exc.value.msg
        assert wallet.diamond() == remaining, "失败不应扣款"


@pytest.mark.negative
def test_token_expired():
    """同一账号二次登录后，旧 token 失效（code=302）。"""
    c = DanaClient(SCRATCH)
    c.login()
    old = c.token
    c.login()                      # 第二次登录挤掉旧 token
    assert c.token != old

    c.token = old
    resp = c.get("/api/v1/props/userWall/getGoldInfo", raise_on_error=False)
    assert resp.code == 302, f"期望 302，实际 {resp.code}"
    c.close()


@pytest.mark.negative
def test_login_wrong_code():
    """错误验证码登录应失败（不返回 token）。"""
    c = DanaClient(SCRATCH)
    try:
        with pytest.raises(BusinessError):
            c.login(code="000000")
        assert not c.token
    finally:
        c.close()
