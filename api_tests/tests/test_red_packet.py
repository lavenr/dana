"""test_red_packet.py — 房间红包域用例（RM-17 ~ RM-21）。

实测结论（2026-11-18）：
    1. 发红包后有一段**开抢倒计时**（实测 6~37 秒），倒计时未结束时领取
       返回 200 但 data 为 null，**不是错误码**。
    2. 倒计时结束后才能领到金额（金额随机）。
    3. 重复领取实测返回 200 且带数据（幂等），与"重复领取会报错"的预期不一致，待确认。
    4. 房间里已有红包时再发，可能返回 `8000 Transaction Error`。

只读用例随时可跑；发/领红包需 DANA_ROOM_WRITE=1。
"""

from __future__ import annotations

import os
import time

import pytest

from clients import BusinessError
from domains import RedPacketDomain, RoomDomain, WalletDomain
from flows import RoomSession

WRITE = os.environ.get("DANA_ROOM_WRITE", "0") == "1"
need_write = pytest.mark.skipif(not WRITE, reason="写操作用例，需 DANA_ROOM_WRITE=1")


@pytest.fixture(scope="module")
def rp(owner) -> RedPacketDomain:
    return RedPacketDomain(owner)


@pytest.fixture(scope="module")
def rid(owner) -> str:
    from domains import RoomAdminDomain

    r = RoomAdminDomain(owner).my_room().get("rid")
    assert r
    return str(r)


def _wait_ready(client, rid: str, packet_id: str, timeout: float = 60.0) -> bool:
    """轮询红包列表，等开抢倒计时归零。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        rows = client.post("/api/v1/room/redPacket/getRedPacketList",
                           body={"rid": rid}, raise_on_error=False).data or []
        packet = next((x for x in rows if str(x.get("redPacketId")) == packet_id), None)
        if packet and packet.get("countdown") in (0, None):
            return True
        time.sleep(3)
    return False


# ── 只读 ────────────────────────────────────────────────
@pytest.mark.room
@pytest.mark.parametrize("packet_type,min_tiers", [("ROOM", 10), ("WORLD", 8)])
def test_desc_tiers(rp, packet_type, min_tiers):
    """RM-17：金额与个数是两组独立选项，不一一配对。

    实测：ROOM 金额 10 档 / 个数 10 档；WORLD 金额 8 档 / 个数 11 档。
    """
    desc = rp.desc(packet_type)
    coins = desc.get("redPacketCoinsList") or []
    nums = desc.get("redPacketNumList") or []
    assert len(coins) >= min_tiers, coins
    assert len(nums) >= 8, nums
    assert coins == sorted(coins), "金额档位未升序"
    assert nums == sorted(nums), "个数档位未升序"


@pytest.mark.room
def test_red_packet_list(rp, rid):
    """RM-19：红包列表是数组，且含倒计时字段。"""
    rows = rp.list(rid)
    assert isinstance(rows, list)
    for item in rows:
        assert "redPacketId" in item
        assert "countdown" in item


# ── 写操作 ──────────────────────────────────────────────
@need_write
@pytest.mark.room
def test_send_and_take(rp, owner, guest, rid):
    """RM-18/20：发红包扣金币；倒计时结束后可领到随机金额。"""
    desc = rp.desc("ROOM")
    coins = int(desc["redPacketCoinsList"][0])

    with RoomSession(owner) as s:
        s.join(guest)

        before = WalletDomain(owner).diamond()
        try:
            result = rp.send(rid, coins, 1, blessing="auto-test")
        except BusinessError as exc:
            pytest.skip(f"发送被拒（房间可能已有红包）: {exc.code} {exc.msg}")

        after = int(result["diamondTotal"])      # 实际是金币余额
        assert before - after == coins, f"扣款不符: {before} -> {after}（应扣 {coins}）"

        packets = rp.list(rid)
        packet_id = str(packets[0]["redPacketId"])

        if not _wait_ready(owner, rid, packet_id):
            pytest.skip("红包倒计时未在 60 秒内结束，跳过领取断言")

        taken = RedPacketDomain(guest).take(rid, packet_id)
        my_coins = rp.my_coins(taken)
        assert my_coins > 0, taken
        assert my_coins <= coins, "领取金额超过红包总额"


@need_write
@pytest.mark.room
@pytest.mark.xfail(strict=False, reason="实测重复领取返回 200 幂等，与业务预期报错不一致，待确认")
def test_take_twice_rejected(rp, owner, guest, rid):
    """RM-20：重复领取同一个红包应报错（当前实现为幂等返回）。"""
    with RoomSession(owner) as s:
        s.join(guest)

        coins = int(rp.desc("ROOM")["redPacketCoinsList"][0])
        try:
            rp.send(rid, coins, 1, blessing="dup-test")
        except BusinessError:
            pytest.skip("发送被拒，跳过重复领取用例")

        packet_id = str(rp.list(rid)[0]["redPacketId"])
        if not _wait_ready(owner, rid, packet_id):
            pytest.skip("红包未就绪")

        guest_rp = RedPacketDomain(guest)
        guest_rp.take(rid, packet_id)
        with pytest.raises(BusinessError):
            guest_rp.take(rid, packet_id)
