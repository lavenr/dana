"""test_matrix_gift.py — 数据驱动：礼物矩阵（礼物 × 数量）。

数据源：``api_tests/data/gift_matrix.yaml``
断言核心（与契约表一致）：
    allCoin == price × num
    Δdiamond == allCoin - ΣwinDiamond
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from domains import GiftDomain, WalletDomain
from flows import RoomSession

MATRIX = yaml.safe_load(
    (Path(__file__).resolve().parents[1] / "data" / "gift_matrix.yaml").read_text(encoding="utf-8")
)
CASES = MATRIX["cases"]


@pytest.mark.parametrize("case", CASES, ids=lambda c: f"gift{c['gift']}-x{c['num']}")
def test_gift_matrix(case, owner, guest):
    propid = str(case["gift"])
    num = int(case["num"])

    with RoomSession(owner) as s:
        s.join(guest)
        assert s.sit(guest, 1)
        assert s.sit(owner, 2)

        gift = GiftDomain(owner)
        gift.config("0")
        price = gift.price_of(propid)
        assert price is not None, f"礼物 {propid} 不在配置中"

        wallet = WalletDomain(owner)
        before = wallet.diamond()

        resp = gift.send(s.rid, propid, num, guest.uid, seat=2, to_seat=1)

        all_coin = int(resp["screenMessageDto"]["gift"]["allCoin"])
        reward = sum(int(x.get("winDiamond") or 0) for x in (resp.get("reward") or []))
        after = int(resp["diamondTotal"])

        assert all_coin == price * num, f"allCoin={all_coin} 期望 {price * num}"
        assert before - after == all_coin - reward, \
            f"扣减={before - after} 期望 {all_coin - reward}（中奖 {reward}）"
