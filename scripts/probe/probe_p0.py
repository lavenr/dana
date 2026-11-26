#!/usr/bin/env python3
"""
probe_p0.py — P0 契约探针（一次性脚本，跑完即弃）

用途：验证 docs/02-P0接口契约表.md 第 9 节中的 5 条待确认项。

  P1  voice_voiceClose 的 status=1/2 语义
  P2  setRoomAdmin 的 role 取值（需要目标用户在房内）
  P5  token 失效错误码
  P6  余额不足错误码
  P7  心跳停止后多久判定离线
  P8  giftConfig.configs[].combo 字段含义

用法：
    .venv/bin/python scripts/probe/probe_p0.py            # 全部
    .venv/bin/python scripts/probe/probe_p0.py --only P5   # 只跑某几项

产出：reports/probe_p0_<时间戳>.json + 控制台摘要
"""
from __future__ import annotations

import argparse
import json
import random
import string
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

BASE = "http://192.168.0.233:9000"
HOST = "192.168.0.233:9000"
CODE = "123456"
UA = "Dart/3.10 (dart:io)"
DEVICE_NAME = (
    "brand=Infinix&hardware=qcom&model=Infinix X620&version=Android8.1.0"
    "&host=bqbot4&product=Q6361&hardware=qcom&bootloader=u"
)
ROOT = Path(__file__).resolve().parents[2]
REPORT_DIR = ROOT / "reports"
TIMEOUT = 15


def _hex32() -> str:
    return "".join(random.choices(string.hexdigits.lower()[:16], k=32))


class Client:
    """最小 HTTP 客户端，只做探针需要的事。"""

    def __init__(self, email: str, deviceid: str):
        self.email = email
        self.deviceid = deviceid
        self.token: str | None = None
        self.uid: str | None = None
        self.s = requests.Session()

    # ---------- 基础 ----------
    def _headers(self) -> dict:
        h = {
            "user-agent": UA,
            "network": "wifi",
            "deviceid": self.deviceid,
            "isemulator": "false",
            "time": str(int(time.time() * 1000)),
            "locale": "zh_CN",
            "content-type": "application/json",
            "root": "false",
            "platform": "Android",
            "platform_ver": "27",
            "timezone": "CST",
            "devicename": DEVICE_NAME,
            "ver": "1.0.70",
            "firstinstalltime": "1792463812287",
            "host": HOST,
            "isvpn": "false",
            "privateid": "",
            "memory": "5.6025390625",
            "languagecode": "en",
        }
        if self.token:
            h["token"] = self.token
        return h

    def call(self, method: str, path: str, *, params=None, body=None) -> dict:
        url = BASE + path
        kwargs = {"headers": self._headers(), "timeout": TIMEOUT}
        if params:
            kwargs["params"] = params
        if body is not None:
            kwargs["json"] = body
        try:
            r = self.s.request(method, url, **kwargs)
        except Exception as e:  # noqa: BLE001
            return {"code": "EXC", "msg": repr(e), "data": None, "http": None}
        out = {"http": r.status_code}
        try:
            out.update(r.json())
        except Exception:  # noqa: BLE001
            out.update({"code": "NONJSON", "msg": r.text[:200], "data": None})
        return out

    # ---------- 业务 ----------
    def login(self) -> dict:
        self.call("GET", "/api/v1/account/session/captcha/emailapp/send",
                  params={"username": self.email})
        r = self.call("GET", "/api/v1/account/session/captcha/emailapp/login",
                      params={"username": self.email, "code": CODE})
        if r.get("code") == 200 and isinstance(r.get("data"), str):
            self.token = r["data"]
        return r

    def user_info(self) -> dict:
        return self.call("POST", "/api/v1/account/user/getUserInfo", body={})

    def gold(self) -> dict:
        return self.call("GET", "/api/v1/props/userWall/getGoldInfo")

    def my_room(self) -> dict:
        return self.call("POST", "/api/v1/room/action/myRoom", body={})

    def in_room(self, ruid: str) -> dict:
        return self.call("POST", "/api/v1/room/action/inRoom", body={"ruid": ruid})

    def leave_room(self, ruid: str) -> dict:
        return self.call("POST", "/api/v1/room/action/leaveRoom", body={"ruid": ruid})

    def sendmsg(self, rid: str, uri: str, payload: dict) -> dict:
        return self.call("POST", "/api/v1/room/action/sendmsg",
                         body={"rid": rid, "uri": uri, "body": json.dumps(payload)})

    def heartbeat(self, ruid: str, mic: str | None = None) -> dict:
        p = {"ruid": ruid, "uid": self.uid}
        if mic:
            p["mic"] = mic
        return self.call("POST", "/api/v1/room/action/heartbeat", params=p, body={})

    def set_admin(self, rid: str, uid: str, role: str) -> dict:
        return self.call("POST", "/api/v1/room/roomAdmin/setRoomAdmin",
                         body={"rid": rid, "uid": uid, "role": role})

    def gift_config(self, version: str = "0") -> dict:
        return self.call("POST", "/api/v1/props/giftConfig/update/v4",
                         body={"giftConfigVersion": version})

    def send_gift(self, rid: str, propid: str, num: int, tid: str,
                  seat: str = "", tseat: str = "") -> dict:
        return self.call("POST", "/api/v1/props/gift/multiSend", body={
            "rid": rid, "fuid": self.uid, "ip": "",
            "content": {"seat": seat, "propid": propid, "num": num,
                        "tidList": [tid], "seatList": [tseat], "isall": 1},
            "backpack": False,
        })


