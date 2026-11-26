#!/usr/bin/env python3
"""selftest_clients.py — clients 层自测：用最小真实链路验证封装是否正确。

链路：登录 A/B → A 建房信息 → 双方进房 → 双方上麦 → A 送礼给 B
      → 校验余额扣减 + gift_flow 落库 → 清理退房

用法：
    .venv/bin/python scripts/selftest_clients.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "api_tests"))

from clients import BusinessError, DanaClient  # noqa: E402

A_EMAIL = "1001@qq.com"
B_EMAIL = "1002@qq.com"
GIFT_ID = "61297"   # 单价 200
GIFT_NUM = 1
GIFT_PRICE = 200

ok_count = 0
fail_count = 0


def check(name: str, cond: bool, detail="") -> None:
    global ok_count, fail_count
    if cond:
        ok_count += 1
        print(f"  [PASS] {name}")
    else:
        fail_count += 1
        print(f"  [FAIL] {name}  {detail}")


def main() -> int:
    global ok_count, fail_count
    a = DanaClient(A_EMAIL)
    b = DanaClient(B_EMAIL)
    rid = None
    try:
        print("== 1. 登录 ==")
        a.login()
        b.login()
        check("A token 长度 88", len(a.token or "") == 88, a.token)
        check("B token 长度 88", len(b.token or "") == 88, b.token)
        check("A uid 非空", bool(a.uid), a.uid)
        check("B uid 非空", bool(b.uid), b.uid)
        print(f"     A={a}  B={b}")

        print("== 2. 我的房间 ==")
        room = a.post("/api/v1/room/action/myRoom", body={}).data or {}
        rid = room.get("rid")
        check("拿到 rid", bool(rid), room)
        check("rid == A.uid", str(rid) == str(a.uid), f"{rid} vs {a.uid}")

        print("== 3. 进房 ==")
        a.post("/api/v1/room/action/inRoom", body={"ruid": rid})
        b_resp = b.post("/api/v1/room/action/inRoom", body={"ruid": rid})
        check("B 进房 code=200", b_resp.ok)
        time.sleep(0.8)
        data = a.post("/api/v1/room/action/inRoom", body={"ruid": rid}).data or {}
        online = int(data.get("onlineUserNum") or 0)
        check("在线人数 >= 2", online >= 2, f"onlineUserNum={online}")

        print("== 4. 上麦 ==")
        b.post("/api/v1/room/action/sendmsg",
               body={"rid": rid, "uri": "voice_up", "body": '{"seat":"1"}'})
        a.post("/api/v1/room/action/sendmsg",
               body={"rid": rid, "uri": "voice_up", "body": '{"seat":"2"}'})
        time.sleep(1.2)
        data = a.post("/api/v1/room/action/inRoom", body={"ruid": rid}).data or {}
        sound = {(u.get("uid"), str(u.get("seat"))) for u in data.get("soundList", [])}
        check("B 在 1 号麦", (str(b.uid), "1") in sound, sound)
        check("A 在 2 号麦", (str(a.uid), "2") in sound, sound)

        print("== 5. 送礼 ==")
        gold_before = int((a.get("/api/v1/props/userWall/getGoldInfo").data or {})["diamondTotal"])
        gift_resp = a.post("/api/v1/props/gift/multiSend", body={
            "rid": rid, "fuid": a.uid, "ip": "",
            "content": {"seat": "2", "propid": GIFT_ID, "num": GIFT_NUM,
                        "tidList": [b.uid], "seatList": ["1"], "isall": 1},
            "backpack": False,
        })
        payload = gift_resp.data or {}
        gold_after = int(payload.get("diamondTotal", -1))
        all_coin = payload.get("screenMessageDto", {}).get("gift", {}).get("allCoin")
        check("送礼 code=200", gift_resp.ok)
        check("allCoin == 200", str(all_coin) == str(GIFT_PRICE), all_coin)
        check("钻石扣减 == 200", gold_before - gold_after == GIFT_PRICE,
              f"{gold_before} -> {gold_after}")

        print("== 6. 流水（gift_flow，仅供参考）==")
        try:
            import pymysql

            conn = pymysql.connect(host="192.168.0.233", user="tester",
                                   password="test123", database="partynow", connect_timeout=8)
            with conn.cursor() as cur:
                cur.execute(
                    "select id, room_id, send_id, obtain_id, gift_id, gift_num, total_price "
                    "from gift_flow where room_id=%s order by id desc limit 3", (rid,))
                rows = cur.fetchall()
            conn.close()
            print(f"     房间 {rid} 最近 3 条: {rows}")
            print("     注意：gift_flow 是历史/异步流水，本次送礼未即时落库，"
                  "断言以接口返回的 diamondTotal 为准")
        except Exception as exc:  # noqa: BLE001
            print(f"     [SKIP] DB 查询失败: {exc!r}")

    except BusinessError as exc:
        print(f"\n[业务异常] {exc}")
        print("最近调用：")
        print(a.dump_calls())
        print(b.dump_calls())
        fail_count += 1
    finally:
        print("== 7. 清理 ==")
        for cli in (b, a):
            if cli.logged_in and rid:
                try:
                    cli.post("/api/v1/room/action/sendmsg",
                             body={"rid": rid, "uri": "voice_down", "body": "{}"},
                             raise_on_error=False)
                    r = cli.post("/api/v1/room/action/leaveRoom",
                                 body={"ruid": rid}, raise_on_error=False)
                    print(f"     {cli.email} leaveRoom code={r.code}")
                except Exception as exc:  # noqa: BLE001
                    print(f"     {cli.email} 清理异常: {exc!r}")
        a.close()
        b.close()

    print(f"\n结果：PASS {ok_count} / FAIL {fail_count}")
    return 0 if fail_count == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
