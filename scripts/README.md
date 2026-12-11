# 独立脚本（第 4 批迁移）

> 迁移日期：2026-11-10
> 源目录：`~/Documents/社交项目/测试项目/`、`~/Downloads/项目工作文档集合/PY_TEST/`、`~/.openclaw-autoclaw/workspace/`、`~/Documents/`
> 原则：只复制不移动，源文件全部保持原样

共 **20 个文件**，按「业务脚本 / 通用工具 / 遗留」三类归档。

---

## dana/ — 业务脚本（测试环境专用）

全部直连内网 `192.168.0.233`，**需要内网可达**才能运行。除 `refund_api_test` 外均依赖 `requests`。

Redis 访问方式统一为**原始 socket 手写 RESP 协议**，不需要装 `redis` 库。

| 脚本 | 用途 | 关键参数 | 前置条件 |
|---|---|---|---|
| `room_seat_keeper.py` | 进房上麦保活。SCAN Redis 取前 N 个用户，进房+上麦+心跳；可选发房间公屏消息 | `--ruid 1101230` `--limit 2` `--duration 25` `--verbose` `--chat` `--chat-interval 60` `--chat-message "Good evening"` | Redis + 房间 |
| `room_gift_round_keeper.py` | 倒序分批取 token，每轮约 30 人上麦保活 1 分钟，麦上用户两两互送礼物，到点换下一批（批量造收礼记录） | `--ruid 1101230` `--batch-size 30` `--round-seconds 60` `--gift-id 61291` `--gift-num 1` `--max-rounds 0` | Redis + 房间 |
| `uid_seat_keeper.py` | 指定 UID 上麦保活（按脚本顶部 `UID_LIST`） | `--duration 25` `--dry-run` | Redis + 房间 |
| `room_gift_sender.py` | 麦上全员互送礼（`PROPID=61466` `GIFT_NUM=77`） | `--ruid 1101236` `--limit 1` `--dry-run` | 房间已有人上麦 |
| `room_gift_sender_propid61456.py` | 同上，参数不同（`PROPID=61456` `GIFT_NUM=1`）⚠️ 见下方说明 | 同上 | 同上 |
| `batch_gift.py` | 批量送礼：前 50 个用户各以自己的身份送一次 | `--limit 2` `--dry-run` | Redis |
| `gift_with_refill.py` | 送礼 + 自动补币编排（余额不足则调后台补 10000 再重试） | `--limit 3` `--dry-run` | Redis + `admin_token.txt` |
| `admin_grant_coin.py` | 管理后台批量赠送金币（治 `code=500299` 余额不足）。**不给 `--uids` 时自动取 Redis 全部有效 token 的 uid** | `--num 100000`（默认 Redis 全量）`--uids 1101744,1101859` `--uids-file failed.txt` `--dry-run` | `admin_token.txt` + Redis |
| `gift_config_concurrent.py` | 礼物配置接口并发测试（验证缓存变更瞬间是否会报错） | `--top 30` `--version 722` `--barrier-timeout 10` | Redis + 房间 |
| `batch_concern.py` | 批量关注 / 取关同一目标用户 | `--limit 5` `--dry-run` | Redis |
| `refund_api_test.py` | 退款接口 `POST /payment/payout/apply/test/refund/{orderNo}` | `DRY_RUN=1` | 仅标准库 urllib |
| `refund_api_test.sh` | 同上，Bash 版 | — | curl |

### `room_seat_keeper` 的公屏消息（`--chat`）

2026-11-23 新增。开启后，每个上麦用户会在自己的心跳线程里按固定间隔发一条房间公屏消息。

| 参数 | 默认值 | 说明 |
|---|---|---|
| `--chat` | 关闭 | 开启公屏发消息 |
| `--chat-interval` | `300` | 每个用户发一条的间隔（秒）；进房后先等一个间隔再发，避免刚进来就刷屏 |
| `--chat-message` | `Good evening` | 消息内容，支持 `{uid}` 占位（如 `"Good evening from {uid}"`） |

```bash
# 只保活，不发消息（行为与之前一致）
python3 room_seat_keeper.py --ruid 1101230

# 保活 + 每人每 60 秒发一条公屏
python3 room_seat_keeper.py --ruid 1101230 --chat --chat-interval 60

# 自定义文案，{uid} 会被替换成当前用户
python3 room_seat_keeper.py --ruid 1101230 --chat --chat-message "Good evening from {uid}"
```

**请求细节**（来自 `房间公屏发消息.har`）：

```
POST /api/v1/momentsmessage/userChat/checkMessageWord
{"messageType":2, "toUserId":"<房间号>:group", "message":"<文本>", "type":1}
→ data.result 是一段加密串
```

- `messageType=2` 表示房间公屏；`toUserId` 固定为 `"<ruid>:group"`
- 汇总里会多一行 `公屏消息 OK / 失败`

**⚠️ 两个注意事项**

