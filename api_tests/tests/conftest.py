"""conftest.py — tests 层共享 fixture。

账号只在 session 开始时登录一次：
  - 避免重复登录把 token 顶掉（同账号二次登录会使旧 token 失效）
  - 1001-1006 是可以拥有房间的账号，测试房主从这里取
"""

from __future__ import annotations

import pytest

from clients import BusinessError, DanaClient

OWNER = "1001@qq.com"
GUEST = "1002@qq.com"
THIRD = "1003@qq.com"
FOURTH = "1004@qq.com"
VICTIM = "1006@qq.com"       # 1005 账号数据已损坏（getUserInfo 恒 server busy），改用 1006
AGENT = "1007@qq.com"       # 代理账号，所在国家组 = en（可转 PK/IN）


def _login(email: str) -> DanaClient:
    """登录并在账号不可用时跳过（测试环境个别账号数据损坏，会恒返回 server busy）。"""
    c = DanaClient(email)
    try:
        c.login()
    except BusinessError as exc:
        c.close()
        pytest.skip(f"账号 {email} 不可用：{exc.code} {exc.msg}")
    return c


@pytest.fixture(scope="session", autouse=True)
def _clean_test_room(owner):
    """会话开始时清理测试房间的封麦/静音残留。

    背景：手工调试或他人测试会在房间里留下「封禁麦位/静音麦位」，
    让本来就正常的用例误报（例如 sit() 失败）。这里统一复位，避免 flaky。
    """
    from domains import MicDomain, RoomDomain

    room = RoomDomain(owner)
    rid = room.my_room().get("rid")
    if not rid:
        return
    mic = MicDomain(owner)
    for seat in range(1, 31):
        try:
            mic.block_seat(rid, seat, 0)
            mic.mute_seat(rid, seat, 0)
        except Exception:  # noqa: BLE001 - 清理失败不影响用例
            pass

    # 清掉占着麦位的外部账号（手工调试常留下），否则 sit() 会报 "already someone on this mic"
    try:
        state = room.enter(rid)
        for user in state.get("soundList") or []:
            uid = str(user.get("uid"))
            if uid and uid != str(owner.uid):
                mic.kick(rid, uid)
    except Exception:  # noqa: BLE001
        pass


@pytest.fixture(scope="session")
def owner() -> DanaClient:
    c = _login(OWNER)
    yield c
    c.close()


@pytest.fixture(scope="session")
def guest() -> DanaClient:
    c = _login(GUEST)
    yield c
    c.close()


@pytest.fixture(scope="session")
def third() -> DanaClient:
    c = _login(THIRD)
    yield c
    c.close()


@pytest.fixture(scope="session")
def fourth() -> DanaClient:
    c = _login(FOURTH)
    yield c
    c.close()


@pytest.fixture(scope="session")
def victim() -> DanaClient:
    c = _login(VICTIM)
    yield c
    c.close()


@pytest.fixture(scope="session")
def agent() -> DanaClient:
    c = _login(AGENT)
    yield c
    c.close()
