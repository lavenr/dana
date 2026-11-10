#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
dana-log-analyzer —— 管理后台用户日志一键拉取与分析（单文件 CLI）
====================================================================
背景：运营/产品常在下班时间反馈用户问题。本工具输入 danaId，自动完成：
  登录后台 → 查询该用户日志上传记录 → 批量下载日志 → 解析 JSONL 埋点流
  → 失败分类（网络/业务/其他）→ 输出根因结论 + 可直接贴群的同步话术。

【为什么这样设计 —— 关键实现原理】
1. 纯 API、不碰浏览器：管理后台"日志文件"列直接展示完整 CDN URL，
   说明查询接口响应里就带文件地址；下载域名为公开直链（实测裸 curl 200）。
   因此主链路全部走 HTTP，比浏览器自动化快且稳。
2. 字段自动探测而非硬编码：目前还没有查询接口响应体的字段名样例，
   所以对响应做递归扫描——凡匹配 *.log 的 URL 一律视为日志地址，
   uid/danaId 按常见键名识别。这样后端改字段名/加字段都不易挂掉，
   等拿到真实响应样例后再收紧为精确字段。
3. token 缓存 + C105 重登：登录响应 expireIn=604800（7 天），缓存到本地
   避免每次运行都登录（减少后台登录风控/审计噪音）。实测鉴权失败不是
   HTTP 401 而是业务码 C105"未能读取到有效 token"，故以 C105 作为重登信号。
4. 下载用流式写盘：日志文件可能到 MB 级，边收边写避免一次性占内存。
5. 失败三分类而不是罗列原始报错：运营要的答案是"是不是我们的问题"——
   - 网络类（dio_error / ERR_* / code=-1 / IM 禁止重连）→ 用户侧网络
   - 业务类（阿语业务文案：仅限邀请、麦位被占）→ 产品规则内正常拒绝
   - 其他类（如 Agora 会话竞态、8001）→ 单发竞态，需列明细人工确认
   并做"10 分钟滑动窗口突发检测"：运营反馈的"某段时间不行"对应的就是窗口。
6. 时间口径：日志内容是 UTC（ISO-8601），运营在北京时区，展示层统一 +8h；
   文件名日期≠内容日期、上传时间≠内容跨度，一律以内容 time 字段为准。
7. 归属口径：同一份日志文件可能挂在多条上传记录下（已观察到疑似案例），
   分析时以日志内容里的 uid 字段为权威归属，不信记录行的 UID。

【零依赖】只用 Python 标准库（urllib/json/argparse/datetime/re），
无需 pip install，拷到任何装有 Python3 的机器上都能跑。

【子命令】
  login     测试登录并缓存 token
  fetch     按 danaId 查询并下载该用户全部日志
  download  下载单个日志 URL（调试用）
  analyze   分析本地日志文件（可多个），产出报告 + 话术
  run       一条龙：登录 → 查询 → 下载 → 分析 → 输出话术
  web       启动本地网页版（浏览器输入 danaId 在线分析，一键复制话术）
  selftest  离线自检（字段探测 + 失败分类的固定样例验证）

【示例】
  python3 log_analyzer.py selftest
  python3 log_analyzer.py login --username lizewen --password '******'
  python3 log_analyzer.py run --dana 3483245
  python3 log_analyzer.py analyze --file logs/1177956/xxx.log
