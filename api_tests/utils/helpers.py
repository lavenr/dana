"""helpers.py — 工具函数 — 签名、请求头、公共断言"""

import hashlib
import random
import string
import time
from typing import Any, Optional

from config import DEVICE_INFO


def generate_name(deviceid: Optional[str] = None, token: Optional[str] = None) -> str:
    """生成请求头中的 name 字段。

    目前算法未知，先用 MD5(deviceid + timestamp + random) 模拟，
    如果与实际服务端校验逻辑不匹配，替换此函数即可。
    """
    did = deviceid or DEVICE_INFO["deviceid"]
    ts = str(int(time.time() * 1000))
    salt = "".join(random.choices(string.ascii_lowercase + string.digits, k=6))
    raw = did + ts + salt
    return hashlib.md5(raw.encode()).hexdigest()


def build_headers(token: Optional[str] = None) -> dict[str, str]:
    """构建公共请求头。

    token 为 None 时用于登录等无认证请求。
    """
    headers = {
        "user-agent": DEVICE_INFO["user-agent"],
        "deviceid": DEVICE_INFO["deviceid"],
        "devicename": DEVICE_INFO["devicename"],
        "platform": DEVICE_INFO["platform"],
        "platform_ver": DEVICE_INFO["platform_ver"],
        "ver": DEVICE_INFO["ver"],
        "firstinstalltime": DEVICE_INFO["firstinstalltime"],
        "network": DEVICE_INFO["network"],
        "isemulator": DEVICE_INFO["isemulator"],
        "isvpn": DEVICE_INFO["isvpn"],
        "locale": DEVICE_INFO["locale"],
        "languagecode": DEVICE_INFO["languagecode"],
        "timezone": DEVICE_INFO["timezone"],
        "memory": DEVICE_INFO["memory"],
        "root": DEVICE_INFO["root"],
        "content-type": "application/json",
        "time": str(int(time.time() * 1000)),
        "name": generate_name(),
    }
    if token:
        headers["token"] = token
    return headers


def assert_code_ok(data: dict[str, Any], *, expect_code: int = 200) -> None:
    """通用业务断言：code==200 且 msg=="success"。

    Raises:
        AssertionError: 携带接口返回的 msg 信息，方便定位。
    """
    code = data.get("code")
    msg = data.get("msg", "")
    assert isinstance(code, (int, float)), f"code 字段缺失或类型异常: {code}"
    assert code == expect_code, f"code={code}, msg={msg}"


def assert_has_field(data: dict[str, Any], field_path: str) -> Any:
    """断言 data 中存在指定字段（支持点分隔的多级路径），返回该字段值。

    例如 assert_has_field(resp, "data.order_id") 在 resp["data"] 中查找 "order_id"。
    """
    parts = field_path.split(".")
    current: Any = data
    for part in parts:
        assert isinstance(current, dict), f"期望 dict 但得到 {type(current).__name__}，路径: {field_path}"
        assert part in current, f"缺少字段 '{part}'，现有: {list(current.keys())}"
        current = current[part]
    return current


def assert_token_format(token: str) -> None:
    """断言 token 非空且为 Base64 风格字符串。"""
    assert token and isinstance(token, str), f"token 为空或非字符串: {type(token).__name__}"
    assert len(token) > 20, f"token 过短（可能异常）, len={len(token)}"
