"""config.py — 测试配置 — 集中管理所有环境参数。

【用法】
  改下面三个值就能切环境：
    LOGIN_EMAIL  → 你要用的邮箱
    LOGIN_CODE   → 验证码（测试环境固定 ***）
    ROOM_RUID    → 要进的房间 ID（房主 UID）

  不改代码只用环境变量也行：
    DANA_EMAIL=your@email.com DANA_ROOM=9999999 python -m pytest test_dana.py -m smoke

  也支持复制一份自己维护（gitignore 掉）：
    cp config.py config.private.py  # 改完直接 python -m pytest
"""

import os

# ═══════════════ 改这里就行 ═══════════════
# 环境变量优先，没有则用下面的默认值

LOGIN_EMAIL = os.environ.get("DANA_EMAIL", "1003@qq.com")
LOGIN_CODE  = os.environ.get("DANA_CODE", "***")

ROOM_RUID   = os.environ.get("DANA_ROOM", "1101233")
ROOM_UID    = os.environ.get("DANA_UID", "1101233")

# 测试环境地址
BASE_URL = os.environ.get("DANA_BASE_URL", "http://192.168.0.233:9000")

# 设备信息（保持与抓包一致）
DEVICE_INFO = {
    "user-agent": "Dart/3.11 (dart:io)",
    "deviceid": "daffe4b0-65d8-11f0-969d-6dc810e1d646",
    "devicename": "iPhone9,1",
    "platform": "iOS",
    "platform_ver": "14.7.1",
    "ver": "1.0.60",
    "firstinstalltime": "1784902672678",
    "network": "wifi",
    "isemulator": "false",
    "isvpn": "false",
    "locale": "zh_null",
    "languagecode": "en",
    "timezone": "CST",
    "memory": "1.9541015625",
    "root": "false",
}

# 请求超时（秒）
REQUEST_TIMEOUT = 30

# 接口之间最小间隔（秒），避免服务端认为请求太密集
REQUEST_DELAY = 0.3


# ═══════════════ 向后兼容别名 ═══════════════
# 说明：config.py 曾重构过一次，旧版 test_auth/test_actions/test_mic/test_query/
# test_room_lifecycle/test_smoke 六个模块仍引用重构前的名字。
# 这里只做映射、不改变语义，等旧模块合并进 test_dana.py 的 YAML 体系后可整块删除。
TEST_ROOM = {"ruid": ROOM_RUID, "uid": ROOM_UID}

TEST_ACCOUNTS = {
    "host": {"username": LOGIN_EMAIL, "code": LOGIN_CODE},
}
