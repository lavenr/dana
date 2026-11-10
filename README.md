# Dana 测试仓库

从 OpenClaw 迁移过来并重新规划的测试工程。一个仓库，按测试类型分目录。

## 目录结构

| 目录 | 内容 | 状态 |
|---|---|---|
| `api_tests/` | 接口自动化（pytest + YAML 数据驱动） | ✅ 已迁入，静态验证通过 |
| `ui_tests/` | App UI 自动化（uiautomator2） | ⏳ 待迁（源：`~/.openclaw-autoclaw/workspace/chat-app-automation/`） |
| `jmeter/` | 性能/并发脚本（.jmx） | ⏳ 待迁（源：`~/Downloads/项目工作文档集合/jmeter脚本`、`jmeter_data`，**有 7 对重名**） |
| `scripts/` | 独立工具脚本（上麦保活、送礼、补币、退款、日志分析、薪资校验） | ✅ 已迁入 20 个文件，见 [scripts/README.md](scripts/README.md) |
| `docs/` | 测试方案、盘点记录、排查手册 | 编写中 |

## 快速开始

```bash
# 依赖已在仓库根目录的 .venv 中装好
cd api_tests

# 只收集用例，不连环境（当前环境 192.168.0.233 不可达时也能跑）
../.venv/bin/python -m pytest --collect-only -q

# 连上测试环境后执行
DANA_EMAIL=xxx@qq.com DANA_CODE=123456 ../.venv/bin/python -m pytest -m smoke
```

环境参数全部集中在 `api_tests/config.py`，支持 `DANA_*` 环境变量覆盖。

## 当前状态

- 用例规模：**118 个**（YAML 驱动 41 + 手写 pytest 39 + 遗留模块 38）
- 收集状态：0 错误
- 已知问题与重构建议：见 [`docs/01-迁移盘点与问题清单.md`](docs/01-迁移盘点与问题清单.md)

## 注意

- 原 OpenClaw 目录（`~/.openclaw-autoclaw/workspace/`）**未做任何修改**，迁移是复制不是移动，可随时回退。
- 测试环境 `http://192.168.0.233:9000` 目前从本机不可达，执行类验证需在能访问内网的网络下进行。
