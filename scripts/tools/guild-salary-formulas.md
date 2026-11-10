# 公会半月结薪资系统 — 业务理解 & 公式手册

> 本文档沉淀自 2026-07-21 ~ 2026-07-22 的对话分析过程。  
> 用于日常参考、新人上手、脚本扩展。

---

## 1. 业务模型

```
BD（商务拓展）
  └─ 邀请公会长组建团队，从公会抽取提成
       └─ 公会长（Guild Master）
            ├─ 邀请用户成为主播，从主播礼物流水按档位抽取提成
            ├─ 自己也可以是一位主播（有 danaId，出现在公会 list 里）
            └─ 在 App 端有公会后台查看每日数据
                 └─ 主播（Anchor）
                       └─ 在语聊房收礼物获得钻石（cleanCoin），按档位兑换美金
```

三层角色关系：

| 角色 | 收入来源 | 查看数据的接口 |
|---|---|---|
| BD | 公会抽成 | `getGuildSalaryTotalHalfMonth`（客户端）+ `getBdDataPage`（管理后台） |
| 公会长 | 主播提成 + 自己作为主播的钻石薪资 | `getGuildPage`（客户端）+ `half-month-guild/salary`（管理后台） |
| 主播 | 钻石薪资 | `getGuildPage` list 中的一行 + `half-month-guild/memberSalary`（管理后台） |

---

## 2. 接口总览

### 2.1 接口清单

| # | 接口 | 方法 | 域名 | 用途 |
|---|---|---|---|---|
| 1 | `getMasterSalaryConfigByMonth/halfMonth/{day}` | GET | 192.168.0.233:9000 | 公会长提成档位表 |
| 2 | `getGuildCoinSalaryConfigs/halfMonth/{day}` | GET | 192.168.0.233:9000 | 主播钻石薪资档位表 |
| 3 | `getGuildPage/halfMonth/{guildId}/{day}/{userId}` | GET | 192.168.0.233:9000 | **单公会全部数据**（核心接口） |
| 4 | `getGuildSalaryTotalHalfMonth` | POST | 192.168.0.233:9000 | BD 旗下所有公会汇总 |
| 5 | `getGuildSalaryListHalfMonth` | POST | 192.168.0.233:9000 | BD 旗下每个公会的明细 |
| 6 | `half-month-guild/salary` | GET | test-admin.danachatapp.com | 管理后台 — 公会长薪资 |
| 7 | `half-month-guild/memberSalary` | GET | test-admin.danachatapp.com | 管理后台 — 主播薪资 |
| 8 | `bd/getBdDataPage` | GET | test-admin.danachatapp.com | 管理后台 — BD 数据页 |

### 2.2 请求头

| 目标 | 关键 Header | 说明 |
|---|---|---|
| 公会中心 + BD 中心 | `H5Token: <你的token>` | 同一套 header，`Host: 192.168.0.233:9000` |
| 管理后台 | `Authorization: Bearer <你的token>` | 另一套 header，`Host: test-admin.danachatapp.com` |

### 2.3 半月参数规则

| 场景 | 参数值 | 说明 |
|---|---|---|
| 上半月 | `20260701` ~ `20260714` | 代表 1-15 号 |
| 下半月 | `20260716` ~ `20260731` | 代表 16-31 号 |
| 管理后台 month | 当月最后一天 | 如 `20260731` |

---

## 3. 档位匹配规则

### 3.1 核心规则

> 在档位表中找 `flowTotal ≤ 输入值` 的**最大**一级，取对应的 `salary`。

两份档位表：

- **主播钻石档位**（`getGuildCoinSalaryConfigs`）：`cleanCoin ÷ 100` → `salary`（主播钻石薪资美金）
- **会长提成档位**（`getMasterSalaryConfigByMonth`）：`giftFlowTotal ÷ 100` → `salary`（会长提成美金）

### 3.2 档位表数据（27 级）

