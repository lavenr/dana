#!/usr/bin/env python3
# wda_recorder.py — 基于 WDA 的 iOS 投屏点选录制器（单文件零依赖）
#
# 作用: 在本机起一个网页，实时显示手机画面。用鼠标在画面上点/拖，每一步会被
#       自动记录成"动作 + 元素定位 + 坐标"，并生成可回放的 Python 脚本。
#       全程只用标准库，不需要 pip 装任何东西。
#
# 用法:
#   python3 wda_recorder.py                 # 默认 http://127.0.0.1:8899
#   python3 wda_recorder.py --port 8899     # 指定端口
#   python3 wda_recorder.py --wda http://127.0.0.1:8100
#
# 前置: WDA 已在跑且 8100 端口已转发（./start_wda.sh 会搞定）
#
# 界面操作:
#   - 直接点画面            → 记录一次点击
#   - 按住拖动画面上         → 记录一次滑动
#   - 输入框里填字后点画面   → 记录"输入文本"（先点元素再输入）
#   - 勾选「断言模式」再点   → 记录一条断言（元素应存在）
#   - 「导出脚本」          → 下载可直接运行的 Python 回放脚本
#   - 「回放」             → 在当前设备上按顺序执行已录步骤

import argparse
import base64
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

WDA_BASE = "http://127.0.0.1:8100"
WEB_PORT = 8899

_lock = threading.Lock()
_state = {
    "session_id": None,
    "steps": [],
    "device_size": None,
}


# ---------------------------------------------------------------- WDA 客户端


def wda(method, path, body=None, timeout=30):
    """发一个请求给 WDA，返回解析后的 JSON。"""
    url = WDA_BASE + path
    data = None
    headers = {"Content-Type": "application/json"}
    if body is not None:
        data = json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        payload = e.read().decode(errors="replace")
        raise RuntimeError(f"WDA {e.code}: {payload[:300]}")


def ensure_session(force=False):
    """拿到一个可用的 WDA session，失效时自动重建。"""
    with _lock:
        sid = _state["session_id"]
    if sid and not force:
        try:
            wda("GET", f"/session/{sid}/window/size", timeout=8)
            return sid
        except Exception:
            pass
    resp = wda("POST", "/session",
               {"capabilities": {"alwaysMatch": {"platformName": "iOS"}}}, timeout=60)
    sid = resp.get("value", {}).get("sessionId")
    if not sid:
        raise RuntimeError(f"创建 session 失败: {json.dumps(resp)[:200]}")
    size = wda("GET", f"/session/{sid}/window/size", timeout=10).get("value", {})
    with _lock:
        _state["session_id"] = sid
        _state["device_size"] = {"width": size.get("width", 375),
                                 "height": size.get("height", 667)}
    return sid


def get_source():
    """拉取当前界面 XML。"""
    sid = ensure_session()
    return wda("GET", f"/session/{sid}/source", timeout=25).get("value", "")


def element_at(x, y):
    """在 UI 树里找包含该坐标的最深/最小元素，返回定位信息。"""
    xml = get_source()
    if not xml:
        return None
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return None

    best = None
    best_area = None
    for node in root.iter():
        if node.tag == "AppiumAUT":
            continue
        try:
            nx = int(float(node.get("x", "0")))
            ny = int(float(node.get("y", "0")))
            nw = int(float(node.get("width", "0")))
            nh = int(float(node.get("height", "0")))
        except ValueError:
            continue
        if nw <= 0 or nh <= 0:
            continue
        if not (nx <= x <= nx + nw and ny <= y <= ny + nh):
            continue
        area = nw * nh
        name = node.get("name") or node.get("label") or ""
        if not name:
            continue  # 无名字的容器没有定位价值
        if best_area is None or area <= best_area:
            best_area = area
            best = {
                "type": node.tag,
                "name": name,
                "label": node.get("label") or "",
                "value": node.get("value") or "",
                "rect": {"x": nx, "y": ny, "width": nw, "height": nh},
            }
    return best


