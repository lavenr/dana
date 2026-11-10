#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
batch_gift.py — 批量送礼脚本（测试环境专用）

功能：
    取 Redis 前 50 个 temp_token，让这 50 个用户各以自己的身份，
    给同一个目标用户送礼物（参数按需求方给定模板原样照搬）。

请求体模板（fuid 是唯一随人变化的字段：它标识"谁送的礼"，
    其余字段全部固定）：
    {"rid":"1101229","fuid":"<当前uid>","ip":"",
     "content":{"seat":"","propid":"61504","num":1,
                "tidList":["1101229"],"seatList":["1"],"isall":1},
     "backpack":false}

    关于 content.seat 留空：按需求方约定，送礼人不在麦上也能送礼，
    座位字段就留空串，服务端不据此校验——所以脚本不做麦位查询。

流程：
    1. SCAN 全库 temp_token:* → 解析 uid → GET 取值去引号 → 按 uid 数字升序取前 50
    2. 逐个用户 POST multiSend，token 放进各自请求头
    3. 成功打印扣费(allCoin)与余额(coin/diamond)；失败(含余额不足)只打印不中断
    4. 最后输出汇总与失败明细

运行示例：
    python3 batch_gift.py                   # 前 50 个用户各送一次
    python3 batch_gift.py --dry-run         # 演练：只打印请求体，不发请求
    python3 batch_gift.py --limit 2         # 冒烟：只让前 2 个用户送
    python3 batch_gift.py --top 10          # 改成取前 10 个 token

为什么串行？
    送礼会触发全房广播（screenMessageDto），串行时服务端压力与日志顺序都可控，
    每一笔都能对应到"谁送的、花了多少"。总量 50 笔，串行几秒完成，无需并发。
