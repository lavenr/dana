#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
admin_grant_coin.py — 管理后台批量赠送金币脚本（测试环境专用）

用途：
    送礼脚本跑出「余额不足（code=500299）」时，用本脚本从管理后台给这些
    用户补币，补完再重跑送礼，保证送礼链路能走通。

链路：
    uid 列表（不传时自动取 Redis 全部有效 token 的 uid）
        → MySQL partynow.user_info 反查 dana_id（客户端 uid 与管理后台 danaId 的对应）
        → 拼 danaIds（英文逗号分隔）调管理后台接口批量赠送金币

运行示例：
    python3 admin_grant_coin.py --num 100000                 # 不给 uid：Redis 全部有效 token 各送一次
    python3 admin_grant_coin.py --num 100000 --dry-run       # 先看会给谁加
    python3 admin_grant_coin.py --uids 1101744,1101859 --num 100000   # 只补指定用户
    python3 admin_grant_coin.py --uids-file failed.txt --num 100000

uid 来源优先级：
    --uids / --uids-file 显式指定 > Redis（temp_token:* 里 value 非空的 key）。
    走 Redis 时 size 由库里 token 决定，脚本不再需要手工维护名单。

Token 说明（重要）：
    管理后台的 JWT 在「重新登录」后即失效，所以不写死在代码里。取值优先级：
      1) --token 命令行（临时用一次）
      2) 环境变量 ADMIN_TOKEN
      3) token 文件（默认同目录 admin_token.txt，只放一行 JWT）
    遇到 401 / 403 会明确提示「请重新登录拿 token 并更新」，而不是笼统报失败。

为什么不做到幂等保护：
    需求方确认后台对不存在的 ID 会做校验，且本脚本是「出事才手动跑一次」的
    处置工具，不是常驻批处理。--dry-run 仍保留，用于先看清"给谁加多少"。