def xpath_for(el):
    """根据抓到的元素拼一个 XPath 选择器。

    元素 name 里可能含换行/引号，直接做等值匹配会失效，这时退化成 contains()；
    没有安全的匹配方式就返回 None（回放时退回坐标点击）。
    """
    if not el:
        return None
    typ = el.get("type") or "XCUIElementTypeAny"
    name = el.get("name") or ""

    if name and "\n" not in name and '"' not in name:
        return f'//{typ}[@name="{name}"]'

    # 退化成「取换行前的一段做包含匹配」
    prefix = name.split("\n")[0].strip()[:24]
    if prefix and '"' not in prefix:
        return f'//{typ}[contains(@name,"{prefix}")]'

    label = (el.get("label") or "").split("\n")[0].strip()[:24]
    if label and '"' not in label:
        return f'//{typ}[contains(@label,"{label}")]'
    return None


def selector_is_unique(xpath):
    """确认这个 XPath 在当前界面上只命中一个元素。"""
    if not xpath:
        return False
    sid = ensure_session()
    try:
        resp = wda("POST", f"/session/{sid}/elements",
                   {"using": "xpath", "value": xpath}, timeout=20)
    except RuntimeError:
        return False
    return len(resp.get("value", [])) == 1


def tap(x, y):
    sid = ensure_session()
    wda("POST", f"/session/{sid}/wda/tap", {"x": int(x), "y": int(y)}, timeout=15)


def swipe(x1, y1, x2, y2, duration=0.4):
    sid = ensure_session()
    wda("POST", f"/session/{sid}/wda/dragfromtoforduration",
        {"fromX": x1, "fromY": y1, "toX": x2, "toY": y2, "duration": duration},
        timeout=20)


def send_text(text):
    sid = ensure_session()
    wda("POST", f"/session/{sid}/wda/keys", {"value": list(text)}, timeout=20)


def find_element(xpath):
    """按 XPath 找元素，返回 element id 或 None。"""
    sid = ensure_session()
    try:
        resp = wda("POST", f"/session/{sid}/elements",
                   {"using": "xpath", "value": xpath}, timeout=20)
    except RuntimeError:
        return None
    for item in resp.get("value", []):
        eid = item.get("ELEMENT") or item.get("element-6066-11e4-a52e-4f735466cecf")
        if eid:
            return eid
    return None


# ---------------------------------------------------------------- 步骤模型


def add_step(step):
    with _lock:
        step["step_id"] = len(_state["steps"]) + 1
        _state["steps"].append(step)
        return step


def clear_steps():
    with _lock:
        _state["steps"] = []


def get_steps():
    with _lock:
        return list(_state["steps"])


def do_record_tap(x, y, text=None, assert_only=False):
    el = None
    try:
        el = element_at(x, y)
    except Exception as e:
        print("[warn] 拿元素失败:", e, file=sys.stderr)

    sel = xpath_for(el)
    if sel and not selector_is_unique(sel):
        sel = None  # 不唯一就退回坐标，避免回放点错元素

    if assert_only:
        step = {"action": "assert_exists",
                "selector": sel,
                "element": el,
                "point": {"x": x, "y": y},
                "note": "断言元素存在: " + one_line((el or {}).get('name') or "坐标")}
        return add_step(step)

    step = {"action": "tap",
            "selector": sel,
            "element": el,
            "point": {"x": x, "y": y},
            "note": one_line((el or {}).get("name") or "") or "(%d,%d)" % (x, y)}
    add_step(step)
    if text:
        add_step({"action": "input", "selector": sel, "element": el,
                  "text": text, "point": {"x": x, "y": y},
                  "note": f"输入: {text}"})
    try:
        tap(x, y)
        if text:
            time.sleep(0.6)
            send_text(text)
    except Exception as e:
        return {"ok": False, "error": str(e), "step": step}
    return {"ok": True, "step": step}


def do_record_swipe(x1, y1, x2, y2):
    step = {"action": "swipe", "from": {"x": x1, "y": y1}, "to": {"x": x2, "y": y2},
            "duration": 0.4, "note": "滑动 (%d,%d)→(%d,%d)" % (x1, y1, x2, y2)}
    add_step(step)
    try:
        swipe(x1, y1, x2, y2)
    except Exception as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "step": step}


