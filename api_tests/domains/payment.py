"""payment.py — 充值档位域（AS-09 ~ AS-11）。

注意：这里只有"档位查询"，**没有下单**（下单走渠道支付）。
造数请用代理充值 ``coinMerchant/sellDiamond``（23000 金币 = 1 美金）。
"""

from __future__ import annotations

from clients import DanaClient


class PaymentDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    def apple_products(self) -> list:
        """AS-09：iOS 档位。"""
        return self.c.get("/api/v1/payment/products/apple/list").data or []

    def google_products(self) -> list:
        """AS-10：Android 档位。"""
        return self.c.get("/api/v1/payment/products/google/list").data or []

    def first_recharge_rewards(self) -> list:
        """AS-11：首充奖励列表。"""
        return self.c.post("/api/v1/payment/products/getFirstRechargeRewardList",
                           body={}).data or []

    # ── 工具 ────────────────────────────────────────────
    @staticmethod
    def price_of(product: dict) -> float:
        return float(product.get("price") or 0)

    @staticmethod
    def diamond_of(product: dict) -> int:
        return int(product.get("diamond") or 0)
