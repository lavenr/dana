#!/usr/bin/env python3
# room_page.py — Dana 语音房页面的 Page Object（iOS）
#
# 【作用】
#   把「房间」这个界面上的元素定位和操作集中在这里，用例只写业务动作，
#   不写 XPath 和坐标。定位策略按稳定性排序：
#     1) 有 accessibility label 的元素 → XPath 精确匹配
#     2) 没有 label 的元素 → 记录一次实测坐标（见 COORDS），并注明原因
#
# 【已知限制】
#   Dana 的底部栏图标（消息/表情/麦克风/礼物/更多）和礼物卡的 Send 按钮都没有
#   accessibility label，只能用坐标。建议让客户端补 accessibilityLabel，
#   但坐标在 iPhone 7 (375x667) 上实测稳定，作为过渡可用。

import os

# 房间名形如 "testroom1这是很长很长...\nID:1001"，含换行，只能 contains
ROOM_NAME_XPATH = '//XCUIElementTypeOther[contains(@name,"testroom")]'

# 麦位：座位图标 name 就是座位号 "1".."30"
SEAT_XPATH = '//XCUIElementTypeImage[@name="%d"]'

# 麦位操作表（点击空麦位后弹出）。注意：Cancel 的 name 带尾部空格，必须用 contains
MIC_SHEET_ACTION_XPATH = '//XCUIElementTypeStaticText[contains(@name,"%s")]'
# 注意：第一项文案随当前用户是否在麦上变化
#   已在麦上 → "Move to mic"（把自己移到此麦位）
#   不在麦上 → "On mic"（自己上此麦位）
MIC_UP_LABELS = ("Move to mic", "On mic")

# 礼物面板里的 tab（有文本标签）
GIFT_TAB_XPATH = '//XCUIElementTypeStaticText[@name="%s"]'

SCRIM_XPATH = '//XCUIElementTypeStaticText[@name="Scrim"]'

# 礼物面板顶部的收礼人头像（name 是麦位号），只在面板打开时存在
RECIPIENT_AVATAR_Y = (270, 326)

