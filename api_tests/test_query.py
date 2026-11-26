"""test_query.py — 房间内查询测试 — 在线用户、在线用户(未上麦)、排行榜、钱包、红包配置"""

import pytest

from config import BASE_URL, TEST_ROOM
from utils.helpers import assert_code_ok, assert_has_field


class TestOnlineUsers:
    """在线用户查询"""

    def test_online_user_v3(self, session, headers, room):
        """查房间在线用户列表：分页参数 → 返回列表"""
        url = f"{BASE_URL}/api/v1/room/action/onlineUserV3"

        payload = {
            "ruid": TEST_ROOM["ruid"],
            "needPage": True,
            "pageSize": 10,
            "page": 1,
            "score": "",
        }
        resp = session.post(url, json=payload, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)

        # data 应为 dict 或 list
        result = data.get("data")
        assert result is not None, "data 字段缺失"

    def test_online_user_v3_page2(self, session, headers, room):
        """翻页查在线用户"""
        url = f"{BASE_URL}/api/v1/room/action/onlineUserV3"

        payload = {
            "ruid": TEST_ROOM["ruid"],
            "needPage": True,
            "pageSize": 10,
            "page": 2,
            "score": "",
        }
        resp = session.post(url, json=payload, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)

    def test_get_online_user_not_on_mic(self, session, headers, room):
        """查未上麦用户列表——用于邀请上麦"""
        url = f"{BASE_URL}/api/v1/room/action/getOnlineUserNotOnMic"

        payload = {
            "ruid": TEST_ROOM["ruid"],
            "needPage": True,
            "pageSize": 30,
            "page": 1,
        }
        resp = session.post(url, json=payload, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)

        result = data.get("data")
        assert result is not None


class TestWealthRank:
    """房间排行榜"""

    def test_wealth_rank(self, session, headers, room):
        """按天获取财富排行榜"""
        url = f"{BASE_URL}/api/v1/props/rank/getWealthRankByDay"

        params = {"limit": "19", "rid": TEST_ROOM["ruid"]}
        resp = session.get(url, params=params, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)


class TestGoldInfo:
    """钱包余额"""

    def test_gold_info(self, session, headers):
        """获取钱包余额：不需要进入房间也能调"""
        url = f"{BASE_URL}/api/v1/props/userWall/getGoldInfo"

        resp = session.get(url, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)


class TestRedPacketConfig:
    """红包配置查询"""

    def test_get_send_red_packet_desc(self, session, headers, room):
        """获取房间红包配置"""
        url = f"{BASE_URL}/api/v1/room/redPacket/getSendRedPacketDesc"

        payload = {"redPacketType": "ROOM"}
        resp = session.post(url, json=payload, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)
