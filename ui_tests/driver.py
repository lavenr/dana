#!/usr/bin/env python3
# driver.py — iOS UI 自动化的 WDA 驱动层（零依赖，纯标准库）
#
# 【作用】
#   把 WDA 的 HTTP 接口封装成一个好用的对象：找元素、点、滑动、输入、等待、截图。
#   上层 Page Object 和用例只调这里的方法，不直接碰 HTTP。
#
# 【重要约束】
#   WDA 同一时间只允许一个客户端持有 session。跑用例时不要再开录制器或其他
#   WDA 客户端（如 Uiautodev），否则会出现 "invalid session id" / 404。
#
# 【用法】
#   from driver import WdaDriver
#   wd = WdaDriver()
#   wd.tap_xpath('//XCUIElementTypeStaticText[@name="Gift"]')

import base64
import json
import os
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

DEFAULT_WDA = os.environ.get("WDA_URL", "http://127.0.0.1:8100")
ELEMENT_ID_KEYS = ("ELEMENT", "element-6066-11e4-a52e-4f735466cecf")


class WdaError(RuntimeError):
    """WDA 调用失败。"""


class WdaDriver:
    """WDA 的薄封装。"""

    def __init__(self, base_url=None, timeout=30):
        self.base_url = base_url or DEFAULT_WDA
        self.timeout = timeout
        self._sid = None

    # ------------------------------------------------------------ 底层
    def _request(self, method, path, body=None, timeout=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            self.base_url + path, data=data,
            headers={"Content-Type": "application/json"}, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
                raw = r.read().decode() or "{}"
                return json.loads(raw)
        except urllib.error.HTTPError as e:
            payload = e.read().decode(errors="replace")[:300]
            raise WdaError(f"{method} {path} -> HTTP {e.code}: {payload}")
        except urllib.error.URLError as e:
            raise WdaError(f"{method} {path} 连接失败: {e}（WDA 没起？先跑 ./start_wda.sh）")

    @property
    def session(self):
        """懒创建 session；失效时自动重建一次。"""
        if self._sid:
            return self._sid
        resp = self._request("POST", "/session",
                             {"capabilities": {"alwaysMatch": {"platformName": "iOS"}}},
                             timeout=60)
        sid = (resp.get("value") or {}).get("sessionId")
        if not sid:
            raise WdaError(f"创建 session 失败: {json.dumps(resp)[:200]}")
        self._sid = sid
        self._request("GET", f"/session/{sid}/window/size", timeout=10)
        return sid

    def reset_session(self):
        """丢掉当前 session，下次访问重建。"""
        self._sid = None

    # ------------------------------------------------------------ 元素查询
    def source(self):
        """返回当前界面的 XML 文本。"""
        return self._request("GET", f"/session/{self.session}/source", timeout=25) \
            .get("value", "") or ""

    def find_all(self, xpath):
        """返回匹配的 element id 列表。"""
        try:
            resp = self._request("POST", f"/session/{self.session}/elements",
                                 {"using": "xpath", "value": xpath}, timeout=20)
        except WdaError:
            self.reset_session()
            return []
        ids = []
        for it in resp.get("value", []) or []:
            for k in ELEMENT_ID_KEYS:
                if it.get(k):
                    ids.append(it[k])
                    break
        return ids

    def find(self, xpath):
        """返回第一个匹配的 element id，没有则 None。"""
        ids = self.find_all(xpath)
        return ids[0] if ids else None

    def exists(self, xpath):
        return self.find(xpath) is not None

    def rect(self, xpath):
        """元素的位置尺寸 dict(x,y,width,height)，找不到返回 None。"""
        eid = self.find(xpath)
        if not eid:
            return None
        try:
            resp = self._request("GET", f"/session/{self.session}/element/{eid}/rect")
            return resp.get("value") or None
        except WdaError:
            return None

    def elements_with_rects(self, min_y=None, max_y=None):
        """遍历 UI 树，返回 [(type, name, label, rect), ...]。

        用于「元素没有 accessibility label、只能靠坐标」的兜底定位。
        """
        xml = self.source()
        if not xml:
            return []
        try:
            root = ET.fromstring(xml)
        except ET.ParseError:
            return []
        out = []

        def walk(node):
            if node.tag == "AppiumAUT":
                for child in node:
                    walk(child)
                return
            try:
                x = int(float(node.get("x", "0")))
                y = int(float(node.get("y", "0")))
                w = int(float(node.get("width", "0")))
                h = int(float(node.get("height", "0")))
            except ValueError:
                x = y = w = h = 0
            if w > 0 and h > 0:
                if (min_y is None or y >= min_y) and (max_y is None or y <= max_y):
                    out.append({"type": node.tag.replace("XCUIElementType", ""),
                                "name": node.get("name") or "",
                                "label": node.get("label") or "",
                                "rect": {"x": x, "y": y, "width": w, "height": h}})
            for child in node:
                walk(child)

        walk(root)
        return out

    # ------------------------------------------------------------ 动作
    def tap_xy(self, x, y):
        """按坐标点击（元素无 label 时的兜底手段）。"""
        self._request("POST", f"/session/{self.session}/wda/tap",
                      {"x": int(x), "y": int(y)}, timeout=15)

    def tap_xpath(self, xpath):
        """按 XPath 点击，找不到抛异常。"""
        eid = self.find(xpath)
        if not eid:
            raise WdaError(f"元素不存在: {xpath}")
        self._request("POST", f"/session/{self.session}/element/{eid}/click", {}, timeout=15)

    def tap_or_none(self, xpath):
        """能点到就点，点不到返回 False（用于可选的收尾操作）。"""
        try:
            self.tap_xpath(xpath)
            return True
        except WdaError:
            return False

    def swipe(self, x1, y1, x2, y2, duration=0.4):
        self._request("POST", f"/session/{self.session}/wda/dragfromtoforduration",
                      {"fromX": int(x1), "fromY": int(y1),
                       "toX": int(x2), "toY": int(y2), "duration": duration},
                      timeout=20)

    def input_text(self, text):
        """向当前聚焦的输入框输入文本。注意：中文走 HID 不可靠，只建议 ASCII。"""
        self._request("POST", f"/session/{self.session}/wda/keys",
                      {"value": list(text)}, timeout=20)

    def screenshot(self, path):
        """截图存盘，返回文件路径。失败不抛异常（避免掩盖真正的用例错误）。"""
        try:
            resp = self._request("GET", f"/session/{self.session}/screenshot", timeout=25)
            raw = base64.b64decode(resp.get("value", ""))
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            with open(path, "wb") as f:
                f.write(raw)
            return path
        except Exception:
            return None

    # ------------------------------------------------------------ 等待
    def wait_until(self, predicate, timeout=10, interval=0.4, message=""):
        """轮询直到 predicate() 为真，超时抛异常。"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return True
            time.sleep(interval)
        raise WdaError(message or f"等待超时（{timeout}s）")

    def wait_xpath(self, xpath, timeout=10):
        """等元素出现。"""
        return self.wait_until(lambda: self.exists(xpath), timeout,
                               message=f"等待元素超时: {xpath}")

    def wait_gone(self, xpath, timeout=10):
        """等元素消失。"""
        return self.wait_until(lambda: not self.exists(xpath), timeout,
                               message=f"等待元素消失超时: {xpath}")
