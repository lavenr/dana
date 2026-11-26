---
name: code-convention
description: 本工作区代码文件规范：文件名一律用英文 snake_case，每个代码文件顶部必须有中文说明（模块 docstring 第一行「文件名 — 一句话说明」）。
---

# 代码文件命名与注释规范

## 一、文件命名：只用英文

**所有新建的代码文件必须用英文 `snake_case` 命名**，不用中文、不用空格、不用大写开头。

| 类型 | 规范 | 示例 |
|---|---|---|
| 业务模块 | `snake_case.py` | `http_client.py`、`room_session.py` |
| 测试文件 | `test_<模块>.py` | `test_p0_core.py`、`test_diwali.py` |
| 脚本 | `snake_case.py` | `selftest_domains.py` |
| 配置 | `snake_case.yaml` | `permission_matrix.yaml` |

### 为什么不用中文文件名

1. **Python 导入规范**：`import` 依赖合法标识符，中文文件只能用 `importlib` 动态加载，静态导入、IDE 跳转、重构、类型检查全部失效。
2. **工具链兼容**：pytest 收集、CI、打包、git hooks、Docker 挂载遇到非 ASCII 路径，在不同系统（尤其中文 Windows 的 GBK）容易乱码或报错。
3. **排查成本**：报错堆栈和日志里的中文路径会被转义成 `\u6392...`，定位问题更慢。

### 例外

`scripts/legacy/` 下已有的中文名文件（如 `rooh登录流程.py`）属于历史遗留，保持不动；
新文件一律不用中文名。若要做重命名，需单独确认，避免破坏外部引用。

## 二、文件头：必须有中文说明

每个代码文件顶部（支持 shebang 的放在 shebang 之后）必须有模块 docstring，**第一行固定格式**：

```
文件名 — 一句话说明这个文件是干嘛的
```

下面按需补充：用途、关键约定、运行方式、注意事项。

### 标准模板（业务模块）

```python
"""http_client.py — HTTP 传输层：一个账号一个客户端实例。

职责边界：
    只管"怎么把请求发出去、怎么把响应拆开"，不管业务语义。

核心约定：
    HTTP 200 ≠ 成功，必须看 body.code。
"""
```

### 标准模板（测试文件）

```python
"""test_diwali.py — 排灯节活动用例：积分 / 签到 / 抽奖 / 榜单。

活动只在 IN/BD/PK 开放，用 1004@qq.com（PK 区）作为活动账号。
写操作用例默认跳过，需 DANA_DIWALI_WRITE=1 开启。
"""
```

### 标准模板（包/空文件）

```python
# utils 包：存放通用辅助函数（构造请求头、断言封装等）。
```

> 纯包的 `__init__.py` 可以用单行 `#` 注释，不必写 docstring。

## 三、新增文件前先自查

1. 文件名是不是纯英文 `snake_case`？
2. 第一行 docstring 是不是 `文件名 — 一句话说明`？
3. 打开这个文件的人，不看代码能不能知道它是干什么的？

## 四、批量检查（可随时跑）

```bash
cd /Users/lavenr/DeepSeek && .venv/bin/python - <<'EOF'
import pathlib, re, ast
cjk = re.compile(r'[\u4e00-\u9fff]')
bad = []
for p in sorted(pathlib.Path(".").rglob("*.py")):
    if {".venv", "__pycache__", ".git"} & set(p.parts):
        continue
    src = p.read_text(encoding="utf-8", errors="ignore")
    if not cjk.search(src[:500]):
        bad.append(f"{p} — 缺中文说明")
        continue
    try:
        ast.parse(src)
    except SyntaxError as e:
        bad.append(f"{p} — 语法错误 {e}")
print("待处理：", len(bad))
for b in bad:
    print("  ", b)
EOF
```

非 Python 文件（`.yaml` / `.sh` / `.ini` / `.json`）同样要求顶部有中文注释说明用途。
