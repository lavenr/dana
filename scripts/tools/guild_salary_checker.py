#!/usr/bin/env python3
"""
guild_salary_checker.py — 公会半月结薪资数据校验：档位匹配、公式计算、三端对账、BD 汇总。

================================================================================
公会半月结薪资数据校验脚本 — Guild Half-Month Salary Data Checker
================================================================================

业务背景：
  BD（商务拓展）邀请公会长组建团队，公会长邀请用户成为主播。
  主播在语聊房收礼物获得钻石（cleanCoin），按档位兑换美金（anchorCoinSalary）。
  公会长从主播的钻石流水按档位抽取提成（masterDeduct），且自己也可作为主播。
  之前测试时偶尔漏测，导致公会中心 / BD 中心 / 管理后台三端数据不一致。
  本脚本实现自动化全链路数据校验。

校验链路（四级）：
  L1 — 档位匹配：每个成员的 cleanCoin÷100 匹配主播钻石档位、giftFlowTotal÷100 匹配公会长提成档位
  L2 — 单主播计算 & 公会聚合：totalAnchorCoinSalary、masterSalary、anchorTotalSalary、totalSalary 公式
  L3 — 跨接口对账：公会中心 vs BD中心 vs 管理后台（公会长薪资 + 主播薪资），逐字段核对
  L4 — BD汇总：验证 BD 汇总值聚合正确性及 halfMonthGuildSalaryTotal 公式

核心公式速查：
  ┌─────────────────────────────────────────────────────────────┐
  │ 单主播：                                                     │
  │   anchorCoinSalary = 主播档位表[cleanCoin÷100]               │
  │   masterDeduct     = 会长档位表[giftFlowTotal÷100]           │
  │   totalAnchorCoinSalary = anchorCoinSalary + coinDollarAmount │
  ├─────────────────────────────────────────────────────────────┤
  │ 公会整体（getGuildPage.main — 公会粒度）：                    │
  │   masterSalary       = 公会长anchorCoinSalary + debuctMasterTotal│
  │   anchorTotalSalary  = Σ旗下主播anchorCoinSalary（不含公会长）│
  │   totalSalary        = masterSalary + anchorTotalSalary      │
  │   debuctMasterTotalOriginal = Σ所有masterDeduct              │
  │   debuctMasterTotalOriginal = debuctMasterTotal + withdrawNumTotalDisplay │
  ├─────────────────────────────────────────────────────────────┤
  │ BD 中心（含公会长）：                                        │
  │   BD.anchorTotalSalary  = Σ所有成员anchorCoinSalary          │
  │   BD.anchorSalaryTotal  = Σ所有成员totalAnchorCoinSalary     │
  ├─────────────────────────────────────────────────────────────┤
  │ 管理后台：                                                   │
  │   主播单行 debuctAndGiftFlow = anchorCoinSalary+masterDeduct │
  │   公会薪资 param.debuctAndGiftFlow = main.totalSalary        │
  │   主播薪资 param.debuctAndGiftFlow = main.totalSalary        │
  │   BD数据页 halfMonthGuildSalaryTotal = withdrawDiamond       │
  │       + withdrawCommission + realSalary（总发薪资）          │
  │   管理后台公会薪资 row.totalSalary/masterSalary 是公会长粒度 │
  │   管理后台 cleanCoin/giftFlowTotal 已经 ÷100                 │
  └─────────────────────────────────────────────────────────────┘

文档来源：
  - dana公会接口+字段说明.txt
  - dana公会接口数据.rtf（完整链路数据，含档位匹配验证）
  - 公会相关请求域名+请求头.rtf

用法：
  # 推荐：先把 token 写进下方 CONFIG 区块，然后直接跑
  python3 guild_salary_checker.py --guild-id 432142651 --user-id 1101493 --half-month 20260716

  # 也可以通过命令行传 token（优先级高于 CONFIG）
  python3 guild_salary_checker.py \\
    --guild-id 432142651 --user-id 1101493 --half-month 20260716 \\
    --h5-token "xxx" --admin-token "xxx"

  # 只检查公会中心+BD中心（不查管理后台）
  python3 guild_salary_checker.py --guild-id 432142651 --user-id 1101493 --half-month 20260716 --h5-token "xxx"

半月参数说明：
  上半月用 1-15 号任意一天（如 20260701），下半月用 16-31 号任意一天（如 20260716）
  管理后台 month 参数自动取当月最后一天（如 20260731）

接口域名：
  公会中心 & BD 中心：http://192.168.0.233:9000
  管理后台：https://test-admin.danachatapp.com
"""

# ══════════════════════════════════════════════════════════════

# TOKEN 配置（可在此直接填写，命令行参数优先级更高）
CONFIG_MASTER_TOKEN = ""   # 公会长 H5Token（getGuildPage + 档位表）
CONFIG_BD_TOKEN     = ""   # BD H5Token（BD中心接口）
CONFIG_ADMIN_TOKEN  = ""   # 管理后台 Bearer token（留空跳过）
TOKEN_CONF_FILE     = "token.conf"

# ── Python 学习笔记：import ──
# import 按顺序分三组：标准库系统 → 标准库工具 → typing
# sys：退出程序 (sys.exit)、命令行参数
# json：JSON 序列化/反序列化
# argparse：命令行参数解析（--xxx 这类）
# calendar：获取每月天数 calendar.monthrange()
# urllib.request：发送 HTTP 请求（Python 内置，不需要 pip install）
# urllib.error：HTTP 错误异常
# datetime：日期计算
# typing：类型标注（Optional[X] 表示 X 或 None，Any 表示任意类型）
import sys
import json
import argparse
import calendar
import urllib.request
import urllib.error
from datetime import date, timedelta
from typing import Optional, Any


# ═══════════════════════════════════════════════════════════════
# 配置
# ═══════════════════════════════════════════════════════════════

# ── Python 学习笔记：常量 ──
# Python 没有真正的常量关键字，约定用全大写表示"不应修改"的值
# 这里放的是基础的 URL 和接口路径，后面用 f-string 拼接
GUILD_HOST = "http://192.168.0.233:9000"
ADMIN_HOST = "https://test-admin.danachatapp.com"

