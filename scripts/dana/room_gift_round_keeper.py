#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
room_gift_round_keeper.py — 倒序取 token、分批上麦互送礼物造收礼记录（测试环境专用）

功能流程（每一轮）：
    1. 从 Redis 扫描 temp_token:*，按 uid 倒序（降序）排好，每轮取其中连续的
       --batch-size 个（默认 30）token，一轮一批，取完即停；
    2. 本批用户逐个进房(inRoom) → 上麦(voice_up)，座位按 1..seatNum 顺序分配，
       自动跳过已占/封麦座位；每轮都重新拉 inRoom，不沿用上一轮名单；
    3. 上麦成功的用户各起一个心跳线程，每 --interval 秒 heartbeat 保活；
    4. 本轮麦位用户互送：人数为偶数时两两配对（A→B 与 B→A 各一次）；
       人数为奇数时改环形（每人送下一位、末位回送第一位）。两种方式都保证
       每人恰好送出 1 次、收到 1 次，同一轮内不出现重复的一对；
    5. 满 --round-seconds 秒（默认 60）后停止心跳、全部下麦(voice_down)，
       换下一批 30 个 token 继续；token 取完即退出。

运行示例：
    python3 room_gift_round_keeper.py --ruid 1101230                # 默认 30 人/轮、每轮 60s
    python3 room_gift_round_keeper.py --ruid 1101230 --gift-id 61323 --gift-num 7
    python3 room_gift_round_keeper.py --ruid 1101230 --batch-size 10 --round-seconds 20  # 冒烟

与 room_seat_keeper.py 的关系：
    取数（Redis RESP 客户端）、请求头、inRoom/sendmsg/heartbeat 封装、座位分配、
    心跳线程全部沿用原脚本的做法；本脚本只把「取数顺序改成倒序 + 分批」、
    新增「两两互送」与「每轮换批」的轮次编排，其余业务参数未增删。

礼物接口：POST /api/v1/props/gift/multiSend
    请求体与项目内已验过的 domains/gift.py 一致：
    {"rid","fuid","ip":"","content":{"seat","propid","num","tidList","seatList","isall"},"backpack":false}
    数量只允许 1 / 7 / 77 / 177 / 777。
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

# ---------------------------------------------------------------------------
# 全局常量（与 room_seat_keeper.py 保持一致，来自抓包）
# ---------------------------------------------------------------------------
DEFAULT_BASE_URL = "http://192.168.0.233:9000"
REDIS_HOST = "192.168.0.233"
REDIS_PORT = 6379
TOKEN_KEY_PREFIX = "temp_token:"

PATH_IN_ROOM = "/api/v1/room/action/inRoom"
PATH_SENDMSG = "/api/v1/room/action/sendmsg"
PATH_HEARTBEAT = "/api/v1/room/action/heartbeat"
PATH_GIFT = "/api/v1/props/gift/multiSend"

GIFT_NUMS = (1, 7, 77, 177, 777)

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
    """线程安全日志（多线程下 print 可能写半行）。"""
    elapsed = time.monotonic() - _t0
    stamp = datetime.now().strftime("%H:%M:%S")
    with _print_lock:
        print(f"[{stamp} +{elapsed:06.1f}s] [{level:<4}] {msg}", flush=True)


# ---------------------------------------------------------------------------
# 极简 Redis 客户端（RESP 协议，与 room_seat_keeper.py 相同实现）
# ---------------------------------------------------------------------------
class SimpleRedis:
    def __init__(self, host: str, port: int, timeout: float = 5.0):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.rfile = self.sock.makefile("rb")

    def _cmd(self, *args) -> object:
        buf = b"*%d\r\n" % len(args)
        for a in args:
            if isinstance(a, int):
                a = str(a)
            a = a.encode() if isinstance(a, str) else a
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

    def scan_all(self, match: str, count: int = 2000) -> list:
        """SCAN 游标遍历全库（一次 SCAN 只回一小片）。"""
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
# HTTP 封装（与 room_seat_keeper.py 相同）
# ---------------------------------------------------------------------------
def build_headers(token: str, device_id: str) -> dict:
    """token/deviceid/time 三个字段每个请求都重新取，其余复刻抓包。"""
    h = dict(STATIC_HEADERS)
    h["token"] = token
    h["deviceid"] = device_id
    h["time"] = str(int(time.time() * 1000))
    return h


