"""guild.py — 公会域（GD-01 ~ GD-15）。

公会与家族是两套体系：公会涉及工资、提成、提现；家族更像群聊。

三个核心概念（别混）：
    钻石流水  房间收礼折算的钻石，是工资/提成的计算基数
    金币      可兑换美元的资产
    美元      工资、提成、提现金额

档位规则：**取档**，落到哪一档就取该档的固定值，不做等比折算。
    ⚠️ 主播工资档位与提现档位是**两份独立配置**，只是当前数值相同。

金额单位：薪资页里的 ``cleanCoin`` / ``giftFlowTotal`` 是「金币 ×100」的量级，
    与其他接口的 ``coinTotal`` 不同源；断言时保持原值，不要除以 100。

资金类接口（兑换、提现）风险高，测试默认不调用。
"""

from __future__ import annotations

from datetime import datetime

from clients import DanaClient

# 结算类型是公会属性，三种是独立公会：
#   MONTH（月结）/ HALF_MONTH（半月结）/ WEEK（周结）
# 后台可切换类型，切换只清除当前结算周期数据。
#
# 实测三种路径的 URL 形状**不一样**（月结没有 settle 段）：
#   MONTH       /salary/v2/getGuildCoinSalaryConfigs/{yyyyMM}
#               /salary/v2/getGuildPage/{guildId}/{yyyyMM}/{uid}
#   HALF_MONTH  /salary/v2/getGuildCoinSalaryConfigs/halfMonth/{yyyyMMdd}
#               /salary/v2/getGuildPage/halfMonth/{guildId}/{yyyyMMdd}/{uid}
#   WEEK        /salary/v2/getGuildCoinSalaryConfigs/week/{yyyyMMdd}
#               /salary/v2/getGuildPage/week/{guildId}/{yyyyMMdd}/{uid}
SETTLE_SEGMENT = {"MONTH": "", "HALF_MONTH": "halfMonth", "WEEK": "week"}

# 提现记录状态（getUserWithdrawRecordList 的 status）
WITHDRAW_STATUS = {1: "等待中", 2: "拒绝", 3: "成功", 4: "超时"}

# 提现来源类型（sourceType）
SOURCE_TYPE_ASSISTANT_COMMISSION = 1   # 助理提成美金
SOURCE_TYPE_MASTER_COMMISSION = 2      # 公会长提成美金
SOURCE_TYPE_DIAMOND_USD = 3            # 钻石美金

# 美元 → 金币 的固定汇率（独立配置，当前所有结算类型/语言都是 20000）
COINS_PER_DOLLAR = 20000

# 提现记录筛选（getUserWithdrawRecordList 的入参 sourceType）
# ⚠️ 入参枚举与返回枚举**不是同一套**：
#   入参 1 → 返回 3（钻石美金，含「提官方」和「钻石美金→代理」）
#   入参 2 → 返回 2（公会长提成→代理）
RECORD_FILTER_DIAMOND_USD = 1
RECORD_FILTER_MASTER_COMMISSION = 2


class GuildDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    # ── 基础信息 ────────────────────────────────────────
    def is_anchor(self, uid: str | None = None) -> bool:
        """GD-01：是否主播。``uid`` 必填，不传默认当前账号。"""
        return bool(self.c.get("/api/v1/guild/anchor/is-anchor",
                               params={"uid": str(uid or self.c.uid)}).data)

    def info(self) -> dict:
        """GD-02：公会信息（guildId/settleType/myGuildRole 等）。"""
        return self.c.get("/api/v1/guild/info/v1/app/getGuildInfo").data or {}

    # ── 档位 ────────────────────────────────────────────
    def anchor_salary_tiers(self, settle_type: str = "HALF_MONTH",
                            date: str | None = None) -> list:
        """GD-03：主播工资档位（flowTotal → salary 美元）。"""
        return self.c.get(self._config_path("getGuildCoinSalaryConfigs",
                                            settle_type, date)).data or []

    def master_salary_tiers(self, settle_type: str = "HALF_MONTH",
                            date: str | None = None) -> list:
        """GD-04：会长提成档位（主播钻石收入 → 提成美元）。"""
        return self.c.get(self._config_path("getMasterSalaryConfigByMonth",
                                            settle_type, date)).data or []

    def gift_flow_tiers(self, settle_type: str = "HALF_MONTH",
                        date: str | None = None) -> list:
        """GD-05：礼物流水返币档位（flowTotal → reward 金币，次日发放）。"""
        return self.c.get(self._config_path("getGuildGiftFlowSalaryConfigs",
                                            settle_type, date)).data or []

    # ── 结算页 ──────────────────────────────────────────
    def settlement_page(self, uid: str, guild_id: str | None = None,
                        settle_type: str | None = None,
                        date: str | None = None) -> dict:
        """GD-06：结算汇总页。

        ``guild_id`` / ``settle_type`` 不传时自动从 GD-02 取当前账号的公会信息。
        """
        info = self.info() if (guild_id is None or settle_type is None) else {}
        gid = guild_id or info.get("guildId")
        settle = settle_type or info.get("settleType")
        if not gid or not settle:
            return {}
        segment = self._seg(settle)
        prefix = f"/api/v1/guild/salary/v2/getGuildPage/{segment}/" if segment \
            else "/api/v1/guild/salary/v2/getGuildPage/"
        return self.c.get(f"{prefix}{gid}/{self._date(date, settle)}/{uid}").data or {}

    def day_coin_reward(self, uid: str | None = None,
                        start: str | int | None = None,
                        end: str | int | None = None) -> list:
        """GD-07：日流水分档。

        ``uid`` / ``start`` / ``end`` 均为必填；日期格式 ``YYYYMMDD``（整数）。
        不传时默认查当天。
        """
        today = datetime.now().strftime("%Y%m%d")
        return self.c.get("/api/v1/guild/info/getDayCoinReward", params={
            "uid": str(uid or self.c.uid),
            "start": int(start or today),
            "end": int(end or today),
        }).data or []

    # ── 提现 ────────────────────────────────────────────
    def withdraw_center(self) -> dict:
        """GD-08：提现中心（coinTotal 钻石流水 / coinDollarTotal 已兑换美元）。"""
        return self.c.post("/api/v1/guild/withdraw/getUserWithdrawCenter", body={}).data or {}

    def coin_dollar_tiers(self) -> dict:
        """GD-09：金币兑美元档位（coins → dollar）。"""
        return self.c.post("/api/v1/guild/withdraw/getCoinDollarPageInfo", body={}).data or {}

    def guild_commission_desc(self, page: int = 1, page_size: int = 10) -> list:
        """GD-11：公会提现流水。"""
        return self.c.post("/api/v1/guild/withdraw/getGuildCommissionDescList",
                           body={"page": page, "pageSize": page_size}).data or []

    def member_commission_list(self, page: int = 1, page_size: int = 100) -> list:
        """GD-12：成员佣金列表（commissionTotal/withdrawNum/commissionRemaining）。"""
        return self.c.post("/api/v1/guild/withdraw/getGuildMemberCommissionDescList",
                           body={"page": page, "pageSize": page_size}).data or []

    def withdraw_records(self, page: int = 1, page_size: int = 20,
                         source_type: int | None = None) -> list:
        """GD-14：提现记录。

        :param source_type: 入参枚举 1=钻石美金（官方 + 钻石美金→代理）、
            2=公会长提成；不传返回全部。注意返回里钻石美金是 ``sourceType=3``。
        :return: 裸数组（无 total / 分页字段），按 createTime 倒序。
        """
        body: dict = {"page": page, "pageSize": page_size}
        if source_type is not None:
            body["sourceType"] = int(source_type)
        return self.c.post("/api/v1/guild/withdraw/getUserWithdrawRecordList",
                           body=body).data or []

    def official_page_info(self) -> dict:
        """GD-10c：提现给官方的汇率页（coinsPerDollar，当前 20000）。"""
        return self.c.post("/api/v1/guild/withdraw/getCoinDollarWithdrawOfficialPageInfo",
                           body={}).data or {}

    def agent_candidates(self) -> list:
        """GD-16：可提现的代理列表（提代理的 agentUserId 从这里取）。"""
        return self.c.post("/api/v1/guild/withdraw/getUserWithdrawPageInfoAgentList",
                           body={}).data or []

    @staticmethod
    def coins_for_withdraw(dollar: int, coins_per_dollar: int = COINS_PER_DOLLAR) -> int:
        """提现 N 美元应得的金币数（美元 → 金币）。"""
        return int(dollar) * int(coins_per_dollar)

    def payment_method(self) -> dict:
        """GD-15：提现方式（未配置时字段为 null）。"""
        return self.c.post("/api/v1/guild/withdraw/getPaymentMethod", body={}).data or {}

    # ── 资金操作（高风险，测试默认不调用）────────────────
    def exchange_coin_dollar(self, coins: int, dollar: str) -> None:
        """GD-10：钻石兑美元。

        :param coins: **钻石**数量（不是金币），如 240000 → $6。
        效果：钻石 -coins，美元 +dollar，产生 DIAMOND 账单（operate=2）。
        ⚠️ 真实资金操作。
        """
        self.c.post("/api/v1/guild/withdraw/exchangeCoinDollar",
                    body={"coins": int(coins), "coinDollar": str(dollar)})

    def withdraw_official(self, dollar: int, coins_per_dollar: int = COINS_PER_DOLLAR) -> None:
        """GD-10b：钻石美金提现给官方。

        效果：美元余额 -dollar，金币余额 +dollar × coinsPerDollar。
        ⚠️ 真实资金操作。
        """
        self.c.post("/api/v1/guild/withdraw/coinDollarWithdrawOfficial",
                    body={"dollar": str(int(dollar)),
                          "coinsPerDollar": str(int(coins_per_dollar))})

    def withdraw_commission(self, members: list[dict]) -> None:
        """GD-13：提取佣金。⚠️ 真实资金操作。

        :param members: [{"memberId": "1101289", "withdrawNum": "22"}]
        """
        self.c.post("/api/v1/guild/withdraw/withdrawGuildCommission",
                    body={"memberReqList": members})

    def withdraw_to_agent_commission(self, dollar: float, agent_user_id: str) -> None:
        """GD-13b：公会长提成提现给代理。⚠️ 真实资金操作。

        效果：commissionTotal -dollar，**不产生钱包账单**，只留提现记录
        （sourceType=2，有机会被代理拒绝，status=2 并原路退回）。
        """
        self.c.post("/api/v1/guild/withdraw/guildWithdrawAgent",
                    body={"agentUserId": str(agent_user_id), "dollar": str(dollar)})

    def withdraw_to_agent_coin_dollar(self, dollar: float, agent_user_id: str) -> None:
        """GD-13c：钻石美金提现给代理。⚠️ 真实资金操作。

        效果：coinDollarTotal -dollar，**不产生钱包账单**，只留提现记录
        （sourceType=3，可能被拒绝）。
        """
        self.c.post("/api/v1/guild/withdraw/coinDollarWithdrawAgent",
                    body={"agentUserId": str(agent_user_id), "dollar": str(dollar)})

    # ── 工具 ────────────────────────────────────────────
    @staticmethod
    def _seg(settle_type: str) -> str:
        settle = str(settle_type).upper()
        if settle not in SETTLE_SEGMENT:
            raise ValueError(f"settle_type 只能是 {list(SETTLE_SEGMENT)}，收到 {settle_type}")
        return SETTLE_SEGMENT[settle]

    def _config_path(self, kind: str, settle_type: str, date: str | None) -> str:
        segment = self._seg(settle_type)
        prefix = f"/api/v1/guild/salary/v2/{kind}/" + (f"{segment}/" if segment else "")
        return f"{prefix}{self._date(date, settle_type)}"

    @staticmethod
    def _date(date: str | None, settle_type: str = "HALF_MONTH") -> str:
        """月结用 yyyyMM，半月结/周结用 yyyyMMdd。"""
        raw = date or datetime.now().strftime("%Y%m%d")
        return raw[:6] if str(settle_type).upper() == "MONTH" else raw

    @staticmethod
    def pick_tier(tiers: list, value: float, key: str = "flowTotal") -> tuple[int, dict | None]:
        """按「取档」规则挑选档位，返回 ``(档位序号 1-based, 档位对象)``。

        规则：value >= 档位门槛即命中，取不超过 value 的最大档；低于最低档返回 ``(0, None)``。
        """
        chosen: tuple[int, dict | None] = (0, None)
        for idx, tier in enumerate(sorted(tiers, key=lambda x: x[key]), start=1):
            if value >= tier[key]:
                chosen = (idx, tier)
            else:
                break
        return chosen

    @classmethod
    def salary_for(cls, flow: float, tiers: list, key: str = "salary") -> float:
        """按档位取薪水/奖励值；未达最低档返回 0。"""
        _, tier = cls.pick_tier(tiers, flow)
        return float(tier[key]) if tier else 0.0
