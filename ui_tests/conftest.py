#!/usr/bin/env python3
# conftest.py — ui_tests 的 pytest 夹具与失败处理
#
# 【作用】
#   - 提供 driver / room 两个夹具
#   - 用例失败自动截图到 reports/ui_fail/，方便事后定位
#   - 缺 WDA 或不在房间时给出可执行的提示，而不是一堆堆栈
#
# 【运行】
#   cd ui_tests
#   ../.venv/bin/python -m pytest cases -v

import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from driver import WdaDriver, WdaError          # noqa: E402
from pages.room_page import RoomPage            # noqa: E402
from helpers.recipient import (ensure_recipient, clear_recipient,  # noqa: E402
                               DEFAULT_RECIPIENT_EMAIL, DEFAULT_SEAT)

# 设备当前所在房间的 rid（房间 1101229 属于 1001@qq.com）。换房间时用环境变量覆盖。
DANA_RID = os.environ.get("DANA_RID", "1101229")

REPORT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "reports", "ui_fail")


@pytest.fixture(scope="session")
def wd():
    """WDA 驱动，整个会话共用一个 session。"""
    driver = WdaDriver()
    try:
        driver.session
    except WdaError as e:
        pytest.skip(f"WDA 不可用，先跑 ./start_wda.sh: {e}")
    yield driver


@pytest.fixture(scope="session")
def room(wd):
    """房间页面对象；不在房间界面时跳过（进房本身要登录态，交给人工/前置脚本）。"""
    page = RoomPage(wd)
    page.dismiss_overlays()          # 先把上一次留下的弹层收掉
    if not page.is_in_room():
        pytest.skip("当前不在房间界面：请先在手机上进入一个房间再跑（或后续接接口自动进房）")
    yield page


@pytest.fixture
def recipient(wd, room):
    """保证房间里有一个「非自己的麦上用户」作收礼人，并返回 (麦位号, 接口客户端)。

    收礼人用 1002@qq.com 造：接口登录 → 进房 → voice_up。跑完下麦退房。
    返回的客户端可以用来做接口侧断言（如魅力值增量）。
    """
    room.dismiss_overlays()
    client, seat = ensure_recipient(DANA_RID, DEFAULT_SEAT)
    if not client:
        pytest.skip(f"无法造出收礼人（{DEFAULT_RECIPIENT_EMAIL} 上麦失败）")
    try:
        yield seat, client
    finally:
        clear_recipient(client, DANA_RID)


@pytest.fixture(autouse=True)
def capture_on_failure(wd, request):
    """用例失败时自动截图。"""
    yield
    rep = getattr(request.node, "rep_call", None)
    if rep is not None and rep.failed:
        os.makedirs(REPORT_DIR, exist_ok=True)
        name = request.node.name.replace("[", "_").replace("]", "")
        path = os.path.join(REPORT_DIR, f"{int(time.time())}_{name}.png")
        saved = wd.screenshot(path)
        if saved:
            print(f"\n失败截图: {saved}")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """把每个阶段的执行结果挂到 item 上，供 capture_on_failure 读取。"""
    outcome = yield
    report = outcome.get_result()
    setattr(item, "rep_" + report.when, report)
