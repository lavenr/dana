"""wallet_ledger.py — 提现 → 钱包账单 链路的对账工具。

已确认口径（与后端/产品核对过，不要再自行推断）：

    1. 钻石余额：getUserWithdrawCenter.coinTotal = getGoldInfo.coinTotal / 100
    2. 金币余额：getGoldInfo.diamondTotal
    3. 美元余额：getUserWithdrawCenter.coinDollarTotal（不做 ×100 换算）
    4. 会长提成：commissionTotal，满足 total = 已提走 + 剩余
    5. 提官方：美元 -dollar，金币 +dollar × coinsPerDollar，落 COIN 账单（operate=1）
    6. 提代理：只扣对应余额（提成 / 美元），**不落任何钱包账单**，只有提现记录
    7. 被拒（status=2）：余额原路退回、记录金额不变；网络失败也会留记录
    8. 兑换：钻石 -coins，美元 +dollar，落 DIAMOND 账单（operate=2）
    9. 账单 amount 恒为正，方向看 operate：1=收入、2=支出
   10. 记录与账单的锚点：record.createTime == bill.createdAt（毫秒），不会撞

用法::

    ledger = WalletLedger(client)
    before = ledger.snapshot()
    guild.withdraw_official(1)
    after = ledger.snapshot()
    assert ledger.official_withdraw_errors(before, after, dollar=1) == []
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime

from clients import DanaClient
from domains import GuildDomain
from domains.guild import COINS_PER_DOLLAR

BILL_COIN = "COIN"
BILL_DIAMOND = "DIAMOND"

OPERATE_INCOME = 1   # 收入
OPERATE_EXPENSE = 2  # 支出

RECORD_FILTER_DIAMOND_USD = 1
RECORD_FILTER_MASTER_COMMISSION = 2

STATUS_WAITING = 1
STATUS_REJECTED = 2
STATUS_SUCCESS = 3
STATUS_TIMEOUT = 4


def _f(value) -> float:
    """接口里的金额多数是字符串，统一转 float（避免 Decimal 与 str 比较）。"""
    if value is None or value == "":
        return 0.0
    return float(value)


def _i(value) -> int:
    return int(round(_f(value)))


def day_of(timestamp_ms: int) -> str:
    """毫秒时间戳 → 本地日期 ``YYYY-MM-DD``（用于把记录和按天查询的账单对齐）。"""
    return datetime.fromtimestamp(timestamp_ms / 1000).strftime("%Y-%m-%d")


@dataclass(frozen=True)
class Snapshot:
    """一次余额快照：提现前后各取一次做差。"""

    diamonds: int      # getUserWithdrawCenter.coinTotal
    coins: int         # getGoldInfo.diamondTotal
    usd: float         # getUserWithdrawCenter.coinDollarTotal
    commission: float  # getUserWithdrawCenter.commissionTotal

    def __str__(self) -> str:
        return (f"钻石={self.diamonds} 金币={self.coins} "
                f"美元={self.usd} 提成={self.commission}")


@dataclass(frozen=True)
class Bill:
    """钱包账单项（getUserSpeciesLogListVO）。"""

    title: str
    amount: float
    balance: float
    operate: int
    created_at: int
    raw: dict

    @classmethod
    def from_raw(cls, row: dict) -> "Bill":
        return cls(
            title=str(row.get("title") or ""),
            amount=_f(row.get("amount")),
            balance=_f(row.get("balance")),
            operate=int(row.get("operate") or 0),
            created_at=int(row.get("createdAt") or 0),
            raw=row,
        )

    @property
    def is_income(self) -> bool:
        return self.operate == OPERATE_INCOME


@dataclass(frozen=True)
class Record:
    """提现记录项（getUserWithdrawRecordList）。"""

    title: str
    amount: float
    status: int
    source_type: int
    created_at: int
    raw: dict

    @classmethod
    def from_raw(cls, row: dict) -> "Record":
        return cls(
            title=str(row.get("title") or ""),
            amount=_f(row.get("amount")),
            status=int(row.get("status") or 0),
            source_type=int(row.get("sourceType") or 0),
            created_at=int(row.get("createTime") or 0),
            raw=row,
        )

    @property
    def is_official(self) -> bool:
        """官方提现（title 后缀 ``to Official``）；其余都是提代理。"""
        return self.title.rstrip().endswith("to Official")


class WalletLedger:
    """提现账单对账：不变量校验 + 写操作前后比对。"""

    def __init__(self, client: DanaClient, guild: GuildDomain | None = None):
        self.c = client
        self.guild = guild or GuildDomain(client)

    # ── 读取 ────────────────────────────────────────────
    def snapshot(self) -> Snapshot:
        center = self.guild.withdraw_center()
        gold = self.c.get("/api/v1/props/userWall/getGoldInfo").data or {}
        return Snapshot(
            diamonds=_i(center.get("coinTotal")),
            coins=_i(gold.get("diamondTotal")),
            usd=_f(center.get("coinDollarTotal")),
            commission=_f(center.get("commissionTotal")),
        )

    def coins_per_dollar(self) -> int:
        """官方提现汇率（独立配置，当前 20000）。"""
        info = self.guild.official_page_info() or {}
        return _i(info.get("coinsPerDollar")) or COINS_PER_DOLLAR

    def bill(self, kind: str, date: str | None = None, page_size: int = 50) -> list[Bill]:
        body = {
            "type": kind,
            "date": date or datetime.now().strftime("%Y-%m-%d"),
            "page": 1,
            "pageSize": page_size,
        }
        data = self.c.post("/api/v1/props/userWall/getUserSpeciesLogListVO",
                           body=body).data or {}
        return [Bill.from_raw(row) for row in (data.get("list") or [])]

    def coin_bill(self, date: str | None = None) -> list[Bill]:
        return self.bill(BILL_COIN, date)

    def diamond_bill(self, date: str | None = None) -> list[Bill]:
        return self.bill(BILL_DIAMOND, date)

    def wait(self, probe, timeout: float = 15.0, interval: float = 0.5):
        """轮询直到 probe() 返回真值（口径 8：账单写入有延迟，不能立即断言）。"""
        deadline = time.time() + timeout
        value = probe()
        while not value and time.time() < deadline:
            time.sleep(interval)
            value = probe()
        return value

    def records(self, source_type: int | None = None, page_size: int = 50,
                date: str | None = None) -> list[Record]:
        """提现记录；``date`` 只保留该天（账单是按天的，对账要先对齐日期）。"""
        rows = self.guild.withdraw_records(page=1, page_size=page_size,
                                           source_type=source_type)
        records = [Record.from_raw(row) for row in rows]
        if date:
            records = [r for r in records if day_of(r.created_at) == date]
        return records

    # ── 只读不变量 ──────────────────────────────────────
    def scale_errors(self) -> list[str]:
        """金币接口的 coinTotal 是钻石 ×100，两个接口必须同源。"""
        center = self.guild.withdraw_center()
        gold = self.c.get("/api/v1/props/userWall/getGoldInfo").data or {}
        diamonds = _i(center.get("coinTotal"))
        scaled = _i(gold.get("coinTotal"))
        if scaled != diamonds * 100:
            return [f"钻石口径不一致：center.coinTotal={diamonds} ×100 != "
                    f"goldInfo.coinTotal={scaled}"]
        return []

    def chain_errors(self, bills: list[Bill]) -> list[str]:
        """账单余额链自洽：时间正序上前一条 balance ± 本条 amount == 本条 balance。"""
        errors: list[str] = []
        ordered = sorted(bills, key=lambda b: b.created_at)
        for prev, cur in zip(ordered, ordered[1:]):
            expected = prev.balance + (cur.amount if cur.is_income else -cur.amount)
            if round(expected, 2) != round(cur.balance, 2):
                sign = "+" if cur.is_income else "-"
                errors.append(
                    f"{cur.title}@{cur.created_at}: {prev.balance}{sign}{cur.amount} "
                    f"!= {cur.balance}"
                )
        return errors

    @staticmethod
    def order_errors(bills: list[Bill]) -> list[str]:
        """列表必须按 createdAt 倒序（新 → 旧）。"""
        errors: list[str] = []
        for newer, older in zip(bills, bills[1:]):
            if newer.created_at < older.created_at:
                errors.append(f"顺序错乱：{newer.created_at} 排在 {older.created_at} 之前")
        return errors

    def official_bill_errors(self, records: list[Record], bills: list[Bill],
                             coins_per_dollar: int | None = None) -> list[str]:
        """每条官方提现都必须能在 COIN 账单里按「时间戳 + 金额」命中一条收入。"""
        rate = coins_per_dollar or self.coins_per_dollar()
        by_key = {(b.created_at, _i(b.amount)): b for b in bills}
        errors: list[str] = []
        for rec in records:
            if not rec.is_official:
                continue
            expected = _i(rec.amount * rate)   # 支持小数美元（$1.5 → 30000）
            key = (rec.created_at, expected)
            if key not in by_key:
                errors.append(
                    f"官方提现缺账单：{rec.title} ${rec.amount:g} "
                    f"createTime={rec.created_at} 期望金币={expected}"
                )
        return errors

    def agent_bill_errors(self, records: list[Record], bills: list[Bill]) -> list[str]:
        """提代理不能产生任何钱包账单（口径 6）。"""
        stamps = {b.created_at for b in bills}
        return [
            f"代理提现产生了账单：{rec.title} ${rec.amount:g} @{rec.created_at}"
            for rec in records
            if not rec.is_official and rec.created_at in stamps
        ]

    def filter_errors(self) -> list[str]:
        """入参 sourceType 的筛选语义（实测）：

        - ``1``（钻石美金）返回 ``sourceType`` 为 1 或 3 的记录（1 是历史数据）
        - ``2``（公会长提成）只返回 ``sourceType == 2``
        - 两个筛选都**不含**另一类的 sourceType
        """
        errors: list[str] = []
        diamond_usd = self.records(source_type=RECORD_FILTER_DIAMOND_USD)
        commission = self.records(source_type=RECORD_FILTER_MASTER_COMMISSION)
        bad = sorted({r.source_type for r in diamond_usd} - {1, 3})
        if bad:
            errors.append(f"sourceType=1 出现了非 {1,3} 的记录：{bad}")
        bad = sorted({r.source_type for r in commission} - {2})
        if bad:
            errors.append(f"sourceType=2 出现了非 2 的记录：{bad}")
        return errors

    # ── 写操作前后校验 ───────────────────────────────────
    @staticmethod
    def delta(before: Snapshot, after: Snapshot) -> dict:
        return {
            "diamonds": after.diamonds - before.diamonds,
            "coins": after.coins - before.coins,
            "usd": round(after.usd - before.usd, 2),
            "commission": round(after.commission - before.commission, 2),
        }

    def official_withdraw_errors(self, before: Snapshot, after: Snapshot,
                                 dollar: float, coins_per_dollar: int | None = None,
                                 new_records: list[Record] | None = None,
                                 bills: list[Bill] | None = None) -> list[str]:
        """提官方：美元 -dollar，金币 +dollar×汇率，钻石/提成不变，落记录 + 账单。"""
        rate = coins_per_dollar or self.coins_per_dollar()
        errors: list[str] = []
        d = self.delta(before, after)
        if d["usd"] != -dollar:
            errors.append(f"美元变动应为 -{dollar:g}，实际 {d['usd']:+g}")
        expected_coins = _i(dollar * rate)
        if d["coins"] != expected_coins:
            errors.append(f"金币变动应为 +{expected_coins}，实际 {d['coins']:+d}")
        if d["diamonds"] != 0:
            errors.append(f"钻石不应变动，实际 {d['diamonds']:+d}")
        if d["commission"] != 0:
            errors.append(f"会长提成不应变动，实际 {d['commission']:+g}")

        if new_records is not None:
            matched = [r for r in new_records
                       if r.is_official and r.amount == dollar and r.status == STATUS_SUCCESS]
            if not matched:
                errors.append(f"未找到成功的官方提现记录：{[(r.title, r.amount, r.status) for r in new_records]}")
            if bills is not None:
                errors.extend(self.official_bill_errors(matched, bills, rate))
        return errors

    def exchange_errors(self, before: Snapshot, after: Snapshot,
                        coins: int, dollar: float,
                        new_bills: list[Bill] | None = None) -> list[str]:
        """兑换：钻石 -coins，美元 +dollar，落一条 DIAMOND 支出。"""
        errors: list[str] = []
        d = self.delta(before, after)
        if d["diamonds"] != -coins:
            errors.append(f"钻石变动应为 {-coins}，实际 {d['diamonds']:+d}")
        if d["usd"] != dollar:
            errors.append(f"美元变动应为 +{dollar:g}，实际 {d['usd']:+g}")
        if d["coins"] != 0:
            errors.append(f"金币不应变动，实际 {d['coins']:+d}")
        if new_bills is not None:
            matched = [b for b in new_bills
                       if b.operate == OPERATE_EXPENSE and _i(b.amount) == coins]
            if not matched:
                errors.append(f"未找到兑换支出账单（amount={coins}, operate=2）")
        return errors

    def agent_withdraw_errors(self, before: Snapshot, after: Snapshot,
                              dollar: float,
                              source_type: int = RECORD_FILTER_MASTER_COMMISSION,
                              new_records: list[Record] | None = None,
                              new_bills: list[Bill] | None = None) -> list[str]:
        """提代理：只扣对应余额，钻石/金币不变，且不产生任何账单。"""
        errors: list[str] = []
        d = self.delta(before, after)
        if d["diamonds"] != 0 or d["coins"] != 0:
            errors.append(f"代理提现不应动钻石/金币，实际 钻石{d['diamonds']:+d} 金币{d['coins']:+d}")
        key = "commission" if source_type == RECORD_FILTER_MASTER_COMMISSION else "usd"
        other = "usd" if key == "commission" else "commission"
        if d[key] != -dollar:
            errors.append(f"{key} 变动应为 -{dollar:g}，实际 {d[key]:+g}")
        if d[other] != 0:
            errors.append(f"代理提现不应动 {other}，实际 {d[other]:+g}")
        if new_bills:
            errors.append(f"代理提现不应产生账单，实际新增 {len(new_bills)} 条")
        if new_records is not None:
            matched = [r for r in new_records if r.amount == dollar and not r.is_official]
            if not matched:
                errors.append(f"未找到代理提现记录：{[(r.title, r.amount, r.status) for r in new_records]}")
        return errors
