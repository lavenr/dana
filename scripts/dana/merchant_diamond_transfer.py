"""merchant_diamond_transfer.py — 代理转账批量脚本（coinMerchant/sellDiamond）。

按账号文件逐行发起转账：一个账号一次请求，`obtainId` 逐个替换，`diamond` 也由账号文件给出。
请求方法、URL、Header（含 H5Token/Referer/ver）、body 字段与 附件「代理转账.har」保持一致，
只替换 `obtainId` 与 `diamond` 两个值。

账号文件格式（每行一个账号，支持 `#` 注释与空行）::

    # uid[,diamond]
    1101236,1000
    1101237 2000
    1101238            # 只写 uid 时用 --diamond 的默认值

用法::

    python scipts_dana/merchant_diamond_transfer.py \
        --accounts scipts_dana/accounts_sample.txt \
        --diamond 46000 \
        --interval 5

    # 只预览将要发什么，不发请求
    python scipts_dana/merchant_diamond_transfer.py --accounts a.txt --dry-run
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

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

PATH_SELL_DIAMOND = "/api/v1/account/coinMerchant/sellDiamond"

# 默认账号批次：脚本同目录的 accounts.txt（不存在时会自动生成模板）
DEFAULT_ACCOUNTS = Path(__file__).resolve().parent / "accounts.txt"
ACCOUNTS_TEMPLATE = """# 每行一个账号：uid[,diamond]
# 只写 uid 时使用 --diamond 的默认值；# 之后是注释
# 例如：
# 1101236,46000
# 1101237 46000
"""

# 与 附件1（代理转账.har）逐项对齐：只替换 body 里的 obtainId / diamond。
# H5Token 固定使用 HAR 里的值（发请求的商家账号），不做自动登录。
HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "H5Token": "5HhvAc4ZgSsWUKC9DGJTmgxEcUUffdjJruIhjcLa4tjVWikw78LPk5S0tOPEz1f4jYgCeJIX5YnXfunVBrplFA%3D%3D",
    "Accept-Language": "zh-CN,zh-Hans;q=0.9",
    "languageCode": "en",
    "ver": "1.0.72",
    "Origin": "http://192.168.0.233",
    "language": "en",
    "User-Agent": ("Mozilla/5.0 (iPhone; CPU iPhone OS 16_7_16 like Mac OS X) "
                   "AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148"),
    "Referer": "http://192.168.0.233/",
    "Content-Type": "application/json",
}


@dataclass(frozen=True)
class Account:
    uid: str
    diamond: int


def load_accounts(path: str, default_diamond: int) -> tuple[list[Account], int]:
    """读取账号批次：按原顺序去重（重复 uid 只保留第一次出现）。"""
    accounts: list[Account] = []
    seen: set[str] = set()
    duplicates = 0
    for lineno, raw in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        parts = [p for p in re.split(r"[,\s]+", line) if p]
        if len(parts) > 2:
            raise SystemExit(f"第 {lineno} 行格式错误（应为 `uid[,diamond]`）：{raw!r}")
        uid = parts[0]
        if not uid.isdigit():
            raise SystemExit(f"第 {lineno} 行 uid 不是数字：{uid!r}")
        diamond = default_diamond
        if len(parts) == 2:
            if not parts[1].isdigit() or int(parts[1]) <= 0:
                raise SystemExit(f"第 {lineno} 行 diamond 非法：{parts[1]!r}")
            diamond = int(parts[1])
        if uid in seen:
            duplicates += 1
            print(f"  ⚠️ 第 {lineno} 行 uid={uid} 重复，已跳过（保留第一次出现的配置）")
            continue
        seen.add(uid)
        accounts.append(Account(uid=uid, diamond=diamond))
    return accounts, duplicates


def sell_diamond(base_url: str, account: Account, timeout: float = 20.0) -> dict:
    """发一次转账请求，返回 {http, code, msg, elapsed_ms}；网络异常也收敛成同结构。"""
    payload = {"diamond": account.diamond, "obtainId": int(account.uid)}
    started = time.time()
    try:
        with new_session() as session:
            resp = session.post(base_url.rstrip("/") + PATH_SELL_DIAMOND,
                                headers=HEADERS, json=payload, timeout=timeout)
        elapsed = int((time.time() - started) * 1000)
        try:
            body = resp.json()
        except ValueError:
            return {"http": resp.status_code, "code": "NONJSON",
                    "msg": resp.text[:120], "elapsed_ms": elapsed}
        return {
            "http": resp.status_code,
            "code": body.get("code"),
            "msg": body.get("msg") or "",
            "elapsed_ms": elapsed,
        }
    except requests.RequestException as exc:
        elapsed = int((time.time() - started) * 1000)
        return {"http": "-", "code": "NETWORK", "msg": str(exc)[:120],
                "elapsed_ms": elapsed}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="代理转账批量脚本：一个账号一次请求，obtainId 逐个替换")
    parser.add_argument("--accounts", default=str(DEFAULT_ACCOUNTS),
                        help="账号批次文件路径（每行 `uid[,diamond]`；"
                             f"默认 {DEFAULT_ACCOUNTS}）")
    parser.add_argument("--base-url", default="http://192.168.0.233:9000",
                        help="服务地址（默认测试环境）")
    parser.add_argument("--diamond", type=int, default=46000,
                        help="账号行没写 diamond 时使用的默认值（默认 46000）")
    parser.add_argument("--interval", type=float, default=5.0,
                        help="两次请求之间的间隔秒数（默认 5）")
    parser.add_argument("--timeout", type=float, default=20.0, help="单次请求超时秒数")
    parser.add_argument("--out", default="", help="可选：把逐条结果写入 CSV")
    parser.add_argument("--dry-run", action="store_true",
                        help="只打印将要发送的 obtainId/diamond，不发请求")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    accounts_path = Path(args.accounts)
    if not accounts_path.exists():
        if args.accounts == str(DEFAULT_ACCOUNTS):
            accounts_path.parent.mkdir(parents=True, exist_ok=True)
            accounts_path.write_text(ACCOUNTS_TEMPLATE, encoding="utf-8")
            print(f"未找到账号文件，已生成模板：{accounts_path}")
            print("请按 `uid[,diamond]` 每行一个账号填入后重跑；"
                  "或用 --accounts 指定其它文件。")
        else:
            print(f"账号文件不存在：{accounts_path}")
        return 2

    accounts, duplicates = load_accounts(str(accounts_path), args.diamond)
    if not accounts:
        print(f"账号文件里没有有效账号：{accounts_path}")
        print("格式：每行 `uid[,diamond]`，例如 `1101236,46000`")
        return 2

    print(f"账号批次：{args.accounts}")
    print(f"共 {len(accounts)} 个账号（去重跳过 {duplicates} 条），"
          f"间隔 {args.interval:g}s，目标 {args.base_url}")
    print("obtainId 序列：" + ", ".join(a.uid for a in accounts))
    print("-" * 72)

    results: list[dict] = []
    for index, account in enumerate(accounts, 1):
        if args.dry_run:
            print(f"[{index}/{len(accounts)}] dry-run obtainId={account.uid} "
                  f"diamond={account.diamond}")
            results.append({"uid": account.uid, "diamond": account.diamond,
                            "code": "-", "msg": "dry-run", "http": "-",
                            "elapsed_ms": 0})
            continue

        result = sell_diamond(args.base_url, account, timeout=args.timeout)
        ok = result["code"] == 200
        flag = "✅" if ok else "❌"
        print(f"[{index}/{len(accounts)}] obtainId={account.uid} "
              f"diamond={account.diamond} → {flag} code={result['code']} "
              f"msg={result['msg']} ({result['elapsed_ms']}ms)")
        results.append({"uid": account.uid, "diamond": account.diamond, **result})

        if index < len(accounts) and args.interval > 0:
            time.sleep(args.interval)

    if args.dry_run:
        print("-" * 72)
        print(f"dry-run：共 {len(results)} 个账号，未发送请求")
        return 0

    successes = sum(1 for r in results if r["code"] == 200)
    failures = len(results) - successes
    print("-" * 72)
    print(f"总计 {len(results)} 个账号：成功 {successes} / 失败 {failures}")
    print("实际发出的 obtainId：" + ", ".join(r["uid"] for r in results))
    if failures:
        print("失败明细：")
        for r in results:
            if r["code"] != 200:
                print(f"  - obtainId={r['uid']} code={r['code']} msg={r['msg']}")

    if args.out:
        with open(args.out, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(
                fh, fieldnames=["uid", "diamond", "http", "code", "msg", "elapsed_ms"])
            writer.writeheader()
            writer.writerows(results)
        print(f"逐条结果已写入：{args.out}")

    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
