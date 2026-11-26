"""
test_dana.py — Dana 语音聊天室接口自动化测试框架（pytest + requests 单文件完整版）。

╔══════════════════════════════════════════════════════════════════════════════╗
║                  Dana 语音聊天室 — 接口自动化测试框架                          ║
║                    pytest + requests 单文件完整版                              ║
╚══════════════════════════════════════════════════════════════════════════════╝

【框架设计原理总览】

本文件实现了从「抓包数据 → 接口自动化测试」的完整流程，核心设计理念：

1. 分层解耦
   ├── 配置层（config 区）：所有可变参数集中管理，环境切换只改一处
   ├── 工具层（helpers 区）：请求头构建、签名算法、公共断言——复用不重写
   ├── Fixture 层（conftest 区）：pytest 依赖注入，自动登录、进房、上麦、清理
   └── 用例层（test_* classes）：只关心「发什么请求、断什么言」，不写样板代码

2. 动态参数处理
   抓包数据里有三类不能硬编码的东西，框架逐一处理：
   - 时间戳（time 头）：每次请求实时生成 int(time.time()*1000)
   - 认证（token）：session 级 fixture 自动登录一次，所有用例注入复用
   - 签名（name 头）：独立函数 generate_name()，算法确定后只改这 5 行代码
   - 业务 ID（seat/mic）：通过 fixture 依赖链传递，上麦产出 seat → 下麦消费 seat

3. 数据清理策略（防测试环境污染）
   测试的黄金法则：用例跑完不留副作用。本框架三层保障：
   ① addfinalizer：pytest 保证即使用例断言失败也会执行清理
   ② 即时恢复：锁麦→立即解锁，禁麦→立即解禁，切布局→切回默认
   ③ LIFO 清理栈：后注册的清理先执行（如：先下麦、再退房）

4. Fixture 作用域（Scope）选择原理
   pytest fixture 有四种 scope，选错会影响性能和隔离：
   - session   → login_token：全局只登录一次，避免频繁登录触发风控
   - function  → headers/room/on_mic：每个用例独立的请求头和房间状态

运行方式：
   cd 本文件所在目录
   python -m pytest test_dana.py -v          # 跑全部
   python -m pytest test_dana.py -m smoke -v # 只跑冒烟
   python -m pytest test_dana.py -k login -v # 模糊匹配用例名
"""

import hashlib
import os
import random
import string
import time
from typing import Any, Optional

import pytest
import requests


# ╔════════════════════════════════════════════════════════════════════════════╗
# ║  第一部分：配置区（Config）                                                  ║
# ║  所有可变参数集中管理，后续环境/账号/设备切换只改 config.py                    ║
# ╚════════════════════════════════════════════════════════════════════════════╝

# 从 config.py 导入（要切的账号/房间/环境都在那里）
from config import (
    BASE_URL, LOGIN_EMAIL, LOGIN_CODE,
    ROOM_RUID, ROOM_UID, DEVICE_INFO,
    REQUEST_TIMEOUT, REQUEST_DELAY,
)

# 兼容旧的引用名
EMAIL = LOGIN_EMAIL
CODE = LOGIN_CODE
ROOM = {"ruid": ROOM_RUID, "uid": ROOM_UID}

# 设备指纹 — 保持与抓包时一致
# 原理：很多后端会校验设备信息的连续性。如果 deviceid 或 ver 变化太频繁，
# 可能触发风控。所以把这些值固定下来与抓包一致，而不是每次随机。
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

# 请求超时（秒）—— 超过这个时间认为请求失败
REQUEST_TIMEOUT = 30

# 接口最小间隔（秒）
# 原理：模拟真实用户操作速度，避免请求太密集被服务端限流或当作机器人
REQUEST_DELAY = 0.3


# ╔════════════════════════════════════════════════════════════════════════════╗
# ║  第二部分：工具函数区（Helpers）                                             ║
# ║  请求头构建、签名算法、公共断言 —— 用例层不重复写这些                          ║
# ╚════════════════════════════════════════════════════════════════════════════╝

def generate_name(deviceid: Optional[str] = None, token: Optional[str] = None) -> str:
    """生成请求头中的 name 字段。

    【原理说明】
    抓包中发现每个请求头都带一个 32 位 hex 字符串（name），且注释标注「动态变化」。
    这通常是客户端的请求签名/防重放机制，常见算法：
      name = MD5(deviceid + timestamp + salt)
      name = MD5(deviceid + token + timestamp)
      name = HMAC-SHA256(payload, secret_key)

    目前真实算法未知，这里用 MD5(deviceid + timestamp + 随机6字符) 模拟。
    如果服务端校验不过：
      1. 先尝试关掉服务端的 name 校验
      2. 或者逆向客户端拿到真实算法后，只改本函数

    【设计原则】
    把算法封装成独立函数，是整个框架里唯一需要了解「签名怎么生成」的地方。
    客户端改算法 → 只改这一个函数 → 全部用例自动生效。
    """
    did = deviceid or DEVICE_INFO["deviceid"]
    ts = str(int(time.time() * 1000))
    salt = "".join(random.choices(string.ascii_lowercase + string.digits, k=6))
    raw = did + ts + salt
    return hashlib.md5(raw.encode()).hexdigest()