def do_replay():
    """按顺序重放已录步骤。"""
    results = []
    for st in get_steps():
        act = st.get("action")
        try:
            if act in ("tap",):
                xpath = st.get("selector")
                eid = find_element(xpath) if xpath else None
                if eid:
                    sid = ensure_session()
                    wda("POST", f"/session/{sid}/element/{eid}/click", {}, timeout=15)
                else:
                    tap(st["point"]["x"], st["point"]["y"])
                results.append({"step": st["step_id"], "ok": True, "how": "element" if eid else "coord"})
            elif act == "input":
                xpath = st.get("selector")
                eid = find_element(xpath) if xpath else None
                if not eid:
                    raise RuntimeError("找不到输入框元素")
                sid = ensure_session()
                wda("POST", f"/session/{sid}/element/{eid}/click", {}, timeout=15)
                time.sleep(0.4)
                send_text(st.get("text", ""))
                results.append({"step": st["step_id"], "ok": True})
            elif act == "swipe":
                swipe(st["from"]["x"], st["from"]["y"], st["to"]["x"], st["to"]["y"],
                      st.get("duration", 0.4))
                results.append({"step": st["step_id"], "ok": True})
            elif act == "assert_exists":
                eid = find_element(st.get("selector") or "")
                ok = eid is not None
                results.append({"step": st["step_id"], "ok": ok,
                                "detail": "断言通过" if ok else "元素不存在"})
            time.sleep(0.5)
        except Exception as e:
            results.append({"step": st["step_id"], "ok": False, "error": str(e)})
    return results


def one_line(s):
    """把多行文本压成一行，避免写进生成的脚本时破坏字符串字面量。"""
    return " ".join(str(s).split())


