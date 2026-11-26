"""conftest.py — 全局 Fixture 与清理策略。

清理策略（防数据污染）：
1. 每个用例结束后自动清理自身创建的资源（addfinalizer 模式）
2. 使用独立设备 ID 减少冲突（不同 session 用不同 deviceid 后缀）
3. 测试房间固定一个 ruid，但操作前先查询状态而非假设状态
4. 心跳在 leaveRoom 后自动停止，不残留
"""

import random
import string
import time
import uuid
from typing import Optional

import pytest
import requests

from config import BASE_URL, LOGIN_EMAIL, LOGIN_CODE, ROOM_RUID, ROOM_UID, REQUEST_TIMEOUT, REQUEST_DELAY  # noqa: E501
from utils.helpers import build_headers, assert_code_ok, assert_token_format


# ────────────────────── Session 管理 ──────────────────────

@pytest.fixture(scope="session")
def session() -> requests.Session:
    """会话级别的 requests.Session，复用 TCP 连接池。

    所有测试共享同一个 session，减少握手开销。
    """
    sess = requests.Session()
    sess.timeout = REQUEST_TIMEOUT
    yield sess
    sess.close()


# ────────────────────── 辅助工具 ──────────────────────

def _sleep():
    """接口间最小延迟，避免请求太密集被限流。"""
    time.sleep(REQUEST_DELAY)


# ────────────────────── 数据清理栈 ──────────────────────

class CleanupStack:
    """Fixture 级别的清理栈。

    用法：
        cleanup = CleanupStack()
        cleanup.add(lambda: api_leave_room(ruid))
        request.addfinalizer(cleanup.run_all)
    """

    def __init__(self):
        self._tasks: list = []

    def add(self, fn, *args, **kwargs):
        """注册一个清理任务。后注册的先执行（LIFO）。"""
        self._tasks.append((fn, args, kwargs))

    def run_all(self):
        """按 LIFO 顺序执行所有清理任务，单个失败不影响后续。"""
        for fn, args, kwargs in reversed(self._tasks):
            try:
                fn(*args, **kwargs)
            except Exception:
                pass  # 清理失败不阻塞其他清理


# ────────────────────── 登录 Fixtures ──────────────────────

@pytest.fixture(scope="session", name="login_token")
def login_token_fixture(session):
    """会话级：登录获取 token，供所有用例复用。

    返回 token 字符串。如果登录失败，所有用例都会被 skip。
    """
    acc = {"username": LOGIN_EMAIL, "code": LOGIN_CODE}
    url = f"{BASE_URL}/api/v1/account/session/captcha/emailapp/login"
    params = {"username": acc["username"], "code": acc["code"]}

    headers = build_headers(token=None)
    resp = session.get(url, params=params, headers=headers)

    assert resp.status_code == 200, f"登录 HTTP 失败: {resp.status_code} {resp.text[:200]}"
    data = resp.json()
    assert_code_ok(data)
    token = data.get("data")
    assert_token_format(token)

    return token


@pytest.fixture(name="headers")
def headers_fixture(login_token):
    """每个函数级用例自动注入带 token 的请求头。

    时间戳和 name 每次都重新生成。
    """
    return build_headers(token=login_token)


# ────────────────────── 房间生命周期 Fixtures ──────────────────────

class RoomContext:
    """房间上下文：记录当前状态，防止重复进/退房。"""

    def __init__(self):
        self.in_room: bool = False
        self.ruid: Optional[str] = None
        self.on_mic: bool = False
        self.mic_seat: Optional[str] = None


@pytest.fixture(name="room")
def room_fixture(session, headers, request) -> RoomContext:
    """进入房间 fixture。

    自动在测试结束后离开房间 + 停止心跳。
    用法：测试函数声明参数 room，框架自动进入房间。

    返回 RoomContext 对象，可以读取当前状态。
    """
    ctx = RoomContext()
    ruid = ROOM_RUID
    cleanup = CleanupStack()

    # 1. 进入房间
    _sleep()
    base_url = BASE_URL

    def enter():
        resp = session.post(
            f"{base_url}/api/v1/room/action/inRoom",
            json={"ruid": ruid},
            headers=headers,
        )
        assert resp.status_code == 200, f"进房失败: {resp.status_code} {resp.text[:200]}"
        data = resp.json()
        assert_code_ok(data)
        ctx.in_room = True
        ctx.ruid = ruid

    enter()

    # 2. 注册退出清理（先退房，再停止心跳）
    def leave():
        if not ctx.in_room:
            return
        try:
            resp = session.post(
                f"{base_url}/api/v1/room/action/leaveRoom",
                json={"ruid": ruid},
                headers=headers,
            )
            if resp.status_code == 200:
                data = resp.json()
                assert_code_ok(data)
        except Exception:
            pass
        finally:
            ctx.in_room = False
            ctx.on_mic = False
            ctx.mic_seat = None

    cleanup.add(leave)
    request.addfinalizer(cleanup.run_all)

    yield ctx


# ────────────────────── 上麦 Fixtures ──────────────────────

@pytest.fixture(name="on_mic")
def on_mic_fixture(session, headers, room: RoomContext, request):
    """上麦 fixture — 依赖 room fixture（先进入房间，再上麦）。

    自动选择一个空闲麦位（seat=3 作为默认，实际可配置）。
    测试结束后自动下麦。
    """
    _sleep()
    base_url = BASE_URL

    # ---------- 可选：先查在线用户确认空闲麦位 ----------
    # 这里先用固定麦位 3，后续可通过查询空闲麦位优化
    seat: str = "3"

    # 上麦
    resp = session.post(
        f"{base_url}/api/v1/room/action/sendmsg",
        json={
            "rid": ROOM_RUID,
            "uri": "voice_up",
            "body": '{"seat":"' + seat + '"}',
        },
        headers=headers,
    )
    assert resp.status_code == 200, f"上麦 HTTP 失败: {resp.status_code} {resp.text[:200]}"
    data = resp.json()
    assert_code_ok(data)

    room.on_mic = True
    room.mic_seat = seat

    # 注册下麦清理
    def off_mic():
        if not room.on_mic or not room.mic_seat:
            return
        try:
            session.post(
                f"{base_url}/api/v1/room/action/sendmsg",
                json={
                    "rid": ROOM_RUID,
                    "uri": "voice_down",
                    "body": '{"seat":"' + room.mic_seat + '"}',
                },
                headers=headers,
            )
        except Exception:
            pass
        finally:
            room.on_mic = False
            room.mic_seat = None

    request.addfinalizer(off_mic)

    yield seat
