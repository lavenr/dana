#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
batch_concern.py — 批量关注/取关脚本（测试环境专用）

功能：
    用 Redis 里「所有」用户身份，批量关注（或取消关注）同一个目标用户。
    关注人 = 请求头 token 决定，请求体里不需要 fuid——所以每个请求必须带上
    各用户自己的 token，这正是本脚本从 Redis 全库取凭证的目的。

流程：
    1. SCAN 全库 temp_token:* → 解析 uid → GET 取值去引号 → 按 uid 数字升序
    2. 逐个用户 POST /api/v1/account/concern/update，body {"toUid":目标,"status":"1"}
    3. 成功计数；失败（如 token 失效）只打印不中断，最后汇总

运行示例：
    python3 batch_concern.py                      # 全部用户关注 1101229
    python3 batch_concern.py --dry-run            # 演练：只列人和请求体，不发请求
    python3 batch_concern.py --limit 5            # 冒烟：只让前 5 个用户关注
    python3 batch_concern.py --unfollow           # 反向：全部取消关注（status=0）
    python3 batch_concern.py --target 1100308     # 临时换目标用户

为什么串行？
    关注接口会写关注关系（可能还触发粉丝数、通知），串行能保证：每个请求的
    结果能精确对应到"谁关注的"，失败也不会彼此污染。总量约百来个，
    串行全程十几秒，没有并发的必要。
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
TARGET_UID = "1101229"               # 被关注的人（--target 可临时覆盖）
DEFAULT_BASE_URL = "http://192.168.0.233:9000"
REDIS_HOST = "192.168.0.233"
REDIS_PORT = 6379
TOKEN_KEY_PREFIX = "temp_token:"     # Redis 里用户凭证的 key 前缀：temp_token:<uid>

PATH_CONCERN = "/api/v1/account/concern/update"

STATUS_FOLLOW = "1"                  # 关注（字符串，与抓包一致）
STATUS_UNFOLLOW = "0"                # 取消关注

# 业务码：实测重复关注会返回 500155 "Followed."——这不是失败，是「已经是关注
# 状态」。单独统计而不是记成失败，否则批量结果会严重失真。
CODE_OK = 200
CODE_ALREADY_FOLLOW = 500155
# code=302 "redirect status code" + error 含 LoginSeesionHandler：网关判定该 token
# 已失效（登录态过期），请求在网关层就被拦回，压根没到关注业务逻辑。
# 遇到它只能重新登录该账号刷新 temp_token，脚本侧无计可施。
CODE_TOKEN_EXPIRED = 302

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
        """SCAN 必须循环游标到 "0"，一次调用只是扫一小片，不循环会漏 key。"""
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
    token 是「谁在关注」的唯一身份来源。
    deviceid 每次随机、time 每次刷新：贴近真实多设备客户端，也避免防重放误伤。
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
# 第一步：Redis 全量凭证
# ---------------------------------------------------------------------------
def fetch_all_users(args) -> list:
    """
    SCAN 全库 temp_token:* → [(uid:int, token)]，按 uid 数字升序。
    * key 形如 temp_token:1101283，冒号后是 uid
    * value 首尾带英文双引号（JSON 字符串序列化过），必须 strip('"')，否则服务端必拒
    * 按 int 排序：字符串排序下 "1102" 会排在 "1101234" 后面，顺序不符合直觉
    """
    r = SimpleRedis(args.redis_host, args.redis_port)
    try:
        keys = r.scan_all(f"{TOKEN_KEY_PREFIX}*")
        log(f"Redis 扫描到 {len(keys)} 个 temp_token key")
        users, skipped = [], []
        for k in keys:
            uid = k[len(TOKEN_KEY_PREFIX):]
            token = (r.get(k) or "").strip().strip('"')
            if not uid.isdigit() or not token:
                skipped.append(k)
                continue
            users.append((int(uid), token))
        users.sort(key=lambda x: x[0])
        if skipped:
            log(f"跳过 {len(skipped)} 个异常条目（uid 非数字或 token 为空）：{skipped[:5]}...", "WARN")
        return users
    finally:
        r.close()


