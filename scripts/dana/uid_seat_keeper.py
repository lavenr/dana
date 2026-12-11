#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
uid_seat_keeper.py — 指定 UID 上麦保活脚本（测试环境专用）

与 room_seat_keeper.py 的区别只有一个：取用户的方式。
    room_seat_keeper.py：SCAN 全库 temp_token:<uid> → 按 uid 升序取前 N 个（"随便凑些人"）
    uid_seat_keeper.py ：按固定 UID 列表逐个 GET temp_token:<uid>（"就要这批人"）
其余能力（进房上麦占座、跳过封闭/被占座位、心跳保活、优雅退出、运行汇总）完整复刻。
本脚本独立运行，不 import、不依赖、不修改 room_seat_keeper.py。

功能流程：
    1. 按脚本顶部的 UID_LIST 逐个查 Redis temp_token:<uid>，建立凭证表；
       某个 uid 查不到 token 只打印告警并跳过，不中断（缺人要知道缺的是谁）
    2. 顺序逐个用户：进房(inRoom) → 上麦(voice_up)，从空闲座位里随机挑一个；
       每次进房响应都刷新服务器真值（soundList / wheatBlockade / seatNum）
    3. 每个上麦成功的用户一个心跳线程，每 10s 调 heartbeat 保活
    4. 默认保持 30 分钟（--duration 可调），到时或 Ctrl+C 优雅退出并打印统计

运行示例：
    python3 uid_seat_keeper.py                        # 标准运行（房间号见 ROOM_ID 常量）
    python3 uid_seat_keeper.py --duration 25          # 冒烟：跑 25 秒
    python3 uid_seat_keeper.py --dry-run              # 只查 token，不上麦
    python3 uid_seat_keeper.py --verbose              # 打印每一次心跳

为什么上麦是顺序的、心跳才是并发的？
    座位分配存在串行依赖：上一个用户占了哪个座位，直接决定下一个用户能用哪些。
    并发做这件事要引入分配锁 + 回滚补偿，复杂度远大于收益（28 人 × 2 个请求，
    局域网串行全程 <10 秒）。心跳阶段则是 28 个彼此独立的 10s 周期，天然适合并发。
