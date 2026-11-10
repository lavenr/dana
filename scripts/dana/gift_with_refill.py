#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gift_with_refill.py — 送礼 + 自动补币编排脚本（测试环境专用）

为什么单独一个脚本而不是塞进 batch_gift.py？
    单一职责：batch_gift.py 只管送礼，admin_grant_coin.py 只管后台加币，
    本脚本只做「编排」——调两个模块、按结果决定要不要补币、补完再重试。
    这样任何一个环节的规则变了，只改对应那一个文件，不会互相牵连。

流程：
    1. 从 Redis 取前 N 个 token（默认 50，按 uid 升序）
    2. 逐个用户送礼（复用 batch_gift 的请求体构造与请求封装）
    3. 若返回「余额不足」（code=500299 Insufficient balance.）：
         a. 调管理后台给该用户补币（默认 num=10000，复用 admin_grant_coin 的逻辑）
         b. 补币成功后**重试一次**送礼
         c. 重试结果照常计入成功/失败
    4. 其他失败（token 失效、业务拒绝等）不触发补币，直接记录
    5. 输出汇总：首轮成功 / 补币后成功 / 最终失败

运行示例：
    python3 gift_with_refill.py                        # 全量：前 50 人，不足则补 10000 再重试
    python3 gift_with_refill.py --limit 3              # 冒烟
    python3 gift_with_refill.py --dry-run              # 只看名单与计划，不发任何请求
    python3 gift_with_refill.py --no-refill            # 关闭自动补币（纯送礼对照）
    python3 gift_with_refill.py --refill-num 50000     # 补币金额改成 50000

token：管理后台 JWT 会随后台重新登录失效，取值优先级
    --admin-token > 环境变量 ADMIN_TOKEN > 同目录 admin_token.txt
