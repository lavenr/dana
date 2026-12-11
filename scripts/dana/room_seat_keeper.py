#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
room_seat_keeper.py — 进房上麦保活脚本（测试环境专用，方案 A：threading + requests）

功能流程：
    1. 从 Redis 取 temp_token:<uid> 用户凭证，按 uid 升序取前 N 个（默认 40，
       多取 10 个是为了容错：部分 token 可能已失效，失效的自动跳过）
    2. 逐个用户：进房(inRoom) → 上麦(voice_up)，座位按 1..seatNum 顺序分配，
       自动跳过已占/封麦座位，直到麦位占满或用户用完
    3. 每个上麦成功的用户启动一个心跳线程，每 10s 调 heartbeat 保活不被踢下麦
    4. （可选，--chat）每个用户按 --chat-interval 间隔发一条房间公屏消息，
       走 momentsmessage/userChat/checkMessageWord 接口
    5. 默认保持 30 分钟（--duration 可调），到时或 Ctrl+C 优雅退出并打印统计

运行示例：
    python3 room_seat_keeper.py --ruid 1101230                          # 标准运行
    python3 room_seat_keeper.py --ruid 1101230 --limit 2 --duration 25  # 冒烟：2 人 25 秒
    python3 room_seat_keeper.py --ruid 1101230 --verbose                # 打印每一次心跳
    python3 room_seat_keeper.py --ruid 1101230 --chat --chat-interval 60  # 每人每 60s 发一条公屏

为什么是 threading + requests 而不是 asyncio？
    负载估算：30 个用户 × 每 10s 一次心跳 ≈ 3 QPS，对线程模型来说是零压力。
    asyncio 的优势在成百上千并发连接的场景，这里用它只会增加代码复杂度和
    调试难度；线程模型虽然"土"，但每个用户一个线程 = 心跳周期彼此独立互不拖累，
    代码一眼能看懂，出问题也好排查。工程选型的第一原则：按实际负载选，不炫技。

为什么做成单文件？
    这是给测试环境用的工具脚本，单文件意味着：拷贝到任何一台装了 Python 的
    机器上直接 python3 跑起来，不需要项目目录、不需要 pip install 项目依赖
    （唯一的第三方依赖是 requests）。工具类脚本的部署成本越低越好。
