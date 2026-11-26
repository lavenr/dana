"""
test_runner.py — 通用测试用例执行器：读取 YAML 用例定义，自动准备上下文 + 发请求 + 断结果 + 清理。

【架构原理】
传统方式：每个接口写一个 Python 函数 → 改用例 = 改代码 = 容易出错。
数据驱动方式：YAML 定义用例（数据层） + test_runner.py 统一执行（逻辑层）。

YAML 的 setup 级别决定了执行器自动做的事情：

  setup=none  → 不注入任何东西（如登录接口本身不需要 token）
  setup=login → 注入 token（自动登录获取，session 级复用）
  setup=room  → 注入 token + 自动进房 + 用例结束后自动退房
  setup=mic   → 注入 token + 自动进房+上麦(seat=3) + 结束后自动下麦+退房

用例定义支持三种格式：

  A. 单步请求 —— request 字段（最常用）
        request: {method: POST, path: /api/.../xxx, body: {a: 1}}

  B. 单步宏 —— macro 字段（sendmsg 快捷方式，自动展开为 POST /sendmsg）
        macro: voice_up
        macro_params: {seat: "3"}

  C. 多步链 —— steps 字段（一个用例内顺序执行多个请求）
        steps:
          - macro: voice_up
            macro_params: {seat: "5"}
            expect: {status: 200}
          - macro: mic_muted
            macro_params: {seat: "5", status: "1"}
            expect: {status: 200}

断言 expect 字段支持：

  status: 200           精确 HTTP 状态码
  status_any: [200, 400]  允许的 HTTP 状态码范围
  code: 200             业务 code 必须等于此值
  code_neq: 200         业务 code 不能等于此值（异常场景）
  fields:              列表中每条检查一个字段的 existence / type / min_len
    - path: data        字段路径，用点号分隔（如 data.list[0].uid 暂不支持数组）
      exists: true
      type: str
      min_len: 20

TAGS:
  smoke    → 冒烟测试
  negative → 异常/边界场景
  boundary → 边界值测试
  skip     → 暂时跳过
"""

import hashlib
import os
import random
import string
import time
from pathlib import Path
from typing import Any, Optional

import pytest
import requests
import yaml


# ╔════════════════════════════════════════════════════════════════════════════╗
# ║  第一部分：配置（与 config.py 解耦，执行器自包含）                            ║
# ╚════════════════════════════════════════════════════════════════════════════╝

BASE_URL = os.environ.get("DANA_BASE_URL", "http://192.168.0.233:9000")

# 账号/房间 — 从 config.py 导入
from config import LOGIN_EMAIL, LOGIN_CODE, ROOM_RUID, ROOM_UID
EMAIL = LOGIN_EMAIL
CODE = LOGIN_CODE
ROOM = {"ruid": ROOM_RUID, "uid": ROOM_UID}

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

REQUEST_TIMEOUT = 30
REQUEST_DELAY = 0.3

# YAML 用例文件目录
CASES_DIR = Path(__file__).parent / "cases"


# ╔════════════════════════════════════════════════════════════════════════════╗
# ║  第二部分：工具函数                                                         ║
# ╚════════════════════════════════════════════════════════════════════════════╝

def _generate_name(deviceid: Optional[str] = None) -> str:
    did = deviceid or DEVICE_INFO["deviceid"]
    ts = str(int(time.time() * 1000))
    salt = "".join(random.choices(string.ascii_lowercase + string.digits, k=6))
    return hashlib.md5((did + ts + salt).encode()).hexdigest()


def _build_headers(token: Optional[str] = None) -> dict[str, str]:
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
        "name": _generate_name(),
    }
    if token:
        headers["token"] = token
    return headers


def _sleep():
    time.sleep(REQUEST_DELAY)


# ╔════════════════════════════════════════════════════════════════════════════╗
# ║  第三部分：断言引擎                                                         ║
# ║  根据 YAML expect 块执行多层断言，失败时给出明确信息                           ║
# ╚════════════════════════════════════════════════════════════════════════════╝

