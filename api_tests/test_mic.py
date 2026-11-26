"""test_mic.py — 麦位操作测试 — 上麦/下麦/锁麦/禁麦/开麦/关麦/踢下麦/邀请上麦"""

import pytest

from config import BASE_URL, TEST_ROOM
from utils.helpers import assert_code_ok

SEAT_DEFAULT = "3"


def _sendmsg(session, headers, uri, body: str):
    """sendmsg 接口通用封装"""
    url = f"{BASE_URL}/api/v1/room/action/sendmsg"
    resp = session.post(
        url,
        json={"rid": TEST_ROOM["ruid"], "uri": uri, "body": body},
        headers=headers,
    )
    return resp


class TestMicOnOff:
    """上麦 / 下麦"""

    def test_voice_up(self, session, headers, room):
        """上麦：voice_up → code=200"""
        resp = _sendmsg(session, headers, "voice_up", '{"seat":"3"}')
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)

    def test_voice_down(self, session, headers, room):
        """下麦：先上再下 → code=200"""
        # 上麦
        resp = _sendmsg(session, headers, "voice_up", '{"seat":"6"}')
        assert resp.status_code == 200

        # 下麦
        resp = _sendmsg(session, headers, "voice_down", '{"seat":"6"}')
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)

    def test_voice_up_down_full_cycle(self, session, headers, room):
        """完整上下麦循环：上麦→验证→下麦"""
        seat = "4"
        # 上麦
        resp = _sendmsg(session, headers, "voice_up", f'{{"seat":"{seat}"}}')
        assert resp.status_code == 200

        # 下麦
        resp = _sendmsg(session, headers, "voice_down", f'{{"seat":"{seat}"}}')
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)


class TestWheatBlockade:
    """锁麦 / 解锁"""

    @pytest.mark.parametrize("seat", ["1", "4", "8"])
    def test_lock_unlock_mic(self, session, headers, room, seat):
        """锁麦→解锁：bid=麦位号, status=1锁 0解锁 → 均返回 code=200"""
        url = f"{BASE_URL}/api/v1/room/action/wheatBlockadeSave"

        # 锁麦
        resp = session.post(
            url,
            json={"rid": TEST_ROOM["ruid"], "bid": seat, "status": "1"},
            headers=headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)

        # 解锁
        resp = session.post(
            url,
            json={"rid": TEST_ROOM["ruid"], "bid": seat, "status": "0"},
            headers=headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)


class TestMicMute:
    """禁麦 / 解禁"""

    def test_mute_mic(self, session, headers, room):
        """禁麦：uri=mic_muted, status=1 → code=200"""
        # 先上麦
        _sendmsg(session, headers, "voice_up", '{"seat":"5"}')

        resp = _sendmsg(session, headers, "mic_muted", '{"seat":"5","status":"1"}')
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)

        # 解禁
        resp = _sendmsg(session, headers, "mic_muted", '{"seat":"5","status":"2"}')
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)


class TestMicOpenClose:
    """开麦 / 关麦"""

    def test_mic_close_open(self, session, headers, room):
        """关麦再开麦：uri=voice_voiceClose, status=2关 1开"""
        # 先上麦
        _sendmsg(session, headers, "voice_up", f'{{"seat":"{SEAT_DEFAULT}"}}')

        # 关麦
        resp = _sendmsg(session, headers, "voice_voiceClose",
                        f'{{"tuid":"{TEST_ROOM["uid"]}","status":"2"}}')
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)

        # 开麦
        resp = _sendmsg(session, headers, "voice_voiceClose",
                        f'{{"tuid":"{TEST_ROOM["uid"]}","status":"1"}}')
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)


class TestMicInvite:
    """邀请上麦"""

    @pytest.mark.skip(reason="需要另一个在线用户在房间内才能验证邀请接收端")
    def test_invite_to_mic(self, session, headers, room):
        """邀请指定用户上 seat=3 麦位"""
        resp = _sendmsg(session, headers, "voice_invite",
                        '{"seat":"3","tuid":"1101293"}')
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)