"""

import argparse
import json
import os
import socket
import sys
import time
from datetime import datetime

import requests

try:
    import pymysql
except ImportError:
    print("[ERROR] 缺少 pymysql，请先安装： pip3 install pymysql", flush=True)
    sys.exit(1)

# ---------------------------------------------------------------------------
# 固定配置（换环境只改这里）
# ---------------------------------------------------------------------------
ADMIN_BASE_URL = "https://test-admin.danachatapp.com"
PATH_GRANT_COIN = "/api/admin/user-species/coin"

DB_HOST = "192.168.0.233"
DB_PORT = 3306
DB_USER = "tester"
DB_PASSWORD = "test123"
DB_NAME = "partynow"

REDIS_HOST = "192.168.0.233"
REDIS_PORT = 6379
TOKEN_KEY_PREFIX = "temp_token:"   # Redis 里用户凭证的 key 前缀：temp_token:<uid>

# 后台接口的固定业务参数（可被命令行覆盖）
DEFAULT_MODE = 1          # 1=增加，2=减少
DEFAULT_GIVE_TYPE = 1     # 1=金币
DEFAULT_SECOND_CHECK = 1  # 1=二次确认
DEFAULT_REASON = "test"
DEFAULT_MESSAGE = ""

# 管理后台前端同源请求头。Authorization 里装载当前有效 JWT。
ADMIN_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/156.0.0.0 Safari/537.36"),
    "Accept": "application/json, text/plain, */*",
    "Content-Type": "application/json",
    "Origin": "https://csdanaadmin.danachatapp.com",
    "Referer": "https://csdanaadmin.danachatapp.com/",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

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
    print(f"[{stamp} +{elapsed:06.1f}s] [{level:<4}] {msg}", flush=True)


# ---------------------------------------------------------------------------
# 极简 Redis 客户端（原生 socket 实现 RESP，与其他脚本同一套做法）
#
# 只为「扫一遍 temp_token:* 拿全部有效 uid」这一个用途：SCAN 增量遍历 + GET。
# 不引入 redis-py，保持脚本拷走即跑。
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
        """SCAN 游标遍历全库：一次只回一小片，必须循环到 cursor=0。"""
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
# Token 读取：命令行 > 环境变量 > 文件，保证「过期了改一处就能接着用」
# ---------------------------------------------------------------------------
def load_token(args) -> str:
    """
    JWT 会随后台重新登录而失效，所以做成外部注入而非代码常量。
    逐级回退，任何一级拿到非空值即用；都没有则给出清晰指引后退出。
    """
    if args.token:
        return args.token.strip()
    env = os.environ.get("ADMIN_TOKEN", "").strip()
    if env:
        return env
    path = os.path.expanduser(args.token_file)
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            tok = f.read().strip()
            if tok:
                return tok
    log("找不到管理后台 token。请用 --token 传入，或设置环境变量 ADMIN_TOKEN，"
        f"或写入文件 {path}（内容只放一行 JWT）", "ERROR")
    sys.exit(1)


# ---------------------------------------------------------------------------
# 第一步：uid → dana_id 反查（一次 SQL 查完，不逐条查询）
# ---------------------------------------------------------------------------
def lookup_dana_ids(uids: list, args=None) -> dict:
    """
    连 MySQL 批量反查 dana_id，返回 {uid(str): dana_id(str)}。
    为什么一条 IN 查询：几十上百个 uid 逐条查询要几十次往返，
    一次 IN 查询既快又保证同一时间点的数据一致。
    args 仅为了与 CLI 风格一致而保留，内部不依赖它（供其它脚本 import 时传 None）。
    """
    log(f"连接 MySQL {DB_HOST}:{DB_PORT}/{DB_NAME}，反查 {len(uids)} 个 uid 的 dana_id…")
    try:
        conn = pymysql.connect(host=DB_HOST, port=DB_PORT, user=DB_USER,
                               password=DB_PASSWORD, database=DB_NAME,
                               charset="utf8mb4", connect_timeout=5)
    except Exception as e:
        log(f"MySQL 连接失败：{e}", "ERROR")
        sys.exit(1)

    mapping = {}
    try:
        with conn.cursor() as cur:
            placeholders = ",".join(["%s"] * len(uids))
            sql = (f"SELECT user_id, dana_id FROM `user_info` "
                   f"WHERE user_id IN ({placeholders})")
            cur.execute(sql, uids)
            for user_id, dana_id in cur.fetchall():
                mapping[str(user_id)] = str(dana_id)
    except Exception as e:
        log(f"查询失败：{e}", "ERROR")
        sys.exit(1)
    finally:
        conn.close()

    found = len(mapping)
    if found < len(uids):
        missing = [u for u in uids if u not in mapping]
        log(f"有 {len(missing)} 个 uid 在库里查不到 dana_id，将跳过：{missing}", "WARN")
    log(f"反查完成：{found}/{len(uids)} 个 uid 拿到 dana_id")
    return mapping


# ---------------------------------------------------------------------------
# 第二步：调管理后台赠送金币
# ---------------------------------------------------------------------------
def grant_coin(session, args, dana_ids: list) -> tuple:
    """
    一次请求批量赠送（danaIds 用英文逗号分隔，后台支持批量）。
    返回 (ok: bool, code, msg, detail)。
    """
    payload = {
        "danaIds": ",".join(dana_ids),      # 英文逗号分隔
        "mode": args.mode,                   # 1=增加 2=减少
        "giveType": args.give_type,          # 1=金币
        "num": args.num,
        "message": args.message,
        "reason": args.reason,
        "secondCheck": args.second_check,    # 1=已确认
    }
    if args.dry_run:
        log(f"[dry-run] POST {PATH_GRANT_COIN} body={json.dumps(payload, ensure_ascii=False)}")
        return True, "-", "dry-run 未真实发送", None

    try:
        resp = session.post(args.base_url + PATH_GRANT_COIN, json=payload,
                            headers=dict(ADMIN_HEADERS, Authorization=f"Bearer {args._token}"),
                            timeout=(5, 20), verify=not args.insecure)
    except requests.exceptions.SSLError as e:
        log(f"SSL 校验失败（可能是测试环境自签证书）：{e}；可加 --insecure 跳过校验", "ERROR")
        return False, None, "SSL 错误", None
    except requests.RequestException as e:
        log(f"网络异常：{e}", "ERROR")
        return False, None, f"网络异常: {e}", None

    # 管理后台 token 失效通常体现为 HTTP 401/403，或业务体里带鉴权错误
    if resp.status_code in (401, 403):
        log(f"HTTP {resp.status_code}：管理后台 token 已失效，"
            f"请重新登录后台，取新 JWT 更新 --token / ADMIN_TOKEN / token 文件", "ERROR")
        return False, resp.status_code, "token 失效", None

    try:
        body = resp.json()
    except ValueError:
        return False, None, f"HTTP {resp.status_code} 非 JSON：{resp.text[:200]}", None

    # 后台返回结构：{"code":"0000","message":"SUCCESS","data":"赠送N个用户金币成功，赠送M个用户金币失败"}
    # 注意 code 是字符串 "0000"（不是 200 也不是 0），这是本接口的成功码。
    # 频控：连续快速调用会返回 code=C110「您的请求过于频繁」，需降速重试。
    code = body.get("code", body.get("status", None))
    msg = body.get("msg") or body.get("message") or ""
    ok = str(code).strip() in ("0000", "200", "0")
    rate_limited = str(code).strip() == "C110"

    # data 里带「成功 N 个、失败 M 个」的实际处理结果，比顶层 code 更有信息量：
    # code=0000 只表示请求被受理，M>0 才是真有用户没加成功（如 danaId 不存在）。
    detail_str = body.get("data") if isinstance(body.get("data"), str) else ""
    if ok and detail_str:
        log(f"后台处理结果：{detail_str.replace(chr(10), ' ')}")

    if rate_limited:
        log(f"后台限流：{msg}，建议调大 --interval 或 --batch-size 减少请求次数", "WARN")

    if not ok:
        # 常见：鉴权失效、ID 不存在、参数校验失败
        log(f"后台返回失败 HTTP={resp.status_code} code={code} msg={msg} "
            f"raw={json.dumps(body, ensure_ascii=False)[:300]}", "WARN")
    return ok, code, msg, body


def verify_db(uids: list, args) -> None:
    """
    加币后查数据库复核。为什么要复核：
        接口返回 code=0000 + "赠送N个用户成功" 只代表后台受理，本脚本实测遇到
        过“看起来成功但表里不见记录”的困惑——原因只是记录写进了 admin_give_record
        （后台赠送专用表），而不是业务流水表 user_species_log。
    关键字段：user_id / type(1=金币3=钻石) / count / remarks / created_at(毫秒)。
    """
    log("—— 数据库复核（admin_give_record）——")
    try:
        conn = pymysql.connect(host=DB_HOST, port=DB_PORT, user=DB_USER,
                               password=DB_PASSWORD, database=DB_NAME, charset="utf8mb4")
    except Exception as e:
        log(f"复核连接失败：{e}", "WARN")
        return
    try:
        with conn.cursor() as cur:
            placeholders = ",".join(["%s"] * len(uids))
            # 为什么按 id 排序而不是 created_at：
            # admin_give_record 里历史行有 created_at 为 NULL 的脏数据，
            # 用它排序会把 NULL 行顶到前面，拿不到刚写入的那条。主键 id 单调递增最可靠。
            cur.execute(
                f"SELECT user_id, dana_id, type, count, remarks, created_at "
                f"FROM `admin_give_record` WHERE user_id IN ({placeholders}) "
                f"ORDER BY id DESC LIMIT {len(uids) * 2}", uids)
            rows = cur.fetchall()
        if not rows:
            log("admin_give_record 里没有查到这些用户的赠送记录", "WARN")
            return
        for user_id, dana_id, gtype, count, remarks, created_at in rows:
            log(f"  uid={user_id} 类型={gtype} 数量={count:g} 操作人/备注={remarks} danaId={dana_id}")
        log("  说明：本接口加金币写入 type=1；本表 type 还混杂了历史其它后台操作"
            "（type=3/4/5/6/7 等，语义待确认），核对时以 type=1 + count + remarks 为准")
    except Exception as e:
        log(f"复核查询失败：{e}", "WARN")
    finally:
        conn.close()


def grant_coin_single(admin_token: str, base_url: str, dana_ids: list, num: int,
                      mode: int = 1, give_type: int = 1, second_check: int = 1,
                      reason: str = "test", message: str = "") -> tuple:
    """
    供其它脚本 import 的单次赠送入口（不带 CLI 依赖）。
    返回 (ok, code, msg, body)。为什么需要它：gift_with_refill.py 要在送礼
    流程里内联调补币，不能去 shell 调命令行，也不应重复写一份后台请求逻辑。
    """
    session = new_session()
    try:
        payload = {
            "danaIds": ",".join(str(d) for d in dana_ids),
            "mode": mode,
            "giveType": give_type,
            "num": num,
            "message": message,
            "reason": reason,
            "secondCheck": second_check,
        }
        try:
            resp = session.post(base_url + PATH_GRANT_COIN, json=payload,
                                headers=dict(ADMIN_HEADERS, Authorization=f"Bearer {admin_token}"),
                                timeout=(5, 20))
        except requests.RequestException as e:
            return False, None, f"网络异常: {e}", None
        if resp.status_code in (401, 403):
            return False, resp.status_code, "token 失效", None
        try:
            body = resp.json()
        except ValueError:
            return False, None, f"HTTP {resp.status_code} 非 JSON", None
        code = body.get("code", body.get("status", None))
        msg = body.get("msg") or body.get("message") or ""
        ok = str(code).strip() in ("0000", "200", "0")
        return ok, code, msg, body
    finally:
        session.close()


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def parse_args():
    p = argparse.ArgumentParser(
        description="管理后台批量赠送金币：uid → dana_id → 后台加币",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    p.add_argument("--uids", default="",
                   help="客户端 uid 列表，英文逗号分隔；留空则自动取 Redis 全部有效 token 的 uid")
    p.add_argument("--uids-file", default="", help="从文件读 uid（每行一个，或逗号分隔）")
    p.add_argument("--redis-host", default=REDIS_HOST, help="Redis 地址（--uids 留空时使用）")
    p.add_argument("--redis-port", type=int, default=REDIS_PORT, help="Redis 端口")
    p.add_argument("--num", type=int, default=100000, help="赠送金币数量")
    p.add_argument("--mode", type=int, default=DEFAULT_MODE, help="1=增加 2=减少")
    p.add_argument("--give-type", type=int, default=DEFAULT_GIVE_TYPE, help="1=金币")
    p.add_argument("--second-check", type=int, default=DEFAULT_SECOND_CHECK, help="1=确认")
    p.add_argument("--reason", default=DEFAULT_REASON, help="后台记录的赠送原因")
    p.add_argument("--message", default=DEFAULT_MESSAGE, help="备注")
    p.add_argument("--token", default="", help="管理后台 JWT（优先于环境变量和文件）")
    p.add_argument("--token-file", default="admin_token.txt", help="JWT 文件路径")
    p.add_argument("--batch-size", type=int, default=50, help="每次请求最多带多少个 danaId")
    p.add_argument("--interval", type=float, default=1.0,
                   help="批次间间隔秒数；后台有频控(C110)，别调太小")
    p.add_argument("--dry-run", action="store_true", help="只打印将发送的请求体，不真正加币")
    p.add_argument("--insecure", action="store_true", help="跳过 SSL 证书校验（自签证书环境用）")
    p.add_argument("--verify-db", action="store_true",
                   help="赠送后查 admin_give_record 复核是否真落库")
    p.add_argument("--base-url", default=ADMIN_BASE_URL, help="管理后台地址")
    return p.parse_args()


def collect_redis_uids(args) -> list:
    """扫描 Redis temp_token:*，返回所有「有效 token」对应的 uid（数字升序）。

    有效 = key 形如 temp_token:<数字 uid> 且 GET 到的 value 去掉引号后非空。
    与 room_seat_keeper.py 的取数口径一致，只是这里要的是全量而不是前 N 个。
    """
    r = SimpleRedis(args.redis_host, args.redis_port)
    try:
        keys = r.scan_all(f"{TOKEN_KEY_PREFIX}*")
        uids = []
        for k in keys:
            uid = k[len(TOKEN_KEY_PREFIX):]
            if not uid.isdigit():
                log(f"跳过非 uid key：{k!r}", "WARN")
                continue
            if (r.get(k) or "").strip().strip('"'):
                uids.append(uid)
        uids.sort(key=int)
        log(f"Redis 扫描到 {len(keys)} 个 temp_token，有效 {len(uids)} 个")
        return uids
    finally:
        r.close()


def collect_uids(args) -> list:
    """合并 --uids 与 --uids-file，去重保序；两者都没给时从 Redis 取全部有效 uid。"""
    raw = []
    if args.uids:
        raw.extend(args.uids.replace("，", ",").split(","))
    if args.uids_file:
        path = os.path.expanduser(args.uids_file)
        if not os.path.isfile(path):
            log(f"uid 文件不存在：{path}", "ERROR")
            sys.exit(1)
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    raw.extend(line.replace("，", ",").split(","))
    if not raw:
        log("未指定 --uids/--uids-file，改为扫描 Redis 全部有效 token")
        return collect_redis_uids(args)

    uids, seen = [], set()
    for u in raw:
        u = u.strip()
        if u and u not in seen:
            seen.add(u)
            uids.append(u)
    return uids


def main():
    args = parse_args()
    uids = collect_uids(args)
    if not uids:
        log("没有可用 uid：Redis 里也没有有效 temp_token，退出", "ERROR")
        sys.exit(1)

    log(f"目标 {len(uids)} 个 uid | 赠送 {args.num} 金币 | mode={args.mode}(1增 2减) "
        f"| giveType={args.give_type}(1金币) | 模式={'dry-run 演练' if args.dry_run else '真实赠送'}")

    if args.mode == 2:
        log(f"注意：mode=2 是减少金币，将从这些用户身上扣除 {args.num}", "WARN")

    args._token = load_token(args) if not args.dry_run else "(dry-run 不需要)"

    mapping = lookup_dana_ids(uids, args)
    if not mapping:
        log("没有任何 uid 查到 dana_id，退出", "ERROR")
        sys.exit(1)

    # 按 uid 输入顺序整理 dana_id，便于与传入名单对照
    ordered = [(u, mapping[u]) for u in uids if u in mapping]
    log("uid → dana_id：" + " ".join(f"{u}→{d}" for u, d in ordered))

    session = new_session()
    ok_count, fail_count = 0, 0
    # 分批调用：一次请求带太多 danaId 可能触发后台参数长度/事务上限
    for start in range(0, len(ordered), args.batch_size):
        chunk = ordered[start:start + args.batch_size]
        dana_ids = [d for _, d in chunk]
        log(f"—— 第 {start // args.batch_size + 1} 批：{len(dana_ids)} 个 danaId ——")
        ok, code, msg, detail = grant_coin(session, args, dana_ids)
        if ok:
            ok_count += len(dana_ids)
            log(f"赠送成功：{len(dana_ids)} 人 × {args.num} 金币 | code={code} msg={msg}")
        else:
            fail_count += len(dana_ids)
            log(f"赠送失败：{len(dana_ids)} 人 | code={code} msg={msg}", "WARN")
        if args.batch_size > 0 and start + args.batch_size < len(ordered):
            time.sleep(args.interval)
    session.close()

    log("======== 运行汇总 ========")
    log(f"uid {len(uids)} 个 → 查到 dana_id {len(ordered)} 个 → "
        f"赠送成功 {ok_count} 人 / 失败 {fail_count} 人"
        + ("（dry-run 未真实加币）" if args.dry_run else ""))
    if fail_count:
        log("失败部分请查看上方后台原始返回；常见原因：code 非成功码、danaId 不存在、token 失效", "WARN")

    # 真实赠送时再查库复核，把“接口说成功”与“数据真落库”闭环起来
    if args.verify_db and not args.dry_run:
        verify_db(uids, args)


if __name__ == "__main__":
    main()