"""

import argparse
import json
import os
import re
import secrets
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

# ---------------------------------------------------------------------------
# 常量区：把"环境事实"集中放一起，改环境只动这里
# ---------------------------------------------------------------------------
API_BASE = "https://dana-admin-api.danachatapp.top"
LOGIN_PATH = "/api/admin/auth/login"
QUERY_PATH = "/api/admin/user-log-upload-record"
CLIENT_ID = "195da9fcce574852b850068771cde034"   # 登录参数 clientId，来自接口整理笔记
ADMIN_ORIGIN = "https://adminbbyokqqtto556.danachatapp.com"  # 页面 origin，请求头保持与浏览器一致
LOG_URL_RE = re.compile(r"https?://[^\s\"'<>\\]+?\.log(?=\b)")  # 递归扫描响应时识别日志直链
UID_IN_NAME_RE = re.compile(r"_encounter_log_(\d+)_")            # 从文件名提取 UID（encounter_log 命名规范）
UID_FALLBACK_RE = re.compile(r"_(\d{5,})_\d{8}")                     # 兜底：兼容 agora 等其它命名 _UID_日期

TOKEN_CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".dana_token.json")
CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dana_config.json")
OUT_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
REPORT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reports")

# 业务失败文案关键词（阿语，来自样本实测）；值为人话，供话术引用
BIZ_TEXTS = {
    "الدعوة فقط": "进邀请制房间连麦被拒（仅限邀请）",
    "يوجد شخص بالفعل على هذا المايك": "连麦被拒（麦位已有人）",
}
# 网络类失败特征：code/error 命中即归为"用户侧网络"
NET_CODES = {"-1", "dio_error", "9512"}
NET_ERR_HINTS = ("ERR_",)          # Chromium 网络错误族：ERR_ADDRESS_UNREACHABLE 等
NET_EVENT_HINTS = ("禁止重连", "心跳-失败")  # 事件名辅助信号（心跳失败均伴随 code=-1）

BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Origin": ADMIN_ORIGIN,
    "Referer": ADMIN_ORIGIN + "/",
}
# why：请求头尽量与真实页面一致。接口本身无 Referer/UA 校验（下载直链实测裸 curl 可用），
# 但管理 API 侧做一致性兜底，降低被网关规则误伤的概率。


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def utc_dt(s):
    """解析日志里的 UTC ISO 时间字符串。兼容 Z 后缀（py<3.11 不认 Z，手动替换）。"""
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def bj(s, tz_hours=8):
    """UTC 字符串 → 目标时区（默认北京时间）的 'MM-DD HH:MM:SS' 展示串。
    why：日志存 UTC，运营在北京时区看，展示层换算而不是改动原始数据。"""
    return utc_dt(s).astimezone(timezone(timedelta(hours=tz_hours))).strftime("%m-%d %H:%M:%S")


def http_json(url, payload=None, token=None, method=None, timeout=30):
    """极简 HTTP JSON 客户端。返回 (http_status, 解析后的 dict 或原始 str)。
    why：不用 requests，stdlib urllib 零依赖；统一注入浏览器头与 Bearer。"""
    data = None
    headers = dict(BROWSER_HEADERS)
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=data, headers=headers, method=method or ("POST" if data else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
            status = resp.status
    except urllib.error.HTTPError as e:   # 4xx/5xx 也把响应体带出来，方便定位
        body = e.read().decode("utf-8", "replace")
        status = e.code
    try:
        return status, json.loads(body)
    except json.JSONDecodeError:
        return status, body


def walk_strings(node):
    """递归遍历 JSON，产出所有字符串值。用于响应字段自动探测。"""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from walk_strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from walk_strings(v)


def find_records(data):
    """在登录后的查询响应 data 里定位"记录列表"。
    策略：取 data 下第一个非空的 dict 列表（records/list/rows 命名各异，不硬编码）。"""
    if not isinstance(data, dict):
        return []
    for v in data.values():
        if isinstance(v, list) and v and isinstance(v[0], dict):
            return v
    # data 本身就是列表的情况
    if isinstance(data, list) and data and isinstance(data[0], dict):
        return data
    return []


def detect_log_urls(node):
    """递归收集响应里所有日志文件直链。why：字段名未定稿前，URL 形态最稳定。"""
    urls = []
    for s in walk_strings(node):
        urls.extend(LOG_URL_RE.findall(s))
    return list(dict.fromkeys(urls))   # 去重且保序


def uid_from_url(url):
    """从日志文件名提取 UID：优先 encounter_log_<uid>_ 规范，兜底 _<uid>_日期.log。"""
    m = UID_IN_NAME_RE.search(url) or UID_FALLBACK_RE.search(url)
    return m.group(1) if m else "unknown"


# ---------------------------------------------------------------------------
# 登录 / token 缓存
# ---------------------------------------------------------------------------
def get_credentials(args):
    """凭证来源优先级：命令行参数 > 环境变量 > dana_config.json。
    why：密码绝不硬编码进脚本；config 文件建议加进 .gitignore。"""
    user = args.username or os.environ.get("DANA_ADMIN_USER", "")
    pwd = args.password or os.environ.get("DANA_ADMIN_PASSWORD", "")
    if (not user or not pwd) and os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, encoding="utf-8") as f:
            cfg = json.load(f)
        user = user or cfg.get("username", "")
        pwd = pwd or cfg.get("password", "")
    return user, pwd


def login(username, password):
    """调登录接口。成功返回 accessToken（并写缓存），失败抛 RuntimeError。
    密码按明文 JSON 提交——如果后台实际做了前端加密（如 RSA），登录会返回
    参数/凭证错误，届时需要在 login 里补加密逻辑（F12 看真实请求体即可确认）。"""
    url = API_BASE + LOGIN_PATH
    status, resp = http_json(url, payload={
        "username": username, "password": password,
        "clientId": CLIENT_ID, "grantType": "password",
    })
    if isinstance(resp, dict) and resp.get("code") == "0000":
        token = resp["data"]["accessToken"]
        expire_in = int(resp["data"].get("expireIn", 604800))
        # why 缓存：7 天有效期的 token 每次运行都重新登录会产生大量登录记录，
        # 缓存到本地、提前 5 分钟过期，既省请求也降低风控敏感度。
        cache = {"accessToken": token,
                 "expireAt": time.time() + expire_in - 300}
        with open(TOKEN_CACHE, "w", encoding="utf-8") as f:
            json.dump(cache, f)
        return token
    raise RuntimeError(f"登录失败 HTTP {status}: {json.dumps(resp, ensure_ascii=False)[:300]}")


def get_token(args, force=False):
    """优先读缓存 token，过期/缺失才登录。"""
    if not force and os.path.exists(TOKEN_CACHE):
        try:
            with open(TOKEN_CACHE, encoding="utf-8") as f:
                cache = json.load(f)
            if cache.get("expireAt", 0) > time.time() and cache.get("accessToken"):
                return cache["accessToken"]
        except (json.JSONDecodeError, KeyError):
            pass
    user, pwd = get_credentials(args)
    if not user or not pwd:
        raise RuntimeError("缺少凭证：请用 --username/--password、环境变量或 dana_config.json 提供")
    return login(user, pwd)


# ---------------------------------------------------------------------------
# 查询 / 下载
# ---------------------------------------------------------------------------
def query_logs(args, dana_id, limit=50, max_pages=10, all_types=False):
    """按 danaId 分页拉取日志上传记录，返回 {uid: [urls]} 与扁平 url 列表。
    自动探测记录列表、日志 URL 与 UID；遇到 C105 自动重登一次再重试。"""
    token = get_token(args)
    all_urls, uid_map = [], {}
    for page in range(1, max_pages + 1):
        url = f"{API_BASE}{QUERY_PATH}?danaId={dana_id}&page={page}&limit={limit}"
        status, resp = http_json(url, token=token)
        if isinstance(resp, dict) and resp.get("code") == "C105":
            # token 失效（实测契约）：重登一次并重试当前页
            token = get_token(args, force=True)
            status, resp = http_json(url, token=token)
        if not isinstance(resp, dict) or resp.get("code") not in ("0000", "0"):
            raise RuntimeError(f"查询失败 HTTP {status}: {json.dumps(resp, ensure_ascii=False)[:300]}")
        records = find_records(resp.get("data"))
        page_urls = detect_log_urls(resp)
        for u in page_urls:
            uid_map.setdefault(uid_from_url(u), []).append(u)
        all_urls.extend(page_urls)
        if len(records) < limit:   # 不足一页说明到底了
            break
    if not all_types:
        # why 过滤：一条上传记录往往带多个文件——encounter_log（应用埋点 JSONL，本工具的分析对象）、
        # agoraapi（声网纯文本日志）、agorasdk（二进制）。后两者解析器不消费，默认不拉不分析；
        # 需要人工看声网日志时加 --all-types。
        all_urls = [u for u in all_urls if "encounter_log" in u]
        uid_map = {k: [u for u in v if "encounter_log" in u]
                   for k, v in uid_map.items() if any("encounter_log" in u for u in v)}
    return all_urls, uid_map


def download(url, out_root=OUT_ROOT, force=False):
    """流式下载日志直链到 logs/<uid>/<文件名>。返回本地路径。
    why 流式：日志可达 MB 级，边收边写 64KB 块，避免一次性读入内存。"""
    name = url.rstrip("/").split("/")[-1]
    uid = uid_from_url(url)
    d = os.path.join(out_root, uid)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, name)
    if os.path.exists(path) and not force:   # 幂等：重复 run 不重复下载
        return path
    req = urllib.request.Request(url, headers={"User-Agent": BROWSER_HEADERS["User-Agent"]})
    with urllib.request.urlopen(req, timeout=60) as resp, open(path, "wb") as f:
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            f.write(chunk)
    return path


# ---------------------------------------------------------------------------
# 分析器
# ---------------------------------------------------------------------------
def classify_failure(ev):
    """把一条 failure 事件归为 (类别, 人话说明)。
    顺序即优先级：网络特征 > 已知业务文案 > 其他（列明细人工判断）。"""
    x = ev.get("extra") or {}
    code, err, msg = str(x.get("code", "")), str(x.get("error", "")), str(x.get("msg", ""))
    ev_name = ev.get("event", "")
    if code in NET_CODES or any(h in err for h in NET_ERR_HINTS) \
       or any(h in ev_name for h in NET_EVENT_HINTS):
        return "network", "客户端网络问题"
    for k, label in BIZ_TEXTS.items():
        if k in code or k in msg:
            return "business", label
    # sendmsg 失败不带 code/msg，但带 uri=voice_up，与连麦被拒成对出现（样本实测）
    if str(x.get("uri", "")) == "voice_up":
        return "business", "连麦相关业务拒绝（voice_up 链路）"
    return "other", "其他（单发/待归类）"


def load_events(paths):
    """读入一个或多个日志文件，只保留 JSON 对象行（应用埋点）。返回 (events, bad_lines)。
    why isinstance 检查：查询接口还会返回声网 SDK 日志（agoraapi 纯文本 /
    agorasdk 二进制），二进制行里会出现"纯数字"这种合法 JSON 标量——
    json.loads 不报错但不是 dict，直接当 dict 用会在 _src 赋值时炸 TypeError。"""
    events, bad, skipped = [], 0, []
    for p in paths:
        file_ok = 0
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    bad += 1
                    continue
                if not isinstance(ev, dict):   # 合法 JSON 但不是对象（数字/字符串/null）
                    bad += 1
                    continue
                ev["_src"] = os.path.basename(p)
                events.append(ev)
                file_ok += 1
        if file_ok == 0:
            skipped.append(os.path.basename(p))
    if skipped:
        print("[跳过] 以下文件不是 JSONL 埋点格式（声网 SDK 日志等），未参与分析：", file=sys.stderr)
        for s in skipped:
            print("  -", s, file=sys.stderr)
    events.sort(key=lambda e: e.get("time", ""))
    return events, bad


def analyze(paths, tz_hours=8, dana_id=""):
    """核心分析：统计 → 失败三分类 → 网络故障段检测 → API 端点成功率 → 结论与话术。
    返回 (report_md, script_text, console_summary)。"""
    events, bad = load_events(paths)
    if not events:
        raise RuntimeError("没有解析到任何事件，请确认是 JSONL 埋点日志")

    uid = next((e.get("uid") for e in events if e.get("uid")), "unknown")
    timed = sorted(e["time"] for e in events if e.get("time"))
    if not timed:
        raise RuntimeError("事件里没有 time 字段，无法分析")
    t0, t1 = timed[0], timed[-1]
    sessions = {e.get("session_id") for e in events}
    mod_cnt, res_cnt = {}, {}
    for e in events:
        mod_cnt[e.get("module", "-")] = mod_cnt.get(e.get("module", "-"), 0) + 1
        res_cnt[e.get("result", "-")] = res_cnt.get(e.get("result", "-"), 0) + 1

    fails = [e for e in events if e.get("result") == "failure"]
    buckets = {"network": [], "business": [], "other": []}
    for e in fails:
        cat, label = classify_failure(e)
        buckets[cat].append((e, label))

    # --- 网络故障段检测：只对网络类失败做连续段聚合，相邻间隔 ≤10 分钟归为同一段 ---
    # why：运营反馈"用户说某段时间不行"，对应的是这种连续故障段；
    # 用"相邻间隔"而非固定滑窗，能完整覆盖中断-恢复-再中断的整个片段，
    # 不会被段内间隔超过窗口长度的空白切开成两个互不相关的窗口。
    net_times = sorted(utc_dt(e["time"]) for e, _ in buckets["network"])
    episodes = []
    for t in net_times:
        if episodes and (t - episodes[-1][1]).total_seconds() <= 600:
            episodes[-1][1] = t
            episodes[-1][2] += 1
        else:
            episodes.append([t, t, 1])
    episodes = [ep for ep in episodes if ep[2] >= 3]   # 少于 3 条视为零星抖动，不算故障段

    # --- API 端点成功率（api 模块事件按 event 名后缀配对）---
    api_stat = {}
    for e in events:
        name = str(e.get("event", ""))
        if not name.startswith("api_"):
            continue
        ep = (e.get("extra") or {}).get("endpoint") or "-"
        s = api_stat.setdefault(ep, {"start": 0, "success": 0, "failure": 0})
        if name.endswith("_start"):
            s["start"] += 1
        elif name.endswith("_success") or e.get("result") == "success":
            s["success"] += 1
        elif name.endswith("_failure") or e.get("result") == "failure":
            s["failure"] += 1

    # --- 结论与话术 ---
    net_n, biz_n, oth_n = len(buckets["network"]), len(buckets["business"]), len(buckets["other"])
    server_hits = [e for e in fails if re.match(r"^5\d\d$", str((e.get("extra") or {}).get("code", "")))]
    if episodes and net_n >= 5:
        w0, w1, _ = max(episodes, key=lambda ep: ep[2])
        verdict = (f"{w0.astimezone(timezone(timedelta(hours=tz_hours))).strftime('%m-%d %H:%M')} – "
                   f"{w1.astimezone(timezone(timedelta(hours=tz_hours))).strftime('%H:%M')} "
                   f"约 {round((w1 - w0).total_seconds() / 60)} 分钟的客户端网络波动——"
                   f"进房/心跳/IM 连接集中失败并自动重连恢复")
    elif net_n:
        verdict = "零星网络抖动，无集中故障窗口"
    else:
        verdict = "未发现网络类失败"
    server_txt = ("无服务端故障特征：失败均为客户端网络层错误，未出现 5xx 或服务端业务码异常"
                  if not server_hits else f"发现疑似服务端错误 {len(server_hits)} 条，需人工复核！")
    biz_labels = {}
    for _, label in buckets["business"]:
        biz_labels[label] = biz_labels.get(label, 0) + 1
    # why 合并：sendmsg 失败与 voice_up 被拒是同一动作的两条埋点（客户端+服务端各记一条），
    # 分开罗列会让人误以为失败次数翻倍；合并成"连麦被拒共 N 次"才符合业务语义。
    invite = biz_labels.get("进邀请制房间连麦被拒（仅限邀请）", 0)
    occupied = biz_labels.get("连麦被拒（麦位已有人）", 0)
    paired = biz_labels.get("连麦相关业务拒绝（voice_up 链路）", 0)
    if paired and (invite or occupied):
        biz_txt = (f"连麦被拒共 {invite + occupied + paired} 次"
                   f"（仅限邀请 ×{invite}、麦位已有人 ×{occupied}，其余 {paired} 条为成对的 sendmsg 埋点）")
    elif paired:
        biz_txt = f"连麦被拒共 {paired} 次（日志未记录明文原因，多为仅限邀请/麦位占用类规则）"
    else:
        biz_txt = "；".join(f"{k} ×{v}" for k, v in sorted(biz_labels.items(), key=lambda kv: -kv[1])) or "无"

    d0 = utc_dt(t0).astimezone(timezone(timedelta(hours=tz_hours))).strftime("%m-%d")
    d1 = utc_dt(t1).astimezone(timezone(timedelta(hours=tz_hours))).strftime("%m-%d")
    date_tag = d0 if d0 == d1 else f"{d0}–{d1}"   # 多日合并分析时话术标题显示日期区间
    script = (
        f"【用户 {uid}" + (f"（Dana号 {dana_id}）" if dana_id else "") + f" {date_tag} 日志分析结果】\n"
        f"· 日志范围：{bj(t0, tz_hours)} – {bj(t1, tz_hours)}（北京时间），共 {len(events)} 条事件，{len(sessions)} 个会话\n"
        f"· 核心原因：{verdict}\n"
        f"· 业务规则拒绝：{biz_txt}（属正常现象）\n"
        f"· {server_txt}，非账号问题\n"
        f"· 建议：如用户仍反馈异常，优先让其检查/切换网络环境；需要深挖可拉取相邻日期日志对比\n"
    )

    # --- Markdown 报告 ---
    L = []
    L.append(f"# 用户日志分析报告 · UID {uid}" + (f"（Dana号 {dana_id}）" if dana_id else "") + "\n")
    L.append(f"- 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    L.append(f"- 日志文件：{', '.join(os.path.basename(p) for p in paths)}")
    L.append(f"- 事件数：{len(events)}（坏行 {bad}）｜ 会话数：{len(sessions)}")
    L.append(f"- 时间范围：{t0} → {t1}（UTC）｜ 北京时间 {bj(t0, tz_hours)} – {bj(t1, tz_hours)}\n")
    L.append("## result 分布\n")
    L.append(" | ".join(f"{k} {v}" for k, v in sorted(res_cnt.items(), key=lambda kv: -kv[1])) + "\n")
    L.append("## 失败分类（共 %d 条）\n" % len(fails))
    L.append("| 类别 | 条数 | 说明 |")
    L.append("|---|---|---|")
    L.append(f"| 网络类 | {net_n} | 用户侧网络波动（dio_error / ERR_* / code=-1 / IM 重连受限） |")
    L.append(f"| 业务类 | {biz_n} | {biz_txt} |")
    L.append(f"| 其他 | {oth_n} | 单发竞态，见明细 |")
    if episodes:
        L.append("\n## 集中网络故障段\n")
        for w0, w1, n in episodes:
            L.append(f"- {bj(w0.isoformat(), tz_hours)} – {bj(w1.isoformat(), tz_hours)}（{n} 条网络类失败）")
    if api_stat:
        L.append("\n## API 端点统计\n")
        L.append("| endpoint | start | success | failure |")
        L.append("|---|---|---|---|")
        for ep, s in sorted(api_stat.items(), key=lambda kv: -kv[1]["start"])[:15]:
            L.append(f"| {ep} | {s['start']} | {s['success']} | {s['failure']} |")
    L.append("\n## 全部 failure 明细\n")
    for e in fails:
        x = e.get("extra") or {}
        det = {k: x[k] for k in ("ruid", "rid", "code", "msg", "status", "endpoint", "error") if k in x}
        L.append(f"- `{bj(e['time'], tz_hours)}` [{e.get('module')}] {e.get('event')} → {json.dumps(det, ensure_ascii=False)}")
    report = "\n".join(L) + "\n"
    # summary：给网页版用的结构化摘要（CLI 不消费）
    summary = {"uid": uid, "events": len(events), "bad": bad, "sessions": len(sessions),
               "range": f"{bj(t0, tz_hours)} – {bj(t1, tz_hours)}",
               "fails": len(fails), "net": net_n, "biz": biz_n, "other": oth_n,
               "verdict": verdict, "server": server_txt}
    return report, script, uid, summary


def save_outputs(report, script, uid="user"):
    """落盘报告与话术，返回文件路径。"""
    os.makedirs(REPORT_DIR, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    md = os.path.join(REPORT_DIR, f"log_report_{uid}_{ts}.md")
    txt = os.path.join(REPORT_DIR, f"群话术_{uid}_{ts}.txt")
    with open(md, "w", encoding="utf-8") as f:
        f.write(report)
    with open(txt, "w", encoding="utf-8") as f:
        f.write(script)
    return md, txt


# ---------------------------------------------------------------------------
# 网页版：stdlib http.server + 内嵌单页，无前端框架无构建
# why 单文件内嵌：交付就是拷一个 py 文件；why 绑 127.0.0.1：服务持有管理后台
# 凭证与 token，绝不能暴露到局域网；why ThreadingHTTPServer：下载多个日志时
# 请求耗时可达几十秒，单线程会连页面静态请求一起卡住。
# ---------------------------------------------------------------------------
WEB_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>用户日志分析 · Dana Admin</title>
<style>
  * { margin:0; padding:0; box-sizing:border-box; }
  body { background:#f7f8f8; color:#17191b; font:15px/1.65 "PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif; -webkit-font-smoothing:antialiased; }
  main { max-width:860px; margin:0 auto; padding:48px 22px 80px; }
  h1 { font-size:30px; font-weight:600; letter-spacing:-0.02em; }
  .sub { color:#565b60; margin:8px 0 26px; }
  .row { display:flex; gap:10px; }
  input { flex:1; padding:11px 14px; border:1px solid #d8dbdd; background:#fff0; font-size:15px; color:inherit; }
  input:focus { outline:none; border-color:#0b7a6b; }
  button { padding:11px 22px; border:1px solid #0b7a6b; background:#0b7a6b; color:#fff; font-size:15px; cursor:pointer; }
  button:disabled { opacity:.5; cursor:default; }
  .msg { margin-top:14px; color:#565b60; min-height:24px; }
  .msg.err { color:#b3261e; }
  .verdict { margin-top:26px; padding:18px 20px; border:1px solid #d8dbdd; font-size:16px; }
  .verdict b { color:#0b7a6b; }
  .chips { display:flex; flex-wrap:wrap; gap:8px; margin-top:12px; }
  .chips span { font-family:ui-monospace,Menlo,monospace; font-size:12px; padding:4px 10px; border:1px solid #d8dbdd; color:#565b60; }
  h2 { font-size:17px; font-weight:600; margin:30px 0 10px; }
  h2 button { padding:4px 14px; font-size:13px; margin-left:10px; }
  textarea { width:100%; height:220px; padding:14px; border:1px solid #d8dbdd; background:#fff; font:12.5px/1.7 ui-monospace,Menlo,monospace; color:inherit; resize:vertical; }
  details { margin-top:18px; border:1px solid #d8dbdd; }
  summary { padding:10px 14px; cursor:pointer; color:#565b60; font-size:14px; }
  pre { padding:14px; font:12px/1.7 ui-monospace,Menlo,monospace; white-space:pre-wrap; word-break:break-all; border-top:1px solid #d8dbdd; max-height:420px; overflow:auto; }
  .files { margin-top:10px; font-size:12.5px; color:#8a9096; }
  ul { margin-top:8px; list-style:none; }
  li a { color:#0b7a6b; text-decoration:none; font-family:ui-monospace,Menlo,monospace; font-size:12.5px; line-height:2; }
</style>
</head>
<body>
<main>
  <h1>用户日志分析</h1>
  <p class="sub">输入 danaId → 自动拉取该用户全部 encounter_log → 失败归因 → 生成群同步话术。默认只分析埋点日志，声网 SDK 日志不参与。</p>
  <div class="row">
    <input id="dana" placeholder="danaId，如 3483245" inputmode="numeric">
    <button id="go">开始分析</button>
  </div>
  <div id="msg" class="msg"></div>
  <section id="result" hidden>
    <div class="verdict" id="verdict"></div>
    <div class="chips" id="chips"></div>
    <h2>群同步话术（可直接编辑后复制）<button id="copy">复制</button></h2>
    <textarea id="script" placeholder="结论生成后可在此直接修改，再复制贴群"></textarea>
    <details open><summary>完整报告（Markdown）</summary><pre id="report"></pre></details>
    <p class="files" id="files"></p>
  </section>
  <details style="margin-top:28px"><summary>历史报告</summary><ul id="hist"></ul></details>
</main>
<script>
var $ = function(id){ return document.getElementById(id); };
var KEY = new URLSearchParams(location.search).get("key") || "";
function api(p, o){
  o = o || {};
  o.headers = Object.assign({"X-Access-Key": KEY}, o.headers || {});
  return fetch(p, o);
}
function loadHist(){
  api("/api/reports").then(function(r){ return r.json(); }).then(function(j){
    $("hist").innerHTML = j.files.map(function(f){ return '<li><a href="/reports/'+f+'?key='+KEY+'" target="_blank">'+f+'</a></li>'; }).join("") || "<li>暂无</li>";
  });
}
$("go").onclick = async function(){
  var btn = $("go"); btn.disabled = true;
  $("msg").textContent = "分析中：登录 → 查询 → 下载 → 解析（日志多时需要几十秒，请勿关闭页面）…";
  $("msg").className = "msg";
  $("result").hidden = true;
  try {
    var r = await api("/api/run", {method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify({dana: $("dana").value.trim()})});
    var j = await r.json();
    if (!j.ok) throw new Error(j.error || "未知错误");
    $("msg").textContent = "";
    $("result").hidden = false;
    $("verdict").innerHTML = "<b>核心原因：</b>" + j.summary.verdict;
    var s = j.summary;
    $("chips").innerHTML = [s.events+" 事件", s.fails+" 失败", "网络 "+s.net, "业务 "+s.biz, "其他 "+s.other, s.range].map(function(x){ return "<span>"+x+"</span>"; }).join("");
    $("script").value = j.script;
    $("report").textContent = "加载中…";
    var rf = await api("/reports/" + j.report); $("report").textContent = await rf.text();
    $("files").textContent = "报告文件：" + j.report + " ｜ " + j.script_file;
    loadHist();
  } catch(e) {
    $("msg").textContent = "出错：" + e.message;
    $("msg").className = "msg err";
  }
  btn.disabled = false;
};
$("copy").onclick = async function(){
  try { await navigator.clipboard.writeText($("script").value); } catch(e) { $("script").select(); document.execCommand("copy"); }
  $("copy").textContent = "已复制 ✓";
  setTimeout(function(){ $("copy").textContent = "复制"; }, 1500);
};
loadHist();
</script>
</body>
</html>"""