def build_headers(token: Optional[str] = None) -> dict[str, str]:
    """构建所有接口的公共请求头。

    【原理说明】
    抓包数据里每个请求都有一大坨相同的头（deviceid、platform、ver 等），
    如果每个用例都手写一遍，重复且容易漏。

    这里的做法是：集中一份「模板」，每次调用时复制一份并填入动态值（time、name、token）。

    关于 token=None：
    - 登录接口不需要 token（此时 token=None，不会加入 headers）
    - 其他所有接口需要登录后拿到的 token

    Content-Type 固定为 application/json，因为这个 App 所有请求都是 JSON 交互。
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
        # 以下两个是「每次请求都必须重新生成」的动态头
        "time": str(int(time.time() * 1000)),  # 毫秒时间戳
        "name": generate_name(),               # 签名/设备指纹
    }
    # token 只在登录后注入——如果传了 token 但值无效，服务端会拒绝请求
    if token:
        headers["token"] = token
    return headers


# ─────────── 公共断言函数 ───────────

def assert_code_ok(data: dict[str, Any], *, expect_code: int = 200) -> None:
    """通用业务断言：响应 JSON 中 code==200 且 msg 字段存在。

    【原理说明】
    抓包显示这个 App 的所有接口响应结构是统一的：
      {"code": 200, "msg": "success", "data": ..., "traceId": null}

    如果把「code==200」的判断在每个用例里写一遍，一旦后端改了 code 字段名
    （比如改成 resultCode），就要改 N 个地方。

    所以抽成公共函数 → 改一处全生效。AssertionError 里会打印实际 msg，
    方便定位是哪种业务错误。

    为什么不等价于 assert data["code"] == 200？
    因为用 .get() 可以防 KeyError：如果后端改成了 {resultCode: 200}，
    会清晰报「code 字段缺失」而不是神秘的 KeyError 堆栈。
    """
    code = data.get("code")
    msg = data.get("msg", "")
    assert isinstance(code, (int, float)), f"code 字段缺失或类型异常: {repr(code)}"
    assert code == expect_code, f"业务 code={code}, msg={msg}"


def assert_has_field(data: dict[str, Any], field_path: str) -> Any:
    """断言 data 中存在指定字段（支持多级路径），返回该字段值。

    例如：assert_has_field(resp, "data.total") — 在 resp["data"] 里查 "total"。

    【原理说明】
    抓包后做自动化时经常要检查「data.list[0].userId 存在吗？」
    如果不封装，就要写：
      assert "data" in resp
      assert "total" in resp["data"]

    封装后用点分隔路径一行搞定，断言失败时会告诉你卡在哪一层。
    这本质是 JSONPath 的极简版本——不需要引入 jmespath 第三方库。
    """
    parts = field_path.split(".")
    current: Any = data
    for part in parts:
        assert isinstance(current, dict), (
            f"期望 dict但得到 {type(current).__name__}，"
            f"路径: {field_path}"
        )
        assert part in current, (
            f"缺少字段 '{part}'，现有键: {list(current.keys())}，"
            f"路径: {field_path}"
        )
        current = current[part]
    return current


def assert_token_format(token: str) -> None:
    """断言 token 非空且长度合法。

    【原理说明】
    抓包得到的 token 是一个 Base64 编码字符串，长度通常 > 60 字符。
    如果登录失败返回 {"code":400, "data":null}，data 就是 None，
    后面所有带 token 的请求都会因为 "token: None" 而报 401。

    这里用长度 > 20 做最小检查（真正的垃圾值不会超过 20 个字符），
    比只检查 bool(token) 更可靠。
    """
    assert token and isinstance(token, str), f"token 为空或非字符串: {type(token).__name__}"
    assert len(token) > 20, f"token 过短（可能登录失败）, len={len(token)}"


# ╔════════════════════════════════════════════════════════════════════════════╗
# ║  第三部分：Fixture 层（Conftest）                                            ║
# ║  核心设计：依赖注入 → 用例声明参数 → 框架自动准备前序资源 + 清理                ║
# ╚════════════════════════════════════════════════════════════════════════════╝

# ─────────── 工具函数 ───────────

def _sleep():
    """接口间最小延迟。

    为什么需要延迟？
    真实 App 用户不可能 1 毫秒内发送 20 个请求。服务端通常有频率限制，
    如果测试脚本全速发请求，可能被判定为攻击直接 ban IP。
    0.3 秒是经验值——够松不触发限流，够紧不拖慢测试总时长。
    """
    time.sleep(REQUEST_DELAY)


# ─────────── 数据清理栈 ───────────

class CleanupStack:
    """Fixture 级别的清理任务栈。

    【原理说明】
    一个测试可能创建多层的临时状态：
      进房间 → 上麦 → 锁麦 → 设置背景
    退出时要反向清理：
      恢复背景 → 解锁 → 下麦 → 退房

    如果用普通列表，需要手动管理顺序。用 CleanupStack：
    - add() 按创建顺序注册
    - run_all() 按 LIFO（后进先出）自动反向执行
    - 单个清理失败不阻塞后续清理（finally 保证状态变量重置）

    这是「资源管理 RAII 模式」在 Python 世界里的简洁实现。
    """

    def __init__(self):
        self._tasks: list = []  # 存储 (函数, 位置参数, 关键字参数) 三元组

    def add(self, fn, *args, **kwargs):
        """注册一个清理任务。后注册的先执行。"""
        self._tasks.append((fn, args, kwargs))

    def run_all(self):
        """按 LIFO 顺序执行所有清理，单个失败不阻断后续。"""
        for fn, args, kwargs in reversed(self._tasks):
            try:
                fn(*args, **kwargs)
            except Exception:
                pass  # 清理失败不抛异常——否则会掩盖真正的测试错误


# ─────────── Session 管理 ───────────

@pytest.fixture(scope="session")
def session() -> requests.Session:
    """会话级别的 requests.Session。

    【原理说明】
    requests 库每次调用 requests.get() 会新建一个 TCP 连接。
    在自动化测试中，一个 session 跑几十个用例，每次都新建 TCP 连接
    会造成不必要的三次握手开销。

    使用 requests.Session()：
    - 底层维护连接池，对同一个 host 复用 TCP 连接
    - cookie 自动在请求间保持（虽然本 App 用 token 而非 cookie）
    - session.close() 在全部用例结束后统一释放连接

    scope="session" 意味着整个 pytest 进程只创建一次。
    """
    sess = requests.Session()
    sess.timeout = REQUEST_TIMEOUT
    yield sess
    sess.close()


# ─────────── 登录 Token ───────────

@pytest.fixture(scope="session", name="login_token")
def login_token_fixture(session):
    """session 级：登录获取 token，供所有用例复用。

    【原理说明】
    为什么 scope="session" 而不是 "function"？
    - function 级：每个用例都登录一次 → 100 个用例 = 100 次登录
      → 可能触发登录频率限制，也浪费时间（每次登录 ~500ms）
    - session 级：整个测试进程只登录一次，token 全局共享

    注意：如果 token 有时效（比如 30 分钟过期），长跑测试中后期用例会失败。
    如果需要解决过期问题，可以改成定时刷新的 fixture，或捕获 401 后自动重新登录。
    当前测试环境 token 无过期，不需要这个复杂度。

    如果登录失败，所有依赖此 fixture 的用例都会被 pytest 标记为 Error。
    """
    acc = {"username": EMAIL, "code": CODE}
    url = f"{BASE_URL}/api/v1/account/session/captcha/emailapp/login"
    params = {"username": acc["username"], "code": acc["code"]}

    # 步骤 1: send 触发验证码生成（必须先调）
    session.get(
        f"{BASE_URL}/api/v1/account/session/captcha/emailapp/send",
        params={"username": acc["username"]},
        headers=build_headers(token=None),
    )
    time.sleep(1.0)

    # 步骤 2: login
    headers = build_headers(token=None)
    resp = session.get(url, params=params, headers=headers)

    assert resp.status_code == 200, f"登录 HTTP 失败: {resp.status_code} {resp.text[:200]}"
    data = resp.json()
    assert_code_ok(data)
    token = data.get("data")
    assert_token_format(token)

    return token  # 字符串，后续通过依赖注入传给 headers fixture


@pytest.fixture(name="headers")
def headers_fixture(login_token):
    """每个 function 级用例自动注入带 token 的请求头。

    【原理说明】
    为什么 scope="function" 而不是 "session"？
    因为每次请求的 time 和 name 都必须更新。
    如果 headers 也是 session 级，那所有用例共享同一份 headers，
    time 和 name 就不变了 → 第一个请求正常，第二个请求 time 重复 → 可能被服务端拒绝。

    每个用例调 build_headers() 时：
    - time = int(time.time() * 1000)  ← 随当前时间变化
    - name = MD5(deviceid + current_ts + random)  ← 每次不同
    - token = login_token  ← 来自 session 级 fixture，不变
    """
    return build_headers(token=login_token)


# ─────────── 房间上下文 ───────────

class RoomContext:
    """房间状态追踪器。

    【原理说明】
    自动化测试中，状态管理是最容易出错的地方：
    - 用例 A 进了房间但没退出，用例 B 又进同一房间，服务端报"已在房间"
    - 用例 C 上麦后断言失败，麦位被占用，后续用例无法上同一麦位

    RoomContext 解决这个问题：记录当前的 in_room / on_mic / mic_seat，
    退出时根据状态决定是否需要清理。

    这是一个简单的「有限状态机」——虽然只有 boolean 字段，但避免了
    在没有进入房间的情况下调用 leaveRoom 的无效请求。
    """
    def __init__(self):
        self.in_room: bool = False
        self.ruid: Optional[str] = None
        self.on_mic: bool = False
        self.mic_seat: Optional[str] = None


@pytest.fixture(name="room")
def room_fixture(session, headers, request):
    """进房 fixture：自动进入测试房间，用例结束后自动退出。

    【原理说明】
    pytest fixture 的「Setup / Teardown」模式：
    1. yield 之前的代码 = Setup（进房）
    2. yield 返回 ctx 给用例使用
    3. request.addfinalizer() 注册的 cleanup = Teardown（退房）

    关键：addfinalizer 保证「即使用例内断言失败、抛出异常」，清理也会执行。
    这是 pytest 框架级别的保证，比 try/finally 更可靠。

    为什么不让用例自己调用 inRoom / leaveRoom？
    → 让用例自己写，时间久了总会有人忘记退房。用 fixture 把"进"和"退"绑在一起，
    由框架保证，用例只关心业务逻辑。
    """
    ctx = RoomContext()
    ruid = ROOM["ruid"]
    base_url = BASE_URL

    # ===== Setup: 进入房间 =====
    _sleep()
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

    # ===== Teardown: 注册退出清理 =====
    def leave():
        """离开房间 + 重置所有麦位状态。"""
        if not ctx.in_room:
            return
        try:
            resp = session.post(
                f"{base_url}/api/v1/room/action/leaveRoom",
                json={"ruid": ruid},
                headers=headers,
            )
            if resp.status_code == 200:
                assert_code_ok(resp.json())
        except Exception:
            pass  # 清理失败不抛，避免掩盖用例真实错误
        finally:
            # 无论 API 调用是否成功，都重置客户端状态
            ctx.in_room = False
            ctx.on_mic = False
            ctx.mic_seat = None

    request.addfinalizer(leave)

    yield ctx  # ← 用例在这里执行


# ─────────── 上麦 Fixture ───────────

@pytest.fixture(name="on_mic")
def on_mic_fixture(session, headers, room: RoomContext, request):
    """上麦 fixture——依赖 room（先进房），自动选麦位上麦，用例结束后自动下麦。

    【原理说明】
    这是「Fixture 依赖链」的经典演示：
      session ──→ login_token ──→ headers ──→ room ──→ on_mic
                                  (每个用例新)  (进房)    (上麦)

    pytest 自动解析依赖图：
    - 用例声明参数 on_mic
    - pytest 发现 on_mic 需要 room
    - room 需要 headers
    - headers 需要 login_token
    - login_token 需要 session
    - 全部准备好后才进入 on_mic 的 Setup

    返回值设计：yield seat（字符串），用例可以用这个 seat 进行后续操作。
    如果后续需要动态选空闲麦位，可以在这里加一步「查在线用户 → 找空闲麦位」。
    """
    _sleep()
    base_url = BASE_URL

    # 固定麦位 3，后续可以优化为「先查空闲麦位，选第一个空闲的」
    seat: str = "3"

    # ===== Setup: 上麦 =====
    resp = session.post(
        f"{base_url}/api/v1/room/action/sendmsg",
        json={
            "rid": ROOM["ruid"],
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

    # ===== Teardown: 注册下麦清理 =====
    def off_mic():
        """下麦：使用上麦时记录的同一麦位号。"""
        if not room.on_mic or not room.mic_seat:
            return
        try:
            session.post(
                f"{base_url}/api/v1/room/action/sendmsg",
                json={
                    "rid": ROOM["ruid"],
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

    yield seat  # 把麦位号传给用例


# ╔════════════════════════════════════════════════════════════════════════════╗
# ║  第四部分：测试用例                                                         ║
# ║  用例层只做三件事：发请求 → 查 code → 断业务字段。不写登录/进房/清理的样板代码  ║
# ╚════════════════════════════════════════════════════════════════════════════╝

# ─────────── 通用封装 ───────────

def _sendmsg(session, headers, uri: str, body: str):
    """sendmsg 接口的通用封装。

    sendmsg 是这个 App 的核心指令通道：上麦、下麦、禁麦、开麦、踢人，
    都通过同一个 POST /sendmsg，靠 uri 字段区分操作类型。
    封装后用例里一行调用，不用每次写 URL 和 rid。
    """
    url = f"{BASE_URL}/api/v1/room/action/sendmsg"
    return session.post(
        url,
        json={"rid": ROOM["ruid"], "uri": uri, "body": body},
        headers=headers,
    )


# ═══════════════════════ 模块 1：认证 ═══════════════════════

class TestLogin:
    """邮箱验证码登录"""

    def test_login_success(self, login_token):
        """正常登录：fixture 获取的 token 格式正确。

        【方案 C 原理】
        不再自己调 send+login，避免与 fixture 抢占 captcha 会话。
        直接验证 login_token fixture 产出的 token——能走到这里说明登录已成功，
        这里只做格式校验。真正的登录全链路由冒烟测试覆盖。
        """
        assert_token_format(login_token)

    @pytest.mark.parametrize("bad_token,desc", [
        pytest.param("", "empty", id="empty_token"),
        pytest.param("short", "too_short", id="short_token"),
        pytest.param("x" * 10, "garbage", id="garbage_token"),
    ])
    def test_login_fail(self, session, bad_token, desc):
        """异常 token：空/短/垃圾 token → 需认证的接口应拒绝。

        【方案 C 原理】
        不调真实 login API，改为用各种无效 token 去请求需要认证的接口，
        验证服务端正确拒绝。这样不会污染 captcha 会话。
        """
        headers = build_headers(token=bad_token or None)
        url = f"{BASE_URL}/api/v1/props/userWall/getGoldInfo"
        resp = session.get(url, headers=headers)
        # 无效 token 应被拒绝
        data = resp.json() if resp.text else {}
        code_val = data.get("code")
        assert code_val != 200 or code_val is None, \
            f"{desc}: 无效 token 不应返回 code=200, 实际 code={code_val}"

    @pytest.mark.parametrize("username", [
        pytest.param("1001@qq.com", id="boundary_1001"),
        pytest.param("1099@qq.com", id="boundary_1099"),
        pytest.param("1050@qq.com", id="boundary_1050"),
    ])
    def test_login_boundary(self, session, username):
        """账号池边界测试：用不同邮箱登录 → 均能成功获取 token。

        【方案 C 原理】
        用独立 session + 独立 deviceid，验证不同账号的登录流程。
        独立 deviceid 确保不和 fixture 的 captcha 会话冲突。
        延长等待窗口避免触发服务端限流。
        """
        s = requests.Session()
        my_h = build_headers(token=None)
        my_h["deviceid"] = f"bd-{username.split('@')[0]}-{int(time.time())}"

        # send 验证码：先等 3 秒避开限流
        time.sleep(3.0)
        r = s.get(
            f"{BASE_URL}/api/v1/account/session/captcha/emailapp/send",
            params={"username": username},
            headers=my_h,
        )
        assert r.status_code == 200
        assert r.json().get("code") == 200

        time.sleep(1.5)
        r = s.get(
            f"{BASE_URL}/api/v1/account/session/captcha/emailapp/login",
            params={"username": username, "code": "123456"},
            headers=my_h,
        )
        assert r.status_code == 200, f"边界账号 {username} 登录失败: {r.text[:200]}"
        data = r.json()
        assert_code_ok(data)
        assert_token_format(data["data"])


# ═══════════════════════ 模块 2：房间生命周期 ═══════════════════════

class TestRoomList:
    """获取首页房间列表"""

    def test_room_list_default(self, session, headers):
        """默认参数：page=1，无筛选 → 返回房间列表

        【headers fixture 的使用】
        session 参数来自 scope="session" 的 fixture（全局共享的 TCP 连接池）
        headers 参数来自 scope="function" 的 fixture（每次重新生成 time + name）
        pytest 自动注入，用例不需要了解它们是怎么来的。
        """
        url = f"{BASE_URL}/api/v1/room/app/roomList"
        params = {"page": "1", "act": "", "labelId": ""}

        resp = session.get(url, params=params, headers=headers)
        assert resp.status_code == 200

        data = resp.json()
        assert_code_ok(data)
        assert isinstance(data.get("data"), (dict, list)), \
            f"data 字段类型异常: {type(data.get('data'))}"

    def test_room_list_page2(self, session, headers):
        """翻页：page=2 —— 验证分页逻辑不报错"""
        url = f"{BASE_URL}/api/v1/room/app/roomList"
        params = {"page": "2", "act": "", "labelId": ""}

        resp = session.get(url, params=params, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)


class TestRoomLifecycle:
    """进房 / 退房 / 心跳"""

    def test_enter_room(self, session, headers):
        """进入房间：传入 ruid → code=200

        【自清理模式】
        这个用例不依赖 room fixture，而是自己管理进退房。
        适用场景：只想验证 inRoom 接口本身，不需要后续麦位操作。
        进房后立即调 leaveRoom 做清理。
        """
        url = f"{BASE_URL}/api/v1/room/action/inRoom"
        resp = session.post(url, json={"ruid": ROOM["ruid"]}, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)

        # 清理：进房后立即退出
        session.post(
            f"{BASE_URL}/api/v1/room/action/leaveRoom",
            json={"ruid": ROOM["ruid"]},
            headers=headers,
        )

    def test_leave_room(self, session, headers):
        """离开房间 → code=200"""
        session.post(
            f"{BASE_URL}/api/v1/room/action/inRoom",
            json={"ruid": ROOM["ruid"]},
            headers=headers,
        )

        url = f"{BASE_URL}/api/v1/room/action/leaveRoom"
        resp = session.post(url, json={"ruid": ROOM["ruid"]}, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())

    def test_heartbeat(self, session, headers):
        """心跳（无麦位）：ruid + uid → code=200

        【心跳机制原理】
        客户端每 10 秒向服务端发送一次心跳，告诉服务端"我还在房间"。
        如果服务端连续 N 次没收到心跳，就会把用户踢出房间。
        测试时只需验证「发一次心跳 → 返回成功」，不需要模拟 10 秒周期。
        """
        session.post(
            f"{BASE_URL}/api/v1/room/action/inRoom",
            json={"ruid": ROOM["ruid"]},
            headers=headers,
        )

        url = f"{BASE_URL}/api/v1/room/action/heartbeat"
        resp = session.post(
            url,
            params={"ruid": ROOM["ruid"], "uid": ROOM["uid"]},
            headers=headers,
        )
        assert resp.status_code == 200
        assert_code_ok(resp.json())

        session.post(
            f"{BASE_URL}/api/v1/room/action/leaveRoom",
            json={"ruid": ROOM["ruid"]},
            headers=headers,
        )

    def test_heartbeat_with_mic(self, session, headers):
        """心跳（带麦位 mic=3）：上麦时心跳多传 mic 参数"""
        session.post(
            f"{BASE_URL}/api/v1/room/action/inRoom",
            json={"ruid": ROOM["ruid"]},
            headers=headers,
        )

        url = f"{BASE_URL}/api/v1/room/action/heartbeat"
        resp = session.post(
            url,
            params={"ruid": ROOM["ruid"], "uid": ROOM["uid"], "mic": "3"},
            headers=headers,
        )
        assert resp.status_code == 200
        assert_code_ok(resp.json())

        session.post(
            f"{BASE_URL}/api/v1/room/action/leaveRoom",
            json={"ruid": ROOM["ruid"]},
            headers=headers,
        )


# ═══════════════════════ 模块 3：麦位操作 ═══════════════════════

class TestMicOnOff:
    """上麦 / 下麦"""

    def test_voice_up(self, session, headers, room):
        """上麦：voice_up + seat=3 → code=200

        【room fixture 依赖】
        用例声明参数 room → pytest 自动执行 room_fixture 的 Setup（进房），
        然后才执行本用例。用例结束后自动执行 Teardown（退房）。
        用例不需要写进房/退房的代码。
        """
        resp = _sendmsg(session, headers, "voice_up", '{"seat":"3"}')
        assert resp.status_code == 200
        assert_code_ok(resp.json())

    def test_voice_down(self, session, headers, room):
        """下麦：先上麦 seat=6，再下同一麦位"""
        _sendmsg(session, headers, "voice_up", '{"seat":"6"}')
        resp = _sendmsg(session, headers, "voice_down", '{"seat":"6"}')
        assert resp.status_code == 200
        assert_code_ok(resp.json())

    def test_voice_up_down_full_cycle(self, session, headers, room):
        """完整上下麦循环：上麦 seat=4 → 下麦 → 验证两端都成功"""
        seat = "4"
        resp = _sendmsg(session, headers, "voice_up", f'{{"seat":"{seat}"}}')
        assert resp.status_code == 200

        resp = _sendmsg(session, headers, "voice_down", f'{{"seat":"{seat}"}}')
        assert resp.status_code == 200
        assert_code_ok(resp.json())


class TestWheatBlockade:
    """锁麦 / 解锁"""

    @pytest.mark.parametrize("seat", ["1", "4", "8"])
    def test_lock_unlock_mic(self, session, headers, room, seat):
        """锁麦 → 立即解锁：用 parametrize 覆盖多个麦位号

        【清理策略】
        锁完立即解锁——如果解锁步骤失败，不会影响后续用例，
        因为 room fixture 退出时会调 leaveRoom，重置所有状态。
        但「立即解锁」是最小化副作用的做法：
        万一 leaveRoom 没有重置锁麦状态，至少我们已经手动恢复了。
        """
        url = f"{BASE_URL}/api/v1/room/action/wheatBlockadeSave"

        # 锁麦
        resp = session.post(
            url,
            json={"rid": ROOM["ruid"], "bid": seat, "status": "1"},
            headers=headers,
        )
        assert resp.status_code == 200
        assert_code_ok(resp.json())

        # 立即解锁
        resp = session.post(
            url,
            json={"rid": ROOM["ruid"], "bid": seat, "status": "0"},
            headers=headers,
        )
        assert resp.status_code == 200
        assert_code_ok(resp.json())


class TestMicMute:
    """禁麦 / 解禁"""

    def test_mute_mic(self, session, headers, room):
        """禁麦 seat=5 → 立即解禁

        【前置操作原理】
        禁麦需要先上麦：一个空麦位不能被禁言。
        这里手动上麦 seat=5，禁完立即解禁，最后 room fixture 自动下麦+退房。

        注意：这里没有用 on_mic fixture，因为禁麦和解禁在自己的用例内完成上麦，
        防止 on_mic fixture 的下麦清理覆盖了已解禁的状态。
        """
        _sendmsg(session, headers, "voice_up", '{"seat":"5"}')

        resp = _sendmsg(session, headers, "mic_muted", '{"seat":"5","status":"1"}')
        assert resp.status_code == 200
        assert_code_ok(resp.json())

        # 解禁：status=2 表示解除禁麦
        resp = _sendmsg(session, headers, "mic_muted", '{"seat":"5","status":"2"}')
        assert resp.status_code == 200
        assert_code_ok(resp.json())


class TestMicOpenClose:
    """开麦 / 关麦"""

    def test_mic_close_open(self, session, headers, room):
        """关麦再开麦：voice_voiceClose, status=2关/1开

        【uri 参数说明】
        voice_voiceClose 控制的是「当前用户自己麦位的开关」，
        与 mic_muted（管理员禁别人麦）是两个不同操作。
        tuid = 目标用户 UID，这里是操作自己。
        """
        _sendmsg(session, headers, "voice_up", '{"seat":"3"}')

        # 关麦
        resp = _sendmsg(
            session, headers, "voice_voiceClose",
            f'{{"tuid":"{ROOM["uid"]}","status":"2"}}',
        )
        assert resp.status_code == 200
        assert_code_ok(resp.json())

        # 开麦
        resp = _sendmsg(
            session, headers, "voice_voiceClose",
            f'{{"tuid":"{ROOM["uid"]}","status":"1"}}',
        )
        assert resp.status_code == 200
        assert_code_ok(resp.json())


class TestMicInvite:
    """邀请上麦"""

    @pytest.mark.skip(reason="需要另一个在线用户在房间内才能验证邀请接收端")
    def test_invite_to_mic(self, session, headers, room):
        """邀请 tuid=1101293 上 seat=3 麦位

        【skip 标记说明】
        voice_invite 接口需要接收方在线，单账号测试环境下无法验证。
        预留此用例，后续多账号扩展时去掉 skip 即可。
        """
        resp = _sendmsg(
            session, headers, "voice_invite",
            '{"seat":"3","tuid":"1101293"}',
        )
        assert resp.status_code == 200
        assert_code_ok(resp.json())


# ═══════════════════════ 模块 4：房间内查询 ═══════════════════════

class TestOnlineUsers:
    """在线用户查询"""

    def test_online_user_v3(self, session, headers, room):
        """查房间在线用户列表：分页第 1 页

        【room 依赖】
        声明 room 参数 = 自动进房。用例结束后自动退房。
        比手写进/退房少了 6 行样板代码。
        """
        url = f"{BASE_URL}/api/v1/room/action/onlineUserV3"
        payload = {
            "ruid": ROOM["ruid"],
            "needPage": True,
            "pageSize": 10,
            "page": 1,
            "score": "",
        }
        resp = session.post(url, json=payload, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)
        assert data.get("data") is not None, "data 字段缺失"

    def test_online_user_v3_page2(self, session, headers, room):
        """翻页第 2 页"""
        url = f"{BASE_URL}/api/v1/room/action/onlineUserV3"
        payload = {
            "ruid": ROOM["ruid"],
            "needPage": True,
            "pageSize": 10,
            "page": 2,
            "score": "",
        }
        resp = session.post(url, json=payload, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())

    def test_get_online_user_not_on_mic(self, session, headers, room):
        """查未上麦用户——用于邀请列表"""
        url = f"{BASE_URL}/api/v1/room/action/getOnlineUserNotOnMic"
        payload = {
            "ruid": ROOM["ruid"],
            "needPage": True,
            "pageSize": 30,
            "page": 1,
        }
        resp = session.post(url, json=payload, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert_code_ok(data)
        assert data.get("data") is not None


class TestWealthRank:
    """房间排行榜"""

    def test_wealth_rank(self, session, headers, room):
        """按天财富排行榜：limit=19, rid=房主"""
        url = f"{BASE_URL}/api/v1/props/rank/getWealthRankByDay"
        params = {"limit": "19", "rid": ROOM["ruid"]}
        resp = session.get(url, params=params, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())


class TestGoldInfo:
    """钱包余额"""

    def test_gold_info(self, session, headers):
        """查钱包余额——不需要进房也能调用"""
        url = f"{BASE_URL}/api/v1/props/userWall/getGoldInfo"
        resp = session.get(url, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())


class TestRedPacketConfig:
    """红包配置查询"""

    def test_get_send_red_packet_desc(self, session, headers, room):
        """查房间红包配置：类型 ROOM"""
        url = f"{BASE_URL}/api/v1/room/redPacket/getSendRedPacketDesc"
        payload = {"redPacketType": "ROOM"}
        resp = session.post(url, json=payload, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())


# ═══════════════════════ 模块 5：房间内写操作 ═══════════════════════

class TestSendGift:
    """送礼"""

    def test_send_gift_all_mic(self, session, headers, room, on_mic):
        """全麦送礼：isall=1

        【on_mic 依赖】
        送礼用例声明了 on_mic 参数 →
        pytest 执行链：session → login_token → headers → room → on_mic → test
        进房、上麦都由 fixture 自动完成，用例只写送礼逻辑。
        用例结束后：先下麦（on_mic teardown）→ 退房（room teardown）。
        """
        url = f"{BASE_URL}/api/v1/props/gift/multiSend"
        payload = {
            "rid": ROOM["ruid"],
            "fuid": ROOM["uid"],
            "ip": "",
            "content": {
                "seat": "8",
                "propid": "61197",
                "num": 1,
                "tidList": ["1101293"],
                "seatList": ["3"],
                "isall": 1,
            },
            "backpack": False,
        }
        resp = session.post(url, json=payload, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())

    @pytest.mark.skip(reason="空麦位无法送礼——seatList为空时服务端拒绝。需要另一个用户上麦后才能验证。")
    def test_send_gift_to_seat(self, session, headers, room, on_mic):
        """指定麦位送礼：isall=0

        【skip 原因】
        送礼接口的 seatList 指定了接收礼物的麦位，空数组时服务端拒绝。
        单账号测试环境下无其他用户在麦位，无法构造有效的 seatList。
        改为 skip，等有多账号支持后再打开。
        """
        url = f"{BASE_URL}/api/v1/props/gift/multiSend"
        payload = {
            "rid": ROOM["ruid"],
            "fuid": ROOM["uid"],
            "ip": "",
            "content": {
                "seat": "8",
                "propid": "61197",
                "num": 1,
                "tidList": [],
                "seatList": ["3"],
                "isall": 0,
            },
            "backpack": False,
        }
        resp = session.post(url, json=payload, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())


class TestRedPacket:
    """发红包"""

    def test_send_red_packet(self, session, headers, room):
        """发房间红包：金额 320，1 个，类型 ROOM

        【数据清理注意】
        红包发出去后金币会减少。目前没有「回收红包」的接口。
        如果测试跑多了金币耗尽，需要手动给测试账号充值，或 mock 金币检查。
        """
        url = f"{BASE_URL}/api/v1/room/redPacket/sendRedPacket"
        payload = {
            "rid": ROOM["ruid"],
            "redPacketCoins": 320,
            "redPacketNum": 1,
            "blessing": "",
            "redPacketType": "ROOM",
        }
        resp = session.post(url, json=payload, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())


class TestSeatLayout:
    """切换麦位布局"""

    @pytest.mark.parametrize("seats", ["20", "15", "10", "30"])
    def test_set_seat_layout(self, session, headers, room, seats):
        """切换麦位布局 → 立即切回 20

        【状态恢复原理】
        每个 parametrize 用例执行后，最后一个步骤是切回 20 麦位。
        如果某个用例的「切回 20」失败了，下一个用例开始前还是旧布局，
        可能导致后续断言失败。

        room fixture 的 leaveRoom 退出后重新进入时可能有新的默认布局，
        但「立即切回」减少了对后续用例的影响。
        """
        url = f"{BASE_URL}/api/v1/room/action/setRoomProperty"
        payload = {"ruid": ROOM["ruid"], "val": seats, "key": "seat_layout"}

        resp = session.post(url, json=payload, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())

        # 恢复：切回 20 麦位（默认布局）
        time.sleep(0.5)
        session.post(
            url,
            json={"ruid": ROOM["ruid"], "val": "20", "key": "seat_layout"},
            headers=headers,
        )


class TestBackground:
    """背景图"""

    def test_get_official_background_list(self, session, headers, room):
        """查官方背景图列表"""
        url = f"{BASE_URL}/api/v1/room/background/getOfficialBackgroundList"
        resp = session.post(url, json={"rid": ROOM["ruid"]}, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())

    def test_get_my_background_list(self, session, headers, room):
        """查自定义背景图列表"""
        url = f"{BASE_URL}/api/v1/room/background/getMyBackgroundList"
        resp = session.post(url, json={"rid": ROOM["ruid"]}, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())

    def test_set_background_official(self, session, headers, room):
        """设置官方背景：type=1, id=2366"""
        url = f"{BASE_URL}/api/v1/room/background/setBackground"
        payload = {"rid": ROOM["ruid"], "type": 1, "id": 2366}
        resp = session.post(url, json=payload, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())


# ═══════════════════════ 模块 6：冒烟测试 ═══════════════════════

@pytest.mark.smoke
class TestSmokeHostFlow:
    """房主完整操作链路 —— 一镜到底测试

    【冒烟测试设计原理】
    前面的模块测试是「单元式」的——每个接口独立测，通过 fixture 管理上下文。
    冒烟测试相反，是一个「端到端」的长链：
      登录 → 进房 → 上麦 → 锁麦 → 禁麦 → 送礼 → 查用户 → 布局 → 红包 → 背景 → 解锁 → 下麦 → 退房

    为什么需要冒烟？
    1. 单元测试验证「每个零件单独能工作」
    2. 冒烟测试验证「零件拼在一起也能工作」
    3. 接口间的上下文传递（token 参数、麦位状态）只能在长链中暴露问题

    冒烟不走共享 session，自己独立开 Requests.Session，防止前面的独立登录用例
    （test_login_success 等）把 captcha 会话污染。
    """

    def test_full_host_flow(self):
        """端到端：登录→进房→上麦→锁麦→禁麦→送礼→查在线→切布局→发红包→下麦→退房

        用独立 Requests.Session——不和 login_token fixture 抢 captcha 会话。
        """
        s = requests.Session()
        # ── 1. send 验证码 → 登录 ──
        acc = {"username": EMAIL, "code": CODE}
        # 步骤 1a: send 激活验证码
        s.get(
            f"{BASE_URL}/api/v1/account/session/captcha/emailapp/send",
            params={"username": acc["username"]},
            headers=build_headers(token=None),
        )
        time.sleep(1.0)
        # 步骤 1b: login
        resp = s.get(
            f"{BASE_URL}/api/v1/account/session/captcha/emailapp/login",
            params={"username": acc["username"], "code": acc["code"]},
            headers=build_headers(token=None),
        )
        assert resp.status_code == 200, f"登录失败: {resp.status_code}"
        login_data = resp.json()
        assert_code_ok(login_data)
        token = login_data["data"]
        assert_token_format(token)

        headers = build_headers(token=token)
        ruid = ROOM["ruid"]
        uid = ROOM["uid"]

        # ── 2. 进房 ──
        resp = s.post(f"{BASE_URL}/api/v1/room/action/inRoom",
                            json={"ruid": ruid}, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())
        _sleep()

        # ── 3. 上麦 seat=3 ──
        resp = _sendmsg_fast(session, headers, ruid, "voice_up", '{"seat":"3"}')
        assert resp.status_code == 200
        assert_code_ok(resp.json())
        _sleep()

        # ── 4. 锁麦 seat=6 ──
        resp = s.post(f"{BASE_URL}/api/v1/room/action/wheatBlockadeSave",
                            json={"rid": ruid, "bid": "6", "status": "1"}, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())
        _sleep()

        # ── 5. 禁麦 seat=3（禁后立即解） ──
        resp = _sendmsg_fast(session, headers, ruid, "mic_muted",
                             '{"seat":"3","status":"1"}')
        assert resp.status_code == 200
        assert_code_ok(resp.json())
        time.sleep(0.2)
        _sendmsg_fast(session, headers, ruid, "mic_muted", '{"seat":"3","status":"2"}')
        _sleep()

        # ── 6. 全麦送礼 ──
        resp = s.post(f"{BASE_URL}/api/v1/props/gift/multiSend",
                            json={"rid": ruid, "fuid": uid, "ip": "",
                                  "content": {"seat": "8", "propid": "61197", "num": 1,
                                              "tidList": ["1101293"], "seatList": ["3"],
                                              "isall": 1},
                                  "backpack": False}, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())
        _sleep()

        # ── 7. 查在线用户 ──
        resp = s.post(f"{BASE_URL}/api/v1/room/action/onlineUserV3",
                            json={"ruid": ruid, "needPage": True, "pageSize": 10,
                                  "page": 1, "score": ""}, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())
        _sleep()

        # ── 8. 切换布局 15 → 20 ──
        for seats in ("15", "20"):
            resp = s.post(f"{BASE_URL}/api/v1/room/action/setRoomProperty",
                                json={"ruid": ruid, "val": seats, "key": "seat_layout"},
                                headers=headers)
            assert resp.status_code == 200
            assert_code_ok(resp.json())
            _sleep()

        # ── 9. 发红包 ──
        resp = s.post(f"{BASE_URL}/api/v1/room/redPacket/sendRedPacket",
                            json={"rid": ruid, "redPacketCoins": 320, "redPacketNum": 1,
                                  "blessing": "", "redPacketType": "ROOM"}, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())
        _sleep()

        # ── 10. 设置背景 ──
        resp = s.post(f"{BASE_URL}/api/v1/room/background/setBackground",
                            json={"rid": ruid, "type": 1, "id": 2366}, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())
        _sleep()

        # ── 11. 解锁 seat=6 ──
        resp = s.post(f"{BASE_URL}/api/v1/room/action/wheatBlockadeSave",
                            json={"rid": ruid, "bid": "6", "status": "0"}, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())
        _sleep()

        # ── 12. 下麦 ──
        resp = _sendmsg_fast(session, headers, ruid, "voice_down", '{"seat":"3"}')
        assert resp.status_code == 200
        assert_code_ok(resp.json())
        _sleep()

        # ── 13. 退房 ──
        resp = s.post(f"{BASE_URL}/api/v1/room/action/leaveRoom",
                            json={"ruid": ruid}, headers=headers)
        assert resp.status_code == 200
        assert_code_ok(resp.json())


# ─────────── 冒烟测试用的快速版 _sendmsg（避免依赖 fixture） ───────────

def _sendmsg_fast(session, headers, ruid: str, uri: str, body: str):
    """冒烟测试专用 sendmsg 封装——不依赖 config 全局变量"""
    return session.post(
        f"{BASE_URL}/api/v1/room/action/sendmsg",
        json={"rid": ruid, "uri": uri, "body": body},
        headers=headers,
    )