# ── Python 学习笔记：f-string 模板 ──
# {day} 是占位符，调用 .format(day=xxx) 时替换
# 例如 API_MASTER_TIER.format(day="20260716")
# 变成 "/api/v1/guild/salary/v2/getMasterSalaryConfigByMonth/halfMonth/20260716"
# f-string 是 Python 3.6+ 的字符串格式化方式，比 % 和 + 拼接更清晰
# ── 接口路径 ──
API_MASTER_TIER    = "/api/v1/guild/salary/v2/getMasterSalaryConfigByMonth/halfMonth/{day}"
API_ANCHOR_TIER    = "/api/v1/guild/salary/v2/getGuildCoinSalaryConfigs/halfMonth/{day}"
API_GUILD_PAGE     = "/api/v1/guild/salary/v2/getGuildPage/halfMonth/{guild_id}/{day}/{user_id}"
API_BD_TOTAL       = "/api/v1/guild/bd/getGuildSalaryTotalHalfMonth"
API_BD_LIST        = "/api/v1/guild/bd/getGuildSalaryListHalfMonth"
API_ADMIN_SALARY   = "/api/admin/half-month-guild/salary"
API_ADMIN_MEMBER   = "/api/admin/half-month-guild/memberSalary"
API_ADMIN_BD       = "/api/admin/bd/getBdDataPage"


# ═══════════════════════════════════════════════════════════════
# HTTP 请求
# ═══════════════════════════════════════════════════════════════

def http_get(url: str, headers: dict, timeout: int = 30) -> dict:
    """GET 请求，返回解析后的 JSON。"""
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        return {"_error": f"HTTP {e.code}", "_body": body[:500]}
    except Exception as e:
        return {"_error": str(e)}


