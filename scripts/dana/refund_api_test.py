#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
refund_api_test.py — 退款测试接口调用脚本（Python 版，支持 DRY_RUN 试跑）
接口: POST /payment/payout/apply/test/refund/{orderNo}

用法:
    python3 refund_api_test.py             # 真实发起请求
    DRY_RUN=1 python3 refund_api_test.py   # 只打印请求内容, 不真正发出

依赖: 仅用 Python 标准库 urllib, 无需 pip install 任何第三方包。
"""

import json
import os
import urllib.request
import urllib.error

# =============================================================================
# 可配置参数区 —— 按需修改这里的值即可
# =============================================================================

# 服务地址 + 退款路径 (退款单号直接拼在 URL 里)
BASE_URL = "http://192.168.0.233:8088"
REFUND_PATH = "/payment/payout/apply/test/refund/r1XBQM9CWrdN93r4rpzB"

# 请求头
USER_INFO = "1101230%2C116724380944632386574%2C%2C%2C-1%2Cnull%2C1%2C-1"
LANGUAGE_CODE = "en"
TOKEN = ""        # 原请求中 Token 为空; 需要登录态时在这里填值（或改用环境变量 DANA_TOKEN 注入，勿提交真实值）
PLATFORM = "iOS"

# 请求体 (JSON) 参数
TRANSACTION_ID = "GPA.3322-0740-8811-97982"   # 要退款的交易 ID

# 调试开关: 1 = 只打印请求内容不发起; 0 = 真实请求
DRY_RUN = os.environ.get("DRY_RUN", "0") == "1"

# 请求超时(秒), 避免接口无响应时脚本一直挂住
TIMEOUT = 30

# =============================================================================
# 以下为请求组装与发送逻辑, 一般无需修改
# =============================================================================

def build_request():
    """按参数区组装出 urllib Request 对象(不发送)。"""
    url = BASE_URL + REFUND_PATH

    # json.dumps 把 dict 转成合法 JSON 字符串, 避免手拼引号出错;
    # indent=1 生成与原始 curl 相同的带换行缩进格式(仅美观, 服务端解析不受影响)。
    body = json.dumps({"transactionId": TRANSACTION_ID}, indent=1)

    headers = {
        "User-Info": USER_INFO,
        "languageCode": LANGUAGE_CODE,
        # 原 curl 的 'Token;' 语义是"发送一个名为 Token 的空头"。
        # 这里把 Token 显式设为空字符串, 请求头里会出现 "Token: "(空值), 与原请求一致。
        "Token": TOKEN,
        "platform": PLATFORM,
        "Content-Type": "application/json",
    }

    # urllib 默认会按 POST + data 自动带上 Content-Length,
    # data 用 .encode("utf-8") 是因为 HTTP 传输的是字节流。
    req = urllib.request.Request(url, data=body.encode("utf-8"),
                                 headers=headers, method="POST")
    return req, body


def send(req):
    """发送请求并返回 (状态码, 响应头, 响应文本)。"""
    try:
        # urlopen 自动处理重定向(等价 curl 的 --location);
        # 服务端返回 4xx/5xx 时会抛 HTTPError, 而不是静默失败。
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            status = resp.status
            resp_headers = dict(resp.headers)
            raw = resp.read()
    except urllib.error.HTTPError as e:
        # 接口返回错误状态码时也能看到服务端响应体, 方便排查
        status = e.code
        resp_headers = dict(e.headers)
        raw = e.read()
    except urllib.error.URLError as e:
        # 连接失败 / DNS / 超时等网络层错误
        print(f"[ERROR] 网络请求失败: {e.reason}")
        raise SystemExit(1)

    # errors="replace" 防止响应编码不是 UTF-8 时解码报错
    text = raw.decode("utf-8", errors="replace")
    return status, resp_headers, text


def print_request(req, body, dry_run=False):
    """打印本次请求的传参: URL、请求头、请求体。
    真实请求和 dry-run 共用此函数, 保证两种模式下看到的传参一致。"""
    mode = "DRY RUN" if dry_run else "发送请求"
    print(f"================ {mode}: 传参如下 ================")
    print(f"URL : POST {req.full_url}")
    print("Headers:")
    for k, v in req.headers.items():
        print(f"  {k}: {v}")
    print("Body:")
    print(body)
    print("========================================================")


def main():
    req, body = build_request()

    # 无论 dry-run 还是真实请求, 都先打印传参, 便于核对
    print_request(req, body, dry_run=DRY_RUN)

    if DRY_RUN:
        return

    status, resp_headers, text = send(req)
    print(f"HTTP 状态码: {status}")
    print(f"Content-Type: {resp_headers.get('Content-Type', 'N/A')}")
    print("响应体:")
    print(text)


if __name__ == "__main__":
    main()