"""

import argparse
import json
import random
import socket
import sys
import threading
import time
import uuid
from datetime import datetime

import requests

# ---------------------------------------------------------------------------
# 固定配置（写死，不做成命令行参数；换环境/换名单只改这里）
# ---------------------------------------------------------------------------
ROOM_ID = "1101239"                      # 目标房间 ID（房间主的 uid）
UID_LIST = [
"1101914","1101898","1101897","1101893","1101881","1101656","1101120","1100539"

]
DEFAULT_BASE_URL = "http://192.168.0.233:9000"
REDIS_HOST = "192.168.0.233"
REDIS_PORT = 6379
TOKEN_KEY_PREFIX = "temp_token:"         # Redis 里用户凭证的 key 前缀：temp_token:<uid>

PATH_IN_ROOM = "/api/v1/room/action/inRoom"
PATH_SENDMSG = "/api/v1/room/action/sendmsg"
PATH_HEARTBEAT = "/api/v1/room/action/heartbeat"

# 复刻自 iOS 抓包的静态请求头（与用户无关的部分）
STATIC_HEADERS = {
    "user-agent": "Dart/3.10 (dart:io)",
    "network": "wifi",
    "isemulator": "false",
    "accept-encoding": "gzip",
    "locale": "zh_EG",
    "content-type": "application/json",
    "root": "false",
    "platform": "iOS",
    "platform_ver": "16.3.1",
    "timezone": "EEST",
    "name": "dcb5b15132799311c512973098040c7d",
    "devicename": "iPhone12,8",
    "ver": "1.0.61",
    "firstinstalltime": "1787908925330",
    "isvpn": "false",
    "privateid": "",
    "memory": "2.8896484375",
    "languagecode": "en",
}


# ---------------------------------------------------------------------------
# 日志：多线程下 print 可能交叉写半行，用锁保证每条日志完整输出
# ---------------------------------------------------------------------------
_print_lock = threading.Lock()
_t0 = time.monotonic()

def new_session() -> requests.Session:
    """统一的 HTTP Session：跳过本机系统代理。

    测试服务端是内网地址（192.168.0.233），本机若开了系统代理（如 127.0.0.1:8888），
    requests 默认会把内网请求也交给代理，表现为随机 ProxyError / 连接被中途掐断。
    trust_env=False 让脚本只认代码里写的地址，不读代理环境变量与系统代理设置。
    """
    session = requests.Session()
    session.trust_env = False
    return session


def log(msg: str, level: str = "INFO") -> None:
    elapsed = time.monotonic() - _t0
    stamp = datetime.now().strftime("%H:%M:%S")
    with _print_lock:
        print(f"[{stamp} +{elapsed:06.1f}s] [{level:<4}] {msg}", flush=True)


# ---------------------------------------------------------------------------
# 极简 Redis 客户端（原生 socket 实现 RESP 协议，零第三方依赖）
# ---------------------------------------------------------------------------
class SimpleRedis:
    def __init__(self, host: str, port: int, timeout: float = 5.0):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.rfile = self.sock.makefile("rb")

    def _cmd(self, *args) -> object:
        buf = b"*%d\r\n" % len(args)
        for a in args:
            a = str(a).encode() if isinstance(a, int) else (a.encode() if isinstance(a, str) else a)
            buf += b"$%d\r\n%s\r\n" % (len(a), a)
        self.sock.sendall(buf)
        return self._read_reply()

    def _read_reply(self) -> object:
        line = self.rfile.readline()
        if not line:
            raise ConnectionError("Redis 连接被关闭")
        t, rest = line[:1], line[1:-2].decode(errors="replace")
        if t == b"+":
            return rest
        if t == b"-":
            raise RuntimeError(f"Redis 错误: {rest}")
        if t == b":":
            return int(rest)
        if t == b"$":
            n = int(rest)
            if n == -1:
                return None
            return self.rfile.read(n + 2)[:-2].decode(errors="replace")
        if t == b"*":
            return [self._read_reply() for _ in range(int(rest))]
        raise RuntimeError(f"未知 RESP 类型: {t!r}")

    def get(self, key: str):
        return self._cmd("GET", key)

    def close(self):
        self.sock.close()


# ---------------------------------------------------------------------------
# HTTP 封装
# ---------------------------------------------------------------------------
def build_headers(token: str, device_id: str) -> dict:
    """
    * token：该用户自己的凭证（本次按 UID 从 Redis 精确取来）。
    * deviceid / time：随机 UUID + 当前毫秒时间戳，贴近真实多设备客户端。
    """
    h = dict(STATIC_HEADERS)
    h["token"] = token
    h["deviceid"] = device_id
    h["time"] = str(int(time.time() * 1000))
    return h


def api_post(session: requests.Session, base_url: str, path: str,
             token: str, device_id: str, payload=None, query=None):
    """统一 POST，返回 (code, msg, data)；code=None 表示请求本身失败。"""
    try:
        resp = session.post(base_url + path, params=query, json=payload,
                            headers=build_headers(token, device_id), timeout=(5, 10))
    except requests.RequestException as e:
        return None, f"网络异常: {e}", None
    try:
        body = resp.json()
    except ValueError:
        return None, f"HTTP {resp.status_code} 非 JSON 响应", None
    return body.get("code"), body.get("msg", ""), body.get("data")


def parse_room_state(data) -> tuple:
    """
    从 inRoom 响应里取服务器真值，返回 (seat_total, occupied{seat:uid}, blocked{seat})。

    关键：当前服务端把 roomMode / soundList / wheatBlockade 放在 data 顶层，
    而不是早期结构里的 data.roomInfo 下面（roomInfo 现在只放房主资料）。
    这里外层优先、roomInfo 兜底——两种结构都兼容，服务端以后再换位置也不至于
    静默退化成"全部座位都是空的"。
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
            if str(wb.get("status", "0")) != "0":     # status 非 0 = 封麦，不可用
                blocked.add(int(wb["id"]))
        except (KeyError, TypeError, ValueError):
            continue
    return seat_total, occupied, blocked


# ---------------------------------------------------------------------------
# 统计器（多线程共享，加锁保护）
# ---------------------------------------------------------------------------
class Stats:
    def __init__(self):
        self._lock = threading.Lock()
        self.in_ok = self.in_fail = 0
        self.up_ok = self.up_fail = 0
        self.hb_ok = self.hb_fail = 0

    def add(self, key: str, n: int = 1):
        with self._lock:
            setattr(self, key, getattr(self, key) + n)

    def snapshot(self) -> dict:
        with self._lock:
            return {k: getattr(self, k) for k in
                    ("in_ok", "in_fail", "up_ok", "up_fail", "hb_ok", "hb_fail")}


