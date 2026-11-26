"""test_actions.py — 房间内写操作测试 — 送礼、发红包、切换麦位、背景图获取与设置"""

import time
import pytest

from config import BASE_URL, TEST_ROOM
from utils.helpers import assert_code_ok


def _sendmsg(session, headers, uri, body: str):
    """sendmsg 封装"""
    url = f"{BASE_URL}/api/v1/room/action/sendmsg"
    return session.post(url, json={"rid": TEST_ROOM["ruid"], "uri": uri, "body": body}, headers=headers)


class TestSendGift:
    """送礼"""

    def test_send_gift_all_mic(self, session, headers, room, on_mic):
        """全麦送礼：isall=1 → code=200"""
        url = f"{BASE_URL}/api/v1/props/gift/multiSend"

        payload = {
            "rid": TEST_ROOM["ruid"],
            "fuid": TEST_ROOM["uid"],
            "ip": "",
            "content": {
                "seat": "8",
                "propid": "61197",
                "num": 1,
                "tidList": ["1101293"],
                "seatList": ["3"],
                "isall": 1,
            },
            "backpack": False,
        }
        resp = session.post(url, json=payload, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)

    def test_send_gift_to_seat(self, session, headers, room):
        """指定麦位送礼：isall=0 → code=200"""
        url = f"{BASE_URL}/api/v1/props/gift/multiSend"

        payload = {
            "rid": TEST_ROOM["ruid"],
            "fuid": TEST_ROOM["uid"],
            "ip": "",
            "content": {
                "seat": "8",
                "propid": "61197",
                "num": 1,
                "tidList": [],
                "seatList": ["3"],
                "isall": 0,
            },
            "backpack": False,
        }
        resp = session.post(url, json=payload, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)


class TestRedPacket:
    """发红包"""

    def test_send_red_packet(self, session, headers, room):
        """发房间红包：金额320，数量1，类型ROOM → code=200"""
        url = f"{BASE_URL}/api/v1/room/redPacket/sendRedPacket"

        payload = {
            "rid": TEST_ROOM["ruid"],
            "redPacketCoins": 320,
            "redPacketNum": 1,
            "blessing": "",
            "redPacketType": "ROOM",
        }
        resp = session.post(url, json=payload, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)


class TestSeatLayout:
    """切换麦位布局"""

    @pytest.mark.parametrize("seats", ["20", "15", "10", "30"])
    def test_set_seat_layout(self, session, headers, room, seats):
        """切换麦位布局：val=10/15/20/30"""
        url = f"{BASE_URL}/api/v1/room/action/setRoomProperty"

        payload = {
            "ruid": TEST_ROOM["ruid"],
            "val": seats,
            "key": "seat_layout",
        }
        resp = session.post(url, json=payload, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)

        # 切换后等一小段再切回默认 20，避免影响后续测试
        time.sleep(0.5)
        session.post(
            url,
            json={"ruid": TEST_ROOM["ruid"], "val": "20", "key": "seat_layout"},
            headers=headers,
        )


class TestBackground:
    """背景图 — 获取与设置"""

    def test_get_official_background_list(self, session, headers, room):
        """获取官方背景图列表"""
        url = f"{BASE_URL}/api/v1/room/background/getOfficialBackgroundList"

        resp = session.post(url, json={"rid": TEST_ROOM["ruid"]}, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)

    def test_get_my_background_list(self, session, headers, room):
        """获取自定义背景图列表"""
        url = f"{BASE_URL}/api/v1/room/background/getMyBackgroundList"

        resp = session.post(url, json={"rid": TEST_ROOM["ruid"]}, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)

    def test_set_background_official(self, session, headers, room):
        """设置官方背景：type=1, id=2366 → code=200"""
        url = f"{BASE_URL}/api/v1/room/background/setBackground"

        payload = {"rid": TEST_ROOM["ruid"], "type": 1, "id": 2366}
        resp = session.post(url, json=payload, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)
