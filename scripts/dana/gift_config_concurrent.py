#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gift_config_concurrent.py — 礼物配置接口并发测试（测试环境专用）

目的：
    验证礼物缓存做优化之后，在「缓存变更」瞬间的并发访问会不会让服务端报错。
    所以本脚本的核心诉求是把 30 个请求尽可能「同时」打到服务端，
    而不是统计每个请求的耗时。

做什么：
    1. 从 Redis 扫 temp_token:*，按 uid 数字升序取前 30 个用户的 token
    2. 30 个线程各自带自己的 token 做请求头，用 threading.Barrier 对齐起跑线，
       屏障放行后同一瞬间发出，保证「1 秒内全部发出」
    3. 只跑一轮，不校验响应内容，只判断有没有报错
    4. 汇总成功/失败，失败项打印完整现场（HTTP 状态、业务 code、msg、响应片段）

判定「报错」的口径（宁可多报不漏报）：
    * HTTP 状态码 != 200          → 网关或服务异常
    * 响应体不是合法 JSON          → 服务端返回了错误页/崩了
    * 业务 code != 200            → 业务层报错
    * 连接失败/超时/被重置          → 服务端扛不住并发

用法：
    python3 gift_config_concurrent.py
    python3 gift_config_concurrent.py --top 30 --version 722
    python3 gift_config_concurrent.py --barrier-timeout 10

注意：
    * 本脚本不依赖同目录其他脚本，可单独拷走使用（唯一第三方依赖 requests）
    * Barrier 的 timeout 只影响「等不齐就报错放弃」，不会拖长请求发出窗口
