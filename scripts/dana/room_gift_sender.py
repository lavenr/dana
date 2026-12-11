#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
room_gift_sender.py — 麦上全员互送礼脚本（测试环境专用）

配合 room_seat_keeper.py 使用：先让用户上麦，再跑本脚本给麦上用户送礼物。

功能流程：
    1. 从 Redis 扫描 temp_token:<uid>，建立 uid → token 的凭证表
    2. 用房间主的 token 调 inRoom，实时获取当前麦上名单（soundList 是服务器真值）
    3. 串行循环麦上列表：每个用户以自己的身份调 multiSend，
       给「除自己外的所有麦上用户」各送 1 个礼物（tidList 剔除送礼者本人）
    4. code=200 记录成功并打印送礼后余额；任何失败（含余额不足）只打印、
       不中断，继续下一个人，最后输出汇总

运行示例：
    python3 room_gift_sender.py --ruid 1101230                    # 全麦位循环送礼
    python3 room_gift_sender.py --ruid 1101239 --limit 1          # 冒烟：只让第 1 个麦位的人送
    python3 room_gift_sender.py --ruid 1101239 --dry-run          # 演练：只打印计划不发请求

为什么是串行循环而不是并发？
    需求明确「单个循环送，循环完整个麦位列表」。串行还有两个额外好处：
    a) 送礼会触发全房广播（screenMessageDto），串行时服务端压力和日志顺序
       都可控，出问题能对应到「哪一个人哪一次发送」；
    b) 余额不足等失败场景天然被隔离——上一个人的失败不影响下一个人。
    真要做压测再改并发，那是另一个工具的职责。

为什么麦上名单用 inRoom 现查而不是读本地文件？
    麦位是动态状态：有人被踢、有人下麦、座位被封，本地文件一定过期。
    inRoom 响应里的 roomInfo.soundList 就是服务器认定的「谁在几号麦」，
    以它为准等于把状态一致性问题交给服务器，脚本不用自己维护账本。

为什么做成单文件、依赖只有 requests？
    与 room_seat_keeper.py 同一套约定：测试工具拷走就能跑，
    Redis 客户端用 60 行原生 socket 实现 RESP 协议，不引入 redis-py。
"""

import argparse
import socket
import sys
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
# 环境常量（与 room_seat_keeper.py 保持一致）
# ---------------------------------------------------------------------------
DEFAULT_BASE_URL = "http://192.168.0.233:9000"
REDIS_HOST = "192.168.0.233"
REDIS_PORT = 6379
TOKEN_KEY_PREFIX = "temp_token:"       # Redis 里用户凭证的 key 前缀：temp_token:<uid>

PATH_IN_ROOM = "/api/v1/room/action/inRoom"
PATH_GIFT_MULTI_SEND = "/api/v1/props/gift/multiSend"

# ---------------------------------------------------------------------------
# 写死的业务参数（需求约定：不做成命令行参数，改这里即可）
# 取自抓包示例：propid=61456 的礼物单价 50 金币（响应 allCoin=50）
# ---------------------------------------------------------------------------
PROPID = "61291"       # 礼物 ID（字符串，与服务端一致）
GIFT_NUM = 77           # 每次发送的礼物数量（整数）
ISALL = 1              # 全麦送礼标记（整数 1，抓包原样）
BACKPACK = False       # 不走背包库存，直接钱包扣费

# 复刻自 iOS 抓包的静态请求头（与用户无关的部分），服务端可能校验其中部分字段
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

_t0 = time.monotonic()   # 程序启动时刻，日志前缀显示相对时间


def log(msg: str, level: str = "INFO") -> None:
    """统一日志格式，与 room_seat_keeper.py 输出风格一致，方便对照看。"""
    elapsed = time.monotonic() - _t0
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp} +{elapsed:06.1f}s] [{level:<4}] {msg}", flush=True)


# ---------------------------------------------------------------------------
# 极简 Redis 客户端（原生 socket 实现 RESP 协议，同 room_seat_keeper.py）
# 只需要 SCAN + GET 两个命令，自己实现换取「除 requests 外零第三方依赖」
# ---------------------------------------------------------------------------
class SimpleRedis:
    def __init__(self, host: str, port: int, timeout: float = 5.0):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.rfile = self.sock.makefile("rb")

    def _cmd(self, *args) -> object:
        """发送一条命令并解析响应，参数统一按 bulk string 编码。"""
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

    def scan_all(self, match: str, count: int = 2000) -> list:
        """SCAN 必须带游标循环到 cursor=0，否则只能拿到第一批 key。"""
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
    每次请求组装独立请求头：
    * token：送礼人自己的凭证——这就是「根据麦位 UID 拿对应 token」的落点，
      服务端靠它识别「这次送礼是谁发的」，用别人的 token 发 = 身份造假。
    * deviceid / time：随机 UUID + 当前毫秒时间戳，贴近真实客户端行为。
    """
    h = dict(STATIC_HEADERS)
    h["token"] = token
    h["deviceid"] = device_id
    h["time"] = str(int(time.time() * 1000))
    return h