# 没有 accessibility label 的元素，实测坐标（iPhone 7 / 375x667）
COORDS = {
    "gift_button": (187, 639),      # 底部中间大圆按钮，打开礼物面板
    "message_button": (303, 639),   # 底部右侧：消息中心
    "more_button": (347, 639),      # 底部最右：网格「更多」（游戏/房间工具）
    "gift_send_button": (327, 648),  # 礼物面板右下角绿色 Send
    "gift_quantity_plus": (561 // 2, 1295 // 2),
}

# 礼物卡片是 Other(name="Small Trophy\n1000")，含换行
GIFT_CARD_BY_NAME = '//XCUIElementTypeOther[contains(@name,"%s")]'


class RoomPage:
    """语音房页面对象。"""

    def __init__(self, wd):
        self.wd = wd

    # ------------------------------------------------------------ 状态判断
    def is_in_room(self):
        """是否停留在房间界面（房间名存在，或被弹层遮挡但能识别出弹层）。"""
        if self.wd.exists(ROOM_NAME_XPATH):
            return True
        # 底部弹层打开时会盖住房间名，用弹层自身的标志判断仍在房内
        return (self.wd.exists('//XCUIElementTypeStaticText[@name="Favorite"]')
                or self.wd.exists(MIC_SHEET_ACTION_XPATH % "Cancel"))

    def dismiss_overlays(self):
        """把挡在上面的弹层/操作表收掉，回到干净的房间界面。"""
        for _ in range(3):
            if self.wd.exists(MIC_SHEET_ACTION_XPATH % "Cancel"):
                self.cancel_mic_sheet()
            elif self.wd.exists(SCRIM_XPATH):
                self.wd.tap_xpath(SCRIM_XPATH)
            else:
                break
            try:
                self.wd.wait_gone(SCRIM_XPATH, timeout=4)
            except Exception:
                pass
        return self.wd.exists(ROOM_NAME_XPATH)

    def room_name(self):
        """房间名（多行压成一行）。"""
        els = [e for e in self.wd.elements_with_rects() if "testroom" in e["name"]]
        if not els:
            return ""
        return " ".join(els[0]["name"].split())

    def seat_numbers(self):
        """当前界面上可见的座位号列表。"""
        out = []
        for e in self.wd.elements_with_rects():
            if e["type"] == "Image" and e["name"].isdigit():
                out.append(int(e["name"]))
        return sorted(out)

    def occupied_seat_of(self, user_prefix):
        """返回某个用户名所在麦位的座位号，没有返回 None。

        麦位上有人时，座位图标会被替换成带头像的 Other(name="用户名")。
        """
        for e in self.wd.elements_with_rects(min_y=100, max_y=480):
            if e["name"].startswith(user_prefix):
                # 用坐标反推座位号：同一行的座位 x 坐标规律
                for num in self.seat_numbers():
                    r = self.wd.rect(SEAT_XPATH % num)
                    if r and abs(r["x"] - e["rect"]["x"]) < 8 and \
                            abs(r["y"] - e["rect"]["y"]) < 8:
                        return num
        return None

    # ------------------------------------------------------------ 动作
    def open_gift_panel(self):
        """打开礼物面板，等面板出现。"""
        if not self.wd.exists('//XCUIElementTypeStaticText[@name="Favorite"]'):
            self.wd.tap_xy(*COORDS["gift_button"])
        self.wd.wait_xpath('//XCUIElementTypeStaticText[@name="Favorite"]', timeout=10)

    def close_panel(self):
        """关闭底部弹层（点遮罩），返回是否关掉。"""
        if self.wd.exists(SCRIM_XPATH):
            self.wd.tap_xpath(SCRIM_XPATH)
            try:
                self.wd.wait_gone(SCRIM_XPATH, timeout=5)
                return True
            except Exception:
                return False
        return True

    def gift_cards(self):
        """礼物面板里的礼物卡片列表 [(name, price, rect), ...]。"""
        cards = []
        for e in self.wd.elements_with_rects(min_y=330, max_y=640):
            if e["type"] == "Other" and e["name"]:
                parts = e["name"].split("\n")
                if len(parts) == 2 and parts[1].strip().isdigit():
                    cards.append({"name": parts[0].strip(),
                                  "price": int(parts[1].strip()),
                                  "rect": e["rect"]})
        return cards

    def gift_recipients(self):
        """礼物面板里可选的收礼人麦位号列表（不含自己）。"""
        out = []
        for e in self.wd.elements_with_rects(*RECIPIENT_AVATAR_Y):
            if e["type"] == "Image" and e["name"].isdigit():
                out.append(int(e["name"]))
        return sorted(out)

    def select_recipient(self, seat_no):
        """选中某个麦位的收礼人头像。用 rect 中心点击，避免和房间麦位同名冲突。"""
        for e in self.wd.elements_with_rects(*RECIPIENT_AVATAR_Y):
            if e["type"] == "Image" and e["name"] == str(seat_no):
                r = e["rect"]
                self.wd.tap_xy(r["x"] + r["width"] // 2, r["y"] + r["height"] // 2)
                return True
        raise AssertionError(f"礼物面板里没有 {seat_no} 号麦位的收礼人头像")

    def balance(self):
        """底部金币余额（纯数字且长度 >= 6 的那个文本）。"""
        for e in self.wd.elements_with_rects(min_y=600):
            if e["name"].isdigit() and len(e["name"]) >= 6:
                return int(e["name"])
        return None

    def select_gift(self, gift_name):
        """选中一个礼物卡片（含换行，用 contains 定位）。"""
        xpath = GIFT_CARD_BY_NAME % gift_name
        if not self.wd.exists(xpath):
            raise AssertionError(f"礼物面板里找不到礼物: {gift_name}")
        self.wd.tap_xpath(xpath)

    def tap_send_gift(self):
        """点礼物面板的 Send（无 label，按坐标）。"""
        self.wd.tap_xy(*COORDS["gift_send_button"])

    def tap_empty_seat(self, seat_no):
        """点一个空麦位，弹出操作表。"""
        xpath = SEAT_XPATH % seat_no
        if not self.wd.exists(xpath):
            raise AssertionError(f"找不到空麦位: {seat_no}")
        self.wd.tap_xpath(xpath)
        self.wd.wait_xpath(MIC_SHEET_ACTION_XPATH % "Cancel", timeout=8)

    def move_to_mic(self):
        """在麦位操作表里把自己放上该麦位（兼容 Move to mic / On mic 两种文案）。"""
        for label in MIC_UP_LABELS:
            if self.wd.exists(MIC_SHEET_ACTION_XPATH % label):
                self.wd.tap_xpath(MIC_SHEET_ACTION_XPATH % label)
                break
        else:
            raise AssertionError(f"麦位操作表里没有上麦项，期望其一: {MIC_UP_LABELS}")
        try:
            self.wd.wait_gone(MIC_SHEET_ACTION_XPATH % "Cancel", timeout=8)
        except Exception:
            pass

    def cancel_mic_sheet(self):
        """取消麦位操作表。"""
        if self.wd.exists(MIC_SHEET_ACTION_XPATH % "Cancel"):
            self.wd.tap_xpath(MIC_SHEET_ACTION_XPATH % "Cancel")