def _assert_request(resp: requests.Response, expect: dict, case_name: str = ""):
    """
    expect 块可以包含：
      status: 200            → 精确 HTTP 状态码
      status_any: [200,400]  → 允许多个状态码
      code: 200              → 业务 code 必须等于此值
      code_neq: 200          → 业务 code 不能等于此值
      fields:                → [{path, exists, type, min_len}, ...]
    """
    prefix = f"[{case_name}]" if case_name else ""

    # ── HTTP status ──
    if "status" in expect:
        assert resp.status_code == expect["status"], \
            f"{prefix} HTTP 状态码 {resp.status_code} != {expect['status']}, body: {resp.text[:300]}"

    if "status_any" in expect:
        assert resp.status_code in expect["status_any"], \
            f"{prefix} HTTP 状态码 {resp.status_code} 不在允许范围 {expect['status_any']}"

    # ── 业务 code ──
    try:
        data = resp.json() if resp.text else {}
    except Exception:
        data = {}

    if "code" in expect:
        actual = data.get("code")
        assert actual == expect["code"], \
            f"{prefix} 业务 code={actual}, 期望={expect['code']}, msg={data.get('msg')}"

    if "code_neq" in expect:
        actual = data.get("code")
        assert actual != expect["code_neq"], \
            f"{prefix} 业务 code={actual} 不应该等于 {expect['code_neq']}, msg={data.get('msg')}"

    # ── 字段断言 ──
    for field in expect.get("fields", []):
        path = field["path"]  # 如 "data" 或 "data.total"
        parts = path.split(".")
        current: Any = data
        for part in parts:
            assert isinstance(current, dict), \
                f"{prefix} 路径 '{path}': 期望 dict, 实际 {type(current).__name__}"
            assert part in current, \
                f"{prefix} 路径 '{path}': 缺少字段 '{part}', 现有键: {list(current.keys())}"
            current = current[part]

        if "exists" in field and field["exists"]:
            assert current is not None, f"{prefix} 路径 '{path}': 值为 None，期望存在"

        if "type" in field:
            type_map = {"str": str, "int": int, "float": float, "list": list, "dict": dict, "bool": bool}
            expected_type = type_map.get(field["type"], str)
            assert isinstance(current, expected_type), \
                f"{prefix} 路径 '{path}': 类型 {type(current).__name__} != {field['type']}"

        if "min_len" in field and isinstance(current, (str, list)):
            assert len(current) >= field["min_len"], \
                f"{prefix} 路径 '{path}': 长度 {len(current)} < {field['min_len']}"


# ╔════════════════════════════════════════════════════════════════════════════╗
# ║  第四部分：请求执行引擎                                                      ║
# ║  一个 execute_one() 函数处理所有 YAML 定义格式                               ║
# ╚════════════════════════════════════════════════════════════════════════════╝

def execute_one(
    session: requests.Session,
    headers: dict,
    case: dict,
    *,
    case_name: str = "",
    base_url: str = BASE_URL,
    variables: Optional[dict] = None,
):
    """
    执行单条 YAML 用例（对应一个 test_* 函数）。

    支持三种模式：
      A. request → 标准 HTTP 请求
      B. macro   → sendmsg 宏（自动展开为 POST /sendmsg）
      C. steps   → 顺序执行多个子步骤（用于锁麦→解锁、上麦→下麦等链式操作）
      D. flow    → 冒烟测试流（步骤间可 store 变量、依赖前序结果）
    """
    results = []
    vars_ = dict(variables or {})

    # ── Mode C: 多步链 ──
    if "steps" in case:
        for step in case["steps"]:
            step_name = step.get("step", case_name)
            step_expect = step.get("expect", {})

            # 步骤间延迟（如 send 验证码后需要等 1s 才能 login）
            delay = step.get("delay", 0)
            if delay:
                time.sleep(delay)

            # 步骤内的 request
            if "request" in step:
                _sleep()
                resp = _make_request(session, headers, step["request"], vars_, base_url)
                _assert_request(resp, step_expect, step_name)
                results.append(resp)

            # 步骤内的 macro
            elif "macro" in step:
                _sleep()
                resp = _make_macro(session, headers, step, vars_, base_url)
                _assert_request(resp, step_expect, step_name)
                results.append(resp)

        return results[-1] if results else None

    # ── Mode D: 冒烟 flow ──
    if "flow" in case:
        for step in case["flow"]:
            step_name = step.get("step", "?")
            step_expect = step.get("expect", {})

            if "request" in step:
                _sleep()
                # 替换变量：${token} 格式
                resolved = _resolve_request(step["request"], vars_)
                resp = _make_request(session, headers, resolved, vars_, base_url)
                _assert_request(resp, step_expect, f"{case_name} / {step_name}")

                # store: 把响应中的某个字段存入变量
                if "store" in step:
                    data = resp.json() if resp.text else {}
                    for var_name, json_path in step["store"].items():
                        val = data.get(json_path)
                        if val is not None:
                            vars_[var_name] = val
                            # 更新 headers，后续请求自动带上新 token
                            if var_name == "token":
                                headers = _build_headers(token=val)

                results.append(resp)

            elif "macro" in step:
                _sleep()
                step["macro_params"] = _resolve_request(step.get("macro_params", {}), vars_)
                resp = _make_macro(session, headers, step, vars_, base_url)
                _assert_request(resp, step_expect, f"{case_name} / {step_name}")
                results.append(resp)

        return results[-1] if results else None

    # ── Mode A: 单步 request ──
    if "request" in case:
        _sleep()
        resp = _make_request(session, headers, case["request"], vars_, base_url)
        _assert_request(resp, case.get("expect", {}), case_name)
        return resp

    # ── Mode B: 单步 macro ──
    if "macro" in case:
        _sleep()
        resp = _make_macro(session, headers, case, vars_, base_url)
        _assert_request(resp, case.get("expect", {}), case_name)
        return resp

    raise ValueError(f"用例 '{case_name}' 既无 request 也无 macro 也无 steps 也无 flow")