1. **敏感词校验**：命中时返回 `code=600051`。实测 `Good evening`、`Nice room`、`测试公屏消息` 能过；
   `Hello`、`Hello everyone`、`Welcome to the room`、`123456` 会被判敏感词。
   脚本遇到 600051 只打 WARN 不中断，换 `--chat-message` 即可。
2. **这个接口只做敏感词校验，不是最终投递**。实测发送返回 200 后，
   房间的 `inRoom.chatMsgList` 仍为 0 条——真正的公屏投递走 IM 通道（需要 `result` 加密串）。
   如果目的是"让消息真的出现在公屏"，还需要 IM 协议支持，当前脚本只保证接口调通。

---

### ⚠️ 需要你确认：`room_gift_sender` 两个版本

同源文件，但**测试参数不同**，不是简单备份：

| 文件 | PROPID | GIFT_NUM | 示例 ruid |
|---|---|---|---|
| `room_gift_sender.py`（原 `room_gift_sender.py`） | 61466 | 77 | 1101236 |
| `room_gift_sender_propid61456.py`（原 `room_gift_sender_副本.py`） | 61456 | 1 | 1101239 |

两份都保留了（`副本` 这个命名在仓库里不合适，改成了带参数的描述性名字）。请确认哪份是当前在用的，确认后可以删掉另一份。

---

## tools/ — 通用工具

| 文件 | 用途 | 依赖 | 前置条件 |
|---|---|---|---|
| `log_analyzer.py` | 管理后台用户日志一键拉取 + 分析（输入 danaId 自动完成） | 仅标准库 | `dana_config.json` + `.dana_token.json` |
| `export_temp_token.py` | 从 ARDM 的 Redis 连接批量导出 `temp_token` 到 txt | **`redis`**（唯一需要 pip 装的） | 本机 ARDM 连接配置 |
| `guild_salary_checker.py` | 公会半月结薪资数据校验 | 仅标准库 | `token.conf`（三个 token） |
| `guild-salary-formulas.md` | 上面脚本配套的薪资计算公式说明 | — | — |

`guild_salary_checker.py` 用法：

```bash
python3 guild_salary_checker.py --guild-id 432142651 --user-id 1101493 --half-month 20260716
```

---

## legacy/ — 遗留 / 学习（保留归档，不再维护）

| 文件 | 说明 |
|---|---|
| `rooh登录流程.py` | ROOH 项目注册/登录流程（旧项目，`test-api.roohlive.com`） |
| `token_manager.py` | token 读写小工具（原 `token_manager.py` 与 `token_manager_副本.py` 内容完全相同，只留一份） |
| `test.py` | **不是测试**，是 dashscope LLM 调用 demo |
| `函数练习_答案.py`、`练习.py` | Python 语法练习，非测试资产 |

> 这几个是历史遗留，删掉也不影响测试能力。留在 `legacy/` 是为了不丢失上下文，你确认不需要后可以整目录删除。

---

## 配置文件（均不入库）

脚本依赖三个凭证文件，都在 `.gitignore` 中，**不要提交**：

| 文件 | 被谁引用 | 说明 |
|---|---|---|
| `dana_config.json` | `log_analyzer.py` | 账号 `username`/`password`/`clientId` |
| `.dana_token.json` | `log_analyzer.py` | 登录态 token 缓存 |
| `admin_token.txt` | `admin_grant_coin.py`、`gift_with_refill.py` | 管理后台 Bearer token |
| `token.conf` | `guild_salary_checker.py` | `MASTER_TOKEN`/`BD_TOKEN`/`ADMIN_TOKEN` |

已提供模板：`config.example.json`、`token.conf.example`。复制成正式文件名再填值。

---

## 迁移时做的处理

1. **剔除损坏文件**：`~/Documents/uid_seat_keeper.py`（19455 字节）是被脱敏流程改坏的副本，代码里有 5 处写死的 `[redacted]`，且 `TOKEN_KEY_PREFIX` 和 `PATH_IN_ROOM` 两个常量被粘成一行，无法运行。已改用完好的版本（`~/Documents/社交项目/测试项目/uid_seat_keeper.py`，19542 字节 / 456 行）。
2. **清空真实 Token**：`refund_api_test.py` 第 30 行原有一个 88 字符的真实 Base64 Token，已置空并加注释说明注入方式。
3. **排除凭证文件**：`dana_config.json`、`.dana_token.json`、`token.conf` 均未复制，改用模板。
4. **未迁移**：`~/Downloads/项目工作文档集合/PY_TEST/连接Redis.py` —— 学习笔记性质，且内含**明文 Redis 密码**和一台公网 IP（`8.209.70.6`），见下方安全提示。

## 🔴 安全提示

`~/Downloads/项目工作文档集合/PY_TEST/连接Redis.py` 第 57 行有明文密码：

```
password='<redacted>'  # 指向公网 8.209.70.6
```

这个密码已经以明文躺在磁盘上很久了，且指向公网地址。**建议轮换该 Redis 密码**。文件本身没迁进仓库。