"""

import argparse
import json
import socket
import sys
import threading
import time
import uuid
from datetime import datetime

import requests

def new_session() -> requests.Session:
    """统一的 HTTP Session：跳过本机系统代理。

    测试服务端是内网地址（192.168.0.233），本机若开了系统代理（如 127.0.0.1:8888），
    requests 默认会把内网请求也交给代理，表现为随机 ProxyError / 连接被中途掐断。
    trust_env=False 让脚本只认代码里写的地址，不读代理环境变量与系统代理设置。
    """
    session = requests.Session()
    session.trust_env = False
    return session

# ---------------------------------------------------------------------------
# 全局常量：这些值来自抓包，服务端可能校验其中部分字段，
# 所以除 token/deviceid/time 这三个"明显该变"的字段外，其余原样复刻。
# ---------------------------------------------------------------------------
DEFAULT_BASE_URL = "http://192.168.0.233:9000"
REDIS_HOST = "192.168.0.233"
REDIS_PORT = 6379
TOKEN_KEY_PREFIX = "temp_token:"       # Redis 里用户凭证的 key 前缀：temp_token:<uid>

PATH_IN_ROOM = "/api/v1/room/action/inRoom"
PATH_SENDMSG = "/api/v1/room/action/sendmsg"
PATH_HEARTBEAT = "/api/v1/room/action/heartbeat"
PATH_CHECK_WORD = "/api/v1/momentsmessage/userChat/checkMessageWord"

# 复刻自 iOS 抓包的静态请求头（与用户无关的部分）
STATIC_HEADERS = {
    "user-agent": "Dart/3.10 (dart:io)",   # 服务端可见这是 Flutter/Dart 客户端
    "network": "wifi",
    "isemulator": "false",
    "accept-encoding": "gzip",
    "locale": "zh_EG",
    "content-type": "application/json",
    "root": "false",
    "platform": "iOS",
    "platform_ver": "16.3.1",
    "timezone": "EEST",
    "name": "dcb5b15132799311c512973098040c7d",   # 抓包值，测试环境大概率不校验
    "devicename": "iPhone12,8",
    "ver": "1.0.61",
    "firstinstalltime": "1787908925330",
    "isvpn": "false",
    "privateid": "",
    "memory": "2.8896484375",
    "languagecode": "en",
}


# ---------------------------------------------------------------------------
# 日志：多线程下 print 可能被多个线程交叉写半行，
# 用一把锁保证每条日志完整输出在同一行。
# ---------------------------------------------------------------------------
_print_lock = threading.Lock()
_t0 = time.monotonic()   # 程序启动时刻，用于日志前缀显示相对时间


def log(msg: str, level: str = "INFO") -> None:
    """线程安全的日志输出。相对时间前缀方便观察脚本运行节奏。"""
    elapsed = time.monotonic() - _t0
    stamp = datetime.now().strftime("%H:%M:%S")
    with _print_lock:
        print(f"[{stamp} +{elapsed:06.1f}s] [{level:<4}] {msg}", flush=True)


# ---------------------------------------------------------------------------
# 极简 Redis 客户端（原生 socket 实现 RESP 协议）
#
# 为什么不用 redis-py 库？
#   本脚本只需要 SCAN + GET 两个命令，而 RESP（Redis 序列化协议）本身非常简单：
#     客户端发送：*<参数个数>\r\n  然后 $<字节长度>\r\n<参数>\r\n 逐个参数
#     服务端返回：+简单字符串 / -错误 / :整数 / $批量字符串 / *数组
#   自己实现约 60 行就够，换来「除 requests 外零第三方依赖」，测试机免装包；
#   同时也顺便理解了 Redis 客户端库底层在做什么。
# ---------------------------------------------------------------------------
class SimpleRedis:
    def __init__(self, host: str, port: int, timeout: float = 5.0):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.rfile = self.sock.makefile("rb")   # 按行/按字节读，解析 RESP 用

    def _cmd(self, *args) -> object:
        """发送一条命令并解析响应。args 全部按 bulk string 编码。"""
        buf = b"*%d\r\n" % len(args)
        for a in args:
            if isinstance(a, int):          # COUNT 等数字参数统一转成字符串编码
                a = str(a)
            a = a.encode() if isinstance(a, str) else a
            buf += b"$%d\r\n%s\r\n" % (len(a), a)
        self.sock.sendall(buf)
        return self._read_reply()

    def _read_reply(self) -> object:
        line = self.rfile.readline()
        if not line:
            raise ConnectionError("Redis 连接被关闭")
        t, rest = line[:1], line[1:-2].decode(errors="replace")   # 去掉行尾 \r\n
        if t == b"+":
            return rest                      # 简单字符串（如 PONG）
        if t == b"-":
            raise RuntimeError(f"Redis 错误: {rest}")
        if t == b":":
            return int(rest)                 # 整数
        if t == b"$":
            n = int(rest)
            if n == -1:
                return None                  # $-1 表示 NULL
            return self.rfile.read(n + 2)[:-2].decode(errors="replace")
        if t == b"*":
            return [self._read_reply() for _ in range(int(rest))]   # 数组：递归读元素
        raise RuntimeError(f"未知 RESP 类型: {t!r}")

    def scan_all(self, match: str, count: int = 2000) -> list:
        """
        SCAN 增量遍历全库，返回匹配的所有 key。
        为什么必须循环游标？SCAN 一次调用只扫一小片（COUNT 只是建议值），
        返回的 cursor 不为 0 就要带着新 cursor 继续请求，否则只能拿到部分 key。
        实测本库 1.1 万个 key，第一次 SCAN 只回 9 个匹配——不循环就会漏。
        """
        keys, cursor = [], "0"
        while True:
            cursor, batch = self._cmd("SCAN", cursor, "MATCH", match, "COUNT", count)
            keys.extend(batch)
            if cursor == "0":
                return keys

    def get(self, key: str):
        return self._cmd("GET", key)

    def close(self):
        self.sock.close()


# ---------------------------------------------------------------------------
# HTTP 封装
# ---------------------------------------------------------------------------
def build_headers(token: str, device_id: str) -> dict:
    """
    组装单次请求头。
    * token：每个用户自己的凭证（来自 Redis）。
    * deviceid：每个用户随机一个 UUID。为什么随机？40 个账号共用一个设备 ID
      在真实风控眼里是「同设备批量登录」，测试环境就算不校验，随机化也是
      零成本的——让脚本行为尽量贴近真实多设备。
    * time：每次请求重新生成的毫秒时间戳。服务端可能用它做请求排序或防重放，
      固定值有被拒的风险。
    * host / content-length 不手动设置：requests 会根据 URL 和 body 自动填，
      手填反而容易和库生成的值打架。
    """
    h = dict(STATIC_HEADERS)
    h["token"] = token
    h["deviceid"] = device_id
    h["time"] = str(int(time.time() * 1000))
    return h


def parse_room_state(data) -> tuple:
    """
    从 inRoom 响应里取服务器真值，返回 (seat_total, occupied{seat:uid}, blocked{seat})。

    为什么不直接读 data["roomInfo"]["soundList"]？
        服务端现在的结构是 roomMode / soundList / wheatBlockade 放在 data 顶层，
        roomInfo 里只有房主资料。旧取法永远拿到 None，于是座位总数退回默认值、
        "是否已在麦上"检测永远判 False、封麦座位被忽略——全是静默错误。
        这里外层优先、roomInfo 兜底，两种结构都兼容，服务端再挪位置也不至于静默退化。
    """
    data = data or {}
    legacy = data.get("roomInfo") or {}
    room_mode = data.get("roomMode") or legacy.get("roomMode") or {}
    sound_list = data.get("soundList") or legacy.get("soundList") or []
    blockade = data.get("wheatBlockade") or legacy.get("wheatBlockade") or []

    seat_total = room_mode.get("seatNum")
    try:
        seat_total = int(seat_total)
    except (TypeError, ValueError):
        seat_total = None

    occupied = {}
    for person in sound_list:
        try:
            occupied[int(person["seat"])] = str(person["uid"])
        except (KeyError, TypeError, ValueError):
            continue
    blocked = set()
    for wb in blockade:
        try:
            if str(wb.get("status", "0")) != "0":   # status 非 0 = 封麦，不可用
                blocked.add(int(wb["id"]))
        except (KeyError, TypeError, ValueError):
            continue
    return seat_total, occupied, blocked


def api_post(session: requests.Session, base_url: str, path: str,
             token: str, device_id: str,
             payload=None, query=None):
    """
    统一的 POST 封装。返回 (code, msg, data)。
    code 为 None 表示请求本身就没成功（网络异常 / 响应不是 JSON）。
    """
    try:
        resp = session.post(
            base_url + path,
            params=query,
            json=payload,           # None 时不发 body（heartbeat 就是空 body）
            headers=build_headers(token, device_id),
            timeout=(5, 10),        # (连接超时, 读超时)：局域网正常 <1s，
                                    # 超时说明服务出问题，快速失败避免线程卡死
        )
    except requests.RequestException as e:
        return None, f"网络异常: {e}", None
    try:
        body = resp.json()
    except ValueError:
        return None, f"HTTP {resp.status_code} 非 JSON 响应", None
    return body.get("code"), body.get("msg", ""), body.get("data")


# ---------------------------------------------------------------------------
# 统计器：多线程共享的计数器，加锁保护。
# 为什么不用直接 += ？多个心跳线程同时 += 会丢失更新（读-改-写不是原子操作）。
# ---------------------------------------------------------------------------
class Stats:
    def __init__(self):
        self._lock = threading.Lock()
        self.in_ok = 0      # 进房成功
        self.in_fail = 0    # 进房失败（多为 token 失效）
        self.up_ok = 0      # 上麦成功
        self.up_fail = 0    # 上麦失败（座位被占/权限等）
        self.hb_ok = 0      # 心跳成功次数
        self.hb_fail = 0    # 心跳失败次数
        self.chat_ok = 0    # 公屏消息发送成功次数
        self.chat_fail = 0  # 公屏消息发送失败次数

    def add(self, key: str, n: int = 1):
        with self._lock:
            setattr(self, key, getattr(self, key) + n)

    def snapshot(self) -> dict:
        with self._lock:
            return {k: getattr(self, k) for k in
                    ("in_ok", "in_fail", "up_ok", "up_fail",
                     "hb_ok", "hb_fail", "chat_ok", "chat_fail")}


# ---------------------------------------------------------------------------
# 第一步：从 Redis 拉用户凭证
# ---------------------------------------------------------------------------
def fetch_users(redis_host: str, redis_port: int, limit: int) -> list:
    """
    扫描 temp_token:* 全部 key，解析出 (uid, token) 列表。
    * key 形如 temp_token:1101283，冒号后就是 uid。
    * value 实测是 90 字符、首尾带英文双引号（写入时做了 JSON 字符串序列化），
      所以要用 strip('"') 去引号——不去的话 token 头里带着引号，服务端必拒。
    * 为什么按 uid 数字升序排：需求方约定「取前 40 个」要有确定顺序，
      字符串排序和数字排序结果不同（"1101234" < "1102" vs 1101234 > 1102），
      必须转 int 再排。
    """
    r = SimpleRedis(redis_host, redis_port)
    try:
        keys = r.scan_all(f"{TOKEN_KEY_PREFIX}*")
        log(f"Redis 扫描到 {len(keys)} 个 temp_token 用户")
        users = []
        for k in keys:
            uid = k[len(TOKEN_KEY_PREFIX):]
            raw = r.get(k)
            token = (raw or "").strip().strip('"')
            if not uid.isdigit() or not token:
                log(f"跳过异常条目 key={k!r}", "WARN")
                continue
            users.append((int(uid), token))
        users.sort(key=lambda x: x[0])          # uid 数字升序
        return users[:limit]
    finally:
        r.close()


# ---------------------------------------------------------------------------
# 第二步：种子阶段 —— 顺序执行进房 + 上麦，直到麦位占满
# ---------------------------------------------------------------------------
def seed_phase(users: list, args, stats: Stats) -> list:
    """
    逐个用户进房、上麦，返回上麦成功名单 [{uid, token, seat, device_id}]。

    为什么这一步是顺序执行而不是并发？
        座位分配存在串行依赖：上一个用户上麦成功与否，直接决定下一个用户
        该用哪个座位。并发做这个需要引入分配锁 + 事务回滚式的补偿逻辑，
        复杂度远大于收益（40 人 × 2 个请求，局域网串行全程 <10 秒）。
        心跳阶段才需要并发（30 个独立的 10s 周期），两者分开处理各得其所。

    座位分配为什么每次从 inRoom 响应刷新？
        inRoom 的响应里带 soundList（当前所有在麦用户及座位）和 wheatBlockade
        （封麦座位），这是服务器真值。每次刷新意味着：即使上一步判断有误
        （比如别人刚抢了座位），下一步也会自动纠正——用服务器状态做自纠错，
        比本地维护一套座位账本可靠得多。
    """
    seated = []                    # 上麦成功名单
    occupied = {}                  # seat(int) -> uid：已占座位（含别人），服务器真值 + 本地补充
    blocked = set()                # 封麦座位
    seat_total = args.seats        # 座位总数，优先用服务器返回值覆盖

    session = requests.Session()   # 种子阶段单线程，共用一个连接（keep-alive 复用）

    for i, (uid, token) in enumerate(users, 1):
        # --- 剩余座位为 0 就收工 ---
        free = [s for s in range(1, seat_total + 1)
                if s not in occupied and s not in blocked]
        if not free:
            log(f"麦位已占满（{seat_total} 个），停止处理后续用户（剩余 {len(users) - i + 1} 个未用）")
            break

        device_id = str(uuid.uuid4())   # 本用户所有请求共用的随机设备 ID

        # --- 进房 ---
        code, msg, data = api_post(session, args.base_url, PATH_IN_ROOM,
                                   token, device_id, payload={"ruid": args.ruid})
        if code != 200:
            stats.add("in_fail")
            log(f"({i}/{len(users)}) uid={uid} 进房失败 code={code} msg={msg}，跳过", "WARN")
            continue   # token 失效等问题的用户直接放弃，把机会留给下一个
        stats.add("in_ok")

        # --- 用进房响应刷新服务器真值（解析统一收在 parse_room_state 里） ---
        new_total, new_occupied, new_blocked = parse_room_state(data)
        if new_total:
            seat_total = new_total
        occupied.update(new_occupied)
        blocked |= new_blocked

        # --- 判断自己是不是已经在麦上（上次运行残留 / 别端已上） ---
        mine = next((int(s) for s, u in occupied.items() if u == str(uid)), None)
        if mine is not None:
            log(f"({i}/{len(users)}) uid={uid} 已在麦上（座位 {mine}），直接纳入心跳")
            seated.append({"uid": uid, "token": token, "seat": mine, "device_id": device_id})
            continue

        # --- 重新算空位，没有就结束 ---
        free = [s for s in range(1, seat_total + 1)
                if s not in occupied and s not in blocked]
        if not free:
            log(f"麦位已占满（{seat_total} 个），停止处理后续用户")
            break
        seat = free[0]   # 需求约定：按 1..N 顺序取第一个空位

        # --- 上麦（sendmsg 的 body 是「JSON 里套 JSON 字符串」的双层结构） ---
        # 为什么双层？sendmsg 是房间的通用消息通道：外层 rid+uri 决定"发什么类型的
        # 消息"（voice_up=上麦），内层 body 才是该消息类型自己的负载 {"seat":"1"}。
        # 通用网关型接口常用这种设计：通道不变，靠 uri 路由到不同处理器。
        inner = json.dumps({"seat": str(seat)})
        code, msg, _ = api_post(session, args.base_url, PATH_SENDMSG,
                                token, device_id,
                                payload={"rid": args.ruid, "uri": "voice_up", "body": inner})
        if code != 200:
            stats.add("up_fail")
            log(f"({i}/{len(users)}) uid={uid} 上麦失败 seat={seat} code={code} msg={msg}，跳过", "WARN")
            # 注意：这里不把 seat 标记为已占——失败原因可能就是座位被别人抢了，
            # 下一个用户的 inRoom 响应会带回最新 soundList，自动纠正。
            continue
        stats.add("up_ok")
        occupied[seat] = str(uid)        # 本地先记账，下个用户的 inRoom 会再次校准
        seated.append({"uid": uid, "token": token, "seat": seat, "device_id": device_id})
        log(f"({i}/{len(users)}) uid={uid} 进房+上麦成功 → 座位 {seat}")

    return seated


# ---------------------------------------------------------------------------
# 公屏消息：调敏感词检查接口
# ---------------------------------------------------------------------------
def send_public_chat(session: requests.Session, args, user: dict, stats: Stats) -> bool:
    """
    给房间公屏发一条消息。

    实测接口：POST /api/v1/momentsmessage/userChat/checkMessageWord
    请求体：{"messageType":2, "toUserId":"<ruid>:group", "message":<文本>, "type":1}
        messageType=2 表示房间公屏；toUserId 用 "<房间号>:group" 的固定格式。
    返回：data.result 是一段加密串（客户端取它走 IM 通道发送），本脚本只负责调通接口。

    注意：该接口会做敏感词校验，命中时返回 code=600051，
         所以消息内容可通过 --chat-message 配置，默认值选了实测能过的文案。
    """
    message = args.chat_message.replace("{uid}", str(user["uid"]))
    code, msg, data = api_post(
        session, args.base_url, PATH_CHECK_WORD, user["token"], user["device_id"],
        payload={
            "messageType": 2,                  # 2 = 房间公屏
            "toUserId": f"{args.ruid}:group",
            "message": message,
            "type": 1,
        },
    )
    if code == 200:
        stats.add("chat_ok")
        if args.verbose:
            log(f"[公屏] uid={user['uid']} 发送成功 msg={message!r}")
        return True

    stats.add("chat_fail")
    if code == 600051:
        log(f"[公屏] uid={user['uid']} 被敏感词拦截，建议换 --chat-message：{msg}", "WARN")
    else:
        log(f"[公屏] uid={user['uid']} 发送失败 code={code} msg={msg}", "WARN")
    return False


# ---------------------------------------------------------------------------
# 第三步：心跳线程 —— 每个上麦用户一个独立线程
# ---------------------------------------------------------------------------
def heartbeat_worker(user: dict, args, stop_event: threading.Event, stats: Stats):
    """
    心跳循环：上麦后立即跳第一拍，之后每 interval 秒一次。
    uid 逐个用户自己的（heartbeat?ruid=房间&uid=用户），token 同理。

    为什么每个线程单独一个 requests.Session？
        Session 内部维护连接池（keep-alive 复用 TCP 连接），复用省去每次请求
        的三次握手；但 Session 的连接池在多线程共享时有竞态隐患，官方也不
        承诺线程安全。30 个线程各建各的 Session，既享受 keep-alive 又完全
        隔离状态——用一点点资源换确定性，值得。

    为什么用 stop_event.wait(interval) 而不是 time.sleep(interval)？
        sleep 睡下去就没法提前唤醒，Ctrl+C 后最坏要等 10s 线程才退；
        Event.wait 同样能"睡"指定秒数，但 stop_event.set() 的瞬间所有线程
        立刻醒来退出——优雅退出的关键就是这行。
    """
    uid, seat = user["uid"], user["seat"]
    session = requests.Session()
    n = 0
    # 公屏发送节拍：开启后先等一个 chat_interval 再发，避免刚进房就刷屏
    next_chat_at = (time.monotonic() + args.chat_interval) if args.chat else None
    try:
        while not stop_event.is_set():
            n += 1
            code, msg, _ = api_post(session, args.base_url, PATH_HEARTBEAT,
                                    user["token"], user["device_id"],
                                    payload=None,   # heartbeat 空 body，对应抓包 content-length: 0
                                    query={"ruid": args.ruid, "uid": uid})
            if code == 200:
                stats.add("hb_ok")
                if args.verbose:
                    log(f"[心跳] uid={uid} seat={seat:>2} 第 {n} 拍 OK")
            else:
                stats.add("hb_fail")
                log(f"[心跳] uid={uid} seat={seat:>2} 第 {n} 拍失败 code={code} msg={msg}", "WARN")
            if next_chat_at is not None and time.monotonic() >= next_chat_at:
                send_public_chat(session, args, user, stats)
                next_chat_at = time.monotonic() + args.chat_interval

            if stop_event.wait(args.interval):   # 被 set() 唤醒 → 返回 True → 退出
                break
    finally:
        session.close()


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def parse_args():
    p = argparse.ArgumentParser(
        description="进房上麦保活脚本：Redis 取 token → 进房 → 顺序占满麦位 → 心跳保活",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    p.add_argument("--ruid", required=True, help="房间 ID（房间主的 uid），如 1101230")
    p.add_argument("--base-url", default=DEFAULT_BASE_URL, help="服务端地址")
    p.add_argument("--redis-host", default=REDIS_HOST)
    p.add_argument("--redis-port", type=int, default=REDIS_PORT)
    p.add_argument("--limit", type=int, default=40,
                   help="最多尝试的用户数（uid 升序前 N 个，含失效缓冲）")
    p.add_argument("--seats", type=int, default=30,
                   help="座位总数兜底值；服务器 inRoom 返回的 seatNum 会覆盖它")
    p.add_argument("--duration", type=int, default=1800,
                   help="保持时长（秒），到时自动退出，Ctrl+C 可随时打断")
    p.add_argument("--interval", type=int, default=10, help="心跳间隔（秒）")
    p.add_argument("--verbose", action="store_true", help="打印每一次成功心跳")
    p.add_argument("--chat", action="store_true",
                   help="开启房间公屏发消息（默认关闭）")
    p.add_argument("--chat-interval", type=int, default=300,
                   help="每个用户发公屏的间隔（秒），仅在 --chat 时生效")
    p.add_argument("--chat-message", default="Good evening",
                   help="公屏消息内容，可用 {uid} 占位；注意服务端有敏感词校验")
    return p.parse_args()


def main():
    args = parse_args()
    stats = Stats()
    log(f"目标房间 ruid={args.ruid} | 服务端 {args.base_url} | "
        f"心跳间隔 {args.interval}s | 保持 {args.duration}s")
    if args.chat:
        log(f"公屏消息已开启：每 {args.chat_interval}s 一条，内容 {args.chat_message!r}")

    # --- 取用户 ---
    users = fetch_users(args.redis_host, args.redis_port, args.limit)
    if not users:
        log("Redis 里没有可用用户，退出", "ERROR")
        sys.exit(1)
    preview = ",".join(str(u) for u, _ in users[:8])
    log(f"按 uid 升序取前 {len(users)} 个：{preview}{'...' if len(users) > 8 else ''}")

    # --- 种子阶段：进房 + 上麦 ---
    seated = seed_phase(users, args, stats)
    if not seated:
        log("没有任何用户上麦成功，请检查 token/房间号，退出", "ERROR")
        sys.exit(1)
    seat_list = ", ".join(f"seat{u['seat']}→{u['uid']}" for u in seated)
    log(f"种子阶段完成：{len(seated)} 人上麦 [{seat_list}]")

    # --- 启动心跳线程 ---
    stop_event = threading.Event()
    threads = []
    for u in seated:
        t = threading.Thread(target=heartbeat_worker,
                             args=(u, args, stop_event, stats),
                             name=f"hb-{u['uid']}", daemon=True)   # daemon：主线程退出时不被心跳线程拖住
        t.start()
        threads.append(t)
    log(f"心跳已启动：{len(threads)} 个线程 × 每 {args.interval}s 一次（Ctrl+C 随时可停）")

    # --- 主线程值守：每 60s 打一次存活汇总，到时或 Ctrl+C 退出 ---
    # 为什么主线程每 60s 醒一次而不是一次性睡到底？为了周期性输出"还活着、
    # 心跳是否正常"的观察点；长跑工具没有中间观测点，出了问题只能全程盲猜。
    start = time.monotonic()
    try:
        while True:
            remaining = args.duration - (time.monotonic() - start)
            if remaining <= 0:
                log("到达设定时长，准备退出")
                break
            if stop_event.wait(min(60, remaining)):
                break   # 外部 set（预留的停止开关位），直接退
            s = stats.snapshot()
            log(f"⏱ 存活检查：在麦 {len(seated)} 人 | 心跳 OK {s['hb_ok']} / 失败 {s['hb_fail']}")
    except KeyboardInterrupt:
        log("收到 Ctrl+C，正在优雅退出…")

    # --- 收尾：广播停止信号，等心跳线程退干净 ---
    stop_event.set()
    for t in threads:
        t.join(timeout=5)   # 最多等 5s；请求中线程最多 10s 读超时，daemon 兜底

    s = stats.snapshot()
    ran = time.monotonic() - start
    log("======== 运行汇总 ========")
    log(f"运行时长 {ran:.0f}s | 用户尝试 {len(users)} | 进房 OK {s['in_ok']} / 失败 {s['in_fail']}")
    log(f"上麦 OK {s['up_ok']} / 失败 {s['up_fail']}（在麦名单见上方种子阶段日志）")
    log(f"心跳累计 OK {s['hb_ok']} / 失败 {s['hb_fail']}")
    if args.chat:
        log(f"公屏消息 OK {s['chat_ok']} / 失败 {s['chat_fail']}")


if __name__ == "__main__":
    main()