| id | flowTotal | 主播 salary ($) | 会长 salary ($) |
|---|---|---|---|
| 1 | 75,000 | 2.0 | 0.5 |
| 2 | 150,000 | 4.0 | 1.0 |
| 3 | 220,000 | 5.5 | 2.0 |
| 4 | 400,000 | 9.5 | 3.0 |
| 5 | 700,000 | 16.5 | 5.0 |
| 6 | 1,100,000 | 26.0 | 7.0 |
| 7 | 1,600,000 | 37.0 | 10.0 |
| 8 | 2,400,000 | 56.0 | 15.0 |
| 9 | 3,600,000 | 84.0 | 22.0 |
| 10 | 5,000,000 | 118.0 | 31.0 |
| 11 | 6,800,000 | 160.0 | 43.0 |
| 12 | 8,600,000 | 203.0 | 55.0 |
| 13 | 12,000,000 | 282.0 | 75.0 |
| 14 | 16,000,000 | 376.0 | 100.0 |
| 15 | 22,000,000 | 517.0 | 137.0 |
| 16 | 32,000,000 | 752.0 | 204.0 |
| 17 | 44,000,000 | 1,036.0 | 275.0 |
| 18 | 58,000,000 | 1,370.0 | 365.0 |
| 19 | 72,000,000 | 1,702.0 | 450.0 |
| 20 | 90,000,000 | 2,120.0 | 570.0 |
| 21 | 120,000,000 | 2,850.0 | 750.0 |
| 22 | 160,000,000 | 3,825.0 | 1,025.0 |
| 23 | 236,000,000 | 5,665.0 | 1,470.0 |
| 24 | 400,000,000 | 9,200.0 | 2,400.0 |
| 25 | 600,000,000 | 13,500.0 | 3,500.0 |
| 26 | 800,000,000 | 17,950.0 | 4,550.0 |
| 27 | 1,000,000,000 | 22,400.0 | 5,600.0 |

### 3.3 匹配示例

以实际链路数据为例：

| 成员 | cleanCoin 原始 | ÷100 | 匹配 id | anchorCoinSalary |
|---|---|---|---|---|
| t86（公会长） | 4,068,900,000 | 40,689,000 | 16（≤32M 最大） | 752.0 |
| t89（主播） | 7,330,870,000 | 73,308,700 | 19（≤72M 最大） | 1702.0 |

| 成员 | giftFlowTotal 原始 | ÷100 | 匹配 id | masterDeduct |
|---|---|---|---|---|
| t86 | 4,428,900,000 | 44,289,000 | 17（≤44M 最大） | 275.0 |
| t89 | 8,010,870,000 | 80,108,700 | 19（≤72M 最大） | 450.0 |

> **注意**：公会中心接口返回的 `cleanCoin` 和 `giftFlowTotal` 是原始值（需 ÷100 后匹配），  
> 管理后台接口返回的 `cleanCoin` 和 `giftFlowTotal` **已经 ÷100**，直接匹配。

---

## 4. 完整计算公式

### 4.1 单主播字段

```
anchorCoinSalary     = 主播档位表[cleanCoin / 100]
masterDeduct         = 会长档位表[giftFlowTotal / 100]
totalAnchorCoinSalary = anchorCoinSalary + coinDollarAmount
```

`coinDollarAmount` = 已提现的钻石薪资美金（历史累计）。  
`totalAnchorCoinSalary` = 当前应发 + 历史已提 = 总钻石薪资记录。

### 4.2 公会整体（getGuildPage.main — 公会粒度）

```
公会长 = list 中 danaId == data.danaId 的成员
旗下主播 = list 中 danaId != data.danaId 的成员

masterSalary            = 公会长.anchorCoinSalary + debuctMasterTotal
anchorTotalSalary       = Σ 旗下主播.anchorCoinSalary（不含公会长）
totalSalary             = masterSalary + anchorTotalSalary
debuctMasterTotalOriginal = Σ 所有成员.masterDeduct
debuctMasterTotal       = commissionRemaining（剩余可提公会长提成）

关系：debuctMasterTotalOriginal = debuctMasterTotal + withdrawNumTotalDisplay
      总提成流水 = 剩余可提 + 已提
```

### 4.3 BD 中心（含公会长的汇总视角）

