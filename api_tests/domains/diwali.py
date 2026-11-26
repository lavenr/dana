"""diwali.py — 排灯节活动域（India Diwali 2026）。

活动键：``diwali_india_2026``
仅在 IN / BD / PK 区开放。

积分规则（固定）：
    普通礼物（cid=1）  金币 : 积分 = 1 : 1
    幸运礼物（cid=7）  金币 : 积分 = 1 : 0.1
    Multiply 礼物      金币 : 积分 = 1 : 0.05

抽奖：5000 积分 / 次，``num`` 只能是 1 或 10。
排行榜：按**累计积分**排名，抽奖扣分不影响榜单。

奖励状态：``0``=未达成，``1``=可领取，``2``=已领取。
"""

from __future__ import annotations

from clients import DanaClient

ACT_KEY = "diwali_india_2026"
BASE = "/api/v1/activity/diwaliIndia"

POINTS_PER_DRAW = 5000
DRAW_NUMS = (1, 10)

SIGN_TARGETS = (5, 10, 15, 20)          # 累计签到天数门槛
DRAW_TARGETS = (77, 177, 277, 577, 777)  # 抽奖次数 / 充值美元 门槛

STATUS_LABEL = {0: "未达成", 1: "可领取", 2: "已领取"}


class DiwaliDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    # ── 签到 ────────────────────────────────────────────
    def info(self) -> dict:
        """活动信息：倒计时 / 签到天数 / 签到奖励状态。"""
        return self.c.post(f"{BASE}/info", body={}).data or {}

    def sign(self, blessing_type: int = 1) -> None:
        """送祝福 = 签到。``blessing_type`` 为祝福语编号（1/2/3）。"""
        if blessing_type not in (1, 2, 3):
            raise ValueError("blessing_type 只能是 1/2/3")
        self.c.post(f"{BASE}/sign", body={"type": blessing_type})

    def sign_marquee(self) -> list:
        return self.c.post(f"{BASE}/signMarquee", body={}).data or []

    # ── 抽奖 ────────────────────────────────────────────
    def draw_info(self) -> dict:
        """积分 / 抽奖次数 / 充值金额 / 两条奖励线的状态。"""
        return self.c.post(f"{BASE}/drawInfo", body={}).data or {}

    def draw(self, num: int = 1) -> dict:
        """抽奖，返回 ``{rewardIds, points}``。"""
        if num not in DRAW_NUMS:
            raise ValueError(f"num 只能是 {DRAW_NUMS}，收到 {num}")
        return self.c.post(f"{BASE}/draw", body={"num": num}).data or {}

    def draw_marquee(self) -> list:
        return self.c.post(f"{BASE}/drawMarquee", body={}).data or []

    # ── 榜单 ────────────────────────────────────────────
    def rank(self) -> dict:
        """榜单原始结构：``{"list": [...], ...}``。"""
        return self.c.post(f"{BASE}/rank", body={}).data or {}

    def rank_list(self) -> list:
        return self.rank().get("list") or []

    # ── 领奖 ────────────────────────────────────────────
    def receive_sign_reward(self, target: int) -> None:
        """领取累计签到奖励，``target`` 为 5/10/15/20。"""
        self.c.post(f"{BASE}/receiveSignReward", body={"target": int(target)})

    def receive_draw_reward(self, target: int, reward_type: int = 1) -> None:
        """领取抽奖相关奖励。

        :param reward_type: 1=抽奖次数奖励（drawRewards），2=充值奖励（extraRewards）
        """
        self.c.post(f"{BASE}/receiveDrawReward",
                    body={"type": int(reward_type), "target": int(target)})

    # ── 榜单结算（占位）──────────────────────────────────
    def settle_rank(self) -> dict:
        """榜单结算。**接口待提供**，先在用例里留白。

        已知线索：Redis 有 ``activity:rank:diwali_india_2026:rank_reward_test_lock``，
        可能是结算的测试锁，结算接口到位后再实现。
        """
        raise NotImplementedError("榜单结算接口待业务方提供")

    # ── 配置 ────────────────────────────────────────────
    def gift_config(self) -> list:
        """活动礼物配置（8 个：5 普通 + 3 幸运）。"""
        return self.c.get("/api/v1/activity/rank/getActGiftConfig",
                          params={"actKey": ACT_KEY}).data or []

    def reward_config(self, reward_type: int = 1) -> list:
        """奖励池与概率配置。"""
        return self.c.get("/api/v1/activity/rank/getActRewardConfigV2",
                          params={"actKey": ACT_KEY, "type": reward_type}).data or []

    # ── 便捷读取 ────────────────────────────────────────
    def points(self) -> int:
        return int(self.draw_info().get("points") or 0)

    def draw_count(self) -> int:
        return int(self.draw_info().get("drawCount") or 0)

    def recharge_amount(self) -> float:
        return float(self.draw_info().get("rechargeAmount") or 0)

    def sign_days(self) -> int:
        return int(self.info().get("signDays") or 0)

    def signed_today(self) -> bool:
        return bool(self.info().get("signed"))

    def first_enter(self) -> bool:
        return bool(self.info().get("firstEnter"))

    @staticmethod
    def status_of(rewards: list, target: int) -> int | None:
        for item in rewards or []:
            if int(item.get("target", -1)) == int(target):
                return int(item.get("status", -1))
        return None

    @staticmethod
    def expected_points(price: int, gift_cid: int, num: int = 1) -> int:
        """按礼物分组估算应得积分：cid 1 → 1:1；cid 7 → 1:0.1；cid 12(multiply) → 1:0.05。"""
        base = price * num
        if int(gift_cid) == 1:
            return base
        if int(gift_cid) == 7:
            return int(base * 0.1)
        if int(gift_cid) == 12:
            return int(base * 0.05)
        return 0
