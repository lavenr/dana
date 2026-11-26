#!/usr/bin/env python3
# recipient.py — 用接口给 UI 用例造「收礼人」等房间侧前置条件
#
# 【为什么需要】
#   Dana 的送礼逻辑：自己在麦上时，头像不可选，Send 会被静默禁用；面板里只会
#   列出「除自己以外」的麦上用户。所以单机跑送礼用例必须先在房间里放一个别人。
#
# 【怎么造】
#   用接口登录一个**别的**账号（默认 1002@qq.com），进房、上麦。
#
#   ⚠️ 千万不要用设备当前登录的账号做接口登录：同账号并发登录会把设备踢下线。
#
# 【用法】
#   from helpers.recipient import ensure_recipient, clear_recipient
#   client = ensure_recipient(rid, seat=5)   # 造数
#   clear_recipient(client, rid)             # 收尾（下麦、退房）

import os
import sys
import time

_API_TESTS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "api_tests")
if _API_TESTS not in sys.path:
    sys.path.insert(0, _API_TESTS)

from domains.room import RoomDomain                 # noqa: E402
from domains.mic import MicDomain                   # noqa: E402
from helpers.api import spawn_account_client, DeviceAccountError   # noqa: E402

DEFAULT_RECIPIENT_EMAIL = os.environ.get("DANA_UI_RECIPIENT", "1002@qq.com")
DEFAULT_SEAT = int(os.environ.get("DANA_UI_RECIPIENT_SEAT", "5"))


def ensure_recipient(rid, seat=DEFAULT_SEAT, email=None):
    """让一个非设备账号进房并坐上麦位，返回 (client, 实际麦位号)；失败返回 (None, None)。

    幂等：已经在麦上就直接复用，不会再 voice_up 一次（重复上麦会返回
    "There is already someone on this mic"）。
    """
    email = email or DEFAULT_RECIPIENT_EMAIL
    client = None
    try:
        client = spawn_account_client(email)      # 设备账号会在这里被拦下
        if client.login().code != 200:
            print(f"[recipient] 登录失败: {email}")
            return None, None

        room = RoomDomain(client)
        on_mic = {str(u.get("seat")): u.get("uid")
                  for u in (room.enter(rid).get("soundList") or [])}

        # 自己已经在麦上 → 直接复用，返回他实际所在麦位
        for seat_no, uid in on_mic.items():
            if uid == client.uid:
                print(f"[recipient] {email} 已在 {seat_no} 号麦位，复用")
                return client, int(seat_no)

        # 指定麦位被占（房间里有别的测试账号在麦上很常见）→ 自动挑一个空位
        if str(seat) in on_mic:
            taken = {int(s) for s in on_mic if s.isdigit()}
            free = next((n for n in range(1, 31) if n not in taken), None)
            if free is None:
                print("[recipient] 30 个麦位全满，无法造收礼人")
                client.close()
                return None, None
            print(f"[recipient] {seat} 号已被占用，改上 {free} 号")
            seat = free

        MicDomain(client).voice_up(rid, seat)
        time.sleep(1.5)             # 等房间侧广播，UI 才会出现头像

        after = {str(u.get("seat")): u.get("uid")
                 for u in (room.enter(rid).get("soundList") or [])}
        if str(seat) in after and after[str(seat)] == client.uid:
            print(f"[recipient] {email} 已上 {seat} 号麦位")
            return client, seat

        print(f"[recipient] 上麦未生效，当前麦上: {after}")
        client.close()
        return None, None
    except DeviceAccountError as e:
        raise                                   # 用错账号是脚本 bug，必须炸出来
    except Exception as e:
        print(f"[recipient] 造数异常: {e}")
        if client:
            client.close()
        return None, None


def clear_recipient(client, rid):
    """把造数账号下麦并退房。"""
    if client is None:
        return
    try:
        MicDomain(client).voice_down(rid)
        RoomDomain(client).leave(rid)
    except Exception:
        pass
    finally:
        client.close()


def charm_of(client, rid, seat):
    """读某麦位用户的魅力值（= 房间接口 soundList[].rank，就是 UI 上那个数字）。

    送礼后这个值应当按礼物价格增加，可用来做「接口侧」双轨断言。
    """
    try:
        for u in (RoomDomain(client).enter(rid).get("soundList") or []):
            if str(u.get("seat")) == str(seat):
                return int(u.get("rank") or 0)
    except Exception as e:
        print(f"[recipient] 读魅力值失败: {e}")
    return None