# ---------------------------------------------------------------------------
# 第一步：按固定 UID 列表取凭证
# ---------------------------------------------------------------------------
def fetch_tokens(uids: list, args) -> list:
    """
    逐个 GET temp_token:<uid>，返回 [(uid:int, token)]，保持 UID_LIST 原始顺序。

    与 keeper 的 SCAN 全库相比：这里不做全库扫描，直接按 key 精确取——
    扫描 1 万多个 key 只为拿 28 个，纯属浪费；而且 SCAN 结果受库大小影响，
    指定名单的查询结果应该只取决于名单本身。

    value 实测首尾带英文双引号（写入时做了 JSON 字符串序列化），必须 strip('"')，
    否则 token 头里带引号，服务端必拒。
    """
    r = SimpleRedis(args.redis_host, args.redis_port)
    found, missing = [], []
    seen = set()
    try:
        for raw_uid in uids:
            uid = str(raw_uid).strip()
            if not uid.isdigit():
                log(f"UID 列表里有非法值 {raw_uid!r}，跳过", "WARN")
                continue
            if uid in seen:      # 名单里写重了只处理一次
                log(f"UID {uid} 在名单里重复，去重保留第一次", "WARN")
                continue
            seen.add(uid)
            token = (r.get(f"{TOKEN_KEY_PREFIX}{uid}") or "").strip().strip('"')
            if token:
                found.append((int(uid), token))
            else:
                missing.append(uid)
    finally:
        r.close()

    log(f"UID 名单 {len(seen)} 个 → 取到凭证 {len(found)} 个")
    if missing:
        log(f"以下 {len(missing)} 个 UID 在 Redis 里没有 temp_token（将不上麦）："
            f"{', '.join(missing)}", "WARN")
    return found


# ---------------------------------------------------------------------------
# 第二步：种子阶段 —— 顺序进房 + 随机占位上麦
# ---------------------------------------------------------------------------
def seed_phase(users: list, args, stats: Stats) -> list:
    """
    逐个用户进房、上麦，返回上麦成功名单 [{uid, token, seat, device_id}]。

    座位策略：从当前空闲座位里随机挑一个（需求约定随机）。
    为什么每次都用 inRoom 响应刷新状态：soundList 是服务器真值，一旦有别人
    抢座/下麦，下一步自动纠正，比本地维护账本可靠得多。
    """
    seated, occupied, blocked = [], {}, set()
    seat_total = args.seats
    session = new_session()   # 顺序流程共用连接，keep-alive 复用

    for i, (uid, token) in enumerate(users, 1):
        free = [s for s in range(1, seat_total + 1)
                if s not in occupied and s not in blocked]
        if not free:
            log(f"麦位已占满（{seat_total} 个），停止处理后续用户（剩余 {len(users) - i + 1} 个未用）")
            break

        device_id = str(uuid.uuid4())
        code, msg, data = api_post(session, args.base_url, PATH_IN_ROOM,
                                   token, device_id, payload={"ruid": args.ruid})
        if code != 200:
            stats.add("in_fail")
            log(f"({i}/{len(users)}) uid={uid} 进房失败 code={code} msg={msg}，跳过", "WARN")
            continue
        stats.add("in_ok")

        # 用服务器真值校正本地视图
        new_total, new_occupied, new_blocked = parse_room_state(data)
        if new_total:
            seat_total = new_total
        occupied.update(new_occupied)
        blocked |= new_blocked

        # 自己是否已经在麦上（上次运行残留 / 别端已上）→ 直接纳入心跳
        mine = next((s for s, u in occupied.items() if u == str(uid)), None)
        if mine is not None:
            log(f"({i}/{len(users)}) uid={uid} 已在麦上（座位 {mine}），直接纳入心跳")
            seated.append({"uid": uid, "token": token, "seat": mine, "device_id": device_id})
            continue

        free = [s for s in range(1, seat_total + 1)
                if s not in occupied and s not in blocked]
        if not free:
            log(f"麦位已占满（{seat_total} 个），停止处理后续用户")
            break
        seat = random.choice(free)      # 需求约定：随机选座

        # sendmsg 双层结构：外层 rid+uri 定消息类型（voice_up=上麦），内层 body 是负载
        inner = json.dumps({"seat": str(seat)})
        code, msg, _ = api_post(session, args.base_url, PATH_SENDMSG,
                                token, device_id,
                                payload={"rid": args.ruid, "uri": "voice_up", "body": inner})
        if code != 200:
            stats.add("up_fail")
            log(f"({i}/{len(users)}) uid={uid} 上麦失败 seat={seat} code={code} msg={msg}，跳过", "WARN")
            # 不标记该座位已占：失败原因可能就是座位被抢，下次 inRoom 会纠正
            continue
        stats.add("up_ok")
        occupied[seat] = str(uid)
        seated.append({"uid": uid, "token": token, "seat": seat, "device_id": device_id})
        log(f"({i}/{len(users)}) uid={uid} 进房+上麦成功 → 座位 {seat}")

    return seated