# ---------------------------------------------------------------------------
# 第二步：批量关注/取关
# ---------------------------------------------------------------------------
def run_batch(session, args, users: list) -> dict:
    """
    串行遍历用户，逐个调关注接口。
    失败（token 失效、被风控、目标不存在等）只记录不中断——
    一个坏 token 不该拖垮其余几十个正常账号的测试准备。
    """
    status = STATUS_UNFOLLOW if args.unfollow else STATUS_FOLLOW
    action = "取消关注" if args.unfollow else "关注"
    payload_template = {"toUid": args.target, "status": status}

    stats = {"ok": 0, "already": 0, "expired": 0, "fail": 0, "self": 0, "failures": []}
    todo = users[: args.limit] if args.limit > 0 else users

    for i, (uid, token) in enumerate(todo, 1):
        # 自己关注自己通常无效，先拦掉省一个请求（也避免制造脏数据）
        if str(uid) == str(args.target):
            stats["self"] += 1
            log(f"({i}/{len(todo)}) uid={uid} 是目标用户本人，跳过")
            continue

        if args.dry_run:
            log(f"({i}/{len(todo)}) [dry-run] uid={uid} → {action} {args.target}，body={payload_template}")
            continue

        code, msg, data = api_post(session, args.base_url, PATH_CONCERN,
                                   token, str(uuid.uuid4()), payload_template)
        if code == CODE_OK:
            stats["ok"] += 1
            log(f"({i}/{len(todo)}) uid={uid} {action}成功 msg={msg}")
        elif code == CODE_ALREADY_FOLLOW and not args.unfollow:
            # 已经是关注状态：幂等结果，计入 already 而非失败
            stats["already"] += 1
            log(f"({i}/{len(todo)}) uid={uid} 本就是关注状态（code={code} {msg}），无需重发")
        elif code == CODE_TOKEN_EXPIRED:
            stats["expired"] += 1
            stats["failures"].append(f"uid={uid} token 失效（code=302，网关登录态拦截）")
            log(f"({i}/{len(todo)}) uid={uid} token 已失效（网关 LoginSessionHandler 拦截），需重新登录刷新", "WARN")
        else:
            stats["fail"] += 1
            stats["failures"].append(f"uid={uid} code={code} msg={msg}")
            log(f"({i}/{len(todo)}) uid={uid} {action}失败 code={code} msg={msg}", "WARN")

        if args.interval > 0:
            time.sleep(args.interval)

    return stats


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def parse_args():
    p = argparse.ArgumentParser(
        description="批量关注：Redis 全量用户以自己的 token 关注同一个目标用户",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    p.add_argument("--target", default=TARGET_UID, help="被关注的目标 uid")
    p.add_argument("--unfollow", action="store_true", help="反向操作：status=0 取消关注")
    p.add_argument("--limit", type=int, default=0, help="只处理前 N 个用户，0=全部")
    p.add_argument("--interval", type=float, default=0.1, help="两次请求间隔（秒）")
    p.add_argument("--dry-run", action="store_true", help="演练：只打印计划，不发请求")
    p.add_argument("--base-url", default=DEFAULT_BASE_URL)
    p.add_argument("--redis-host", default=REDIS_HOST)
    p.add_argument("--redis-port", type=int, default=REDIS_PORT)
    return p.parse_args()


def main():
    args = parse_args()
    action = "取消关注" if args.unfollow else "关注"
    log(f"目标 uid={args.target} | 动作={action} | 服务端 {args.base_url} | "
        f"模式={'dry-run 演练' if args.dry_run else '真实发送'}")

    users = fetch_all_users(args)
    if not users:
        log("Redis 里没有任何可用 temp_token，退出", "ERROR")
        sys.exit(1)
    preview = ",".join(str(u) for u, _ in users[:8])
    log(f"可用用户 {len(users)} 个（uid 升序）：{preview}{'...' if len(users) > 8 else ''}")

    session = requests.Session()
    stats = run_batch(session, args, users)
    session.close()

    log("======== 运行汇总 ========")
    total = len(users) if args.limit <= 0 else min(args.limit, len(users))
    log(f"{action} {args.target}：成功 {stats['ok']} | 已关注(幂等) {stats['already']} | "
        f"token 失效 {stats['expired']} | 失败 {stats['fail']} | 自己跳过 {stats['self']} | 处理 {total} 人"
        + ("（dry-run 未真实发送）" if args.dry_run else ""))
    for f in stats["failures"]:
        log(f"失败明细：{f}", "WARN")


if __name__ == "__main__":
    main()