def parse_room_state(data) -> tuple:
    """从 inRoom 响应取 (seat_total, occupied{seat:uid}, blocked{seat})。"""
    data = data or {}
    legacy = data.get("roomInfo") or {}
    room_mode = data.get("roomMode") or legacy.get("roomMode") or {}
    sound_list = data.get("soundList") or legacy.get("soundList") or []
    blockade = data.get("wheatBlockade") or legacy.get("wheatBlockade") or []

    try:
        seat_total = int(room_mode.get("seatNum"))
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
            if str(wb.get("status", "0")) != "0":
                blocked.add(int(wb["id"]))
        except (KeyError, TypeError, ValueError):
            continue
    return seat_total, occupied, blocked


def api_post(session: requests.Session, base_url: str, path: str,
             token: str, device_id: str, payload=None, query=None):
    """统一 POST，返回 (code, msg, data)；code=None 表示请求本身失败。"""
    try:
        resp = session.post(
            base_url + path,
            params=query,
            json=payload,
            headers=build_headers(token, device_id),
            timeout=(5, 10),
        )
    except requests.RequestException as e:
        return None, f"网络异常: {e}", None
    try:
        body = resp.json()
    except ValueError:
        return None, f"HTTP {resp.status_code} 非 JSON 响应", None
    return body.get("code"), body.get("msg", ""), body.get("data")


# ---------------------------------------------------------------------------
# 统计：心跳计数 + 送礼/收礼去重集合（跨线程安全）
# ---------------------------------------------------------------------------
class Stats:
    def __init__(self):
        self._lock = threading.Lock()
        self.in_ok = 0
        self.in_fail = 0
        self.up_ok = 0
        self.up_fail = 0
        self.hb_ok = 0
        self.hb_fail = 0
        self.gift_ok = 0
        self.gift_fail = 0
        self.senders = set()      # 全程去重送礼人
        self.receivers = set()    # 全程去重收礼人
        self.poor = set()         # 送礼时余额不足（500299）的账号，收尾统一提示

    def add(self, key: str, n: int = 1):
        with self._lock:
            setattr(self, key, getattr(self, key) + n)

    def record_gift(self, sender: int, receiver: int, ok: bool, code=None):
        with self._lock:
            if ok:
                self.gift_ok += 1
                self.senders.add(sender)
                self.receivers.add(receiver)
            else:
                self.gift_fail += 1
                if code == 500299:
                    self.poor.add(sender)

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "in_ok": self.in_ok, "in_fail": self.in_fail,
                "up_ok": self.up_ok, "up_fail": self.up_fail,
                "hb_ok": self.hb_ok, "hb_fail": self.hb_fail,
                "gift_ok": self.gift_ok, "gift_fail": self.gift_fail,
                "senders": len(self.senders), "receivers": len(self.receivers),
                "poor": len(self.poor),
            }