def gen_python_script(steps, device_note=""):
    """把步骤生成一份可独立运行的 Python 脚本（零依赖）。"""
    j = lambda s: json.dumps(s, ensure_ascii=False)  # 文本统一转义，避免破坏语法
    lines = [
        '#!/usr/bin/env python3',
        '# replay_script.py — 由 wda_recorder.py 生成的回放脚本（自动生成，可直接运行）',
        '#',
        '# 需要 WDA 在 8100 端口就绪: ./start_wda.sh',
        '# 运行: python3 replay_script.py',
    ]
    if device_note:
        lines.append('# 来源设备: ' + device_note)
    lines += [
        'import json',
        'import time',
        'import urllib.request',
        '',
        'WDA = "http://127.0.0.1:8100"',
        '_sid = None',
        '',
        '',
        'def wda(method, path, body=None, timeout=30):',
        '    data = json.dumps(body).encode() if body is not None else None',
        '    req = urllib.request.Request(WDA + path, data=data,',
        '                                 headers={"Content-Type": "application/json"},',
        '                                 method=method)',
        '    with urllib.request.urlopen(req, timeout=timeout) as r:',
        '        return json.loads(r.read().decode() or "{}")',
        '',
        '',
        'def session():',
        '    global _sid',
        '    if _sid is None:',
        '        _sid = wda("POST", "/session",',
        '                   {"capabilities": {"alwaysMatch": {"platformName": "iOS"}}}'
        ')["value"]["sessionId"]',
        '        wda("GET", "/session/%s/window/size" % _sid)',
        '    return _sid',
        '',
        '',
        'def find(xpath):',
        '    resp = wda("POST", "/session/%s/elements" % session(),',
        '               {"using": "xpath", "value": xpath})',
        '    for it in resp.get("value", []):',
        '        eid = it.get("ELEMENT") or it.get("element-6066-11e4-a52e-4f735466cecf")',
        '        if eid:',
        '            return eid',
        '    return None',
        '',
        '',
        'def tap(x, y):',
        '    wda("POST", "/session/%s/wda/tap" % session(), {"x": x, "y": y})',
        '',
        '',
        'def tap_element_or_point(xpath, x, y):',
        '    eid = find(xpath) if xpath else None',
        '    if eid:',
        '        wda("POST", "/session/%s/element/%s/click" % (session(), eid))',
        '    else:',
        '        tap(x, y)',
        '',
        '',
        'def input_on(xpath, text):',
        '    eid = find(xpath)',
        '    if not eid:',
        '        raise RuntimeError("找不到元素: " + str(xpath))',
        '    wda("POST", "/session/%s/element/%s/click" % (session(), eid))',
        '    time.sleep(0.4)',
        '    wda("POST", "/session/%s/wda/keys" % session(), {"value": list(text)})',
        '',
        '',
        'def swipe(x1, y1, x2, y2, duration=0.4):',
        '    wda("POST", "/session/%s/wda/dragfromtoforduration" % session(),',
        '        {"fromX": x1, "fromY": y1, "toX": x2, "toY": y2, "duration": duration})',
        '',
        '',
        'def main():',
    ]

    for st in steps:
        act = st.get("action")
        sid = st.get("step_id")
        note = one_line(st.get("note") or "")
        sel = j(st.get("selector") or "")
        if act == "tap":
            pt = st.get("point") or {"x": 0, "y": 0}
            lines.append('    print("step %d: tap " + %s)' % (sid, j(note)))
            lines.append('    tap_element_or_point(%s, %d, %d)'
                         % (sel, pt.get("x", 0), pt.get("y", 0)))
        elif act == "input":
            txt = j(st.get("text", ""))
            lines.append('    print("step %d: input " + %s)' % (sid, txt))
            lines.append('    input_on(%s, %s)' % (sel, txt))
        elif act == "swipe":
            f, t = st.get("from", {}), st.get("to", {})
            lines.append('    print("step %d: swipe")' % sid)
            lines.append('    swipe(%d, %d, %d, %d, %s)'
                         % (f.get("x", 0), f.get("y", 0), t.get("x", 0), t.get("y", 0),
                            st.get("duration", 0.4)))
        elif act == "assert_exists":
            lines.append('    print("step %d: assert " + %s)' % (sid, j(note)))
            lines.append('    if not find(%s):' % sel)
            lines.append('        raise AssertionError(%s)' % j("断言失败: 元素不存在 " + note))
        lines.append('    time.sleep(0.5)')

    lines += [
        '    print("✓ 全部步骤执行完成")',
        '',
        '',
        'if __name__ == "__main__":',
        '    main()',
        '',
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------- Web 服务

PAGE = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>WDA 点选录制器</title>
<style>
  :root { color-scheme: dark; }
  body { margin:0; background:#141518; color:#e6e6e6;
         font:14px/1.5 -apple-system,"PingFang SC",sans-serif; }
  .wrap { display:flex; gap:16px; padding:16px; align-items:flex-start; }
  .screen-box { position:relative; flex:0 0 auto; border:1px solid #333;
                border-radius:8px; overflow:hidden; background:#000; }
  #screen { display:block; width:375px; height:auto; cursor:crosshair; }
  .panel { flex:1; min-width:300px; max-width:520px; }
  .row { display:flex; gap:8px; margin-bottom:10px; flex-wrap:wrap; align-items:center; }
  button { background:#2b6cb0; color:#fff; border:0; padding:7px 12px;
           border-radius:6px; cursor:pointer; font-size:13px; }
  button:hover { background:#3182ce; }
  button.ghost { background:#2d2f34; }
  button.danger { background:#9b2c2c; }
  input[type=text] { flex:1; min-width:140px; padding:7px 10px; border-radius:6px;
                     border:1px solid #3a3d44; background:#1d1f23; color:#eee; }
  #steps { border:1px solid #2d2f34; border-radius:8px; max-height:520px;
           overflow:auto; }
  .step { padding:8px 10px; border-bottom:1px solid #232529; font-size:13px; }
  .step:last-child { border-bottom:0; }
  .tag { display:inline-block; padding:1px 6px; border-radius:4px; font-size:11px;
         background:#2b6cb0; margin-right:6px; }
  .tag.swipe { background:#6b46c1; } .tag.input { background:#2f855a; }
  .tag.assert_exists { background:#b7791f; }
  .sel { color:#8ab4f8; font-family:ui-monospace,monospace; font-size:11px;
         word-break:break-all; }
  .hint { color:#8b8f98; font-size:12px; }
  #log { font-family:ui-monospace,monospace; font-size:12px; color:#9ae6b4;
         white-space:pre-wrap; max-height:120px; overflow:auto; }
</style></head>
<body><div class="wrap">
  <div class="screen-box"><img id="screen" alt="设备画面"></div>
  <div class="panel">
    <div class="row">
      <input type="text" id="text" placeholder="要输入的文本（填了再点元素=输入动作）">
      <label class="hint"><input type="checkbox" id="assertMode"> 断言模式</label>
    </div>
    <div class="row">
      <button onclick="exportScript()">导出脚本</button>
      <button class="ghost" onclick="replay()">回放</button>
      <button class="ghost" onclick="refreshTree()">刷新元素树</button>
      <button class="danger" onclick="clearSteps()">清空</button>
      <span class="hint" id="status">加载中…</span>
    </div>
    <div id="log"></div>
    <div id="steps"></div>
  </div>
</div>
<script>
let deviceSize = {width: 375, height: 667};
let lastStepCount = -1;

function log(msg) {
  const el = document.getElementById('log');
  el.textContent = (msg + "\n" + el.textContent).slice(0, 2000);
}

async function refreshScreen() {
  try {
    const r = await fetch('/api/screenshot?t=' + Date.now());
    if (!r.ok) throw new Error('http ' + r.status);
    const b = await r.blob();
    const img = document.getElementById('screen');
    const url = URL.createObjectURL(b);
    const old = img.src;
    img.onload = () => { if (old.startsWith('blob:')) URL.revokeObjectURL(old);
                         if (img.naturalWidth) {
                           deviceSize.width = 375;
                         } };
    img.src = url;
    document.getElementById('status').textContent = '已连接 · ' +
        new Date().toLocaleTimeString('zh-CN', {hour12:false});
  } catch (e) {
    document.getElementById('status').textContent = '连接失败: ' + e.message;
  }
}

function toDevice(ev) {
  const img = document.getElementById('screen');
  const rect = img.getBoundingClientRect();
  const sx = deviceSize.width / rect.width;
  const sy = deviceSize.height / rect.height;
  return { x: Math.round((ev.clientX - rect.left) * sx),
           y: Math.round((ev.clientY - rect.top) * sy) };
}

let downPoint = null;
const img = document.getElementById('screen');
img.addEventListener('pointerdown', ev => { downPoint = toDevice(ev); });
img.addEventListener('pointerup', async ev => {
  if (!downPoint) return;
  const up = toDevice(ev);
  const moved = Math.hypot(up.x - downPoint.x, up.y - downPoint.y);
  if (moved > 20) {
    await post('/api/swipe', {x1: downPoint.x, y1: downPoint.y, x2: up.x, y2: up.y});
    log('滑动记录的坐标 ' + JSON.stringify(downPoint) + ' → ' + JSON.stringify(up));
  } else {
    const text = document.getElementById('text').value;
    const isAssert = document.getElementById('assertMode').checked;
    const res = await post('/api/tap',
        {x: up.x, y: up.y, text: text || null, assert_only: isAssert});
    if (isAssert) { /* 断言不点设备 */ }
    if (text && !isAssert) document.getElementById('text').value = '';
    if (res.error) log('✗ ' + res.error);
  }
  downPoint = null;
  loadSteps();
});

async function post(path, body) {
  const r = await fetch(path, {method: 'POST',
      headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  return await r.json();
}

async function clearSteps() { await post('/api/clear', {}); loadSteps(); }

async function replay() {
  log('开始回放…');
  const r = await post('/api/replay', {});
  const bad = (r.results || []).filter(x => !x.ok);
  log(bad.length ? ('回放完成，失败 ' + bad.length + ' 步: ' +
       JSON.stringify(bad)) : '✓ 回放全部通过');
}

function refreshTree() { log('元素树已刷新（每次点击都会重新抓取）'); }

function exportScript() {
  window.location = '/api/export';
  log('已下载 replay_script.py');
}

async function loadSteps() {
  const r = await fetch('/api/steps');
  const d = await r.json();
  const box = document.getElementById('steps');
  if (!d.steps.length) { box.innerHTML = '<div class="step hint">还没有步骤，点一下画面试试</div>'; return; }
  box.innerHTML = d.steps.map(s => {
    const sel = s.selector ? '<div class="sel">' + escapeHtml(s.selector) + '</div>' : '';
    const extra = s.text ? ' → “' + escapeHtml(s.text) + '”' : '';
    return '<div class="step"><span class="tag ' + s.action + '">' + s.action +
        '</span>#' + s.step_id + ' ' + escapeHtml(s.note || '') + extra + sel + '</div>';
  }).join('');
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"]/g, c =>
      ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
}

refreshScreen();
setInterval(refreshScreen, 400);
loadSteps();
fetch('/api/size').then(r => r.json()).then(d => {
  if (d.width) { deviceSize = d; document.getElementById('status').textContent =
      '已连接 · ' + d.width + '×' + d.height; }
});
</script></body></html>
"""


class Handler(BaseHTTPRequestHandler):
    server_version = "wda-recorder/1.0"

    def log_message(self, fmt, *args):  # 静音默认访问日志
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode() or "{}")
        except json.JSONDecodeError:
            return {}

    def do_GET(self):
        path = self.path.split("?")[0]
        try:
            if path == "/":
                return self._send(200, PAGE, "text/html; charset=utf-8")
            if path == "/api/size":
                ensure_session()
                with _lock:
                    size = _state["device_size"] or {"width": 375, "height": 667}
                return self._send(200, size)
            if path == "/api/screenshot":
                sid = ensure_session()
                resp = wda("GET", f"/session/{sid}/screenshot", timeout=25)
                raw = base64.b64decode(resp.get("value", ""))
                return self._send(200, raw, "image/png")
            if path == "/api/steps":
                return self._send(200, {"steps": get_steps()})
            if path == "/api/export":
                steps = get_steps()
                with _lock:
                    size = _state["device_size"] or {}
                script = gen_python_script(
                    steps, f"iOS {size.get('width','?')}x{size.get('height','?')}")
                return self._send(200, script, "text/x-python; charset=utf-8",
                                  {"Content-Disposition":
                                   'attachment; filename="replay_script.py"'})
            return self._send(404, {"error": "not found"})
        except Exception as e:
            return self._send(500, {"error": str(e)})

    def do_POST(self):
        path = self.path.split("?")[0]
        body = self._json_body()
        try:
            if path == "/api/tap":
                res = do_record_tap(int(body.get("x", 0)), int(body.get("y", 0)),
                                    text=(body.get("text") or None),
                                    assert_only=bool(body.get("assert_only")))
                return self._send(200, res)
            if path == "/api/swipe":
                res = do_record_swipe(int(body.get("x1", 0)), int(body.get("y1", 0)),
                                      int(body.get("x2", 0)), int(body.get("y2", 0)))
                return self._send(200, res)
            if path == "/api/clear":
                clear_steps()
                return self._send(200, {"ok": True})
            if path == "/api/replay":
                return self._send(200, {"results": do_replay()})
            return self._send(404, {"error": "not found"})
        except Exception as e:
            return self._send(500, {"error": str(e)})


def main():
    global WDA_BASE, WEB_PORT
    ap = argparse.ArgumentParser(description="WDA 投屏点选录制器")
    ap.add_argument("--port", type=int, default=8899, help="网页端口，默认 8899")
    ap.add_argument("--wda", default="http://127.0.0.1:8100", help="WDA 地址")
    args = ap.parse_args()
    WEB_PORT = args.port
    WDA_BASE = args.wda

    try:
        ensure_session()
    except Exception as e:
        print(f"✗ 连不上 WDA: {e}\n  先跑 ./start_wda.sh 确认 /status 正常", file=sys.stderr)
        return 1

    srv = ThreadingHTTPServer(("127.0.0.1", WEB_PORT), Handler)
    print(f"✓ 录制器已启动: http://127.0.0.1:{WEB_PORT}")
    print(f"  WDA: {WDA_BASE}")
    print("  Ctrl+C 退出")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已退出")
    return 0


if __name__ == "__main__":
    sys.exit(main())