def http_post(url: str, headers: dict, body: dict, timeout: int = 15) -> dict:
    """POST 请求，返回解析后的 JSON。
    
    【Python 学习笔记】
    - json.dumps(body) 把 Python dict 转为 JSON 字符串
    - .encode("utf-8") 把字符串转为字节（bytes），HTTP 请求体需要字节
    - {**headers, "Content-Type": "application/json"} 是字典解包（dict unpacking）
      **headers 把原 headers 拆开，然后加上/覆盖 Content-Type 键
      等价于：copy 一份 headers 再 headers_copy["Content-Type"] = "application/json"
    - urllib.request.Request 第三个参数 data 是 POST 请求体
    """
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={**headers, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        return {"_error": f"HTTP {e.code}", "_body": err_body[:500]}
    except Exception as e:
        return {"_error": str(e)}


# ═══════════════════════════════════════════════════════════════
# 档位匹配
# ═══════════════════════════════════════════════════════════════

def match_tier(coin_value: float, tier_list: list[dict]) -> Optional[dict]:
    """
    在档位列表中匹配：找 flowTotal ≤ coin_value 的最大一级。
    返回匹配到的档位对象，无匹配返回 None。
    
    【Python 学习笔记】
    - list[dict] 类型标注：一个列表，里面每个元素是 dict
    - Optional[dict] = dict | None，可能返回字典也可能返回空
    - None 是 Python 的空值，表示"没有"
    - for t in tier_list: 遍历列表中的每个元素
    - t["flowTotal"] 是 dict 取值，键不存在会抛 KeyError
      用 t.get("flowTotal", 0) 更安全（键缺失时返回默认值 0）
    - 算法逻辑：记录一个 best，遍历所有满足条件的项，保留最大的那个
    """
    best = None
    for t in tier_list:
        if coin_value >= t["flowTotal"]:
            if best is None or t["flowTotal"] > best["flowTotal"]:
                best = t
    return best


def fetch_tiers(guild_headers: dict, half_month: str) -> tuple[list[dict], list[dict]]:
    """拉取两份档位表：会长提成档位 + 主播钻石档位。
    
    【Python 学习笔记】
    - -> tuple[list[dict], list[dict]] 表示返回一个元组，包含两个列表
    - return master_tiers, anchor_tiers 逗号分隔的返回值自动打包成 tuple
      调用方可以写：a, b = fetch_tiers(...) 同时接收两个值（解包/拆包）
    - isinstance(x, list) 检查 x 是不是 list 类型
      isinstance 比 type(x) == list 更好，因为支持继承判断
    - if/elif/else 逻辑：先检查接口是否成功返回了列表数据
      成功 → 用接口数据
      接口报 _error → 降级用内置档位
      接口返回了但格式不对 → 也降级用内置档位
      这叫"优雅降级"（graceful degradation）
    """
    master_url = f"{GUILD_HOST}{API_MASTER_TIER.format(day=half_month)}"
    anchor_url = f"{GUILD_HOST}{API_ANCHOR_TIER.format(day=half_month)}"

    master_tiers = http_get(master_url, guild_headers)
    anchor_tiers = http_get(anchor_url, guild_headers)

    # 检查业务码（公会中心接口非 200 表示失败）
    def _is_ok(resp):
        if "_error" in resp:
            return False
        if isinstance(resp, dict) and resp.get("code", 200) != 200:
            return False
        return isinstance(resp, list)

    if not _is_ok(master_tiers):
        err = master_tiers.get("_error") or f"code={master_tiers.get('code')} msg={master_tiers.get('msg')}"
        print(f"[WARN] 会长档位接口失败: {err}，使用内置档位")
        master_tiers = BUILTIN_MASTER_TIERS

    if not _is_ok(anchor_tiers):
        err = anchor_tiers.get("_error") or f"code={anchor_tiers.get('code')} msg={anchor_tiers.get('msg')}"
        print(f"[WARN] 主播档位接口失败: {err}，使用内置档位")
        anchor_tiers = BUILTIN_ANCHOR_TIERS

    return master_tiers, anchor_tiers


# 内置档位数据（接口拉取失败时兜底）
BUILTIN_MASTER_TIERS = [
    {"id":1,"flowTotal":75000,"salary":0.5},{"id":2,"flowTotal":150000,"salary":1.0},
    {"id":3,"flowTotal":220000,"salary":2.0},{"id":4,"flowTotal":400000,"salary":3.0},
    {"id":5,"flowTotal":700000,"salary":5.0},{"id":6,"flowTotal":1100000,"salary":7.0},
    {"id":7,"flowTotal":1600000,"salary":10.0},{"id":8,"flowTotal":2400000,"salary":15.0},
    {"id":9,"flowTotal":3600000,"salary":22.0},{"id":10,"flowTotal":5000000,"salary":31.0},
    {"id":11,"flowTotal":6800000,"salary":43.0},{"id":12,"flowTotal":8600000,"salary":55.0},
    {"id":13,"flowTotal":12000000,"salary":75.0},{"id":14,"flowTotal":16000000,"salary":100.0},
    {"id":15,"flowTotal":22000000,"salary":137.0},{"id":16,"flowTotal":32000000,"salary":204.0},
    {"id":17,"flowTotal":44000000,"salary":275.0},{"id":18,"flowTotal":58000000,"salary":365.0},
    {"id":19,"flowTotal":72000000,"salary":450.0},{"id":20,"flowTotal":90000000,"salary":570.0},
    {"id":21,"flowTotal":120000000,"salary":750.0},{"id":22,"flowTotal":160000000,"salary":1025.0},
    {"id":23,"flowTotal":236000000,"salary":1470.0},{"id":24,"flowTotal":400000000,"salary":2400.0},
    {"id":25,"flowTotal":600000000,"salary":3500.0},{"id":26,"flowTotal":800000000,"salary":4550.0},
    {"id":27,"flowTotal":1000000000,"salary":5600.0},
]

BUILTIN_ANCHOR_TIERS = [
    {"id":1,"flowTotal":75000,"salary":2.0},{"id":2,"flowTotal":150000,"salary":4.0},
    {"id":3,"flowTotal":220000,"salary":5.5},{"id":4,"flowTotal":400000,"salary":9.5},
    {"id":5,"flowTotal":700000,"salary":16.5},{"id":6,"flowTotal":1100000,"salary":26.0},
    {"id":7,"flowTotal":1600000,"salary":37.0},{"id":8,"flowTotal":2400000,"salary":56.0},
    {"id":9,"flowTotal":3600000,"salary":84.0},{"id":10,"flowTotal":5000000,"salary":118.0},
    {"id":11,"flowTotal":6800000,"salary":160.0},{"id":12,"flowTotal":8600000,"salary":203.0},
    {"id":13,"flowTotal":12000000,"salary":282.0},{"id":14,"flowTotal":16000000,"salary":376.0},
    {"id":15,"flowTotal":22000000,"salary":517.0},{"id":16,"flowTotal":32000000,"salary":752.0},
    {"id":17,"flowTotal":44000000,"salary":1036.0},{"id":18,"flowTotal":58000000,"salary":1370.0},
    {"id":19,"flowTotal":72000000,"salary":1702.0},{"id":20,"flowTotal":90000000,"salary":2120.0},
    {"id":21,"flowTotal":120000000,"salary":2850.0},{"id":22,"flowTotal":160000000,"salary":3825.0},
    {"id":23,"flowTotal":236000000,"salary":5665.0},{"id":24,"flowTotal":400000000,"salary":9200.0},
    {"id":25,"flowTotal":600000000,"salary":13500.0},{"id":26,"flowTotal":800000000,"salary":17950.0},
    {"id":27,"flowTotal":1000000000,"salary":22400.0},
]


# ═══════════════════════════════════════════════════════════════
# 校验结果收集
# ═══════════════════════════════════════════════════════════════

# ── Python 学习笔记：全局变量 ──
# 模块级变量在整个文件里都能访问
# _PASS, _FAIL 以下划线开头表示"模块内部使用，不要从外部导入"
# 列表 CHECK_RESULTS 存放校验日志
CHECK_RESULTS = []
_PASS, _FAIL = 0, 0


def check(label: str, expected, actual, tolerance: float = 0.01):
    """断言 expected ≈ actual，记录结果。
    
    【Python 学习笔记】
    - global _PASS, _FAIL：在函数内修改模块级变量必须声明 global
      不声明的话 Python 会当成本地变量，赋值后模块级的不会被改变
    - isinstance(expected, (int, float))：检查 expected 是不是 int 或 float
      (int, float) 是元组，表示"任一是其中之一即可"
    - abs(a - b) <= tolerance：浮点数不能直接用 == 比较（精度问题）
      用差值小于容忍度来判断"近似相等"
    - expected.strip()：字符串去首尾空白，防止 "275" vs "275 " 被误判
    - str() 兜底：所有类型转字符串比较，是最稳妥的方式
    """
    global _PASS, _FAIL
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        ok = abs(expected - actual) <= tolerance
    elif isinstance(expected, str) and isinstance(actual, str):
        ok = expected.strip() == actual.strip()
    else:
        # 统一转字符串比较
        ok = str(expected) == str(actual)
    
    status = "✅ PASS" if ok else "⚠️ MISMATCH"
    if ok:
        _PASS += 1
    else:
        _FAIL += 1
    
    detail = f"  expect={expected}  actual={actual}"
    CHECK_RESULTS.append(f"{status} | {label}{detail}")
    # PASS 和 MISMATCH 都打印具体值
    print(f"  {status} | {label}")
    if not ok:
        print(f"          expect: {expected}")
        print(f"          actual: {actual}")


def check_info(msg: str):
    """纯信息输出，不参与 PASS/FAIL 统计。"""
    CHECK_RESULTS.append(f"ℹ️  INFO | {msg}")


# ═══════════════════════════════════════════════════════════════
# L1+L2：单主播 & 公会聚合校验
# ═══════════════════════════════════════════════════════════════

def validate_guild(guild_data: dict, master_tiers: list[dict], anchor_tiers: list[dict]):
    """校验单个公会的 getGuildPage 返回数据。"""
    data = guild_data.get("data", guild_data)
    if not data or "_error" in guild_data:
        check_info(f"getGuildPage 失败: {guild_data.get('_error', '无数据')}")
        return None

    main = data.get("main", {})
    salary = data.get("salary", {})
    members = data.get("list", [])
    guild_master_dana = data.get("danaId", "")

    print(f"\n{'='*60}")
    print(f"公会: {data.get('nickname', '?')}  danaId={guild_master_dana}")
    print(f"成员数: {len(members)}")
    print(f"{'='*60}")

    # ── 打印公会原始数据摘要 ──
    print(f"\n  📋 公会整体数据:")
    for k in ['totalSalary', 'masterSalary', 'anchorTotalSalary', 'debuctMasterTotal',
              'debuctMasterTotalOriginal', 'withdrawNumTotalDisplay']:
        print(f"     main.{k} = {main.get(k)}")

    print(f"\n  📋 成员明细:")
    for m in members:
        name = m.get('nickName', '?')
        dana = m.get('danaId', '?')
        tag = '👑公会长' if dana == guild_master_dana else ' 主播'
        print(f"     [{tag}] {name} (danaId={dana})")
        print(f"        cleanCoin={m.get('cleanCoin')}  giftFlowTotal={m.get('giftFlowTotal')}")
        print(f"        anchorCoinSalary={m.get('anchorCoinSalary')}  coinSalaryLv={m.get('coinSalaryLv')}")
        print(f"        masterDeduct={m.get('masterDeduct')}")
        print(f"        totalAnchorCoinSalary={m.get('totalAnchorCoinSalary')}  coinDollarAmount={m.get('coinDollarAmount')}")

    # ── Python 学习笔记：列表遍历 ──
    # for m in members：逐个遍历列表元素，m 是每个成员的 dict
    # .get("key", default) 比 ["key"] 安全，键不存在时返回默认值而不是报错
    # float(m.get("cleanCoin", 0)) → 取值→转浮点数，没有则返回 0
    # ── L1: 每个成员的档位匹配 ──
    print("\n── L1 档位匹配校验 ──")
    for m in members:
        name = m.get("nickName", "?")
        dana = m.get("danaId", "?")
        is_master = (dana == guild_master_dana)
        role = "公会长" if is_master else "主播"

        # 钻石薪资档位 (cleanCoin/100 后匹配)
        raw_coin = float(m.get("cleanCoin", 0))
        coin = raw_coin / 100.0
        tier = match_tier(coin, anchor_tiers)
        if tier:
            check(
                f"[{role}] {name}({dana}) coinSalaryLv",
                tier["id"], int(m.get("coinSalaryLv") or 0)
            )
            check(
                f"[{role}] {name}({dana}) anchorCoinSalary",
                tier["salary"], float(m.get("anchorCoinSalary") or 0)
            )
        else:
            check_info(f"[{role}] {name}({dana}) cleanCoin={coin} 无匹配档位")

        # 公会长提成档位 (giftFlowTotal/100 后匹配 masterDeduct)
        raw_flow = float(m.get("giftFlowTotal", 0))
        flow = raw_flow / 100.0
        m_tier = match_tier(flow, master_tiers)
        if m_tier:
            check(
                f"[{role}] {name}({dana}) masterDeduct",
                m_tier["salary"], float(m.get("masterDeduct") or 0)
            )
        else:
            check_info(f"[{role}] {name}({dana}) giftFlowTotal={flow} 无匹配会长档位")

    # ── L2: 单主播字段计算 ──
    print("\n── L2 单主播字段计算 ──")
    for m in members:
        name = m.get("nickName", "?")
        dana = m.get("danaId", "?")

        # totalAnchorCoinSalary = anchorCoinSalary + coinDollarAmount
        anchor_salary = float(m.get("anchorCoinSalary") or 0)
        coin_dollar = float(m.get("coinDollarAmount") or 0)
        total_anchor = str(m.get("totalAnchorCoinSalary") or "")
        if total_anchor:
            check(
                f"{name}({dana}) totalAnchorCoinSalary = anchorCoinSalary+coinDollarAmount",
                anchor_salary + coin_dollar, float(total_anchor)
            )

    # ── L2: 公会整体聚合 ──
    print("\n── L2 公会整体聚合 ──")

    # ── Python 学习笔记：列表推导式（list comprehension）──
    # [表达式 for 变量 in 可迭代对象 if 条件]
    # 下面这一行读作："对 members 中的每个 m，如果 m 的 danaId 等于公会长 danaId，就把 m 放进新列表"
    # 等价于：
    #   master_members = []
    #   for m in members:
    #       if m.get("danaId") == guild_master_dana:
    #           master_members.append(m)
    # 列表推导式更简洁，Python 惯用写法
    master_members = [m for m in members if m.get("danaId") == guild_master_dana]
    anchor_members = [m for m in members if m.get("danaId") != guild_master_dana]

    if master_members:
        gm = master_members[0]
        gm_anchor_salary = float(gm.get("anchorCoinSalary") or 0)
        gm_master_deduct = float(gm.get("masterDeduct") or 0)

        # masterSalary = 公会长 anchorCoinSalary + 公会长 masterDeduct???
        # 实际公式：masterSalary = 公会长anchorCoinSalary + debuctMasterTotal
        # 而 debuctMasterTotal = commissionRemaining（剩余可提公会长提成）
        # 这里 debuctMasterTotal 来自 main，不是某个成员
        m_debuct = float(main.get("debuctMasterTotal") or 0)
        expected_master = gm_anchor_salary + m_debuct
        check(
            f"main.masterSalary = 公会长anchorCoinSalary({gm_anchor_salary}) + debuctMasterTotal({m_debuct})",
            expected_master, float(main.get("masterSalary") or 0)
        )

    # ── Python 学习笔记：生成器表达式 + sum() ──
    # sum(float(m.get(...) or 0) for m in anchor_members)
    # (表达式 for m in 可迭代对象) 是一个生成器表达式（generator expression）
    # 它不会创建中间列表，而是逐个产出值给 sum()，省内存
    # 和列表推导式的区别：生成器用 ()，列表推导用 []
    # "或 0" 是短路求值：如果 get 返回 None/0/空字符串（falsy），就用 0
    anchor_sum = sum(float(m.get("anchorCoinSalary") or 0) for m in anchor_members)
    check(
        "main.anchorTotalSalary = Σ非公会长anchorCoinSalary",
        anchor_sum, float(main.get("anchorTotalSalary") or 0)
    )

    # totalSalary = masterSalary + anchorTotalSalary
    ms = float(main.get("masterSalary") or 0)
    ats = float(main.get("anchorTotalSalary") or 0)
    check("main.totalSalary = masterSalary + anchorTotalSalary", ms + ats, float(main.get("totalSalary") or 0))

    # debuctMasterTotalOriginal = Σ所有成员的 masterDeduct
    all_master_deduct_sum = sum(float(m.get("masterDeduct") or 0) for m in members)
    orig = str(main.get("debuctMasterTotalOriginal") or "")
    if orig:
        check(
            "main.debuctMasterTotalOriginal = Σ所有masterDeduct",
            all_master_deduct_sum, float(orig)
        )

    # 公会长的 commissionRemaining + withdrawNumDisplay = ΣmasterDeduct ???
    # 这是公会长的：commissionRemainingDisplay + withdrawNumDisplay
    if master_members:
        gm = master_members[0]
        gm_comm = float(gm.get("commissionRemainingDisplay") or 0)
        gm_withdraw = float(gm.get("withdrawNumDisplay") or 0)
        # 公会长的 commission(剩余) + withdraw(已提) = 公会长的 masterDeduct?
        # 实际上：debuctMasterTotalOriginal = commissionRemaining + withdrawNumTotal
        # 公会长的这两个字段代表全公会的汇总
        check(
            f"公会长 commissionRemainingDisplay+withdrawNumDisplay = masterDeduct(会长)",
            gm_comm + gm_withdraw, float(gm.get("masterDeduct") or 0) if gm_comm + gm_withdraw > 0 else 0,
        )

    # ── Python 学习笔记：dict 构建 & 函数返回值 ──
    # 返回 dict 作为"结果对象"，Python 中常见做法
    # 比返回 tuple 更清晰：调用方用 result["key"] 取值，不用记位置
    # 如果项目变大，可以考虑用 dataclass 或 NamedTuple（更结构化的方式）
    all_anchor_sum = sum(float(m.get("anchorCoinSalary") or 0) for m in members)
    guild_result = {
        "guild_id": None,
        "guild_master_dana": guild_master_dana,
        "members": members,
        "master_members": master_members,
        "anchor_members": anchor_members,
        "main": main,
        "bd_anchor_total": all_anchor_sum,
        "bd_anchor_salary_total": sum(
            float(m.get("totalAnchorCoinSalary") or 0) for m in members
        ),
        "all_master_deduct_sum": all_master_deduct_sum,
        "all_coin_dollar_sum": sum(
            float(m.get("coinDollarAmount") or 0) for m in members
        ),
        "all_withdraw_num_sum": sum(
            float(m.get("withdrawNumDisplay") or 0) for m in members
        ),
    }
    return guild_result


# ═══════════════════════════════════════════════════════════════
# L3+L4：跨接口对账 + BD 汇总
# ═══════════════════════════════════════════════════════════════

def validate_bd_center(guild_result: dict, guild_id: int, half_month: str,
                       guild_headers: dict, bd_headers: dict,
                       admin_headers: Optional[dict],
                       admin_token_provided: bool):
    """校验 BD 中心 & 管理后台数据一致性。"""
    main = guild_result["main"]
    members = guild_result["members"]
    master_members = guild_result["master_members"]
    guild_master_dana = guild_result["guild_master_dana"]

    # ── 先拉 BD 汇总，获取真实的 batchNo ──
    print("\n── L3+4 BD 中心数据 ──")

    bd_total_url = f"{GUILD_HOST}{API_BD_TOTAL}"
    bd_total_resp = http_post(bd_total_url, bd_headers, {"day": int(half_month)})
    bd_total = bd_total_resp.get("data", bd_total_resp)
    real_batch_no = bd_total.get("batchNo", "") if isinstance(bd_total, dict) else ""

    # ── 打印 BD 汇总数据 ──
    print(f"  📋 BD汇总数据 (batchNo={real_batch_no}):")
    if isinstance(bd_total, dict):
        for k in ['totalSalary', 'debuctMasterTotal', 'anchorTotalSalary',
                  'anchorSalaryTotal', 'commissionRemainingTotal',
                  'withdrawNumTotal', 'anchorWithdrawNumTotal']:
            print(f"     BD汇总.{k} = {bd_total.get(k)}")

    # ── 用真实 batchNo 拉 BD 列表 ──
    bd_list_url = f"{GUILD_HOST}{API_BD_LIST}"
    list_body = {"page": 1, "pageSize": 50, "day": int(half_month)}
    if real_batch_no:
        list_body["batchNo"] = real_batch_no
    bd_list_resp = http_post(bd_list_url, bd_headers, list_body)

    bd_guild = None
    if "_error" not in bd_list_resp:
        bd_list = bd_list_resp.get("data", bd_list_resp)
        if isinstance(bd_list, list):
            for g in bd_list:
                if g.get("guildId") == guild_id:
                    bd_guild = g
                    break

    if bd_guild is None:
        check_info(f"BD 列表中未找到 guildId={guild_id}，跳过 BD 校验")
    else:
        print(f"\n  📋 BD列表公会数据 (guildId={guild_id}):")
        print(f"     name={bd_guild.get('name')}  masterDanaId={bd_guild.get('masterDanaId')}")
        for k in ['totalSalary', 'debuctMasterTotal', 'anchorTotalSalary',
                  'anchorSalaryTotal', 'commissionRemainingTotal',
                  'withdrawNumTotal', 'anchorWithdrawNumTotal']:
            print(f"     BD公会.{k} = {bd_guild.get(k)}")

        # totalSalary
        check("BD.totalSalary = main.totalSalary",
              main.get("totalSalary"), float(bd_guild.get("totalSalary") or 0))

        # debuctMasterTotal = main.debuctMasterTotalOriginal
        check("BD.debuctMasterTotal = main.debuctMasterTotalOriginal",
              float(main.get("debuctMasterTotalOriginal") or 0),
              float(bd_guild.get("debuctMasterTotal") or 0))

        # anchorTotalSalary (BD = 含公会长)
        check("BD.anchorTotalSalary = Σ所有成员anchorCoinSalary(含公会长)",
              guild_result["bd_anchor_total"],
              float(bd_guild.get("anchorTotalSalary") or 0))

        # anchorSalaryTotal = Σ所有 totalAnchorCoinSalary
        check("BD.anchorSalaryTotal = Σ所有totalAnchorCoinSalary",
              guild_result["bd_anchor_salary_total"],
              float(bd_guild.get("anchorSalaryTotal") or 0))

        # commissionRemainingTotal = main.debuctMasterTotal (剩余提成)
        check("BD.commissionRemainingTotal = main.debuctMasterTotal",
              float(main.get("debuctMasterTotal") or 0),
              float(bd_guild.get("commissionRemainingTotal") or 0))

        # 提现相关
        check("BD.anchorWithdrawNumTotal = Σ所有coinDollarAmount",
              guild_result["all_coin_dollar_sum"],
              float(bd_guild.get("anchorWithdrawNumTotal") or 0))

    # ── BD 汇总校验（使用前面已拉取的 bd_total） ──
    if "_error" not in bd_total_resp and bd_total and isinstance(bd_total, dict):
        # BD 汇总值应该 ≥ 本公会值（因为可能包含多个公会）
        bd_total_salary = float(bd_total.get("totalSalary") or 0)
        guild_total = float(main.get("totalSalary") or 0)
        if bd_total_salary == 0:
            check_info(f"BD汇总 totalSalary=0，可能该半月({half_month})尚未跑批，跳过汇总校验")
        else:
            check(f"BD汇总.totalSalary({bd_total_salary}) >= 本公会totalSalary({guild_total})",
                  True, bd_total_salary >= guild_total)

    # ── 管理后台校验 ──
    if admin_token_provided and admin_headers:
        validate_admin_backend(guild_result, guild_id, half_month, admin_headers)


def validate_admin_backend(guild_result: dict, guild_id: int, half_month: str,
                           admin_headers: dict):
    """校验管理后台数据。"""
    main = guild_result["main"]
    members = guild_result["members"]
    master_members = guild_result["master_members"]
    guild_master_dana = guild_result["guild_master_dana"]

    # ── Python 学习笔记：字符串切片 & calendar ──
    # half_month[:4] 取前 4 个字符 → "2026"（年）
    # half_month[4:6] 取第 5-6 个字符 → "07"（月，索引从 0 开始）
    # half_month[6:8] 取第 7-8 个字符 → "16"（日）
    # int() 转整数
    # calendar.monthrange(y, m) 返回 (当月第一天星期几, 当月天数)
    #   [1] 取第二个元素 = 当月最后一天
    # f"{half_month[:6]}{last_day:02d}"  → "202607" + "31" → "20260731"
    #   :02d 格式说明：整数占 2 位，不足补 0（如 5 → "05"）
    y, m, _ = int(half_month[:4]), int(half_month[4:6]), int(half_month[6:8])
    last_day = calendar.monthrange(y, m)[1]
    guild_month = f"{half_month[:6]}{last_day:02d}"

    # ── 公会长薪资 ──
    print(f"\n── L3 管理后台: 公会长薪资 (masterDanaId={guild_master_dana}) ──")
    admin_salary_url = (f"{ADMIN_HOST}{API_ADMIN_SALARY}"
                        f"?month={guild_month}&masterDanaId={guild_master_dana}&page=1&limit=10")
    print(f"  🔍 请求URL: {admin_salary_url}")
    admin_salary_resp = http_get(admin_salary_url, admin_headers)

    if "_error" in admin_salary_resp:
        check_info(f"管理后台公会薪资接口失败: {admin_salary_resp['_error']}")
    elif not isinstance(admin_salary_resp, dict):
        check_info(f"管理后台公会薪资接口返回非JSON: {str(admin_salary_resp)[:200]}")
    else:
        data = admin_salary_resp.get("data", {})
        if not isinstance(data, dict):
            check_info(f"管理后台公会薪资 data 非dict: {str(data)[:200]}")
            data = {}
        print(f"  🔍 返回 data 总行数 total={data.get('total', '?')} 页 totalPage={data.get('totalPage', '?')}")
        rows = data.get("rows", [])
        param = data.get("param", {})

        if rows:
            row = rows[0]
            print(f"  📋 管理后台公会薪资 row:")
        else:
            print(f"  📋 管理后台公会薪资: 无数据（rows 为空）")

        if rows:
            for k in ['debuctAndGiftFlow', 'anchorCoinSalary', 'debuctMasterTotal',
                      'coinSalaryTotal', 'commissionRemaining', 'withdrawNumTotal',
                      'withdrawCoinTotalSalary', 'totalSalary', 'masterSalary', 'anchorTotalSalary']:
                print(f"     row.{k} = {row.get(k)}")
            if param:
                print(f"  📋 管理后台公会薪资 param (汇总):")
                for k in ['debuctAndGiftFlow', 'anchorCoinSalary', 'debuctMasterTotal']:
                    print(f"     param.{k} = {param.get(k)}")

            # debuctAndGiftFlow = main.totalSalary
            check("管理后台.公会薪资.debuctAndGiftFlow = main.totalSalary",
                  main.get("totalSalary"), float(row.get("debuctAndGiftFlow") or 0))

            # anchorCoinSalary(后台) = BD 的 anchorTotalSalary（含公会长）
            check("管理后台.公会薪资.anchorCoinSalary = Σ所有anchorCoinSalary(含公会长)",
                  guild_result["bd_anchor_total"],
                  float(row.get("anchorCoinSalary") or 0))

            # debuctMasterTotal = main.debuctMasterTotalOriginal
            check("管理后台.公会薪资.debuctMasterTotal = main.debuctMasterTotalOriginal",
                  float(main.get("debuctMasterTotalOriginal") or 0),
                  float(row.get("debuctMasterTotal") or 0))

            # coinSalaryTotal = Σ所有 totalAnchorCoinSalary
            check("管理后台.公会薪资.coinSalaryTotal = Σ所有totalAnchorCoinSalary",
                  guild_result["bd_anchor_salary_total"],
                  float(row.get("coinSalaryTotal") or 0))

            # commissionRemaining(后台) = main.debuctMasterTotal
            check("管理后台.公会薪资.commissionRemaining = main.debuctMasterTotal",
                  float(main.get("debuctMasterTotal") or 0),
                  float(row.get("commissionRemaining") or 0))

        # param 行校验
        if param:
            check("管理后台.param.debuctAndGiftFlow = main.totalSalary",
                  main.get("totalSalary"), float(param.get("debuctAndGiftFlow") or 0))

            check("管理后台.param.anchorCoinSalary = Σ所有anchorCoinSalary(含公会长)",
                  guild_result["bd_anchor_total"],
                  float(param.get("anchorCoinSalary") or 0))

            check("管理后台.param.debuctMasterTotal = main.debuctMasterTotalOriginal",
                  float(main.get("debuctMasterTotalOriginal") or 0),
                  float(param.get("debuctMasterTotal") or 0))

    # ── 主播薪资 ──
    print(f"\n── L3 管理后台: 主播薪资 (masterId={guild_master_dana}) ──")
    admin_member_url = (f"{ADMIN_HOST}{API_ADMIN_MEMBER}"
                        f"?guildMonth={guild_month}&masterId={guild_master_dana}&page=1&limit=100")
    print(f"  🔍 请求URL: {admin_member_url}")
    admin_member_resp = http_get(admin_member_url, admin_headers)

    if "_error" in admin_member_resp:
        check_info(f"管理后台主播薪资接口失败: {admin_member_resp['_error']}")
    elif not isinstance(admin_member_resp, dict):
        check_info(f"管理后台主播薪资接口返回非JSON: {str(admin_member_resp)[:200]}")
    else:
        m_data = admin_member_resp.get("data", {})
        if not isinstance(m_data, dict):
            check_info(f"管理后台主播薪资 data 非dict: {str(m_data)[:200]}")
            m_data = {}
        member_rows = m_data.get("rows", [])
        member_param = m_data.get("param", {})

        # 打印管理后台主播薪资数据
        if member_rows:
            print(f"  📋 管理后台主播薪资 ({len(member_rows)}人):")
            for mr in member_rows:
                m_dana = mr.get('memberDanaId', '?')
                nk = mr.get('nickname', '?')
                print(f"     [{nk}] danaId={m_dana}")
                for k in ['anchorCoinSalary', 'masterDeduct', 'debuctAndGiftFlow',
                          'coinSalaryTotal', 'withdrawCoinTotalSalary', 'cleanCoin', 'giftFlowTotal']:
                    print(f"        row.{k} = {mr.get(k)}")
        else:
            print(f"  📋 管理后台主播薪资: 0人（无数据）")
        if member_param:
            print(f"  📋 管理后台主播薪资 param (汇总):")
            for k in ['debuctAndGiftFlow', 'anchorCoinSalary', 'masterDeduct',
                      'coinSalaryTotal', 'commissionRemaining', 'withdrawCoinTotalSalary']:
                print(f"     param.{k} = {member_param.get(k)}")

        # 逐行对账
        for mr in member_rows:
            m_dana = mr.get("memberDanaId", "")
            # ── Python 学习笔记：next() + 生成器表达式 ──
            # next(生成器, 默认值) 取生成器的第一个元素，没找到就用默认值
            # (m for m in members if ...) 是生成器，逐个匹配直到找到
            # 对比：用 for 循环 + break 写要 4 行，这里一行搞定
            # None 作为默认值表示"没找到"
            guild_m = next((m for m in members if m.get("danaId") == m_dana), None)
            if not guild_m:
                check_info(f"管理后台主播 {m_dana} 在公会列表中未找到")
                continue

            g_name = guild_m.get("nickName", "?")

            # anchorCoinSalary
            check(f"管理后台.{g_name}({m_dana}).anchorCoinSalary = 公会.anchorCoinSalary",
                  float(guild_m.get("anchorCoinSalary") or 0),
                  float(mr.get("anchorCoinSalary") or 0))

            # masterDeduct
            check(f"管理后台.{g_name}({m_dana}).masterDeduct = 公会.masterDeduct",
                  float(guild_m.get("masterDeduct") or 0),
                  float(mr.get("masterDeduct") or 0))

            # debuctAndGiftFlow = anchorCoinSalary + masterDeduct
            exp_dgf = float(guild_m.get("anchorCoinSalary") or 0) + float(guild_m.get("masterDeduct") or 0)
            check(f"管理后台.{g_name}({m_dana}).debuctAndGiftFlow = anchorCoinSalary+masterDeduct",
                  exp_dgf, float(mr.get("debuctAndGiftFlow") or 0))

            # coinSalaryTotal = totalAnchorCoinSalary
            tas = str(guild_m.get("totalAnchorCoinSalary") or "")
            if tas:
                check(f"管理后台.{g_name}({m_dana}).coinSalaryTotal = 公会.totalAnchorCoinSalary",
                      float(tas), float(mr.get("coinSalaryTotal") or 0))

            # 管理后台的 cleanCoin 应该 = 公会 cleanCoin / 100
            admin_coin = float(mr.get("cleanCoin") or 0)
            guild_coin = float(guild_m.get("cleanCoin") or 0)
            check(f"管理后台.{g_name}({m_dana}).cleanCoin = 公会.cleanCoin/100",
                  guild_coin / 100, admin_coin)

            # 管理后台的 giftFlowTotal 应该 = 公会 giftFlowTotal / 100
            admin_flow = float(mr.get("giftFlowTotal") or 0)
            guild_flow = float(guild_m.get("giftFlowTotal") or 0)
            check(f"管理后台.{g_name}({m_dana}).giftFlowTotal = 公会.giftFlowTotal/100",
                  guild_flow / 100, admin_flow)

        # param 汇总行
        if member_param:
            check("管理后台.主播param.debuctAndGiftFlow = main.totalSalary",
                  main.get("totalSalary"), float(member_param.get("debuctAndGiftFlow") or 0))

            check("管理后台.主播param.anchorCoinSalary = Σ所有anchorCoinSalary(含公会长)",
                  guild_result["bd_anchor_total"],
                  float(member_param.get("anchorCoinSalary") or 0))

            check("管理后台.主播param.coinSalaryTotal = Σ所有totalAnchorCoinSalary",
                  guild_result["bd_anchor_salary_total"],
                  float(member_param.get("coinSalaryTotal") or 0))

            check("管理后台.主播param.masterDeduct = Σ所有masterDeduct",
                  guild_result["all_master_deduct_sum"],
                  float(member_param.get("masterDeduct") or 0))

            check("管理后台.主播param.commissionRemaining = main.debuctMasterTotal",
                  float(main.get("debuctMasterTotal") or 0),
                  float(member_param.get("commissionRemaining") or 0))

            check("管理后台.主播param.withdrawCoinTotalSalary = Σ所有coinDollarAmount",
                  guild_result["all_coin_dollar_sum"],
                  float(member_param.get("withdrawCoinTotalSalary") or 0))


# ═══════════════════════════════════════════════════════════════
# 主入口
# ═══════════════════════════════════════════════════════════════

def main():
    # ── Python 学习笔记：argparse 命令行参数解析 ──
    # ArgumentParser 创建参数解析器
    # add_argument 添加一个参数：
    #   --xxx     参数名（命令行用 --guild-id 123）
    #   type=int  自动转换为整数
    #   required  是否必填
    #   default   默认值（不传时用）
    #   help      帮助文字（--help 时显示）
    # parse_args() 执行解析，返回一个 Namespace 对象
    #   访问方式：args.guild_id, args.user_id（参数名的 - 变 _）
    parser = argparse.ArgumentParser(
        description="公会半月结薪资数据校验脚本",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例：
  %(prog)s --guild-id 432142651 --user-id 1101493 --half-month 20260716 --h5-token "xxx"
  %(prog)s --guild-id 432142651 --user-id 1101493 --half-month 20260716 --h5-token "xxx" --admin-token "xxx"
        """
    )
    parser.add_argument("--guild-id", type=int, required=True, help="公会 ID")
    parser.add_argument("--user-id", type=int, required=True, help="用户 ID（用于 getGuildPage 的第三个参数）")
    parser.add_argument("--half-month", type=str, required=True,
                        help="半月参数，如 20260701（上半月）或 20260716（下半月）")
    parser.add_argument("--master-token", type=str, default=None,
                        help="公会长 H5Token（公会中心）。不传则从 token.conf MASTER_TOKEN 读取")
    parser.add_argument("--bd-token", type=str, default=None,
                        help="BD H5Token（BD中心）。不传则从 token.conf BD_TOKEN 读取")
    parser.add_argument("--admin-token", type=str, default=None,
                        help="管理后台 Bearer token。不传则使用 CONFIG_ADMIN_TOKEN（仍为空则跳过管理后台校验）")
    args = parser.parse_args()

    # ── Python 学习笔记：or 短路求值 ──
    # a or b：如果 a 是真值（非空/非 None/非 0），返回 a；否则返回 b
    # 这里实现"命令行传了用命令行的，没传用 token.conf 或 CONFIG"
    # token 优先级：命令行 > token.conf 文件 > CONFIG 变量
    # 三套 token：公会长 / BD / 管理后台，角色不同 token 不同
    master_token = args.master_token
    bd_token = args.bd_token
    admin_token = args.admin_token
    # 尝试从 token.conf 读取未提供的 token
    import os
    conf_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), TOKEN_CONF_FILE)
    if os.path.exists(conf_path):
        try:
            with open(conf_path, 'r') as f:
                for line in f:
                    line = line.strip()
                    if line.startswith('MASTER_TOKEN=') and not master_token:
                        master_token = line.split('=', 1)[1].strip()
                    elif line.startswith('BD_TOKEN=') and not bd_token:
                        bd_token = line.split('=', 1)[1].strip()
                    elif line.startswith('ADMIN_TOKEN=') and not admin_token:
                        admin_token = line.split('=', 1)[1].strip()
        except Exception:
            pass
    if not master_token:
        master_token = CONFIG_MASTER_TOKEN
    if not bd_token:
        bd_token = CONFIG_BD_TOKEN
    if not admin_token:
        admin_token = CONFIG_ADMIN_TOKEN

    if not master_token:
        print("❌ 未提供公会长 H5Token。请通过 --master-token 传入或在 token.conf 填写 MASTER_TOKEN=***")
        sys.exit(1)

    half_month = args.half_month
    guild_id = args.guild_id
    user_id = args.user_id

    # ── 构建请求头（公会中心和 BD 中心用不同的 token + header）──
    # 公会中心 header（公会长 token，从公会长抓包还原）
    guild_headers = {
        "Host": "192.168.0.233:9000",
        "Accept": "*/*",
        "H5Token": master_token,
        "Accept-Language": "zh-cn",
        "languageCode": "en",
        "ver": "1.0.18",
        "Origin": "http://192.168.0.233",
        "language": "en",
        "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 14_7_1 like Mac OS X) AppleWebKit/605.1.15",
        "Referer": "http://192.168.0.233/guild-pages/?language=en",
        "Content-Type": "application/x-www-form-urlencoded",
    }

    # BD 中心 header（BD token + BD 专用 User-Agent，从 BD 抓包还原）
    bd_headers = {
        "Host": "192.168.0.233:9000",
        "Accept": "application/json, text/plain, */*",
        "H5Token": bd_token if bd_token else master_token,
        "Accept-Language": "zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7",
        "languageCode": "en",
        "ver": "1.0.18",
        "Origin": "http://192.168.0.233",
        "language": "en",
        "User-Agent": "Mozilla/5.0 (Linux; Android 12; PGEM10 Build/W528JS; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/91.0.4472.114 Mobile Safari/537.36",
        "X-Requested-With": "com.sync.partynow.company",
        "Referer": "http://192.168.0.233/",
        "Content-Type": "application/json",
    }

    admin_headers = None
    if admin_token:
        admin_headers = {
            "Host": "test-admin.danachatapp.com",
            "Authorization": f"Bearer {admin_token}",
            "Accept": "application/json, text/plain, */*",
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
            "Origin": "https://csdanaadmin.danachatapp.com",
            "Referer": "https://csdanaadmin.danachatapp.com/",
            "Accept-Language": "zh-CN,zh;q=0.9",
        }

    print("=" * 60)
    print("公会半月结薪资校验")
    print(f"公会ID: {guild_id}  用户ID: {user_id}  半月: {half_month}")
    print(f"管理后台: {'已配置' if admin_headers else '未配置（跳过）'}")
    print("=" * 60)

    # ── 拉档位表 ──
    print("\n── 拉取档位配置 ──")
    master_tiers, anchor_tiers = fetch_tiers(guild_headers, half_month)
    print(f"  会长档位: {len(master_tiers)} 级")
    print(f"  主播档位: {len(anchor_tiers)} 级")

    # ── 拉公会整体数据 ──
    guild_url = f"{GUILD_HOST}{API_GUILD_PAGE.format(guild_id=guild_id, day=half_month, user_id=user_id)}"
    print(f"  正在请求公会数据...")
    guild_data = http_get(guild_url, guild_headers)

    if "_error" in guild_data:
        print(f"\n❌ 获取公会数据失败: {guild_data['_error']}")
        print(f"   URL: {guild_url}")
        sys.exit(1)

    # ── 执行校验 ──
    # 检查业务层返回码（公会中心接口 code=302 表示无数据或权限不足）
    guild_code = guild_data.get("code", 200)
    if guild_code != 200:
        print(f"\n❌ 公会数据业务错误: code={guild_code}, msg={guild_data.get('msg', 'N/A')}")
        print(f"   完整响应: {json.dumps(guild_data, ensure_ascii=False)[:300]}")
        print(f"   提示: 可能是 user_id={user_id} 无权查看 guild_id={guild_id} 的数据, 或该半月 {half_month} 无数据")
        sys.exit(1)

    guild_result = validate_guild(guild_data, master_tiers, anchor_tiers)
    if guild_result is None:
        sys.exit(1)

    guild_result["guild_id"] = guild_id
    validate_bd_center(guild_result, guild_id, half_month, guild_headers,
                       bd_headers, admin_headers, bool(admin_token))

    # ── 汇总报告 ──
    print(f"\n{'='*60}")
    print(f"校验完成: 总计 {_PASS + _FAIL} 项, ✅ {_PASS} 通过, ⚠️ {_FAIL} 差异")
    if _FAIL > 0:
        print(f"\n差异项:")
        for r in CHECK_RESULTS:
            if "MISMATCH" in r:
                print(f"  {r}")
    print(f"{'='*60}")


# ── Python 学习笔记：入口守卫 ──
# if __name__ == "__main__"：判断这个文件是直接运行还是被 import
# 直接运行 python3 guild_salary_checker.py → __name__ = "__main__" → 执行 main()
# 被 import guild_salary_checker → __name__ = "guild_salary_checker" → 不执行 main()
# 这是 Python 脚本的标准写法，让文件既能独立运行，又能被其他脚本 import 复用函数
if __name__ == "__main__":
    main()