# ---------------------------------------------------------------------------
# 第三步：心跳线程
# ---------------------------------------------------------------------------
def heartbeat_worker(user: dict, args, stop_event: threading.Event, stats: Stats):
    """
    上麦后立即跳第一拍，之后每 interval 秒一次。
    每个线程独立 Session：连接池在多线程共享时有竞态隐患，各建各的换确定性。
    用 stop_event.wait() 而不是 sleep()：Ctrl+C 时能立刻叫醒所有线程退出。
    """
    uid, seat = user["uid"], user["seat"]
    session = new_session()
    n = 0
    try:
        while not stop_event.is_set():
            n += 1
            code, msg, _ = api_post(session, args.base_url, PATH_HEARTBEAT,
                                    user["token"], user["device_id"],
                                    payload=None,
                                    query={"ruid": args.ruid, "uid": uid})
            if code == 200:
                stats.add("hb_ok")
                if args.verbose:
                    log(f"[心跳] uid={uid} seat={seat:>2} 第 {n} 拍 OK")
            else:
                stats.add("hb_fail")
                log(f"[心跳] uid={uid} seat={seat:>2} 第 {n} 拍失败 code={code} msg={msg}", "WARN")
            if stop_event.wait(args.interval):
                break
    finally:
        session.close()


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def parse_args():
    p = argparse.ArgumentParser(
        description="指定 UID 上麦保活：按固定名单查 Redis token → 进房 → 随机占座 → 心跳",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    p.add_argument("--ruid", default=ROOM_ID, help="房间 ID（默认取脚本顶部 ROOM_ID 常量）")
    p.add_argument("--base-url", default=DEFAULT_BASE_URL, help="服务端地址")
    p.add_argument("--redis-host", default=REDIS_HOST)
    p.add_argument("--redis-port", type=int, default=REDIS_PORT)
    p.add_argument("--seats", type=int, default=30,
                   help="座位总数兜底值；服务器返回的 seatNum 会覆盖它")
    p.add_argument("--duration", type=int, default=1800,
                   help="保持时长（秒），到时自动退出，Ctrl+C 可随时打断")
    p.add_argument("--interval", type=int, default=10, help="心跳间隔（秒）")
    p.add_argument("--dry-run", action="store_true",
                   help="只查 Redis 凭证并打印名单，不调进房/上麦接口")
    p.add_argument("--verbose", action="store_true", help="打印每一次成功心跳")
    return p.parse_args()


def main():
    args = parse_args()
    stats = Stats()
    log(f"目标房间 ruid={args.ruid} | 服务端 {args.base_url} | "
        f"名单 {len(UID_LIST)} 个 | 心跳 {args.interval}s | 保持 {args.duration}s")

    users = fetch_tokens(UID_LIST, args)
    if not users:
        log("名单里没有任何可用 token，请检查 Redis key 是否已写入，退出", "ERROR")
        sys.exit(1)

    if args.dry_run:
        log(f"[dry-run] 将上麦 {len(users)} 人：{', '.join(str(u) for u, _ in users)}")
        return

    seated = seed_phase(users, args, stats)
    if not seated:
        log("没有任何用户上麦成功，请检查 token/房间号，退出", "ERROR")
        sys.exit(1)
    log(f"种子阶段完成：{len(seated)} 人上麦 | "
        + " ".join(f"seat{u['seat']}→{u['uid']}" for u in sorted(seated, key=lambda x: x["seat"])))

    # --- 心跳 ---
    stop_event = threading.Event()
    threads = []
    for u in seated:
        t = threading.Thread(target=heartbeat_worker, args=(u, args, stop_event, stats),
                             name=f"hb-{u['uid']}", daemon=True)
        t.start()
        threads.append(t)
    log(f"心跳已启动：{len(threads)} 个线程 × 每 {args.interval}s 一次（Ctrl+C 随时可停）")

    start = time.monotonic()
    try:
        while True:
            remaining = args.duration - (time.monotonic() - start)
            if remaining <= 0:
                log("到达设定时长，准备退出")
                break
            if stop_event.wait(min(60, remaining)):
                break
            s = stats.snapshot()
            log(f"⏱ 存活检查：在麦 {len(seated)} 人 | 心跳 OK {s['hb_ok']} / 失败 {s['hb_fail']}")
    except KeyboardInterrupt:
        log("收到 Ctrl+C，正在优雅退出…")

    stop_event.set()
    for t in threads:
        t.join(timeout=5)

    s = stats.snapshot()
    log("======== 运行汇总 ========")
    log(f"运行时长 {(time.monotonic() - start):.0f}s | 名单 {len(UID_LIST)} → 有凭证 {len(users)} "
        f"→ 在麦 {len(seated)}")
    log(f"进房 OK {s['in_ok']} / 失败 {s['in_fail']} | 上麦 OK {s['up_ok']} / 失败 {s['up_fail']}")
    log(f"心跳累计 OK {s['hb_ok']} / 失败 {s['hb_fail']}")


if __name__ == "__main__":
    main()