"""

import argparse
import os
import sys
import time
import uuid
from datetime import datetime

import requests

# 复用两个单一职责脚本里的公共能力，避免三份拷贝互相漂移
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from batch_gift import (  # noqa: E402
    CODE_NO_BALANCE, CODE_OK, GIFT_NUM, PATH_GIFT_MULTI_SEND, PROPID,
    SimpleRedis, TARGET_SEAT, TARGET_UID, TOKEN_KEY_PREFIX, api_post, build_payload,
)
import admin_grant_coin as admin  # noqa: E402  复用其后台请求封装（grant_coin_single）

_t0 = time.monotonic()


def log(msg: str, level: str = "INFO") -> None:
    elapsed = time.monotonic() - _t0
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp} +{elapsed:06.1f}s] [{level:<4}] {msg}", flush=True)


# ---------------------------------------------------------------------------
# 补币：失败也算过，不中断整体流程
# ---------------------------------------------------------------------------
def refill(uid: int, token: str, args, dana_id: str) -> bool:
    """
    给单个用户补币。返回是否补成功。

    关键：后台接口吃的是 **danaId**，不是客户端 uid。两者完全不是一回事：
        1101861 的 danaId 是 7736119，而 1100022 的 danaId 就是 1100022。
    早期版本直接把 uid 当 danaId 传给后台，后台会回“赠送1个用户成功”
    （内部做了隐式匹配并在失败时静默成功应答），但钱根本加不到目标人身上。
    所以这里必须用 MySQL 反查出来的 dana_id。
    """
    if not token:
        log(f"  ↳ uid={uid} 无管理后台 token，无法补币", "WARN")
        return False
    if not dana_id:
        log(f"  ↳ uid={uid} 查不到 danaId，无法补币", "WARN")
        return False

    ok, code, msg, body = admin.grant_coin_single(
        token, args.admin_base_url, [dana_id], args.refill_num,
        mode=1, give_type=1, second_check=1, reason="gift auto refill")
    if ok:
        log(f"  ↳ uid={uid}(danaId={dana_id}) 补币 {args.refill_num} 成功")
        return True

    # C110 = 后台频控。补币是突发行为（一批余额不足的账号连着触发），
    # 很容易撞上跟流。等一下再试一次，比直接放弃更符合实际预期。
    if str(code).strip() == "C110":
        log(f"  ↳ uid={uid} 后台限流，等待 {args.rate_wait}s 后重试…")
        time.sleep(args.rate_wait)
        ok, code, msg, body = admin.grant_coin_single(
            token, args.admin_base_url, [dana_id], args.refill_num,
            mode=1, give_type=1, second_check=1, reason="gift auto refill")
        if ok:
            log(f"  ↳ uid={uid}(danaId={dana_id}) 限流重试后补币 {args.refill_num} 成功")
            return True

    log(f"  ↳ uid={uid} 补币失败 code={code} msg={msg}", "WARN")
    return False


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def parse_args():
    p = argparse.ArgumentParser(
        description="送礼编排：余额不足自动补币并重试（复用 batch_gift + admin_grant_coin）",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    p.add_argument("--top", type=int, default=50, help="取 Redis 前多少个 token")
    p.add_argument("--limit", type=int, default=0, help="只处理前 N 个用户，0=全部")
    p.add_argument("--interval", type=float, default=0.1, help="送礼之间的间隔（秒）")
    p.add_argument("--no-refill", action="store_true", help="关闭自动补币，纯送礼对照")
    p.add_argument("--refill-num", type=int, default=10000, help="每次补币的金币数")
    p.add_argument("--rate-wait", type=float, default=3.0,
                   help="后台限流(C110)后等待多久重试一次")
    p.add_argument("--dry-run", action="store_true", help="只打印计划，不发任何请求")
    p.add_argument("--base-url", default="http://192.168.0.233:9000")
    p.add_argument("--redis-host", default="192.168.0.233")
    p.add_argument("--redis-port", type=int, default=6379)
    p.add_argument("--admin-token", default="", help="管理后台 JWT")
    p.add_argument("--admin-token-file", default="admin_token.txt")
    p.add_argument("--admin-base-url", default="https://test-admin.danachatapp.com")
    return p.parse_args()


def fetch_users(host: str, port: int, top_n: int) -> list:
    r = SimpleRedis(host, port)
    try:
        keys = r.scan_all(f"{TOKEN_KEY_PREFIX}*")
        users = []
        for k in keys:
            uid = k[len(TOKEN_KEY_PREFIX):]
            token = (r.get(k) or "").strip().strip('"')
            if uid.isdigit() and token:
                users.append((int(uid), token))
        users.sort(key=lambda x: x[0])
        log(f"Redis 扫到 {len(keys)} 个 key → 可用用户 {len(users)} 个，取前 {min(top_n, len(users))} 个")
        return users[:top_n]
    finally:
        r.close()


def main():
    args = parse_args()
    log(f"送礼编排 | 目标 {TARGET_UID}(seat{TARGET_SEAT}) | "
        f"礼物 {PROPID} ×{GIFT_NUM} | 取前 {args.top} 个 token | "
        f"补币={'关闭' if args.no_refill else f'每次 {args.refill_num}'}"
        + (" | dry-run 演练" if args.dry_run else ""))

    users = fetch_users(args.redis_host, args.redis_port, args.top)
    if not users:
        log("Redis 里没有可用 token，退出", "ERROR")
        sys.exit(1)

    admin_token = ""
    if not args.no_refill and not args.dry_run:
        admin_token = (args.admin_token or os.environ.get("ADMIN_TOKEN", "")).strip()
        if not admin_token:
            path = os.path.expanduser(args.admin_token_file)
            if os.path.isfile(path):
                admin_token = open(path, encoding="utf-8").read().strip()
        if not admin_token:
            log("未提供管理后台 token，补币环节将全部跳过。可用 --admin-token / "
                f"ADMIN_TOKEN / {args.admin_token_file}", "WARN")

    todo = users[: args.limit] if args.limit > 0 else users

    # 补币要用 danaId，先把整批 uid → dana_id 一次查好，送礼物循环里直接查字典，
    # 避免“遇到一个余额不足就建一次 MySQL 连接”的低效做法。
    dana_map = {}
    if not args.no_refill and not args.dry_run and admin_token:
        try:
            dana_map = admin.lookup_dana_ids([str(u) for u, _ in todo], args)
        except SystemExit:
            log("uid→danaId 反查失败，本次将无法自动补币", "WARN")

    session = requests.Session()
    stats = {"ok": 0, "refilled_ok": 0, "refill_fail": 0, "fail": 0, "failures": []}

    for i, (uid, token) in enumerate(todo, 1):
        payload = build_payload(uid)
        if args.dry_run:
            log(f"({i}/{len(todo)}) [dry-run] uid={uid} → 送礼；若余额不足则补 {args.refill_num} 并重试")
            continue

        code, msg, data = api_post(session, args.base_url, PATH_GIFT_MULTI_SEND,
                                   token, str(uuid.uuid4()), payload)

        if code == CODE_OK:
            stats["ok"] += 1
            d = data or {}
            gift = ((d.get("screenMessageDto") or {}).get("gift")) or {}
            log(f"({i}/{len(todo)}) uid={uid} 送礼成功 | 扣费 allCoin={gift.get('allCoin', '?')} | "
                f"余额 coin={d.get('coinTotal', '?')} diamond={d.get('diamondTotal', '?')}")
        elif code == CODE_NO_BALANCE and not args.no_refill:
            log(f"({i}/{len(todo)}) uid={uid} 余额不足，尝试补币 {args.refill_num}…", "WARN")
            if refill(uid, admin_token, args, dana_map.get(str(uid), "")):
                # 补完立刻重试同一笔送礼：这是整个编排的核心一步
                code2, msg2, data2 = api_post(session, args.base_url, PATH_GIFT_MULTI_SEND,
                                              token, str(uuid.uuid4()), payload)
                if code2 == CODE_OK:
                    stats["refilled_ok"] += 1
                    d = data2 or {}
                    gift = ((d.get("screenMessageDto") or {}).get("gift")) or {}
                    log(f"({i}/{len(todo)}) uid={uid} 补币后重试送礼成功 | "
                        f"扣费 allCoin={gift.get('allCoin', '?')} | coin={d.get('coinTotal', '?')}")
                else:
                    stats["fail"] += 1
                    stats["failures"].append(f"uid={uid} 补币后仍失败 code={code2} msg={msg2}")
                    log(f"({i}/{len(todo)}) uid={uid} 补币后重试仍失败 code={code2} msg={msg2}", "WARN")
            else:
                stats["refill_fail"] += 1
                stats["failures"].append(f"uid={uid} 补币失败（余额不足未解决）")
        else:
            stats["fail"] += 1
            stats["failures"].append(f"uid={uid} code={code} msg={msg}")
            log(f"({i}/{len(todo)}) uid={uid} 送礼失败 code={code} msg={msg}", "WARN")

        if args.interval > 0:
            time.sleep(args.interval)

    session.close()

    log("======== 运行汇总 ========")
    log(f"处理 {len(todo)} 人 | 首轮成功 {stats['ok']} | 补币后成功 {stats['refilled_ok']} | "
        f"补币失败 {stats['refill_fail']} | 最终失败 {stats['fail']}"
        + ("（dry-run）" if args.dry_run else ""))
    if stats["ok"] + stats["refilled_ok"]:
        log(f"送礼全通率 {(stats['ok'] + stats['refilled_ok']) / len(todo) * 100:.1f}%")
    for f in stats["failures"]:
        log(f"失败明细：{f}", "WARN")


if __name__ == "__main__":
    main()