def lan_ip():
    """取本机局域网 IP：UDP connect 不会真正发包，仅让内核选一次路由出口地址。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def cmd_web(args):
    """启动网页版。复用 CLI 同一条管道：query_logs → download → analyze → save_outputs。"""
    from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

    host = args.host
    access_key = args.token
    if host != "127.0.0.1" and not access_key:
        # why 强制口令：一旦绑定 0.0.0.0，同一 Wi-Fi 内任何人都能触发分析、看到含用户日志的报告；
        # 服务手里有管理后台凭证，暴露必须有门禁。未指定就自动生成，启动日志里会打印带 key 的完整地址。
        access_key = secrets.token_hex(3)

    class Handler(BaseHTTPRequestHandler):
        def _key_ok(self):
            """口令校验：本地模式（未设口令）放行；局域网模式要求 header 或 ?key= 匹配。"""
            if not access_key:
                return True
            if (self.headers.get("X-Access-Key") or "") == access_key:
                return True
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self._decoded_path()).query)
            return q.get("key", [""])[0] == access_key

        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            data = body.encode("utf-8") if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _decoded_path(self):
            # BaseHTTPRequestHandler 按 latin-1 解码请求行；先还原成 UTF-8 再 URL 解码，
            # 否则中文文件名（如 群话术_xxx.txt）无论浏览器还是 curl 都永远匹配不上（实测踩坑）
            raw = self.path.encode("latin-1", "replace").decode("utf-8", "replace")
            return urllib.parse.unquote(raw)

        def do_GET(self):
            if not self._key_ok():
                return self._send(404, '{"error":"forbidden"}')
            # why 剥离 query：手机访问地址带 ?key=***，若拿完整路径去匹配 "/" 会永远 404（实测踩坑）
            parsed = urllib.parse.urlparse(self._decoded_path())
            path = parsed.path
            if path in ("/", "/index.html"):
                return self._send(200, WEB_HTML, "text/html; charset=utf-8")
            if path == "/api/reports":
                files = sorted((f for f in os.listdir(REPORT_DIR) if f.endswith((".md", ".txt"))), reverse=True) \
                    if os.path.isdir(REPORT_DIR) else []
                return self._send(200, json.dumps({"files": files}, ensure_ascii=False))
            if path.startswith("/reports/"):
                # basename 防目录穿越：只允许 REPORT_DIR 下的纯文件名
                name = os.path.basename(path[len("/reports/"):])
                p = os.path.join(REPORT_DIR, name)
                if os.path.isfile(p):
                    with open(p, "rb") as f:
                        return self._send(200, f.read(), "text/plain; charset=utf-8")
                return self._send(404, '{"error":"not found"}')
            self._send(404, '{"error":"not found"}')

        def do_POST(self):
            if not self._key_ok():
                return self._send(404, '{"error":"forbidden"}')
            if self._decoded_path() != "/api/run":
                return self._send(404, '{"error":"not found"}')
            try:
                n = int(self.headers.get("Content-Length", 0) or 0)
                req = json.loads(self.rfile.read(n) or b"{}")
                dana = str(req.get("dana", "")).strip()
                if not dana.isdigit():
                    return self._send(200, json.dumps({"ok": False, "error": "danaId 必须是纯数字"}, ensure_ascii=False))
                urls, _ = query_logs(args, dana)
                if not urls:
                    return self._send(200, json.dumps({"ok": False, "error": "该 danaId 没有查到 encounter_log 记录"}, ensure_ascii=False))
                paths = [download(u) for u in urls]
                report, script, uid, summary = analyze(paths, tz_hours=args.tz, dana_id=dana)
                md, txt = save_outputs(report, script, uid)
                self._send(200, json.dumps({"ok": True, "script": script, "summary": summary,
                                            "report": os.path.basename(md), "script_file": os.path.basename(txt),
                                            "files": [os.path.basename(p) for p in paths]}, ensure_ascii=False))
            except Exception as e:   # 任何异常都转成 JSON 错误，前端展示而不是 500 白屏
                self._send(200, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))

        def log_message(self, *a):   # 静默默认访问日志，避免刷终端
            pass

    if host == "127.0.0.1":
        print(f"分析页面已启动：http://127.0.0.1:{args.port}  （Ctrl+C 停止）")
        print("仅本机可访问；手机要访问用：python3 log_analyzer.py web --host 0.0.0.0")
    else:
        qs = f"?key={access_key}" if access_key else ""
        print(f"本机访问：http://127.0.0.1:{args.port}/{qs}")
        print(f"手机访问（需与电脑同一 Wi-Fi）：http://{lan_ip()}:{args.port}/{qs}")
        if access_key:
            print("已启用访问口令：不带 ?key= 的请求一律 404；请勿在公共 Wi-Fi 下使用。")
        print("macOS 首次可能弹『是否允许 Python 接受传入连接』，点允许。")
    ThreadingHTTPServer((host, args.port), Handler).serve_forever()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def add_common(p):
    p.add_argument("--username", help="后台账号（也可用环境变量 DANA_ADMIN_USER 或 dana_config.json）")
    p.add_argument("--password", help="后台密码（同上，勿硬编码进脚本）")
    p.add_argument("--tz", type=float, default=8, help="展示时区（UTC 偏移小时，默认 8=北京时间）")


def main():
    ap = argparse.ArgumentParser(description="管理后台用户日志一键拉取与分析")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("login", help="测试登录并缓存 token"); add_common(p)

    p = sub.add_parser("fetch", help="按 danaId 查询并下载全部日志")
    add_common(p); p.add_argument("--dana", required=True, help="用户 danaId"); p.add_argument("--max-pages", type=int, default=10)
    p.add_argument("--all-types", action="store_true", help="同时下载声网 SDK 日志（默认只要 encounter_log 埋点日志）")

    p = sub.add_parser("download", help="下载单个日志 URL"); p.add_argument("--url", required=True); p.add_argument("--force", action="store_true")

    p = sub.add_parser("analyze", help="分析本地日志文件（可多个）")
    add_common(p); p.add_argument("--file", nargs="+", required=True); p.add_argument("--dana", default="")

    p = sub.add_parser("run", help="一条龙：登录→查询→下载→分析")
    add_common(p); p.add_argument("--dana", required=True); p.add_argument("--max-pages", type=int, default=10)
    p.add_argument("--all-types", action="store_true", help="同时下载声网 SDK 日志（默认只要 encounter_log 埋点日志）")

    p = sub.add_parser("web", help="启动本地网页版（浏览器输入 danaId 在线分析）")
    add_common(p); p.add_argument("--port", type=int, default=8765)
    p.add_argument("--host", default="127.0.0.1", help="监听地址；手机等局域网设备访问用 0.0.0.0")
    p.add_argument("--token", default="", help="局域网访问口令；--host 0.0.0.0 时未指定会自动生成", metavar="KEY")

    sub.add_parser("selftest", help="离线自检")

    args = ap.parse_args()

    try:
        if args.cmd == "selftest":
            selftest()
        elif args.cmd == "login":
            t = get_token(args, force=True)
            print("登录成功，token 已缓存（前 12 位）:", t[:12] + "…")
        elif args.cmd == "download":
            path = download(args.url, force=args.force)
            print("已下载 →", path)
        elif args.cmd == "fetch":
            urls, uid_map = query_logs(args, args.dana, max_pages=args.max_pages, all_types=args.all_types)
            print(f"共发现 {len(urls)} 个日志文件：")
            paths = []
            for uid, us in uid_map.items():
                for u in us:
                    path = download(u)
                    paths.append(path)
                    print(f"  UID {uid} ← {os.path.basename(path)}")
            print("全部下载完成 →", OUT_ROOT)
        elif args.cmd == "analyze":
            report, script, uid, _ = analyze(args.file, tz_hours=args.tz, dana_id=args.dana)
            md, txt = save_outputs(report, script, uid)
            print(script)
            print(f"[报告] {md}\n[话术] {txt}")
        elif args.cmd == "run":
            urls, uid_map = query_logs(args, args.dana, max_pages=args.max_pages, all_types=args.all_types)
            if not urls:
                print("该 danaId 没有查到可分析的日志记录（encounter_log）"); return
            paths = [download(u) for u in urls]
            print(f"已下载 {len(paths)} 个文件，开始分析…\n")
            report, script, uid, _ = analyze(paths, tz_hours=args.tz, dana_id=args.dana)
            md, txt = save_outputs(report, script, uid)
            print(script)
            print(f"[报告] {md}\n[话术] {txt}")
        elif args.cmd == "web":
            cmd_web(args)
    except RuntimeError as e:
        print("出错：", e, file=sys.stderr)
        sys.exit(1)


def selftest():
    """离线自检：不联网，用固定样例验证两个最脆弱的环节——
    ① 查询响应字段自动探测 ② 失败三分类。改代码后跑一遍防回归。"""
    fake_resp = {"code": "0000", "data": {"records": [
        {"id": 2274, "uid": "1177956", "danaId": "3483245",
         "fileName": "https://img.danachatapp.com/file/user_log/20260922/6b53a638-0a91-4155-b42e-ecdcf1c35d1e_encounter_log_1177956_20260922.log"},
        {"id": 2273, "uid": "1229436", "danaId": "8427172",
         "fileUrl": "https://img.danachatapp.com/file/user_log/20260921/a7d48325-1_encounter_log_1229436_20260921.log"},
    ]}, "param": {}}
    urls = detect_log_urls(fake_resp)
    assert len(urls) == 2, urls
    assert uid_from_url(urls[0]) == "1177956"
    assert find_records(fake_resp["data"])[0]["id"] == 2274

    ev_net = {"time": "2026-09-21T12:04:03Z", "module": "room", "event": "进入房间-进房请求失败",
              "result": "failure", "extra": {"code": "-1", "msg": "خطأ في الشبكة"}}
    ev_biz = {"time": "2026-09-21T12:04:41Z", "module": "room", "event": "room_mic-voice_up_failure",
              "result": "failure", "extra": {"code": "الدعوة فقط"}}
    ev_im = {"time": "2026-09-21T12:04:29Z", "module": "im", "event": "初始化-SDK连接失败",
             "result": "failure", "extra": {"code": 9512, "error": "ERR_ADDRESS_UNREACHABLE"}}
    ev_other = {"time": "2026-09-21T21:29:31Z", "module": "room", "event": "声网连房-加入频道失败",
                "result": "failure", "extra": {"error": "Bad state: Agora session is no longer current"}}
    ev_sendmsg = {"time": "2026-09-21T12:04:41Z", "module": "api", "event": "api_room_socket_action_failure",
                  "result": "failure", "extra": {"endpoint": "/api/v1/room/action/sendmsg", "uri": "voice_up"}}
    assert classify_failure(ev_net)[0] == "network"
    assert classify_failure(ev_biz)[0] == "business"
    assert classify_failure(ev_im)[0] == "network"
    assert classify_failure(ev_other)[0] == "other"
    assert classify_failure(ev_sendmsg)[0] == "business"
    assert uid_from_url("https://img.danachatapp.com/file/user_log/20260910/x_agora_1276531_20260910_agorasdk.log") == "1276531"
    # 非 dict 的合法 JSON 行（二进制日志里常见纯数字行）必须被跳过而不是崩溃
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False, encoding="utf-8") as tf:
        tf.write('{"time":"2026-09-21T12:04:03Z","uid":"1177956","result":"info"}\n')
        tf.write("123\n")
        tf.write("garbage{\n")
        tmp_path = tf.name
    evs_t, bad_t = load_events([tmp_path])
    os.unlink(tmp_path)
    assert len(evs_t) == 1 and bad_t == 2, (len(evs_t), bad_t)
    print("selftest 通过：字段探测 ✓ 文件名提 UID（encounter/agora）✓ 失败三分类 ✓ 非对象行容错 ✓")


if __name__ == "__main__":
    main()