def _resolve_request(obj: Any, variables: dict) -> Any:
    """递归替换 ${variable_name} 占位符为实际值。

    变量来源：setup 阶段自动提供的 $token + smoke flow 中 store 存入的变量。
    """
    if isinstance(obj, dict):
        return {k: _resolve_request(v, variables) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [_resolve_request(item, variables) for item in obj]
    elif isinstance(obj, str) and obj.startswith("${") and obj.endswith("}"):
        var_name = obj[2:-1]
        return variables.get(var_name, obj)
    return obj


def _make_request(
    session: requests.Session,
    headers: dict,
    req: dict,
    variables: dict,
    base_url: str,
) -> requests.Response:
    """执行一个标准 HTTP 请求，返回响应对象。"""
    method = req["method"].upper()
    path = req["path"]
    url = f"{base_url}{path}" if not path.startswith("http") else path

    # 解析 params（GET 的 query 参数）和 body（POST 的 JSON 体）
    params = _resolve_request(req.get("params", {}) or {}, variables)
    body = _resolve_request(req.get("body", {}) or {}, variables)

    kwargs = {"headers": headers, "timeout": REQUEST_TIMEOUT}
    if params:
        kwargs["params"] = params
    if body:
        kwargs["json"] = body

    return session.request(method, url, **kwargs)


# ─────────── sendmsg 宏展开 ───────────

# 宏映射表：macro 名称 → 展开规则
MACRO_MAP = {
    "voice_up":          {"uri": "voice_up", "body_keys": ["seat"]},
    "voice_down":        {"uri": "voice_down", "body_keys": ["seat"]},
    "mic_muted":         {"uri": "mic_muted", "body_keys": ["seat", "status"]},
    "voice_voiceClose":  {"uri": "voice_voiceClose", "body_keys": ["tuid", "status"]},
    "voice_invite":      {"uri": "voice_invite", "body_keys": ["seat", "tuid"]},
    "down_the_mic":      {"uri": "down_the_mic", "body_keys": ["seat"]},
}


def _make_macro(
    session: requests.Session,
    headers: dict,
    step: dict,
    variables: dict,
    base_url: str,
) -> requests.Response:
    """
    将 YAML 宏定义展开为标准 HTTP 请求。

    例如：
      macro: voice_up
      macro_params: {seat: "3"}

    展开为：
      POST /api/v1/room/action/sendmsg
      body: {"rid": "1101233", "uri": "voice_up", "body": "{\"seat\":\"3\"}"}

    原理：所有麦位/房间操作都通过同一个 POST /sendmsg 接口，靠 uri 区分操作类型。
    每个 uri 需要特定的 body JSON 字段，由 MACRO_MAP 定义。这样 YAML 里写一两行就行。
    """
    uri = step["macro"]
    params = _resolve_request(step.get("macro_params", {}) or {}, variables)

    if uri not in MACRO_MAP:
        raise ValueError(f"未知宏: {uri}，已知宏: {list(MACRO_MAP.keys())}")

    mapping = MACRO_MAP[uri]
    # 构建 body JSON 字符串
    body_dict = {k: params[k] for k in mapping["body_keys"] if k in params}
    import json as _json
    body_str = _json.dumps(body_dict, ensure_ascii=False, separators=(",", ":"))

    return session.post(
        f"{base_url}/api/v1/room/action/sendmsg",
        json={"rid": ROOM["ruid"], "uri": mapping["uri"], "body": body_str},
        headers=headers,
    )


# ╔════════════════════════════════════════════════════════════════════════════╗
# ║  第五部分：Fixture 层（上下文管理 + 自动清理）                                ║
# ╚════════════════════════════════════════════════════════════════════════════╝

@pytest.fixture(scope="session")
def session() -> requests.Session:
    sess = requests.Session()
    sess.timeout = REQUEST_TIMEOUT
    yield sess
    sess.close()


@pytest.fixture(scope="session")
def login_token(session) -> str:
    """全局只登录一次：send 激活验证码 → login 获取 token。

    【原理】
    这个 App 的登录是两步流程，不是一步直接登录：
    1. GET /captcha/emailapp/send     → 触发服务端生成验证码
    2. GET /captcha/emailapp/login?code → 用验证码换取 token

    模拟真实客户端行为，send 必须在 login 之前调。
    """
    acc = {"username": EMAIL, "code": CODE}
    headers = _build_headers(token=None)
    base = BASE_URL

    # 步骤 1: 发送验证码
    time.sleep(0.5)
    resp = session.get(
        f"{base}/api/v1/account/session/captcha/emailapp/send",
        params={"username": acc["username"]},
        headers=headers,
    )
    assert resp.status_code == 200, f"send 验证码失败: {resp.status_code}"
    send_data = resp.json()
    assert send_data.get("code") == 200, f"send 验证码业务失败: {send_data}"

    # 步骤 2: 等一小段后用验证码登录
    time.sleep(1.0)
    resp = session.get(
        f"{base}/api/v1/account/session/captcha/emailapp/login",
        params={"username": acc["username"], "code": acc["code"]},
        headers=headers,
    )
    assert resp.status_code == 200, f"登录失败: {resp.status_code} {resp.text[:200]}"
    data = resp.json()
    assert data.get("code") == 200, f"登录业务失败: {data}"
    token = data["data"]
    assert len(token) > 20, f"token 异常: len={len(token)}"
    return token


# ─────────── 上下文工厂 ───────────

def _enter_room(session, headers):
    """进入测试房间。"""
    resp = session.post(
        f"{BASE_URL}/api/v1/room/action/inRoom",
        json={"ruid": ROOM["ruid"]},
        headers=headers,
    )
    assert resp.status_code == 200, f"进房失败: {resp.status_code}"


def _leave_room(session, headers):
    """离开测试房间（清理用）。"""
    try:
        session.post(
            f"{BASE_URL}/api/v1/room/action/leaveRoom",
            json={"ruid": ROOM["ruid"]},
            headers=headers,
        )
    except Exception:
        pass


def _voice_up(session, headers, seat: str = "3"):
    """上麦。"""
    import json as _json
    body = _json.dumps({"seat": seat}, ensure_ascii=False, separators=(",", ":"))
    resp = session.post(
        f"{BASE_URL}/api/v1/room/action/sendmsg",
        json={"rid": ROOM["ruid"], "uri": "voice_up", "body": body},
        headers=headers,
    )
    assert resp.status_code == 200, f"上麦失败: {resp.status_code}"
    return seat


def _voice_down(session, headers, seat: str = "3"):
    """下麦（清理用）。"""
    import json as _json
    body = _json.dumps({"seat": seat}, ensure_ascii=False, separators=(",", ":"))
    try:
        session.post(
            f"{BASE_URL}/api/v1/room/action/sendmsg",
            json={"rid": ROOM["ruid"], "uri": "voice_down", "body": body},
            headers=headers,
        )
    except Exception:
        pass


# ─────────── setup 级别分发 ───────────
# 每个已加载用例通过 pytest_generate_tests 动态创建测试函数时，
# 根据 YAML setup 字段决定准备什么上下文。

def prepare_context(session, login_token, setup: str, request):
    """
    根据 YAML 用例的 setup 级别准备测试上下文。

    返回值: (headers_dict, cleanup_callable, variables_dict)

    cleanup_callable 在用例结束后被调用（通过 request.addfinalizer 注册），
    按「下麦 → 退房」的 LIFO 顺序执行。

    变量字典 variables 可以存入 token 等运行时值，供 smoke flow 使用。
    """
    headers = _build_headers(token=login_token)
    cleanups = []
    variables = {"token": login_token}

    # --- setup=none: 无 token 无房间 ---
    if setup == "none":
        return _build_headers(token=None), lambda: None, {"token": None}

    # --- setup=login: 仅 token ---
    if setup == "login":
        return headers, lambda: None, variables

    # --- setup=room: token + 进房 ---
    if setup == "room":
        _sleep()
        _enter_room(session, headers)
        cleanups.append(lambda: _leave_room(session, headers))
        return headers, _make_cleanup_fn(cleanups), variables

    # --- setup=mic: token + 进房 + 上麦 ---
    if setup == "mic":
        seat = "3"
        _sleep()
        _enter_room(session, headers)
        cleanups.append(lambda: _leave_room(session, headers))
        _sleep()
        _voice_up(session, headers, seat)
        cleanups.append(lambda: _voice_down(session, headers, seat))
        return headers, _make_cleanup_fn(cleanups), variables

    raise ValueError(f"未知 setup 级别: {setup}，有效值: none/login/room/mic")


def _make_cleanup_fn(cleanups: list):
    """将清理函数列表包装为一个可调用的清理函数。"""
    def _do_cleanup():
        # LIFO: 后注册的先清理（先下麦，后退房）
        for fn in reversed(cleanups):
            try:
                fn()
            except Exception:
                pass
    return _do_cleanup


# ─────────── 用例级别的 cleanup 响应清理 ───────────

def _execute_cleanup(session, headers, cleanup_def: dict):
    """执行 YAML 中定义的 cleanup 块（用例级自定义清理）。"""
    if not cleanup_def:
        return
    req = cleanup_def.get("request")
    if not req:
        return
    try:
        _sleep()
        _make_request(session, headers, req, {}, BASE_URL)
    except Exception:
        pass


# ╔════════════════════════════════════════════════════════════════════════════╗
# ║  第六部分：用例加载 & 动态测试生成                                           ║
# ║  pytest_generate_tests 是 pytest 的钩子：扫描所有 YAML，为每条用例生成一个     ║
# ║  参数化的测试函数。这样跑 pytest --co 就能看到完整用例清单。                    ║
# ╚════════════════════════════════════════════════════════════════════════════╝

def load_all_cases() -> list:
    """加载 cases/ 目录下所有 YAML 文件，返回扁平化的用例列表。"""
    all_cases = []
    yaml_files = sorted(CASES_DIR.glob("*.yaml"))

    for yf in yaml_files:
        with open(yf, "r", encoding="utf-8") as f:
            module = yaml.safe_load(f)
        module_name = os.path.splitext(yf.name)[0]

        for case in module.get("cases", []):
            case["_module"] = module_name
            all_cases.append(case)

    return all_cases


def pytest_generate_tests(metafunc):
    """
    pytest 钩子：为 test_yaml_case 动态生成参数化用例。

    工作机制：
    1. 加载所有 YAML 中的用例
    2. 根据 tags 过滤（如果用户指定了 -m smoke 则只跑 tagged smoke 的）
    3. 为每条用例生成一个 test_yaml_case[...] 实例
    """
    if "case_data" in metafunc.fixturenames:
        all_cases = load_all_cases()

        # 过滤 skip 标记（pytest -m smoke 时通过 marker 过滤，这里跟过滤）
        active = []
        ids = []
        for c in all_cases:
            tags = c.get("tags", [])
            if "skip" in tags:
                continue

            module = c["_module"]
            name = c["name"]
            # 生成可读的 test id，如 auth/正常登录获取token
            test_id = f"{module}/{name}"

            # 动态打 marker：根据 YAML tags 映射到 pytest marker
            markers = []
            for tag in tags:
                # 跳过未知 marker 以避免 pytest 警告：只打在 pytest.ini 中注册的
                if tag in ("smoke", "negative", "boundary"):
                    markers.append(getattr(pytest.mark, tag))

            active.append(pytest.param(c, id=test_id, marks=markers))
            ids.append(test_id)

        metafunc.parametrize("case_data", active, ids=ids)


def test_yaml_case(session, login_token, request, case_data: dict):
    """
    万能测试函数 — 所有 YAML 用例通过参数化注入这里执行。

    执行流程：
    1. 解析 setup 级别 → 准备上下文（headers + 进房/上麦 + 注册清理）
    2. 调用 execute_one() 执行 YAML 定义的请求/宏/多步链/冒烟流
    3. 断言结果
    4. 执行用例级 cleanup（如果有）
    5. 执行上下文级 cleanup（fixture addfinalizer 保证）
    """
    setup = case_data.get("setup", "login")
    case_name = case_data["name"]
    module = case_data.get("_module", "?")

    # 1. 准备上下文
    headers, cleanup_fn, variables = prepare_context(session, login_token, setup, request)

    # 注册上下文清理（pytest 保证即使用例失败也会执行）
    request.addfinalizer(cleanup_fn)

    # 2. 执行用例
    try:
        execute_one(
            session, headers, case_data,
            case_name=f"{module}/{case_name}",
            variables=variables,
        )
    except AssertionError:
        raise  # 让 pytest 正确显示失败信息
    except Exception as e:
        raise AssertionError(f"[{module}/{case_name}] 执行异常: {e}") from e

    # 3. 执行 YAML 定义的 cleanup
    cleanup_def = case_data.get("cleanup")
    if cleanup_def:
        _execute_cleanup(session, headers, cleanup_def)