# --------------------------------------------------------------------------
# 探针
# --------------------------------------------------------------------------
results: list[dict] = []


def record(pid: str, name: str, ok: bool, detail) -> None:
    results.append({"id": pid, "name": name, "ok": ok, "detail": detail})
    flag = "OK " if ok else "FAIL"
    print(f"[{flag}] {pid} {name}")
    print("       " + json.dumps(detail, ensure_ascii=False)[:600])


def p5_token_invalid(acc: Client) -> None:
    """同账号登录两次，用旧 token 请求，捕获失效码。"""
    print("\n=== P5 token 失效码 ===")
    first = acc.login()
    old_token = acc.token
    if not old_token:
        record("P5", "token 失效码", False, {"login": first})
        return
    acc.call("POST", "/api/v1/account/user/getUserInfo", body={})  # 先确认旧 token 可用
    # 第二次登录会挤掉旧 token
    acc.login()
    new_token = acc.token
    saved, acc.token = acc.token, old_token
    r = acc.call("GET", "/api/v1/props/userWall/getGoldInfo")
    acc.token = saved
    record("P5", "Token 失效错误码", r.get("code") not in (200,),
           {"old_token_prefix": old_token[:12], "new_token_prefix": (new_token or "")[:12],
            "old_token_resp": r})


def p2_set_admin(a: Client, b: Client, a_room: str) -> dict:
    """A 是房主，B 在房内，A 尝试把 B 设为管理员（role 1/2/3）。"""
    print("\n=== P2 setRoomAdmin role 取值 ===")
    b.in_room(a_room)
    time.sleep(0.6)
    out = {}
    for role in ("1", "2", "3"):
        r = a.set_admin(a_room, b.uid, role)
        out[role] = {"code": r.get("code"), "data": r.get("data"), "msg": r.get("msg")}
        print(f"  role={role} -> code={r.get('code')} data={r.get('data')} msg={r.get('msg')}")
    ok = any(v["data"] is True for v in out.values())
    record("P2", "setRoomAdmin role 取值", ok, out)
    return out


def p1_voice_close(a: Client, b: Client, a_room: str) -> dict:
    """B 上麦，A 对 B 执行 voice_voiceClose status=1/2，观察 inRoom 状态。"""
    print("\n=== P1 voice_voiceClose 语义 ===")
    b.in_room(a_room)
    b.sendmsg(a_room, "voice_up", {"seat": "1"})
    time.sleep(1.2)
    # 用 A 的视角看房间里 B 的状态
    before = a.in_room(a_room).get("data") or {}
    sound_before = [(u.get("uid"), u.get("seat")) for u in before.get("soundList", [])]

    s1 = a.sendmsg(a_room, "voice_voiceClose", {"tuid": b.uid, "status": "1"})
    time.sleep(1.0)
    mid = a.in_room(a_room).get("data") or {}
    sound_mid = [(u.get("uid"), u.get("seat")) for u in mid.get("soundList", [])]

    s2 = a.sendmsg(a_room, "voice_voiceClose", {"tuid": b.uid, "status": "2"})
    time.sleep(1.0)
    after = a.in_room(a_room).get("data") or {}
    sound_after = [(u.get("uid"), u.get("seat")) for u in after.get("soundList", [])]

    detail = {
        "soundList_before": sound_before,
        "after_status_1": {"resp": s1, "soundList": sound_mid},
        "after_status_2": {"resp": s2, "soundList": sound_after},
        "note": "soundList 若不变，说明关麦不影响麦位，需要用 DB 或音频状态判断",
    }
    record("P1", "voice_voiceClose status 1/2", True, detail)
    return detail


def p6_balance_insufficient(c: Client, host: Client, host_room: str) -> None:
    """用低余额账号在房主房间里送礼，先小额成功，再大额触发余额不足。"""
    print("\n=== P6 余额不足错误码 ===")
    g = c.gold()
    diamond = ((g.get("data") or {}).get("diamondTotal"))
    print(f"  账号 {c.email} diamondTotal={diamond}")
    c.in_room(host_room)
    time.sleep(0.8)
    # 1. 小额（200），应该成功
    small = c.send_gift(host_room, "61145", 1, host.uid)
    # 2. 大额（155400），超过余额，应该失败
    big = c.send_gift(host_room, "61145", 777, host.uid)
    detail = {
        "email": c.email, "diamondTotal_before": diamond,
        "small_200": {"code": small.get("code"), "msg": small.get("msg")},
        "big_155400": {"code": big.get("code"), "msg": big.get("msg"),
                       "error": big.get("error"), "path": big.get("path")},
    }
    low_balance = big.get("code") not in (200,)
    record("P6", "余额不足错误码", low_balance, detail)


