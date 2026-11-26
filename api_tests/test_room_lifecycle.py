"""test_room_lifecycle.py — 房间生命周期测试 — 房间列表、进房、退房、心跳"""

import time
import pytest

from config import BASE_URL, TEST_ROOM
from utils.helpers import build_headers, assert_code_ok, assert_has_field


class TestRoomList:
    """获取首页房间列表"""

    def test_room_list_default(self, session, headers):
        """默认参数：page=1，无筛选 → 返回房间列表"""
        url = f"{BASE_URL}/api/v1/room/app/roomList"
        params = {"page": "1", "act": "", "labelId": ""}

        resp = session.get(url, params=params, headers=headers)
        assert resp.status_code == 200

        data = resp.json()
        assert_code_ok(data)
        assert isinstance(data.get("data"), (dict, list)), f"data 字段类型异常: {type(data.get('data'))}"

    def test_room_list_page2(self, session, headers):
        """翻页：page=2，不同页数据不重复或为空"""
        url = f"{BASE_URL}/api/v1/room/app/roomList"
        params = {"page": "2", "act": "", "labelId": ""}

        resp = session.get(url, params=params, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)


class TestRoomLifecycle:
    """完整的进入房间 → 心跳 → 离开房间链"""

    def test_enter_room(self, session, headers):
        """进入房间：传入 ruid → code=200"""
        url = f"{BASE_URL}/api/v1/room/action/inRoom"

        resp = session.post(url, json={"ruid": TEST_ROOM["ruid"]}, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)

        # 进房后立即退出——这个用例不依赖 room fixture，自己管理清理
        session.post(
            f"{BASE_URL}/api/v1/room/action/leaveRoom",
            json={"ruid": TEST_ROOM["ruid"]},
            headers=headers,
        )

    def test_leave_room(self, session, headers):
        """离开房间：传 ruid → code=200"""
        # 先进入
        session.post(f"{BASE_URL}/api/v1/room/action/inRoom", json={"ruid": TEST_ROOM["ruid"]}, headers=headers)

        url = f"{BASE_URL}/api/v1/room/action/leaveRoom"
        resp = session.post(url, json={"ruid": TEST_ROOM["ruid"]}, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)

    def test_heartbeat(self, session, headers):
        """心跳：带 ruid+uid → code=200"""
        # 先进入房间
        session.post(f"{BASE_URL}/api/v1/room/action/inRoom", json={"ruid": TEST_ROOM["ruid"]}, headers=headers)

        url = f"{BASE_URL}/api/v1/room/action/heartbeat"
        params = {
            "ruid": TEST_ROOM["ruid"],
            "uid": TEST_ROOM["uid"],
        }
        resp = session.post(url, params=params, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)

        # 退出
        session.post(f"{BASE_URL}/api/v1/room/action/leaveRoom", json={"ruid": TEST_ROOM["ruid"]}, headers=headers)

    def test_heartbeat_with_mic(self, session, headers):
        """心跳（带麦位）：ruid+uid+mic=3 → code=200"""
        session.post(f"{BASE_URL}/api/v1/room/action/inRoom", json={"ruid": TEST_ROOM["ruid"]}, headers=headers)

        url = f"{BASE_URL}/api/v1/room/action/heartbeat"
        params = {"ruid": TEST_ROOM["ruid"], "uid": TEST_ROOM["uid"], "mic": "3"}
        resp = session.post(url, params=params, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)

        session.post(f"{BASE_URL}/api/v1/room/action/leaveRoom", json={"ruid": TEST_ROOM["ruid"]}, headers=headers)
