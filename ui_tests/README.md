# ui_tests — App UI 自动化（iOS，基于 WDA）

App UI 层的自动化，和 `api_tests/` 互补：**接口负责造数和状态校验，UI 负责真实交互和表现校验**。

## 目录

| 路径 | 内容 |
|---|---|
| `driver.py` | WDA 驱动层（零依赖，纯标准库）：找元素、点击、滑动、输入、等待、截图 |
| `pages/room_page.py` | 语音房 Page Object：麦位、麦位操作表、礼物面板 |
| `cases/test_room_flow.py` | 房间链路用例 |
| `helpers/api.py` | 接口客户端入口，**带设备账号保护**（登录 1001 会直接抛异常） |
| `helpers/recipient.py` | 用接口造「收礼人」：自动挑空麦位、幂等、可读魅力值 |
| `conftest.py` | 夹具（`recipient`）+ 失败自动截图到 `reports/ui_fail/` |
| `pytest.ini` | pytest 配置与标记 |

## 前置

```bash
cd .. && ./start_wda.sh          # 挂 DDI + 转发 8100 + 拉起 WDA
curl 127.0.0.1:8100/status       # 确认 ready: true
```

> ⚠️ **WDA 同一时间只允许一个客户端持有 session**。跑用例时不要同时开
> `wda_recorder.py` 或 Uiautodev 的 iOS 设备页，否则会报 `invalid session id`。

环境变量：`DANA_RID`（默认 1101229，即设备所在房间）、`DANA_UI_RECIPIENT`（默认 1002@qq.com）、
`DANA_UI_RECIPIENT_SEAT`（默认 5）。

用例默认要求手机**已经在一个房间内**（进房依赖登录态，暂时交给人工或后续接接口进房）。

## 运行

```bash
cd ui_tests
../.venv/bin/python -m pytest cases -v                     # 只读用例
DANA_UI_WRITE=1 ../.venv/bin/python -m pytest cases -v     # 含写操作（上麦/送礼）
```

| 用例 | 类型 | 说明 |
|---|---|---|
| `test_in_room` | 只读 | 房间已进入、房间名可读 |
| `test_seat_grid_filled` | 只读 | 麦位网格完整（≥20 个座位） |
| `test_gift_panel_opens` | 只读 | 礼物面板可打开，礼物带名称和价格 |
| `test_move_to_mic` | 写 | 点空麦位 → Move to mic，座位被用户头像替换 |
| `test_send_gift` | 写 | 双轨断言：UI 金币精确减少 + 接口侧收礼人魅力值（`soundList[].rank`）精确增加 |

## 已知限制（重要）

**App 大量控件没有 accessibility label**，这是当前 UI 自动化最大的成本来源：

- 麦位是 `Image name="1..30"`，只能靠座位号定位
- 底部栏图标（消息/表情/麦克风/礼物/更多）、礼物面板的 `Send`、`Scrim` 遮罩
  都没有 name，只能用坐标（`pages/room_page.py` 的 `COORDS`，实测于 iPhone 7 375×667）
- 有 label 的部分反而很好用：麦位操作表 `Move to mic` / `Invite to mic` /
  `Mute the mic` / `Lock mic`、礼物名 `Small Trophy\n1000`、房间工具面板
  `Lucky Bag` / `Lucky Wheel` / `Egg Pop` 等

建议向客户端提需求：给底部栏按钮、送礼 Send、遮罩补 `accessibilityLabel`，
补完后这些坐标可以全部替换成 XPath，用例在换机型/换分辨率时也不会挂。

## 写新用例的套路

1. 先在页面上手动走一遍，用 `driver.elements_with_rects()` 看元素有没有 name
2. 有 name → 在 Page Object 里加 XPath；没 name → 量坐标并注释为什么
3. 用例里写业务语义（上麦/送礼/断言状态），不写坐标
4. 会改变设备状态的用例加 `@write_only`

## 坑（踩过的）

| 坑 | 症状 | 规避 |
|---|---|---|
| **同账号并发登录互踢**（踩了两次） | 用接口登录设备上正在用的账号，手机立刻被踢回登录页 | 统一从 `helpers/api.py` 的 `api_client()` 拿客户端；登录 `1001@qq.com` 会直接抛 `DeviceAccountError` |
| WDA 单会话 | 录制器/用例同时开会 `invalid session id` | 同一时间只跑一个 WDA 客户端 |
| 弹层挡住房间名 | 夹具误判“不在房间” | `dismiss_overlays()` 先收弹层 |
| 控件 name 带尾随空格 | 精确 XPath 匹配不到（如 `Cancel `） | 用 `contains(@name,"...")` |
| 无 accessibility label | 底部栏、Send、遮罩只能按坐标 | 坐标集中在 `COORDS`，并推动客户端补 label |
| 麦位操作表文案会变 | 在麦上时是 `Move to mic`，不在麦上是 `On mic` | 两者都匹配（`MIC_UP_LABELS`） |
| 送礼必须先有收礼人 | 自己单独在房时 Send 静默禁用，无报错 | `recipient` 夹具先用接口把 1002 送上麦 |