"""

import argparse
import socket
import sys
import time
import uuid
from datetime import datetime

import requests

# ---------------------------------------------------------------------------
# 固定配置
# ---------------------------------------------------------------------------
ROOM_ID = "1101229"                  # 房间 ID（= 目标用户 uid）
TARGET_UID = "1101229"               # 收礼人 uid
TARGET_SEAT = "1"                    # 收礼人所在麦位
PROPID = "61504"                     # 礼物 ID（字符串，与模板一致）
GIFT_NUM = 1                         # 礼物数量（整数）
ISALL = 1                            # 全麦标记（整数，按模板原样）
BACKPACK = False                     # 不走背包，直接钱包扣费

TOP_N = 50                           # 取 Redis 前多少个 token（uid 升序）

DEFAULT_BASE_URL = "http://192.168.0.233:9000"
REDIS_HOST = "192.168.0.233"
REDIS_PORT = 6379
TOKEN_KEY_PREFIX = "temp_token:"     # Redis 里用户凭证的 key 前缀：temp_token:<uid>

PATH_GIFT_MULTI_SEND = "/api/v1/props/gift/multiSend"

# ---------------------------------------------------------------------------
# 业务码：实测这些返回码含义各不相同，混在一起统计会让结果失真。
#   500299 Insufficient balance.   钱包不够（最常见的批量失败原因）
#   500300 You can't send it to yourself.  把自己当收礼人
#   302    redirect status code     网关 LoginSessionHandler 拦截 = token 失效
#   null   can't send gift          SendGiftService 业务拒绝（如礼物不可送/限制）
# ---------------------------------------------------------------------------
CODE_OK = 200
CODE_TOKEN_EXPIRED = 302
CODE_NO_BALANCE = 500299
CODE_SELF = 500300
CODE_BIZ_REJECT = None           # 网关直接透传业务 msg，code 为 null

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

_t0 = time.monotonic()


def log(msg: str, level: str = "INFO") -> None:
    elapsed = time.monotonic() - _t0
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp} +{elapsed:06.1f}s] [{level:<4}] {msg}", flush=True)


# ---------------------------------------------------------------------------
# 极简 Redis 客户端（原生 socket 实现 RESP，零第三方依赖）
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
        """SCAN 必须循环游标到 "0"，一次调用只扫一小片，不循环会漏 key。"""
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
# HTTP
# ---------------------------------------------------------------------------
def build_headers(token: str, device_id: str) -> dict:
    """
    token 是「谁在送礼」的唯一身份来源，每个用户必须带自己的。
    deviceid 每次随机、time 每次刷新：贴近真实多设备客户端，避免防重放误伤。
    """
    h = dict(STATIC_HEADERS)
    h["token"] = token
    h["deviceid"] = device_id
    h["time"] = str(int(time.time() * 1000))
    return h


def api_post(session, base_url, path, token, device_id, payload):
    """返回 (code, msg, data)；code=None 表示请求本身失败（网络/非 JSON）。"""
    try:
        resp = session.post(base_url + path, json=payload,
                            headers=build_headers(token, device_id), timeout=(5, 10))
    except requests.RequestException as e:
        return None, f"网络异常: {e}", None
    try:
        body = resp.json()
    except ValueError:
        return None, f"HTTP {resp.status_code} 非 JSON 响应", None
    return body.get("code"), body.get("msg", ""), body.get("data")


# ---------------------------------------------------------------------------
# 第一步：取 Redis 前 N 个 token
# ---------------------------------------------------------------------------
def fetch_users(redis_host: str, redis_port: int, top_n: int) -> list:
    """
    SCAN 全库 temp_token:* → [(uid:int, token)]，按 uid 数字升序取前 top_n 个。
    * key 形如 temp_token:1101283，冒号后是 uid
    * value 首尾带英文双引号（JSON 字符串序列化过），必须 strip('"')，否则服务端必拒
    * 按 int 排序：字符串排序下 "1102" 会排在 "1101234" 后面，顺序不符合直觉
    """
    r = SimpleRedis(redis_host, redis_port)
    try:
        keys = r.scan_all(f"{TOKEN_KEY_PREFIX}*")
        log(f"Redis 扫描到 {len(keys)} 个 temp_token key")
        users, bad = [], []
        for k in keys:
            uid = k[len(TOKEN_KEY_PREFIX):]
            token = (r.get(k) or "").strip().strip('"')
            if not uid.isdigit() or not token:
                bad.append(k)
                continue
            users.append((int(uid), token))
        users.sort(key=lambda x: x[0])
        if bad:
            log(f"跳过 {len(bad)} 个异常条目（uid 非数字或 token 为空）：{bad[:5]}...", "WARN")
        log(f"可用用户 {len(users)} 个，按 uid 升序取前 {min(top_n, len(users))} 个")
        return users[:top_n]
    finally:
        r.close()


# ---------------------------------------------------------------------------
# 第二步：组装请求体
# ---------------------------------------------------------------------------
def build_payload(sender_uid: int) -> dict:
    """
    严格按需求方给定模板组装，字段类型不能擅改：
        rid / fuid / ip / propid / seat / tidList / seatList 都是字符串，
        num / isall 是整数，backpack 是布尔。
    强类型接口里 "1" 和 1 是两回事，类型对不上可能直接报参数错误。

    唯一动态的是 fuid：它标识送礼人。若写死成别人，50 个用户就变成
    "一个人送了 50 次"，统计数据全错。
    content.seat 按约定留空串（送礼人不在麦上也能送礼）。
    """
    return {
        "rid": ROOM_ID,
        "fuid": str(sender_uid),
        "ip": "",
        "content": {
            "seat": "",
            "propid": PROPID,
            "num": GIFT_NUM,
            "tidList": [TARGET_UID],
            "seatList": [TARGET_SEAT],
            "isall": ISALL,
        },
        "backpack": BACKPACK,
    }


# ---------------------------------------------------------------------------
# 第三步：逐个送礼
# ---------------------------------------------------------------------------
def run_batch(session, args, users: list) -> dict:
    """
    串行遍历，每人送一次。
    失败（余额不足、token 失效、礼物下架等）只记录不中断——
    一个穷号不该拖垮其余几十个账号的测试准备。
    """
    stats = {"ok": 0, "no_balance": 0, "expired": 0, "self": 0, "reject": 0,
             "fail": 0, "failures": []}
    todo = users[: args.limit] if args.limit > 0 else users

    for i, (uid, token) in enumerate(todo, 1):
        payload = build_payload(uid)

        if args.dry_run:
            log(f"({i}/{len(todo)}) [dry-run] uid={uid} → body={payload}")
            continue

        code, msg, data = api_post(session, args.base_url, PATH_GIFT_MULTI_SEND,
                                   token, str(uuid.uuid4()), payload)
        if code == CODE_OK:
            stats["ok"] += 1
            d = data or {}
            gift_info = ((d.get("screenMessageDto") or {}).get("gift")) or {}
            log(f"({i}/{len(todo)}) uid={uid} 送礼成功 → 目标 {TARGET_UID} | "
                f"扣费 allCoin={gift_info.get('allCoin', '?')} | "
                f"余额 coin={d.get('coinTotal', '?')} diamond={d.get('diamondTotal', '?')}")
        else:
            stats["fail"] += 1
            stats["failures"].append(f"uid={uid} code={code} msg={msg}")
            # 失败按业务含义分类，避免把「没钱」「token 失效」「业务拒绝」混成一片
            if code == CODE_NO_BALANCE:
                stats["no_balance"] += 1
                label = "余额不足"
            elif code == CODE_TOKEN_EXPIRED:
                stats["expired"] += 1
                label = "token 失效（网关拦截）"
            elif code == CODE_SELF:
                stats["self"] += 1
                label = "不能送给自己"
            elif code == CODE_BIZ_REJECT:
                stats["reject"] += 1
                label = f"业务拒绝（{msg}）"
            else:
                label = f"失败（{msg}）"
            log(f"({i}/{len(todo)}) uid={uid} 送礼{label} code={code} msg={msg}", "WARN")

        if args.interval > 0:
            time.sleep(args.interval)

    return stats


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def parse_args():
    p = argparse.ArgumentParser(
        description="批量送礼：Redis 前 N 个用户各以自己的 token 给同一目标送礼",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    p.add_argument("--top", type=int, default=TOP_N, help="取 Redis 前多少个 token（uid 升序）")
    p.add_argument("--limit", type=int, default=0, help="只让前 N 个用户实际送礼，0=全部")
    p.add_argument("--interval", type=float, default=0.1, help="两次送礼间隔（秒）")
    p.add_argument("--dry-run", action="store_true", help="演练：只打印请求体，不发请求")
    p.add_argument("--base-url", default=DEFAULT_BASE_URL)
    p.add_argument("--redis-host", default=REDIS_HOST)
    p.add_argument("--redis-port", type=int, default=REDIS_PORT)
    return p.parse_args()


def main():
    args = parse_args()
    log(f"房间 rid={ROOM_ID} | 目标 {TARGET_UID}(seat{TARGET_SEAT}) | 礼物 propid={PROPID} ×{GIFT_NUM} | "
        f"取前 {args.top} 个 token | 模式={'dry-run 演练' if args.dry_run else '真实发送'}")

    users = fetch_users(args.redis_host, args.redis_port, args.top)
    if not users:
        log("Redis 里没有任何可用 temp_token，退出", "ERROR")
        sys.exit(1)

    session = requests.Session()
    stats = run_batch(session, args, users)
    session.close()

    log("======== 运行汇总 ========")
    total = len(users) if args.limit <= 0 else min(args.limit, len(users))
    log(f"送礼 {TARGET_UID}：成功 {stats['ok']} | 失败 {stats['fail']} | 处理 {total} 人"
        + ("（dry-run 未真实发送）" if args.dry_run else ""))
    if not args.dry_run:
        log(f"失败分类：余额不足 {stats['no_balance']} | token 失效 {stats['expired']} | "
            f"不能送自己 {stats['self']} | 业务拒绝 {stats['reject']} | "
            f"其他 {stats['fail'] - stats['no_balance'] - stats['expired'] - stats['self'] - stats['reject']}")
    for f in stats["failures"]:
        log(f"失败明细：{f}", "WARN")


if __name__ == "__main__":
    main()