def api_post(session: requests.Session, base_url: str, path: str,
             token: str, device_id: str, payload=None):
    """
    统一 POST 封装，返回 (code, msg, data)。
    code 为 None 表示请求本身没成功（网络异常 / 响应不是 JSON），
    这样调用方只需判断 code == 200，不用分别处理两类异常。
    """
    try:
        resp = session.post(base_url + path, json=payload,
                            headers=build_headers(token, device_id),
                            timeout=(5, 10))
    except requests.RequestException as e:
        return None, f"网络异常: {e}", None
    try:
        body = resp.json()
    except ValueError:
        return None, f"HTTP {resp.status_code}  非 JSON 响应", None
    return body.get("code"), body.get("msg", ""), body.get("data")


# ---------------------------------------------------------------------------
# 第一步：Redis 凭证表
# ---------------------------------------------------------------------------
def load_tokens(args) -> dict:
    """
    扫描 temp_token:* 全部 key，返回 {uid 字符串: token}。
    * value 实测首尾带英文双引号（写入时被 JSON 字符串序列化过），
      必须 strip('"')，否则 token 头里带引号，服务端必拒。
    * 这里不设数量上限、不预先筛选：麦上是谁不可预知，
      先把全量凭证拉到手，之后按麦上 uid 现取现用。
    """
    r = SimpleRedis(args.redis_host, args.redis_port)
    try:
        keys = r.scan_all(f"{TOKEN_KEY_PREFIX}*")
        tokens = {}
        for k in keys:
            uid = k[len(TOKEN_KEY_PREFIX):]
            token = ((r.get(k) or "")).strip().strip('"')
            if uid.isdigit() and token:
                tokens[uid] = token
        log(f"Redis 凭证表就绪：{len(tokens)} 个用户（temp_token:*）")
        return tokens
    finally:
        r.close()


# ---------------------------------------------------------------------------
# 第二步：实时获取麦上名单
# ---------------------------------------------------------------------------
def fetch_onmic_users(session, args, tokens) -> list:
    """
    调 inRoom 拿当前麦上名单，返回 [{uid:int, seat:int}] 按座位升序。

    用谁的 token 调 inRoom？
        优先房间主（ruid）的——进房查名单是房主的正常行为；
        ruid 的 token 不在 Redis 时退而求其次用任意一个可用凭证，
        因为 inRoom 的响应体对任何进房者都一样，都带全量 soundList。

    为什么过滤 seat < 1？
        soundList 里可能混有非麦上成员（座位 0/-1 之类的占位条目），
        真正的麦位从 1 开始编号；过滤掉避免把观众也塞进 tidList。
    """
    caller_uid = str(args.ruid) if str(args.ruid) in tokens else next(iter(tokens), None)
    if not caller_uid:
        log("Redis 里没有任何可用 token，无法查询麦位", "ERROR")
        sys.exit(1)
    if caller_uid != str(args.ruid):
        log(f"房间主 {args.ruid} 的 token 不在 Redis，改用 uid={caller_uid} 的凭证查询麦位", "WARN")

    device_id = str(uuid.uuid4())
    code, msg, data = api_post(session, args.base_url, PATH_IN_ROOM,
                               tokens[caller_uid], device_id,
                               payload={"ruid": str(args.ruid)})
    if code != 200:
        log(f"进房查麦位失败 code={code} msg={msg}", "ERROR")
        sys.exit(1)

    # 实测当前服务端把 roomMode / soundList / wheatBlockade 放在 data 顶层；
    # 兼容回退到 roomInfo 里找一层（老版本结构），两边都取不到才真是空房间。
    data = data or {}
    legacy = data.get("roomInfo") or {}
    room_mode = data.get("roomMode") or legacy.get("roomMode") or {}
    sound_list = data.get("soundList") or legacy.get("soundList") or []
    seat_total = room_mode.get("seatNum")
    users = []
    for person in sound_list or []:
        try:
            uid, seat = int(person["uid"]), int(person["seat"])
        except (KeyError, TypeError, ValueError):
            continue
        if seat >= 1:
            users.append({"uid": uid, "seat": seat})
    users.sort(key=lambda u: u["seat"])
    log(f"实时麦上名单：{len(users)} 人（总座位 {seat_total}）｜"
        + " ".join(f"seat{u['seat']}→{u['uid']}" for u in users))
    return users


# ---------------------------------------------------------------------------
# 第三步：串行送礼循环
# ---------------------------------------------------------------------------
def build_gift_payload(sender: dict, targets: list) -> dict:
    """
    组装 multiSend 请求体，字段类型严格对齐抓包示例：
    字符串的（uid/seat/propid）保持字符串，整数的（num/isall）保持整数——
    强类型接口里 "1" 和 1 是两回事，类型对不上服务端可能直接报参数错误。
    """
    return {
        "rid": str(sender["rid"]),
        "fuid": str(sender["uid"]),
        "ip": "",
        "content": {
            "seat": str(sender["seat"]),
            "propid": PROPID,
            "num": GIFT_NUM,
            "tidList": [str(t["uid"]) for t in targets],
            "seatList": [str(t["seat"]) for t in targets],
            "isall": ISALL,
        },
        "backpack": BACKPACK,
    }


