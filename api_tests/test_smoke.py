"""test_smoke.py — 冒烟测试 — 核心业务链一镜到底

pytest -m smoke 单独运行，覆盖：
登录 → 进房 → 上麦 → 送礼 → 查用户 → 下麦 → 退房
"""

import time
import pytest

from config import BASE_URL, TEST_ACCOUNTS, TEST_ROOM
from utils.helpers import build_headers, assert_code_ok, assert_token_format


class TestSmokeHostFlow:
    """房主完整操作链路"""

    @pytest.mark.smoke
    def test_full_host_flow(self, session):
        """端到端：登录→进房→上麦→锁麦→禁麦→送礼→查在线→切布局→发红包→下麦→退房"""
        headers = build_headers(token=None)

        # ── 1. 登录 ──
        acc = TEST_ACCOUNTS["host"]
        resp = session.get(
            f"{BASE_URL}/api/v1/account/session/captcha/emailapp/login",
            params={"username": acc["username"], "code": acc["code"]},
            headers=headers,
        )
        assert resp.status_code == 200, f"login failed: {resp.status_code}"
        login_data = resp.json()
        assert_code_ok(login_data)
        token = login_data["data"]
        assert_token_format(token)

        headers = build_headers(token=token)
        ruid = TEST_ROOM["ruid"]
        uid = TEST_ROOM["uid"]

        # ── 2. 进入房间 ──
        resp = session.post(f"{BASE_URL}/api/v1/room/action/inRoom",
                            json={"ruid": ruid}, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())
        time.sleep(0.3)

        # ── 3. 上麦（seat=3） ──
        resp = session.post(f"{BASE_URL}/api/v1/room/action/sendmsg",
                            json={"rid": ruid, "uri": "voice_up", "body": '{"seat":"3"}'},
                            headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())
        time.sleep(0.3)

        # ── 4. 锁麦 seat=6 ──
        resp = session.post(f"{BASE_URL}/api/v1/room/action/wheatBlockadeSave",
                            json={"rid": ruid, "bid": "6", "status": "1"}, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())
        time.sleep(0.3)

        # ── 5. 禁麦 seat=3（先禁后解） ──
        resp = session.post(f"{BASE_URL}/api/v1/room/action/sendmsg",
                            json={"rid": ruid, "uri": "mic_muted",
                                  "body": '{"seat":"3","status":"1"}'},
                            headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())
        time.sleep(0.2)
        # 解禁
        session.post(f"{BASE_URL}/api/v1/room/action/sendmsg",
                     json={"rid": ruid, "uri": "mic_muted",
                           "body": '{"seat":"3","status":"2"}'},
                     headers=headers)
        time.sleep(0.3)

        # ── 6. 送礼（全麦） ──
        resp = session.post(f"{BASE_URL}/api/v1/props/gift/multiSend",
                            json={
                                "rid": ruid, "fuid": uid, "ip": "",
                                "content": {"seat": "8", "propid": "61197", "num": 1,
                                            "tidList": ["1101293"], "seatList": ["3"],
                                            "isall": 1},
                                "backpack": False,
                            }, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())
        time.sleep(0.3)

        # ── 7. 查在线用户 ──
        resp = session.post(f"{BASE_URL}/api/v1/room/action/onlineUserV3",
                            json={"ruid": ruid, "needPage": True, "pageSize": 10,
                                  "page": 1, "score": ""}, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())
        time.sleep(0.3)

        # ── 8. 切换麦位布局 15 → 20 ──
        for seats in ("15", "20"):
            resp = session.post(f"{BASE_URL}/api/v1/room/action/setRoomProperty",
                                json={"ruid": ruid, "val": seats, "key": "seat_layout"},
                                headers=headers)
            assert resp.status_code == 200
            assert_code_ok(resp.json())
            time.sleep(0.3)

        # ── 9. 发红包 ──
        resp = session.post(f"{BASE_URL}/api/v1/room/redPacket/sendRedPacket",
                            json={"rid": ruid, "redPacketCoins": 320, "redPacketNum": 1,
                                  "blessing": "", "redPacketType": "ROOM"},
                            headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())
        time.sleep(0.3)

        # ── 10. 设置背景 ──
        resp = session.post(f"{BASE_URL}/api/v1/room/background/setBackground",
                            json={"rid": ruid, "type": 1, "id": 2366}, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())
        time.sleep(0.3)

        # ── 11. 解锁 seat=6 ──
        resp = session.post(f"{BASE_URL}/api/v1/room/action/wheatBlockadeSave",
                            json={"rid": ruid, "bid": "6", "status": "0"}, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())
        time.sleep(0.3)

        # ── 12. 下麦 seat=3 ──
        resp = session.post(f"{BASE_URL}/api/v1/room/action/sendmsg",
                            json={"rid": ruid, "uri": "voice_down",
                                  "body": '{"seat":"3"}'},
                            headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())
        time.sleep(0.3)

        # ── 13. 退房 ──
        resp = session.post(f"{BASE_URL}/api/v1/room/action/leaveRoom",
                            json={"ruid": ruid}, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())
