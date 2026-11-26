#!/usr/bin/env python3
# api.py — UI 用例的接口客户端入口（带「禁止登录设备账号」的保护）
#
# 【为什么有这个文件】
#   Dana 同一账号并发登录会互踢 token。设备上登录的账号（默认 1001@qq.com）
#   一旦被接口再登录一次，手机会立刻被踢回登录页 —— 这个坑已经踩过两次。
#
#   所以：凡是要用接口，**统一从这里拿客户端**，别直接 new DanaClient。
#
# 【用法】
#   from helpers.api import api_client
#   client = api_client("1002@qq.com")      # 1001 会直接抛异常

import os
import sys

_API_TESTS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "api_tests")
if _API_TESTS not in sys.path:
    sys.path.insert(0, _API_TESTS)

from clients.http_client import DanaClient          # noqa: E402

# 设备上登录的账号，绝对不能用于接口登录
DEVICE_ACCOUNT = os.environ.get("DANA_UI_DEVICE_ACCOUNT", "1001@qq.com")


class DeviceAccountError(RuntimeError):
    """试图用设备账号做接口登录 —— 会把手机关掉登录态。"""


def api_client(email, allow_device_account=False):
    """返回已登录的 DanaClient；email 是设备账号时直接报错。"""
    if not allow_device_account and email.split("@")[0] == DEVICE_ACCOUNT.split("@")[0]:
        raise DeviceAccountError(
            f"禁止用设备账号 {email} 做接口登录：会互踢 token 把手机踢下线。"
            f"造数请用别的账号（如 1002@qq.com）。")
    client = DanaClient(email)
    client.login()
    return client


def spawn_account_client(email):
    """同 api_client，但返回未登录的客户端（调用方自己控制登录时机）。"""
    if email.split("@")[0] == DEVICE_ACCOUNT.split("@")[0]:
        raise DeviceAccountError(f"禁止用设备账号 {email} 做接口登录")
    return DanaClient(email)
