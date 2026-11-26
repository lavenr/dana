#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
export_temp_token.py — 从 ARDM 的 Redis 连接批量导出 temp_token 到本地 txt。
=====================
从 ARDM(Another Redis Desktop Manager) 的 Redis 连接中，批量导出匹配
"*temp_token*" 的 key，保存到本地文稿 da_token.txt。

特性
----
- 自动从 ARDM 的本地配置读取连接信息（默认找名为 dana_test 的连接）
- 支持命令行参数覆盖连接 / 匹配规则 / 输出路径
- 缺 redis 库时自动安装
- 只导出每个 key 的 value，纯文本格式（每行一条，不带引号）

用法
----
    # 默认：读 ARDM 的 dana_test 连接，导出 *temp_token* -> ~/Documents/da_token.txt
    python3 export_temp_token.py

    # 指定连接名（在 ARDM 里显示的名字）
    python3 export_temp_token.py --connection rooh_test

    # 直接给定连接参数（不读 ARDM 配置）
    python3 export_temp_token.py --host 192.168.0.233 --port 6379

    # 只导出单个 key / 换匹配规则 / 换输出
    python3 export_temp_token.py --match "temp_token:1101485"
    python3 export_temp_token.py --output ~/Desktop/tokens.txt

注意
----
- 本脚本只做只读拉取，不会修改 Redis 中的任何数据。
- 导出文件含明文 token，请妥善保管。
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time


# ------------------------- 路径与默认值 -------------------------
ARDM_LEVELDB = os.path.expanduser(
    "~/Library/Application Support/another-redis-desktop-manager/"
    "Local Storage/leveldb/000003.log"
)
DEFAULT_OUTPUT = os.path.expanduser("~/Documents/da_token.txt")
DEFAULT_MATCH = "*temp_token*"
DEFAULT_CONN_NAME = "dana_test"


# ------------------------- 依赖：redis -------------------------
def ensure_redis():
    try:
        import redis  # noqa: F401
        return True
    except ImportError:
        print("未检测到 redis 库，尝试自动安装（pip install redis）...")
        try:
            subprocess.check_call(
                [sys.executable, "-m", "pip", "install", "--user", "redis"]
            )
            return True
        except Exception as e:  # noqa: BLE001
            print(f"自动安装失败：{e}\n请手动执行: {sys.executable} -m pip install redis")
            return False


# ------------------------- 读取 ARDM 连接配置 -------------------------
def load_ardm_connections(path=ARDM_LEVELDB):
    """从 ARDM 的 Chromium leveldb 日志中解析出最新的 connections 配置。"""
    if not os.path.exists(path):
        return {}
    with open(path, "rb") as f:
        data = f.read()

    dec = json.JSONDecoder()
    candidates = []
    marker = b"connections"
    for m in re.finditer(re.escape(marker), data):
        i = data.find(b"{", m.start())
        if i == -1:
            continue
        try:
            # 用 JSON 解码器正确解析（可处理嵌套 sshOptions 等）
            obj, _ = dec.raw_decode(data[i:].decode("utf-8", "replace"))
        except Exception:  # noqa: BLE001
            continue
        if isinstance(obj, dict) and any(k[:2].isdigit() for k in obj):
            candidates.append(obj)

    # 取日志中最后一次写入的连接配置（最新）
    return candidates[-1] if candidates else {}


def pick_connection(connections, name):
    for c in connections.values():
        if isinstance(c, dict) and c.get("name") == name:
            return c
    return None


# ------------------------- 导出逻辑 -------------------------
def dump_value(r, key):
    """按类型读取单个 key 的值。"""
    t = r.type(key)
    if isinstance(t, bytes):
        t = t.decode()
    if t == "string":
        v = r.get(key)
        return t, v.decode() if isinstance(v, bytes) else v
    if t == "hash":
        return t, {k.decode(): vv.decode() for k, vv in r.hgetall(key).items()}
    if t == "list":
        return t, [x.decode() for x in r.lrange(key, 0, -1)]
    if t == "set":
        return t, [x.decode() for x in r.smembers(key)]
    if t == "zset":
        return t, [(m.decode(), s) for m, s in r.zrange(key, 0, -1, withscores=True)]
    return t, None


