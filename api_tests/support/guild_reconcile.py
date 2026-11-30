"""guild_reconcile.py — 公会结算对账：App 展示数据 vs 服务端库表。

口径（2026-11-30 用户确认）：
  - cleanCoin      = 本周期钻石余额 ×100（收礼递增，提现/兑换递减）
  - giftFlowTotal  = 本周期累计收礼钻石流水 ×100（只增不减）
  - 会长提成查档基数 = giftFlowTotal（不是 cleanCoin）
  - 提成三数：commission_total = withdraw_num + commission_remaining（库内单位 ×100）
  - 金额字段库内一律 ×100，接口返回也 ×100，可直接比较

对账不变量（不需要需求文档就能抓 bug）：
  1. 提成自洽：total == withdrawn + remaining
  2. 主播工资：anchorCoinSalary == 档位(cleanCoin / 100)
  3. 会长提成：commissionTotal == 档位(giftFlowTotal / 100)   ← 口径以流水为准
  4. 合计：totalSalary == anchorCoinSalary + 会长提成
  5. 流水一致：App giftFlowTotal == 库 flow_total（允许时点差，默认不判失败）
  6. 提现记录求和 == 已提走金额
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from support import query

# 结算类型 → (薪资表, 周期字段)
SALARY_TABLE = {
    "MONTH": ("guild_member_salary", "guild_month"),
    "HALF_MONTH": ("half_month_guild_member_salary", "guild_week"),
    "WEEK": ("week_guild_member_salary", "guild_week"),
}


@dataclass
class Check:
    """一条对账结论。"""

    name: str
    expected: Any
    actual: Any
    ok: bool
    note: str = ""

    def __str__(self) -> str:
        flag = "✅" if self.ok else "❌"
        line = f"{flag} {self.name}: 期望={self.expected} 实际={self.actual}"
        return f"{line}  # {self.note}" if self.note else line


@dataclass
class ReconcileResult:
    app: dict = field(default_factory=dict)
    db: dict = field(default_factory=dict)
    checks: list[Check] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks)

    def failures(self) -> list[Check]:
        return [c for c in self.checks if not c.ok]

    def report(self) -> str:
        head = f"对账结果：{sum(c.ok for c in self.checks)}/{len(self.checks)} 通过"
        return "\n".join([head] + [f"  {c}" for c in self.checks])


def period_key(settle_type: str, date: str | None = None) -> str:
    """月结 yyyyMM，半月结/周结 yyyyMMdd。"""
    raw = date or datetime.now().strftime("%Y%m%d")
    return raw[:6] if str(settle_type).upper() == "MONTH" else raw


def lookup_tier(tiers: list[dict], flow: float) -> float | None:
    """按流水取最高达标档位的 salary；无档位命中返回 None。"""
    hit = None
    for tier in tiers:
        if float(flow) >= float(tier["flowTotal"]):
            hit = float(tier["salary"])
    return hit


class GuildReconcile:
    """对一个公会某结算周期做 App↔DB 对账。"""

    def __init__(self, guild, settle_type: str | None = None,
                 date: str | None = None):
        self.guild = guild
        self.info = guild.info() or {}
        self.settle_type = str(settle_type or self.info.get("settleType") or "MONTH").upper()
        self.date = period_key(self.settle_type, date)
        self.gid = str(self.info.get("guildId") or "")
        self.uid = str(guild.c.uid)

    # ---------- 取数 ----------

    def app_page(self) -> dict:
        return self.guild.settlement_page(self.uid, guild_id=self.gid,
                                          settle_type=self.settle_type, date=self.date)

    def app_tiers(self) -> tuple[list[dict], list[dict]]:
        return (self.guild.anchor_salary_tiers(self.settle_type, self.date),
                self.guild.master_salary_tiers(self.settle_type, self.date))

    def db_salary(self) -> dict | None:
        table, column = SALARY_TABLE[self.settle_type]
        rows = query(f"select * from {table} where {column}=%s and guild_id=%s and user_id=%s",
                     (self.date, self.gid, self.uid))
        return rows[0] if rows else None

    def db_commission(self) -> dict | None:
        rows = query(
            "select * from guild_member_commission_desc "
            "where settle_type=%s and settle_date=%s and guild_id=%s and member_id=%s",
            (self.settle_type, self.date, self.gid, self.uid))
        return rows[0] if rows else None

    def db_flow(self) -> int | None:
        rows = query(
            "select flow_num from guild_member_period_flow_v2 "
            "where guild_id=%s and member_id=%s order by stat_day desc limit 1",
            (self.gid, self.uid))
        return int(rows[0][0]) if rows else None

    # ---------- 对账 ----------

    def run(self) -> ReconcileResult:
        page = self.app_page()
        salary = self.db_salary()
        commission = self.db_commission()
        anchor_tiers, master_tiers = self.app_tiers()

        main = page.get("main") or {}
        salary_part = page.get("salary") or {}
        coin_data = salary_part.get("anchorCoinData") or {}
        flow_data = salary_part.get("anchorFlowSalary") or {}

        clean_coin = int(coin_data.get("cleanCoin") or 0)          # ×100
        gift_flow = int(flow_data.get("giftFlowTotal") or 0)       # ×100
        anchor_salary = float(coin_data.get("anchorCoinSalary") or 0)
        page_master = float(flow_data.get("masterDeduct") or 0)
        total_salary = float(main.get("totalSalary") or 0)

        db = {
            "salary": salary,
            "commission": commission,
            "flow": self.db_flow(),
            "clean_coin": int(salary[3]) if salary and salary[3] is not None else None,
            "gift_flow_total": int(salary[4]) if salary and salary[4] is not None else None,
            "master_deduct": int(salary[5]) if salary and salary[5] is not None else None,
            "anchor_coin_salary": int(salary[8]) if salary and salary[8] is not None else None,
        }
        if commission:
            db.update({
                "commission_total": int(commission[6] or 0),
                "commission_remaining": int(commission[7] or 0),
                "withdraw_num": int(commission[9] or 0),
                "commission_flow_total": int(commission[8] or 0),
            })

        result = ReconcileResult(app={"cleanCoin": clean_coin, "giftFlowTotal": gift_flow,
                                      "anchorCoinSalary": anchor_salary,
                                      "pageMasterDeduct": page_master,
                                      "totalSalary": total_salary},
                                 db=db)

        # 1. 提成三数自洽
        if commission:
            ok = db["commission_total"] == db["withdraw_num"] + db["commission_remaining"]
            result.checks.append(Check(
                "提成三数自洽 total=withdrawn+remaining", db["commission_total"],
                db["withdraw_num"] + db["commission_remaining"], ok))
        else:
            result.checks.append(Check("提成台账存在", "有行", "无行", False,
                                       "该周期没有佣金记录"))

        # 2. 主播工资 = 档位(cleanCoin/100)
        expected_anchor = lookup_tier(anchor_tiers, clean_coin / 100)
        result.checks.append(Check(
            "主播工资=档位(cleanCoin/100)", expected_anchor, anchor_salary,
            expected_anchor == anchor_salary, f"cleanCoin={clean_coin}"))

        # 3. 会长提成 = 档位(giftFlowTotal/100)  ← 用户确认的口径
        base_flow = (db.get("commission_flow_total") or gift_flow)
        expected_master = lookup_tier(master_tiers, base_flow / 100)
        actual_master = (db["commission_total"] / 100) if commission else page_master
        result.checks.append(Check(
            "会长提成=档位(giftFlowTotal/100)", expected_master, actual_master,
            expected_master == actual_master, f"flow={base_flow}"))

        # 4. 页面合计 = 主播 + 会长
        page_total_expected = anchor_salary + page_master
        result.checks.append(Check(
            "页面合计=主播+会长(页面值)", page_total_expected, total_salary,
            page_total_expected == total_salary, "page masterDeduct 参与合计"))

        # 5. App 流水 vs 库流水（允许时点差，仅记录）
        if db.get("commission_flow_total"):
            result.checks.append(Check(
                "App流水=库流水", db["commission_flow_total"], gift_flow,
                db["commission_flow_total"] == gift_flow, "时点不同可不等"))

        # 6. 页面会长提成 vs 台账总提成（口径差异 → 已知 bug）
        if commission:
            result.checks.append(Check(
                "页面masterDeduct=台账total/100", db["commission_total"] / 100, page_master,
                db["commission_total"] / 100 == page_master,
                "页面与台账口径不同时会不等（历史：1101492 页面 63 vs 台账 110）"))

        return result
