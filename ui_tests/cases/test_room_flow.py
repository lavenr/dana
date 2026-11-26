#!/usr/bin/env python3
# test_room_flow.py — 语音房核心链路用例（iOS / WDA）
#
# 【覆盖】
#   只读（默认执行）：
#     - 房间已进入、房间名可读
#     - 麦位网格渲染完整
#     - 礼物面板能打开、礼物列表带名称和价格
#   写操作（需 DANA_UI_WRITE=1 显式开启，避免污染环境）：
#     - 点空麦位上麦
#     - 送礼（当前阻塞：需先指定收礼人，见用例内说明）
#
# 【运行】
#   cd ui_tests
#   ../.venv/bin/python -m pytest cases -v                    # 只读
#   DANA_UI_WRITE=1 ../.venv/bin/python -m pytest cases -v    # 含写操作

import os

import pytest

from helpers.recipient import charm_of
from conftest import DANA_RID

WRITE_ENABLED = os.environ.get("DANA_UI_WRITE") == "1"
write_only = pytest.mark.skipif(
    not WRITE_ENABLED,
    reason="写操作默认关闭，设 DANA_UI_WRITE=1 才执行（会上麦/消耗金币）")


def test_in_room(room):
    """房间已进入，且房间名可读。"""
    assert room.is_in_room(), "房间名元素不存在，说明不在房间界面"
    name = room.room_name()
    assert name, "房间名为空"
    print(f"\n当前房间: {name}")


def test_seat_grid_filled(room):
    """麦位网格渲染完整：至少 20 个座位可见。"""
    seats = room.seat_numbers()
    assert len(seats) >= 20, f"麦位数量异常，只看到 {len(seats)} 个: {seats}"
    print(f"\n可见麦位: {seats[0]}~{seats[-1]}，共 {len(seats)} 个")


def test_gift_panel_opens(room):
    """礼物面板能打开，且礼物卡片带名称和价格。"""
    room.open_gift_panel()
    try:
        cards = room.gift_cards()
        assert len(cards) >= 8, f"礼物卡片过少，只有 {len(cards)} 个"
        for c in cards:
            assert c["name"], "礼物名称为空"
            assert c["price"] > 0, f"礼物 {c['name']} 价格异常: {c['price']}"
        cheapest = min(cards, key=lambda c: c["price"])
        print(f"\n礼物 {len(cards)} 个，最便宜: {cheapest['name']} {cheapest['price']} 金币")
    finally:
        room.close_panel()


@write_only
def test_move_to_mic(room):
    """点一个空麦位并「Move to mic」，座位图标应被用户头像替换。"""
    seats = room.seat_numbers()
    assert seats, "没有找到空麦位"
    target = seats[-1]  # 取最后一个空位，避开已有用户的 1 号位
    print(f"\n上麦目标座位: {target}")

    room.tap_empty_seat(target)
    room.move_to_mic()

    def seat_taken():
        return target not in room.seat_numbers()

    room.wd.wait_until(seat_taken, timeout=8,
                       message=f"上麦后 {target} 号麦位仍显示为空位")
    print(f"✓ {target} 号麦位已被占用")


@write_only
def test_send_gift(room, recipient):
    """送礼双轨断言：UI 金币精确减少 + 接口侧收礼人魅力值精确增加。

    前置: recipient 夹具保证有一个非自己的麦上用户（自己在麦上时头像从不可选）。
    """
    seat, client = recipient
    before_charm = charm_of(client, DANA_RID, seat)
    assert before_charm is not None, f"读不到 {seat} 号麦位的魅力值"

    room.open_gift_panel()
    try:
        recipients = room.gift_recipients()
        assert seat in recipients, \
            f"礼物面板里没有 {seat} 号麦位的收礼人，实际可选: {recipients}"
        room.select_recipient(seat)

        cards = room.gift_cards()
        assert cards, "礼物列表为空"
        cheapest = min(cards, key=lambda c: c["price"])
        room.select_gift(cheapest["name"])

        before_coin = room.balance()
        assert before_coin is not None, "读不到金币余额"

        room.tap_send_gift()
        price = cheapest["price"]

        # 轨一：UI 上送方金币精确减少
        room.wd.wait_until(
            lambda: room.balance() == before_coin - price,
            timeout=12,
            message=f"金币未按预期减少：期望 {before_coin}→{before_coin - price}，"
                    f"实际 {room.balance()}")

        # 轨二：接口上收礼人魅力值精确增加
        room.wd.wait_until(
            lambda: charm_of(client, DANA_RID, seat) == before_charm + price,
            timeout=15,
            interval=0.8,
            message=f"收礼人魅力值未按预期增加：期望 {before_charm}→{before_charm + price}，"
                    f"实际 {charm_of(client, DANA_RID, seat)}")

        print(f"\n送出 {cheapest['name']}（{price}）给 {seat} 号麦位："
              f"\n  金币 {before_coin} → {before_coin - price}"
              f"\n  魅力值 {before_charm} → {before_charm + price}")
    finally:
        room.close_panel()