```
BD.anchorTotalSalary  = Σ 所有成员.anchorCoinSalary（含公会长）
BD.anchorSalaryTotal  = Σ 所有成员.totalAnchorCoinSalary
BD.debuctMasterTotal  = 公会中心.debuctMasterTotalOriginal
BD.totalSalary        = 公会中心.main.totalSalary

BD 汇总(getGuildSalaryTotalHalfMonth) 的各字段 = 
    BD 列表(getGuildSalaryListHalfMonth) 各公会对应字段求和
```

> ⚠️ `BD.anchorTotalSalary`（含公会长） ≠ `main.anchorTotalSalary`（仅旗下主播）

### 4.4 管理后台

**公会长薪资页（half-month-guild/salary）row：**

```
debuctAndGiftFlow = main.totalSalary              # 等同公会总薪资
anchorCoinSalary  = BD.anchorTotalSalary（含公会长）
debuctMasterTotal = main.debuctMasterTotalOriginal
coinSalaryTotal   = BD.anchorSalaryTotal
```

> row 的 `totalSalary`/`masterSalary` 是公会长粒度，与 main 的同名字段含义不同。

**主播薪资页（half-month-guild/memberSalary）单行：**

```
debuctAndGiftFlow = anchorCoinSalary + masterDeduct  # 单个主播的贡献
```

**主播薪资页 param 汇总行：**

```
debuctAndGiftFlow = main.totalSalary       # 公会总薪资
anchorCoinSalary  = Σ 所有人 anchorCoinSalary（含公会长）
masterDeduct      = Σ 所有人 masterDeduct
coinSalaryTotal   = Σ 所有人 totalAnchorCoinSalary
```

### 4.5 BD 管理后台数据页（bd/getBdDataPage）

```
总发薪资 halfMonthGuildSalaryTotal 
    = halfMonthGuildMemberWithdrawNumTotal（已提现钻石薪资 244）
    + halfMonthGuildWithdrawNumTotal（已提现公会长提成 450）
    + halfMonthGuildRealSalaryTotal（公会应发总薪资 2729）
    = 3423
```

---

## 5. 数据流向总图

```
                    ┌──────────────────┐
                    │   管理后台       │
                    │  test-admin      │
                    ├──────────────────┤
                    │ 公会薪资 page     │ ← getGuildPage.main
                    │ 主播薪资 page     │ ← getGuildPage.list
                    │ BD 数据 page     │ ← BD 中心汇总
                    └────────▲─────────┘
                             │
    ┌────────────┬───────────┴───────────┬──────────────┐
    │            │                       │              │
    ▼            ▼                       ▼              ▼
┌───────┐  ┌──────────┐          ┌───────────┐  ┌──────────┐
│档位表A │  │ 公会中心  │          │  BD 中心   │  │ BD 数据页 │
│会长提成│  │getGuild- │          │getGuild-  │  │(管理后台) │
│档位   │  │Page      │          │SalaryTotal│  │          │
│       │  │          │          │HalfMonth  │  │          │
└───────┘  └────┬─────┘          └─────┬─────┘  └──────────┘
                │                      │
┌───────┐       │  ┌──────────────┐    │
│档位表B │       ├──┤ main (公会粒度)│    │
│主播钻石│       │  └──────────────┘    │   getGuildSalary-
│档位   │       │  ┌──────────────┐    │   ListHalfMonth
│       │       ├──┤ salary       │    │  （列表 → 汇总）
└───────┘       │  └──────────────┘    │
                │  ┌──────────────┐    │
                └──┤ list (成员行) │    │
                   └──────────────┘    │
                    每个成员:           │
                    anchorCoinSalary───┘
                    masterDeduct
                    totalAnchorCoinSalary
```

---

## 6. 校验脚本使用说明

详见 `guild_salary_checker.py` 顶部 docstring。

```bash
# 快速使用（先在脚本顶部填 CONFIG_H5_TOKEN）
python3 guild_salary_checker.py --guild-id 432142651 --user-id 1101493 --half-month 20260716
```

---

*最后更新: 2026-07-22*
