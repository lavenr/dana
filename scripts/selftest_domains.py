#!/usr/bin/env python3
"""selftest_domains.py — domains 层自测：覆盖房间 / 麦位 / 礼物 / 资产 / 权限。

链路：登录 A/B → 进房 → 上麦 → 静音麦位 → 封麦位 → 送礼（校验余额）
      → 心跳带麦位 → 设管理员并反查 → 切房型并恢复 → 清理

用法：
    .venv/bin/python scripts/selftest_domains.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "api_tests"))

from clients import BusinessError, DanaClient  # noqa: E402
from domains import AuthDomain, GiftDomain, MicDomain, RoomDomain, WalletDomain  # noqa: E402

A_EMAIL = "1001@qq.com"
B_EMAIL = "1002@qq.com"
GIFT_ID = "61297"

ok = fail = 0


def check(name: str, cond: bool, detail="") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  [PASS] {name}")
    else:
        fail += 1
        print(f"  [FAIL] {name}  {detail}")


def main() -> int:
    global ok, fail
    a = DanaClient(A_EMAIL)
    b = DanaClient(B_EMAIL)
    rid = original_layout = None

    room_a, mic_a, gift_a, wallet_a, auth_a = (
        RoomDomain(a), MicDomain(a), GiftDomain(a), WalletDomain(a), AuthDomain(a))
    room_b, mic_b = RoomDomain(b), MicDomain(b)

    try:
        print("== 1. 登录 ==")
        auth_a.login()
        AuthDomain(b).login()
        check("双方登录成功", a.logged_in and b.logged_in)

        print("== 2. 房间信息 ==")
        my = room_a.my_room()
        rid = my.get("rid")
        first = room_a.enter(rid)
        original_layout = int(first.get("seatLayout") or 30)
        mode = (first.get("roomMode") or {}).get("mode")
        check("rid 与 uid 一致", str(rid) == str(a.uid), (rid, a.uid))
        check("房型为 normal", mode == "normal", mode)
        print(f"     rid={rid} 原始麦位数={original_layout}")

        print("== 3. 进房 ==")
        room_a.enter(rid)
        room_b.enter(rid)
        time.sleep(0.8)
        state = room_a.enter(rid)
        check("在线人数 >= 2", int(state.get("onlineUserNum") or 0) >= 2,
              state.get("onlineUserNum"))

        print("== 4. 上麦 ==")
        mic_b.voice_up(rid, 1)
        mic_a.voice_up(rid, 2)
        time.sleep(1.2)
        state = room_a.enter(rid)
        check("B 在 1 号麦", RoomDomain.seat_of(state, b.uid) == "1", room_a.sound_list(rid))
        check("A 在 2 号麦", RoomDomain.seat_of(state, a.uid) == "2", room_a.sound_list(rid))

        print("== 5. 静音 / 封麦（三个独立状态位）==")
        mic_a.mute_seat(rid, 3, 1)
        time.sleep(0.6)
        check("3 号麦已静音", RoomDomain.seat_status(room_a.enter(rid), "muteMicList").get(3) == "1")
        mic_a.unmute_seat(rid, 3)
        time.sleep(0.6)
        check("3 号麦已取消静音", RoomDomain.seat_status(room_a.enter(rid), "muteMicList").get(3) == "0")

        mic_a.block_seat(rid, 4, 1)
        time.sleep(0.6)
        check("4 号麦已封禁", RoomDomain.seat_status(room_a.enter(rid), "wheatBlockade").get(4) == "1")
        mic_a.unblock_seat(rid, 4)
        time.sleep(0.6)
        check("4 号麦已解封", RoomDomain.seat_status(room_a.enter(rid), "wheatBlockade").get(4) == "0")

        print("== 6. 礼物配置 ==")
        cfg = gift_a.config("0")
        gifts = cfg.get("configs") or []
        check("拉到礼物配置", len(gifts) > 0, len(gifts))
        check("gift 61297 单价 200", gift_a.price_of(GIFT_ID) == 200, gift_a.price_of(GIFT_ID))
        check("combo 字段可读", isinstance(gift_a.gift(GIFT_ID), dict)
              and gift_a.gift(GIFT_ID).get("combo") is not None)

        print("== 7. 送礼 ==")
        before = wallet_a.diamond()
        resp = gift_a.send(rid, GIFT_ID, 1, b.uid, seat=2, to_seat=1)
        after = int(resp.get("diamondTotal") or -1)
        all_coin = (resp.get("screenMessageDto") or {}).get("gift", {}).get("allCoin")
        check("扣减 == 200", before - after == 200, f"{before} -> {after}")
        check("allCoin == 200", str(all_coin) == "200", all_coin)
        check("余额接口一致", wallet_a.diamond() == after, (wallet_a.diamond(), after))

        print("== 8. 心跳 ==")
        hb_ok = True
        try:
            mic_a.heartbeat(rid, mic=2)
        except Exception as exc:  # noqa: BLE001
            hb_ok = False
            print(f"     心跳异常: {exc!r}")
        check("心跳携带 mic 成功", hb_ok)

        print("== 9. 设置管理员（data 不可信，靠反查）==")
        room_a.set_admin(rid, b.uid, "2")
        time.sleep(0.5)
        role = str(auth_a.room_user(b.uid, rid).get("role"))
        check("B 已变为管理员(role=2)", role == "2", role)
        room_a.set_admin(rid, b.uid, "1")
        time.sleep(0.5)
        role = str(auth_a.room_user(b.uid, rid).get("role"))
        check("B 已取消管理员(role=1)", role == "1", role)

        print("== 10. 切房型 ==")
        check("切到 20 麦", room_a.switch_mode(rid, 20), "switch_mode 返回 False")
        time.sleep(0.6)
        check("seatLayout == 20", str(room_a.enter(rid).get("seatLayout")) == "20",
              room_a.enter(rid).get("seatLayout"))
        check("恢复原布局", room_a.switch_mode(rid, original_layout or 30))

    except BusinessError as exc:
        fail += 1
        print(f"\n[业务异常] {exc}")
        print(a.dump_calls())
        print(b.dump_calls())
    finally:
        print("== 11. 清理 ==")
        for cli, room, mic in ((b, room_b, mic_b), (a, room_a, mic_a)):
            if not cli.logged_in:
                continue
            try:
                if rid:
                    mic.voice_down(rid)
                    r = room.leave(rid)
                    print(f"     {cli.email} leaveRoom={r}")
            except Exception as exc:  # noqa: BLE001
                print(f"     {cli.email} 清理异常: {exc!r}")
        a.close()
        b.close()

    print(f"\n结果：PASS {ok} / FAIL {fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
