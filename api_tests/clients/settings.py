"""settings.py — 环境与账号配置（clients 层专用，与 api_tests/config.py 互不干扰）。

优先级：环境变量 > 代码默认值。
"""

from __future__ import annotations

import hashlib
import os

# ── 环境 ────────────────────────────────────────────────
BASE_URL = os.environ.get("DANA_BASE_URL", "http://192.168.0.233:9000").rstrip("/")
HOST = BASE_URL.split("://", 1)[-1]
LOGIN_CODE = os.environ.get("DANA_CODE", "123456")

REQUEST_TIMEOUT = float(os.environ.get("DANA_TIMEOUT", "20"))
# 接口之间最小间隔（秒），默认 0；调试时可设 0.2 观察
REQUEST_DELAY = float(os.environ.get("DANA_DELAY", "0"))

APP_VERSION = "1.0.70"
PLATFORM = "Android"
PLATFORM_VER = "27"

# ── 账号 ────────────────────────────────────────────────
# 测试环境通道限制：只有 1001-1006 能创建/拥有房间。
ROOM_CAPABLE_ACCOUNTS = tuple(f"100{i}@qq.com" for i in range(1, 7))
ALL_TEST_ACCOUNTS = tuple(f"{i}@qq.com" for i in range(1001, 1100))

DEVICE_NAME = (
    "brand=Infinix&hardware=qcom&model=Infinix X620&version=Android8.1.0"
    "&host=bqbot4&product=Q6361&hardware=qcom&bootloader=u"
)


def device_id_for(email: str) -> str:
    """同一账号始终得到同一个 deviceid，避免被当成频繁换设备。"""
    return hashlib.md5(email.encode()).hexdigest()[:16]


def build_headers(email: str, token: str | None = None) -> dict[str, str]:
    """构造与抓包一致的公共请求头。"""
    import time as _time

    headers = {
        "user-agent": "Dart/3.10 (dart:io)",
        "network": "wifi",
        "deviceid": device_id_for(email),
        "isemulator": "false",
        "time": str(int(_time.time() * 1000)),
        "locale": "zh_CN",
        "content-type": "application/json",
        "root": "false",
        "platform": PLATFORM,
        "platform_ver": PLATFORM_VER,
        "timezone": "CST",
        "devicename": DEVICE_NAME,
        "ver": APP_VERSION,
        "firstinstalltime": "1792463812287",
        "host": HOST,
        "isvpn": "false",
        "privateid": "",
        "memory": "5.6025390625",
        "languagecode": "en",
    }
    if token:
        headers["token"] = token
    return headers