def p7_offline(a: Client, b: Client, a_room: str) -> None:
    """B 进房后停止心跳，A 侧轮询 onlineUserNum，直到 B 消失。"""
    print("\n=== P7 心跳停止后判定离线时长 ===")
    b.in_room(a_room)
    time.sleep(1.0)
    start_num = (a.in_room(a_room).get("data") or {}).get("onlineUserNum")
    print(f"  初始 onlineUserNum={start_num}")
    timeline = []
    t0 = time.time()
    while time.time() - t0 < 240:  # 最多等 4 分钟
        waited = round(time.time() - t0, 1)
        data = a.in_room(a_room).get("data") or {}
        num = data.get("onlineUserNum")
        uids = [u.get("uid") for u in data.get("soundList", [])]
        timeline.append({"t": waited, "onlineUserNum": num, "on_mic": uids})
        print(f"  t={waited:6.1f}s onlineUserNum={num}")
        if str(num) == "1" or (num and int(num) <= 1):
            break
        time.sleep(20)
    time.sleep(0.5)
    record("P7", "心跳停止判定离线", len(timeline) > 1, {"timeline": timeline})


def p8_combo_field(a: Client) -> None:
    """拉礼物配置，统计 combo 字段取值，判断是否表示'支持连击'。"""
    print("\n=== P8 礼物 combo 字段 ===")
    r = a.gift_config("0")
    data = r.get("data") or {}
    configs = data.get("configs") or []
    if not configs:
        r = a.call("POST", "/api/v1/props/giftConfig/getAllGiftConfig",
                   body={"giftConfigVersion": "0"})
        data = r.get("data") or {}
        configs = data.get("configs") or []
    combos = {}
    for g in configs:
        c = str(g.get("combo"))
        combos[c] = combos.get(c, 0) + 1
    sample = [{"id": g.get("id"), "title": g.get("title"),
               "price": g.get("price"), "combo": g.get("combo")}
              for g in configs if str(g.get("combo")) not in ("0", "None")][:5]
    record("P8", "礼物 combo 字段分布", bool(configs),
           {"count": len(configs), "combo_dist": combos,
            "version": data.get("giftConfigVersion"), "combo_nonzero_sample": sample})


# --------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="", help="逗号分隔，如 P1,P5")
    args = ap.parse_args()
    only = {x.strip().upper() for x in args.only.split(",") if x.strip()}

    def want(pid: str) -> bool:
        return not only or pid in only

    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    a = Client("1001@qq.com", "19e8b63c0c105703")
    b = Client("1002@qq.com", "a1b2c3d4e5f60718")
    poor = Client("1090@qq.com", "0f1e2d3c4b5a6978")

    print("== 登录 ==")
    ra = a.login()
    print("  A(1001)", ra.get("code"), "token_len=", len(a.token or ""))
    rb = b.login()
    print("  B(1002)", rb.get("code"), "token_len=", len(b.token or ""))
    if want("P6"):
        rp = poor.login()
        print("  C(1090)", rp.get("code"), "token_len=", len(poor.token or ""))
    for cli in (a, b, poor):
        if not cli.token:
            continue
        info = cli.user_info().get("data") or {}
        cli.uid = info.get("uid")
        print(f"  {cli.email} uid={cli.uid} nickname={info.get('nickname')}")
    if not (a.token and b.token and a.uid and b.uid):
        print("登录失败，终止")
        return 1

    a_room = (a.my_room().get("data") or {}).get("rid") or a.uid
    print(f"  A 的房间 rid={a_room}")

    try:
        if want("P5"):
            p5_token_invalid(a)
        if want("P8"):
            p8_combo_field(a)

        # P6 用低余额账号在 A 的房间里试探
        if want("P6"):
            p6_balance_insufficient(poor, a, a_room)

        if want("P1") or want("P2") or want("P7"):
            a.in_room(a_room)
        if want("P1"):
            p1_voice_close(a, b, a_room)
        if want("P2"):
            p2_set_admin(a, b, a_room)
        if want("P7"):
            p7_offline(a, b, a_room)
    finally:
        print("\n== 清理 ==")
        for cli in (a, b, poor):
            if not cli.token:
                continue
            try:
                r = cli.leave_room(a_room)
                print(f"  {cli.email} leaveRoom -> {r.get('code')} {r.get('data')}")
            except Exception as e:  # noqa: BLE001
                print(f"  {cli.email} leaveRoom 异常: {e}")

    out = REPORT_DIR / f"probe_p0_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n报告: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
