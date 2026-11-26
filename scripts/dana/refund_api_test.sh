#!/usr/bin/env bash
# refund_api_test.sh — 退款测试接口调用脚本（Bash 版，支持 DRY_RUN 试跑）
# =============================================================================
# 退款测试接口调用脚本
# 接口: POST /payment/payout/apply/test/refund/{orderNo}
# 用法:
#   ./refund_api_test.sh           # 真实发起请求
#   DRY_RUN=1 ./refund_api_test.sh # 只打印将执行的 curl 命令, 不真正请求
# =============================================================================
set -euo pipefail

# =============================================================================
# 可配置参数区 —— 按需修改这里的值即可
# =============================================================================

# 服务地址 + 退款路径 (退款单号直接拼在 URL 里)
BASE_URL="http://192.168.0.233:8088"
REFUND_PATH="/payment/payout/apply/test/refund/r1XBQM9CWrdN93r4rpzB"

# 请求头
USER_INFO="1101230%2C116724380944632386574%2C%2C%2C-1%2Cnull%2C1%2C-1"
LANGUAGE_CODE="en"
TOKEN=""            # 原请求中 Token 为空; 需要登录态时在这里填值
PLATFORM="iOS"

# 请求体 (JSON) 参数
TRANSACTION_ID="1"  # 要退款的交易 ID

# 调试开关: 1 = 只打印命令不发起请求; 0 = 真实请求
DRY_RUN="${DRY_RUN:-0}"

# =============================================================================
# 以下为请求组装逻辑, 一般无需修改
# =============================================================================

# 组装完整 URL: 地址 + 路径
URL="${BASE_URL}${REFUND_PATH}"

# 组装 JSON 请求体。用 printf 拼 JSON 而不是直接写死,
# 是为了让 TRANSACTION_ID 的修改只发生在一处。
BODY=$(printf '{\n "transactionId": "%s"\n}' "${TRANSACTION_ID}")

# 请求头数组。注意 "Token;" 是原请求的写法:
# curl 会把 "名称;" 解析成"发送一个名为 Token 的空头", 必须保留分号才能复现原请求。
HEADERS=(
  -H "User-Info: ${USER_INFO}"
  -H "languageCode: ${LANGUAGE_CODE}"
  -H "Token;"
  -H "platform: ${PLATFORM}"
  -H "Content-Type: application/json"
)

# DRY_RUN 模式: 打印将要执行的完整命令, 便于核对参数后再真正发起
if [ "${DRY_RUN}" = "1" ]; then
  echo "================ DRY RUN: 将执行以下命令 ================"
  echo "curl --location --request POST '${URL}' \\"
  for h in "${HEADERS[@]}"; do
    echo "  ${h} \\"
  done
  echo "  --data-raw '${BODY}'"
  echo "========================================================"
  exit 0
fi

# 真实请求。--location 跟随重定向, --request POST 显式指定方法,
# --data-raw 发送原始 JSON(不做 form 编码), 与原 curl 行为一致。
curl --location --request POST "${URL}" \
  "${HEADERS[@]}" \
  --data-raw "${BODY}"

echo # 输出末尾补一个换行, 避免响应与 shell 提示符粘在一起