def export(host, port, password, username, db, match, output):
    import redis

    r = redis.Redis(
        host=host,
        port=port,
        password=password or None,
        username=username or None,
        db=db,
        decode_responses=False,
        socket_timeout=5,
    )
    r.ping()
    print(f"已连接 Redis {host}:{port} (db={db})")

    values = []
    count = 0
    for key in r.scan_iter(match=match, count=500):
        k = key.decode() if isinstance(key, bytes) else key
        t, v = dump_value(r, key)
        # 只取 value：string 直接输出原文；其它类型转成可读文本
        if t == "string":
            if isinstance(v, bytes):
                v = v.decode()
            # Redis 中存的值本身可能带外层双引号，去掉（同时处理转义）
            if isinstance(v, str) and v.startswith('"') and v.endswith('"'):
                try:
                    v = json.loads(v)
                except Exception:  # noqa: BLE001
                    v = v[1:-1]
            line = v
        else:
            line = json.dumps(v, ensure_ascii=False)
        values.append((k, line))
        count += 1
        print(f"  [{count:>3}] {k}  [{t}]")

    # 按 key 排序，输出更整齐
    values.sort(key=lambda x: x[0])
    with open(output, "w", encoding="utf-8") as f:
        for _, line in values:
            f.write(line + "\n")

    print(f"\n共导出 {count} 条 value -> {output}")
    return count


# ------------------------- 入口 -------------------------
def main():
    ap = argparse.ArgumentParser(
        description="从 ARDM 的 Redis 连接批量导出 temp_token 到本地文稿"
    )
    ap.add_argument("--connection", default=DEFAULT_CONN_NAME,
                    help=f"ARDM 中连接的名字（默认 {DEFAULT_CONN_NAME}）")
    ap.add_argument("--host", default=None, help="Redis host（不填则读 ARDM 配置）")
    ap.add_argument("--port", type=int, default=None, help="Redis port")
    ap.add_argument("--password", default=None, help="Redis 密码")
    ap.add_argument("--username", default=None, help="Redis 用户名(ACL)")
    ap.add_argument("--db", type=int, default=0, help="Redis db 序号（默认 0）")
    ap.add_argument("--match", default=DEFAULT_MATCH, help=f"key 匹配规则（默认 {DEFAULT_MATCH}）")
    ap.add_argument("--output", default=DEFAULT_OUTPUT, help="输出文件路径")
    ap.add_argument("--no-ardm", action="store_true",
                    help="强制不使用 ARDM 配置，必须配合 --host/--port")
    args = ap.parse_args()

    if not ensure_redis():
        sys.exit(1)

    host = args.host
    port = args.port
    password = args.password
    username = args.username

    # 未显式给连接参数时，尝试从 ARDM 配置读取
    if host is None and not args.no_ardm:
        connections = load_ardm_connections()
        conn = pick_connection(connections, args.connection)
        if conn:
            host = conn.get("host")
            port = int(conn.get("port", 6379))
            password = conn.get("auth") or None
            username = conn.get("username") or None
            print(f"已从 ARDM 读取连接 [{args.connection}]: {host}:{port}")
        else:
            print(f"在 ARDM 配置中未找到名为 '{args.connection}' 的连接，"
                  f"请改用 --host/--port 指定。")
            sys.exit(1)

    if not host or not port:
        print("缺少 Redis 连接信息：请使用 --host/--port，或确认 ARDM 已配置 "
              f"'{args.connection}' 连接。")
        sys.exit(1)

    try:
        export(host, port, password, username, args.db, args.match, args.output)
    except Exception as e:  # noqa: BLE001
        print(f"导出失败：{e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