"""

import argparse
import json
import os
import socket
import sys
import threading
import time
import uuid
from datetime import datetime

import requests

# ---------------------------------------------------------------------------
# 固定配置
# ---------------------------------------------------------------------------
BASE_URL = "http://192.168.0.233:9000"
PATH_GIFT_CONFIG = "/api/v1/props/giftConfig/getAllGiftConfig"

REDIS_HOST = "192.168.0.233"
REDIS_PORT = 6379
TOKEN_KEY_PREFIX = "temp_token:"       # Redis 里用户凭证的 key 前缀：temp_token:<uid>

TOP_N = 30                             # 默认取前多少个用户
GIFT_CONFIG_VERSION = "722"            # 客户端缓存的配置版本号（字符串）
CONCURRENCY_WINDOW = 1.0               # 需求约定的发出窗口：1 秒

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

_print_lock = threading.Lock()
_t0 = time.monotonic()


def log(msg: str, level: str = "INFO") -> None:
    """线程安全日志：并发时多个线程同时 print 会写出半行交织的乱码。"""
    elapsed = time.monotonic() - _t0
    stamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
    with _print_lock:
        print(f"[{stamp} +{elapsed:07.3f}s] [{level:<4}] {msg}", flush=True)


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
        """SCAN 必须循环游标到 "0"：单次调用只扫一小片，不循环会漏 key。"""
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
# 取 token
# ---------------------------------------------------------------------------
def fetch_users(host: str, port: int, top_n: int) -> list:
    """
    SCAN 全库 temp_token:* → [(uid:int, token)]，按 uid 数字升序取前 top_n 个。
    * key 形如 temp_token:1101283，冒号后是 uid
    * value 首尾带英文双引号（写入时做过 JSON 序列化），必须 strip('"')，否则服务端必拒
    * 按 int 排序：字符串排序下 "1102" 会排在 "1101234" 之后，顺序不符合直觉
    """
    r = SimpleRedis(host, port)
    try:
        keys = r.scan_all(f"{TOKEN_KEY_PREFIX}*")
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
        log(f"Redis 扫到 {len(keys)} 个 key → 可用用户 {len(users)} 个，取前 {min(top_n, len(users))} 个")
        return users[:top_n]
    finally:
        r.close()


# ---------------------------------------------------------------------------
# 请求头
# ---------------------------------------------------------------------------
def build_headers(token: str) -> dict:
    """
    每个用户带自己的 token：这就是「各自身份」的来源，服务端按它识别请求方。
    deviceid / time 每次随机/刷新，贴近真实多设备客户端，也避免服务端按固定值做去重缓存。
    """
    h = dict(STATIC_HEADERS)
    h["token"] = token
    h["deviceid"] = str(uuid.uuid4())
    h["time"] = str(int(time.time() * 1000))
    return h


# ---------------------------------------------------------------------------
# 并发执行：Barrier 对齐起跑线
# ---------------------------------------------------------------------------
class Runner:
    """
    用 threading.Barrier 让 N 个线程在同一个瞬间放行，尽量把「发出时刻」压平。

    为什么不用 asyncio？
        本场景只关心「同一瞬间打出去」，30 个请求量级很小。线程模型配 Barrier
        能精确控制放行时刻，代码也直白；asyncio 在这里省不下什么，反而要多一层调度。
        压到上千并发时才值得换。

    为什么每个线程自己建 Session？
        Session 的连接池在多线程共享时有竞态隐患（官方也不承诺线程安全）。
        每线程一个 Session 意味着每线程自己建连；本脚本不统计单请求耗时，
        所以建连开销不影响结论——我们的指标是「发出时刻的离散度」。
    """

    def __init__(self, users: list, args):
        self.users = users
        self.args = args
        self.barrier = threading.Barrier(len(users))
        self.lock = threading.Lock()
        self.results = []          # [(uid, send_ts, http_status, code, msg, raw, err)]
        self.ready_count = 0       # 已到屏障等待的数量（用于观察是否真的同时就绪）

    def worker(self, uid: int, token: str):
        session = requests.Session()
        # 记录尽可能完整的请求上下文：出问题时能精确到「哪个用户、什么身份、什么时候发的」
        record = {"uid": uid, "send_ts": None, "status": None,
                  "code": None, "msg": None, "raw": None, "err": None,
                  "token_head": token[:16] + "..." if len(token) > 16 else token,
                  "device_id": None, "elapsed_ms": None}
        try:
            with self.lock:
                self.ready_count += 1
            # 到屏障处等待，所有线程到齐后同一瞬间返回 → 请求几乎同时发出
            self.barrier.wait(timeout=self.args.barrier_timeout)

            payload = {"giftConfigVersion": self.args.version}
            headers = build_headers(token)
            record["device_id"] = headers.get("deviceid")
            record["send_ts"] = time.time()
            t_req = time.monotonic()
            try:
                resp = session.post(self.args.base_url + PATH_GIFT_CONFIG,
                                    json=payload,
                                    headers=headers,
                                    timeout=(self.args.connect_timeout, self.args.read_timeout))
                record["elapsed_ms"] = (time.monotonic() - t_req) * 1000
                record["status"] = resp.status_code
                # 完整响应体先存下来，保留 trace_id / error / path 等排查关键字段
                record["raw"] = resp.text
                try:
                    body = resp.json()
                except ValueError:
                    record["err"] = f"响应不是合法 JSON（长度 {len(resp.text)}，Content-Type={resp.headers.get('content-type')}）"
                else:
                    record["code"] = body.get("code")
                    record["msg"] = body.get("msg", "")
                    record["trace_id"] = body.get("trace_id")
                    record["error"] = body.get("error")
                    record["path"] = body.get("path")
                    # 只判断是否报错，不校验配置内容（需求明确不做内容校验）
                    if isinstance(body, dict) and "data" in body:
                        d = body["data"]
                        record["data_len"] = len(d) if hasattr(d, "__len__") else "n/a"
            except requests.RequestException as e:
                record["elapsed_ms"] = (time.monotonic() - t_req) * 1000
                record["err"] = f"请求异常: {type(e).__name__}: {e}"
        except threading.BrokenBarrierError:
            record["err"] = f"屏障超时/中断（{self.args.barrier_timeout}s 内未凑齐）"
        finally:
            session.close()
            with self.lock:
                self.results.append(record)

    def run(self) -> list:
        threads = [threading.Thread(target=self.worker, args=(uid, token), daemon=True)
                   for uid, token in self.users]
        log(f"启动 {len(threads)} 个线程，等待全部就绪后同时放行…")
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=self.args.barrier_timeout + self.args.read_timeout + 5)
        return self.results


# ---------------------------------------------------------------------------
# 判定与汇总
# ---------------------------------------------------------------------------
def is_error(r: dict) -> bool:
    """
    「报错」的统一口径：任何一种异常都算，宁可多报不漏报。
    目的是发现缓存变更瞬间的并发问题，漏报比误报代价大得多。
    """
    if r["err"]:
        return True
    if r["status"] != 200:
        return True
    if r["code"] not in (200, "200"):
        return True
    return False


def error_reason(r: dict) -> str:
    """把一条记录的失败原因归纳成一句话，用于按原因分组统计。
    分组统计的价值：如果 30 个请求里 28 个都报同一个错，一眼就能看出
    是缓存切换瞬间的服务端问题，而不是个别用户 token 失效之类的干扰项。
    """
    if r["err"]:
        if "屏障" in r["err"]:
            return "屏障超时"
        if "Timeout" in r["err"] or "超时" in r["err"]:
            return "请求超时"
        if "Connection" in r["err"] or "connection" in r["err"]:
            return "连接失败"
        if "响应不是合法 JSON" in r["err"]:
            return "响应非 JSON"
        return "请求异常"
    if r["status"] != 200:
        return f"HTTP {r['status']}"
    return f"业务码 {r['code']}"


def summarize(results: list, args) -> int:
    """打印汇总并返回退出码：0=无报错，1=有报错。"""
    ok = [r for r in results if not is_error(r)]
    bad = [r for r in results if is_error(r)]

    sends = [r["send_ts"] for r in results if r["send_ts"]]
    window = (max(sends) - min(sends)) if len(sends) > 1 else 0.0

    log("======== 并发结果汇总 ========")
    log(f"总请求 {len(results)} | 成功 {len(ok)} | 报错 {len(bad)}")
    log(f"发出窗口：{window * 1000:.1f} ms（首个发出→最后一个发出）"
        f" | 需求上限 {CONCURRENCY_WINDOW * 1000:.0f} ms"
        f" → {'满足' if window <= CONCURRENCY_WINDOW else '超出！'}")
    log(f"请求体：{{\"giftConfigVersion\": \"{args.version}\"}} | 接口 {PATH_GIFT_CONFIG}")

    # 按「谁」分组：一眼看出是全量崩塌还是个别用户问题
    if bad:
        by_reason = {}
        for r in bad:
            by_reason.setdefault(error_reason(r), []).append(r["uid"])
        log("---------------- 报错原因分布 ----------------", "ERROR")
        for reason, uids in sorted(by_reason.items(), key=lambda kv: -len(kv[1])):
            log(f"{reason}：{len(uids)} 个用户 → {sorted(uids)}", "ERROR")
        log("", "ERROR")

    if bad:
        log("---------------- 报错明细（逐个用户）----------------", "ERROR")
        for idx, r in enumerate(sorted(bad, key=lambda x: x["uid"]), 1):
            log(f"[{idx}/{len(bad)}] ★ uid={r['uid']} —— {error_reason(r)}", "ERROR")
            log(f"      HTTP={r['status']} code={r['code']} msg={r['msg']}", "ERROR")
            if r["elapsed_ms"] is not None:
                log(f"      发出时刻={datetime.fromtimestamp(r['send_ts']).strftime('%H:%M:%S.%f')[:-3]}"
                    f" 耗时={r['elapsed_ms']:.0f}ms", "ERROR")
            log(f"      token前缀={r['token_head']} deviceid={r['device_id']}", "ERROR")
            if r.get("err"):
                log(f"      异常={r['err']}", "ERROR")
            if r.get("trace_id"):
                log(f"      trace_id={r['trace_id']}", "ERROR")
            if r.get("error"):
                log(f"      error={r['error']}", "ERROR")
            if r.get("path"):
                log(f"      path={r['path']}", "ERROR")
            if r.get("raw"):
                snippet = str(r["raw"]).replace(chr(10), " ")[:600]
                log(f"      响应体={snippet}", "ERROR")
            log("      " + "-" * 60, "ERROR")
        log(f"共 {len(bad)} 个请求报错，缓存优化存在并发问题，需排查", "ERROR")
        return 1

    log("全部请求无报错")
    return 0


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def parse_args():
    p = argparse.ArgumentParser(
        description="礼物配置接口并发测试：30 个用户 1 秒内同时发出请求",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    p.add_argument("--top", type=int, default=TOP_N, help="取 Redis 前多少个用户")
    p.add_argument("--version", default=GIFT_CONFIG_VERSION,
                   help="giftConfigVersion（字符串，按需求写死 722）")
    p.add_argument("--base-url", default=BASE_URL, help="服务端地址")
    p.add_argument("--redis-host", default=REDIS_HOST)
    p.add_argument("--redis-port", type=int, default=REDIS_PORT)
    p.add_argument("--barrier-timeout", type=float, default=10.0,
                   help="等所有线程就绪的最长秒数，超时就全部放弃")
    p.add_argument("--connect-timeout", type=float, default=5.0)
    p.add_argument("--read-timeout", type=float, default=30.0)
    p.add_argument("--save-report", default="",
                   help="可选：把每个用户的完整结果落成 JSON 文件（便于发给开发排查/回放）")
    return p.parse_args()


def save_report(results: list, path: str, args) -> None:
    """
    把所有请求（不分成功失败）落盘。为什么连成功的也存：
        排查并发问题时，需要对比「成功用户的响应」与「失败用户的响应」
        才能在同一个时刻切面上看出差异（例如返回的配置版本/数量不同）。
    """
    path = os.path.expanduser(path)
    data = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "api": args.base_url + PATH_GIFT_CONFIG,
        "payload": {"giftConfigVersion": args.version},
        "total": len(results),
        "error_count": sum(1 for r in results if is_error(r)),
        "records": sorted(results, key=lambda x: x["uid"]),
    }
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        log(f"完整结果已写入 {path}")
    except OSError as e:
        log(f"写报告失败：{e}", "WARN")


def main():
    args = parse_args()
    log(f"礼物配置并发测试 | 接口 {args.base_url}{PATH_GIFT_CONFIG}")
    log(f"用户数 {args.top} | giftConfigVersion={args.version} | 只跑 1 轮（不校验响应内容）")

    users = fetch_users(args.redis_host, args.redis_port, args.top)
    if not users:
        log("Redis 里没有可用 temp_token，退出", "ERROR")
        sys.exit(1)
    if len(users) < args.top:
        log(f"可用用户不足 {args.top} 个，实际按 {len(users)} 个并发", "WARN")

    runner = Runner(users, args)
    t_begin = time.monotonic()
    results = runner.run()
    total = time.monotonic() - t_begin
    log(f"本轮结束，总耗时 {total:.3f}s（含等就绪时间，仅供参考）")

    if args.save_report:
        save_report(results, args.save_report, args)

    sys.exit(summarize(results, args))


if __name__ == "__main__":
    main()
