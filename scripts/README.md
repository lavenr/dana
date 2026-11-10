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
| `room_seat_keeper.py` | 进房上麦保活。SCAN Redis 取前 N 个用户，进房+上麦+心跳 | `--ruid 1101230` `--limit 2` `--duration 25` `--verbose` | Redis + 房间 |
| `uid_seat_keeper.py` | 指定 UID 上麦保活（按脚本顶部 `UID_LIST`） | `--duration 25` `--dry-run` | Redis + 房间 |
| `room_gift_sender.py` | 麦上全员互送礼（`PROPID=61466` `GIFT_NUM=77`） | `--ruid 1101236` `--limit 1` `--dry-run` | 房间已有人上麦 |
| `room_gift_sender_propid61456.py` | 同上，参数不同（`PROPID=61456` `GIFT_NUM=1`）⚠️ 见下方说明 | 同上 | 同上 |
| `batch_gift.py` | 批量送礼：前 50 个用户各以自己的身份送一次 | `--limit 2` `--dry-run` | Redis |
| `gift_with_refill.py` | 送礼 + 自动补币编排（余额不足则调后台补 10000 再重试） | `--limit 3` `--dry-run` | Redis + `admin_token.txt` |
| `admin_grant_coin.py` | 管理后台批量赠送金币（治 `code=500299` 余额不足） | `--uids 1101744,1101859` `--uids-file failed.txt` `--num 100000` `--dry-run` | `admin_token.txt` |
| `gift_config_concurrent.py` | 礼物配置接口并发测试（验证缓存变更瞬间是否会报错） | `--top 30` `--version 722` `--barrier-timeout 10` | Redis + 房间 |
| `batch_concern.py` | 批量关注 / 取关同一目标用户 | `--limit 5` `--dry-run` | Redis |
| `refund_api_test.py` | 退款接口 `POST /payment/payout/apply/test/refund/{orderNo}` | `DRY_RUN=1` | 仅标准库 urllib |
| `refund_api_test.sh` | 同上，Bash 版 | — | curl |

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