# ---------------------------------------------------------------------------
# 第一步：从 Redis 拉用户凭证（倒序）
# ---------------------------------------------------------------------------
def fetch_users_desc(redis_host: str, redis_port: str) -> list:
    """扫描 temp_token:* → [(uid, token)]，按 uid 数字倒序（降序）返回全量。

    key 形如 temp_token:1101283，冒号后是 uid；value 带引号需 strip。
    倒序是需求指定的取数顺序：每轮从列表头部往后切片，取完即停。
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
        users.sort(key=lambda x: x[0], reverse=True)   # 倒序
        return users
    finally:
        r.close()


# ---------------------------------------------------------------------------
# 第二步：本轮进房 + 上麦
# ---------------------------------------------------------------------------
def seat_batch(batch: list, args, stats: Stats) -> list:
    """逐个进房、上麦，返回上麦成功名单 [{uid, token, seat, device_id}]。

    与 room_seat_keeper.seed_phase 相同：顺序执行，每次 inRoom 都用响应里的
    soundList/wheatBlockade 刷新服务器真值，座位按 1..N 取第一个空位。
    """
    seated, occupied, blocked = [], {}, set()
    seat_total = args.seats
    session = new_session()

    for i, (uid, token) in enumerate(batch, 1):
        free = [s for s in range(1, seat_total + 1)
                if s not in occupied and s not in blocked]
        if not free:
            log(f"麦位已占满（{seat_total} 个），本批剩余 {len(batch) - i + 1} 个用户跳过")
            break

        device_id = str(uuid.uuid4())
        code, msg, data = api_post(session, args.base_url, PATH_IN_ROOM,
                                   token, device_id, payload={"ruid": args.ruid})
        if code != 200:
            stats.add("in_fail")
            log(f"({i}/{len(batch)}) uid={uid} 进房失败 code={code} msg={msg}，跳过", "WARN")
            continue
        stats.add("in_ok")

        new_total, new_occupied, new_blocked = parse_room_state(data)
        if new_total:
            seat_total = new_total
        occupied.update(new_occupied)
        blocked |= new_blocked

        mine = next((int(s) for s, u in occupied.items() if u == str(uid)), None)
        if mine is not None:
            log(f"({i}/{len(batch)}) uid={uid} 已在麦上（座位 {mine}），直接纳入心跳")
            seated.append({"uid": uid, "token": token, "seat": mine, "device_id": device_id})
            continue

        free = [s for s in range(1, seat_total + 1)
                if s not in occupied and s not in blocked]
        if not free:
            log(f"麦位已占满（{seat_total} 个），本批剩余用户跳过")
            break
        seat = free[0]

        inner = json.dumps({"seat": str(seat)})
        code, msg, _ = api_post(session, args.base_url, PATH_SENDMSG, token, device_id,
                                payload={"rid": args.ruid, "uri": "voice_up", "body": inner})
        if code != 200:
            stats.add("up_fail")
            log(f"({i}/{len(batch)}) uid={uid} 上麦失败 seat={seat} code={code} msg={msg}，跳过", "WARN")
            continue
        stats.add("up_ok")
        occupied[seat] = str(uid)
        seated.append({"uid": uid, "token": token, "seat": seat, "device_id": device_id})
        log(f"({i}/{len(batch)}) uid={uid} 进房+上麦成功 → 座位 {seat}")

    return seated


# ---------------------------------------------------------------------------
# 第三步：心跳线程（与 room_seat_keeper.heartbeat_worker 相同，去掉公屏）
# ---------------------------------------------------------------------------
def heartbeat_worker(user: dict, args, stop_event: threading.Event, stats: Stats):
    """每 --interval 秒一次 heartbeat?ruid=&uid=，stop_event 唤醒即退出。"""
    uid, seat = user["uid"], user["seat"]
    session = new_session()
    n = 0
    try:
        while not stop_event.is_set():
            n += 1
            code, msg, _ = api_post(session, args.base_url, PATH_HEARTBEAT,
                                    user["token"], user["device_id"],
                                    payload=None, query={"ruid": args.ruid, "uid": uid})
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
# 第四步：两两互送
# ---------------------------------------------------------------------------
def build_edges(users: list, round_no: int) -> list:
    """生成本轮的送礼有向边 [(sender, receiver), ...]，保证每人送出 1 次、收到 1 次。

    * 先按轮次左移（round_no % n）轮转名单，让不同轮次搭出不同组合；
    * 人数为偶数：相邻两人成对，A→B 与 B→A 各一条（两两互送）；
    * 人数为奇数：无法完全两两配对，改为环形——每人送给下一位，最后一位回送第一位。
      这样每个人依然「既有送礼也有收礼」，且本轮内不会出现重复的一对。
    """
    n = len(users)
    if n < 2:
        return []
    shift = round_no % n
    ordered = users[shift:] + users[:shift]

    if n % 2 == 0:
        edges = []
        for i in range(0, n, 2):
            a, b = ordered[i], ordered[i + 1]
            edges.append((a, b))
            edges.append((b, a))
        return edges

    return [(ordered[i], ordered[(i + 1) % n]) for i in range(n)]


def send_gift(session: requests.Session, args, sender: dict, receiver: dict) -> tuple:
    """A→B 送一次礼物，返回 (ok, code, msg)。数量/礼物 ID 均来自命令行参数。"""
    body = {
        "rid": args.ruid,
        "fuid": str(sender["uid"]),
        "ip": "",
        "content": {
            "seat": str(sender["seat"]),
            "propid": str(args.gift_id),
            "num": args.gift_num,
            "tidList": [str(receiver["uid"])],
            "seatList": [str(receiver["seat"])],
            "isall": 0,
        },
        "backpack": False,
    }
    code, msg, _ = api_post(session, args.base_url, PATH_GIFT,
                            sender["token"], sender["device_id"], payload=body)
    return code == 200, code, msg


def gift_round(seated: list, args, stats: Stats, round_no: int) -> tuple:
    """本轮互送：打印每次 from→to 结果，返回 (本轮送礼去重集合, 本轮收礼去重集合)。"""
    edges = build_edges(seated, round_no)
    round_senders, round_receivers = set(), set()

    for sender, receiver in edges:
        ok, code, msg = send_gift(session_for(sender), args, sender, receiver)
        stats.record_gift(sender["uid"], receiver["uid"], ok, code)
        if ok:
            round_senders.add(sender["uid"])
            round_receivers.add(receiver["uid"])
            log(f"[送礼] {sender['uid']}(seat{sender['seat']}) → "
                f"{receiver['uid']}(seat{receiver['seat']}) 成功")
        else:
            log(f"[送礼] {sender['uid']}(seat{sender['seat']}) → "
                f"{receiver['uid']}(seat{receiver['seat']}) 失败 "
                f"code={code} msg={msg}", "WARN")

    return round_senders, round_receivers


def session_for(user: dict) -> requests.Session:
    """每个用户复用一个 Session（keep-alive）；懒建后缓存在 user 字典里。"""
    sess = user.get("_session")
    if sess is None:
        sess = new_session()
        user["_session"] = sess
    return sess


# ---------------------------------------------------------------------------
# 第五步：本轮收尾 —— 停心跳、全部下麦
# ---------------------------------------------------------------------------
def release_batch(seated: list, args) -> None:
    """voice_down 下麦，把座位让给下一批；失败只告警不中断。"""
    for user in seated:
        payload = {"rid": args.ruid, "uri": "voice_down", "body": json.dumps({})}
        code, msg, _ = api_post(session_for(user), args.base_url, PATH_SENDMSG,
                                user["token"], user["device_id"], payload=payload)
        if code != 200:
            log(f"[下麦] uid={user['uid']} seat={user['seat']} 失败 code={code} msg={msg}", "WARN")
        sess = user.pop("_session", None)
        if sess is not None:
            sess.close()
    time.sleep(1.0)   # 给服务端一点时间把下麦状态落库，避免下一批上麦时座位仍显示被占


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def parse_args():
    p = argparse.ArgumentParser(
        description="倒序分批取 token → 上麦保活 → 麦上用户两两互送 → 换下一批",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    p.add_argument("--ruid", required=True, help="房间 ID（房间主的 uid），如 1101230")
    p.add_argument("--base-url", default=DEFAULT_BASE_URL, help="服务端地址")
    p.add_argument("--redis-host", default=REDIS_HOST)
    p.add_argument("--redis-port", type=int, default=REDIS_PORT)
    p.add_argument("--batch-size", type=int, default=30,
                   help="每轮取多少个 token（倒序，从列表头开始逐个批次切）")
    p.add_argument("--round-seconds", type=int, default=60,
                   help="每轮保活/互送时长（秒），到点换下一批")
    p.add_argument("--interval", type=int, default=10, help="心跳间隔（秒）")
    p.add_argument("--seats", type=int, default=30,
                   help="座位总数兜底值；服务器 inRoom 返回的 seatNum 会覆盖它")
    p.add_argument("--gift-id", default="61291", help="礼物 ID")
    p.add_argument("--gift-num", type=int, default=1, choices=GIFT_NUMS,
                   help=f"每次赠送数量，只允许 {GIFT_NUMS}")
    p.add_argument("--max-rounds", type=int, default=0,
                   help="最多跑几轮，0=直到 token 取完")
    p.add_argument("--verbose", action="store_true", help="打印每一次成功心跳")
    return p.parse_args()


def run_round(seated: list, args, stats: Stats, round_no: int) -> None:
    """一轮：心跳线程 + 互送 + 等待到点 + 收尾。"""
    stop_event = threading.Event()
    threads = []
    for u in seated:
        t = threading.Thread(target=heartbeat_worker, args=(u, args, stop_event, stats),
                             name=f"hb-{u['uid']}", daemon=True)
        t.start()
        threads.append(t)
    log(f"心跳已启动：{len(threads)} 个线程 × 每 {args.interval}s 一次")

    start = time.monotonic()
    round_senders, round_receivers = gift_round(seated, args, stats, round_no)

    remaining = args.round_seconds - (time.monotonic() - start)
    if remaining > 0:
        time.sleep(remaining)

    stop_event.set()
    for t in threads:
        t.join(timeout=5)

    log(f"本轮汇总：上麦 {len(seated)} 人 | 送礼去重 {len(round_senders)} 人 | "
        f"收礼去重 {len(round_receivers)} 人")
    log(f"本轮送礼用户：{sorted(round_senders)}")
    log(f"本轮收礼用户：{sorted(round_receivers)}")


def main():
    args = parse_args()
    stats = Stats()
    log(f"目标房间 ruid={args.ruid} | 服务端 {args.base_url} | "
        f"每轮 {args.batch_size} 人 × {args.round_seconds}s | "
        f"礼物 {args.gift_id}×{args.gift_num}")

    users = fetch_users_desc(args.redis_host, args.redis_port)
    if not users:
        log("Redis 里没有可用用户，退出", "ERROR")
        sys.exit(1)
    log(f"倒序取数：共 {len(users)} 个 token，uid 范围 {users[0][0]} → {users[-1][0]}")

    batch_size = max(2, args.batch_size)
    batches = [users[i:i + batch_size] for i in range(0, len(users), batch_size)]
    if args.max_rounds > 0:
        batches = batches[:args.max_rounds]
    log(f"共 {len(batches)} 轮，每轮 {batch_size} 个 token（末轮可能不足）")

    try:
        for round_no, batch in enumerate(batches, 1):
            uids = [u for u, _ in batch]
            log("=" * 70)
            log(f"第 {round_no}/{len(batches)} 轮开始 | 本批 {len(batch)} 个 token | "
                f"uid: {uids}")

            seated = seat_batch(batch, args, stats)
            if not seated:
                log(f"第 {round_no} 轮无人上麦成功，跳过本轮", "WARN")
                continue
            log(f"本轮麦位用户（{len(seated)} 人）：" +
                ", ".join(f"seat{u['seat']}→{u['uid']}" for u in seated))

            run_round(seated, args, stats, round_no)
            release_batch(seated, args)
            log(f"第 {round_no} 轮结束：已下麦 {len(seated)} 人，准备换批")
    except KeyboardInterrupt:
        log("收到 Ctrl+C，正在退出…")

    s = stats.snapshot()
    log("======== 全程汇总 ========")
    log(f"进房 OK {s['in_ok']} / 失败 {s['in_fail']} | "
        f"上麦 OK {s['up_ok']} / 失败 {s['up_fail']} | "
        f"心跳 OK {s['hb_ok']} / 失败 {s['hb_fail']}")
    log(f"送礼 OK {s['gift_ok']} / 失败 {s['gift_fail']}")
    log(f"全程去重送礼人数 {s['senders']} | 全程去重收礼人数 {s['receivers']}")
    if s["poor"]:
        log(f"提示：{s['poor']} 个账号送礼时余额不足（500299），这些账号本轮没有送出礼物；"
            f"可用 scripts/dana/admin_grant_coin.py 补币后重跑", "WARN")


if __name__ == "__main__":
    main()