def gift_loop(session, args, users: list, tokens: dict) -> dict:
    """
    串行遍历麦上列表，每人发一次「给其余所有麦上用户」的礼物。
    返回统计 dict：ok / fail / skip 无凭证 / skip 单人，及失败明细。

    失败策略（需求约定）：余额不足等任何失败都只打印，不中断——
    一个钱包空的用户不应该影响后面有余额用户的送礼行为，
    汇总时再统一列出失败名单，方便事后核对。
    """
    stats = {"ok": 0, "fail": 0, "no_token": 0, "alone": 0, "failures": []}
    senders = users[: args.limit] if args.limit > 0 else users

    for i, u in enumerate(senders, 1):
        uid, seat = u["uid"], u["seat"]
        token = tokens.get(str(uid))
        if not token:
            stats["no_token"] += 1
            log(f"({i}/{len(senders)}) uid={uid} seat={seat} Redis 无凭证，跳过", "WARN")
            continue

        # 核心规则：tidList = 麦上全员 − 自己（不能送礼给自己）
        targets = [t for t in users if t["uid"] != uid]
        if not targets:
            stats["alone"] += 1
            log(f"({i}/{len(senders)}) uid={uid} seat={seat} 麦上只有自己，无人可送，跳过")
            continue

        sender = {"uid": uid, "seat": seat, "rid": args.ruid}
        payload = build_gift_payload(sender, targets)

        if args.dry_run:
            log(f"({i}/{len(senders)}) [dry-run] uid={uid} seat={seat} → "
                f"将送 {GIFT_NUM} 个礼物(propid={PROPID})给 {len(targets)} 人："
                f"{[t['uid'] for t in targets]}")
            continue

        device_id = str(uuid.uuid4())
        code, msg, data = api_post(session, args.base_url, PATH_GIFT_MULTI_SEND,
                                   token, device_id, payload=payload)
        if code == 200:
            stats["ok"] += 1
            d = data or {}
            gift_info = ((d.get("screenMessageDto") or {}).get("gift")) or {}
            log(f"({i}/{len(senders)}) uid={uid} seat={seat} 送礼成功 → 目标 {len(targets)} 人 | "
                f"扣费 allCoin={gift_info.get('allCoin', '?')} | "
                f"余额 coin={d.get('coinTotal', '?')} diamond={d.get('diamondTotal', '?')}")
        else:
            stats["fail"] += 1
            stats["failures"].append(f"uid={uid} seat={seat} code={code} msg={msg}")
            # 余额不足就落在这条打印里：看 code/msg 即可定位是谁的钱包不够
            log(f"({i}/{len(senders)}) uid={uid} seat={seat} 送礼失败 code={code} msg={msg}", "WARN")

        if args.interval > 0:
            time.sleep(args.interval)

    return stats


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def parse_args():
    p = argparse.ArgumentParser(
        description="麦上全员互送礼：实时查麦位 → 每人给其他麦上用户送礼 → 失败打印不中断",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    p.add_argument("--ruid", default="1101239", help="房间 ID（房间主的 uid）")
    p.add_argument("--base-url", default=DEFAULT_BASE_URL, help="服务端地址")
    p.add_argument("--redis-host", default=REDIS_HOST)
    p.add_argument("--redis-port", type=int, default=REDIS_PORT)
    p.add_argument("--limit", type=int, default=0, help="只让前 N 个麦位用户送礼，0=全部")
    p.add_argument("--interval", type=float, default=0.2, help="两次送礼之间的间隔秒数")
    p.add_argument("--dry-run", action="store_true", help="演练模式：只打印送礼计划，不真正发请求")
    return p.parse_args()

def main():
    args = parse_args()
    log(f"目标房间 ruid={args.ruid} | 礼物 propid={PROPID} ×{GIFT_NUM} | "
        f"模式={'dry-run 演练' if args.dry_run else '真实发送'}")

    tokens = load_tokens(args)

    session = requests.Session()   # 串行流程共用一个连接，keep-alive 复用
    users = fetch_onmic_users(session, args, tokens)
    if not users:
        log("麦上没有人，先用 room_seat_keeper.py 上麦再运行本脚本", "ERROR")
        sys.exit(1)

    stats = gift_loop(session, args, users, tokens)

    log("======== 运行汇总 ========")
    log(f"麦上 {len(users)} 人 | 成功 {stats['ok']} | 失败 {stats['fail']} | "
        f"无凭证跳过 {stats['no_token']} | 单人无人可送 {stats['alone']}"
        + ("（dry-run 未真实发送）" if args.dry_run else ""))
    for f in stats["failures"]:
        log(f"失败明细：{f}", "WARN")


if __name__ == "__main__":
    main()
