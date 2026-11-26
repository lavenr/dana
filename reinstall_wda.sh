#!/usr/bin/env bash
# reinstall_wda.sh — 免费签名到期后的一键重装 WDA
#
# 背景: 免费 Apple ID 签的 WDA 每 7 天过期，过期后 App 打不开、8100 无响应。
#       本脚本把「检查 → 打开 Sideloadly → 装好后自动拉起」串起来，你只需要在
#       Sideloadly 里点一次 Start。
#
# 用法:
#   ./reinstall_wda.sh              # 半自动：打开 Sideloadly 并引导，回车后自动拉起 WDA
#   ./reinstall_wda.sh --check      # 只检查签名是否还有效
#   ./reinstall_wda.sh --force      # 即使当前 WDA 正常也强制走一遍重装流程
#
# 全自动模式（可选，需要付费证书）:
#   把 p12 和 mobileprovision 放进 ~/wda-signing/ 目录，并安装 zsign，
#   脚本会自动用 zsign 重签，不需要开 Sideloadly：
#     ~/wda-signing/dev.p12  ~/wda-signing/dev.mobileprovision  密码放 P12_PASS 环境变量
#
# 依赖: ios(go-ios)、Sideloadly、加密后的 ipa（默认 ~/Downloads/WDA.ipa）

set -uo pipefail

IPA="${IPA:-${HOME}/Downloads/WDA.ipa}"
SIGN_DIR="${SIGN_DIR:-${HOME}/wda-signing}"
P12_PASS="${P12_PASS:-123456}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
START_SCRIPT="${SCRIPT_DIR}/start_wda.sh"
WORK_DIR="${WORK_DIR:-/tmp/wda-reinstall}"

info() { printf '  %s\n' "$*"; }
step() { printf '\n\033[1m%s\033[0m\n' "$*"; }
fail() { printf '✗ %s\n' "$*" >&2; exit 1; }

wda_ready() {
    curl -sS -m 3 "http://127.0.0.1:8100/status" 2>/dev/null | grep -q '"ready" *: *true'
}

device_present() {
    ios list 2>/dev/null | grep -q '"[0-9a-f]\{40\}'
}

check_state() {
    step "① 检查当前 WDA 状态"

    if wda_ready; then
        printf '✓ 签名有效，WDA 正在运行（无需重装）\n'
        return 0
    fi

    # 注意：WDA 没在跑 ≠ 签名过期。可能只是手机没插、或上次手动停掉了。
    # 签名是否有效只能靠“能不能把它拉起来”来判断。
    if ! device_present; then
        printf '？ 手机没有连上电脑，无法判断签名是否有效\n'
        printf '  插好数据线后再跑一次，或直接跑 ./start_wda.sh 验证\n'
        return 2
    fi

    if ! curl -sS -m 2 "http://127.0.0.1:${PORT:-8100}/status" >/dev/null 2>&1; then
        printf '？ WDA 未在运行（可能上次手动停掉了），暂不能断定签名过期\n'
        printf '  跑 ./start_wda.sh：能起来说明签名还有效，起不来才是真的过期\n'
        return 2
    fi

    printf '✗ WDA 有响应但不可用 —— 大概率签名已过期（每 7 天一次）\n'
    return 1
}

auto_sign() {
    # 付费证书全自动路径：zsign 重签，完全不需要 GUI
    local p12 prof
    p12=$(find "$SIGN_DIR" -name "*.p12" 2>/dev/null | head -1)
    prof=$(find "$SIGN_DIR" -name "*.mobileprovision" 2>/dev/null | head -1)
    [ -n "$p12" ] && [ -n "$prof" ] || return 1
    command -v zsign >/dev/null 2>&1 || return 1

    step "② 用 zsign 全自动重签"
    info "证书: $p12"
    info "描述文件: $prof"
    local out="${WORK_DIR}/WDA-resigned.ipa"
    mkdir -p "$WORK_DIR"
    zsign --pkey "$p12" --password "$P12_PASS" --prov "$prof" \
          --zip_level 7 --output "$out" "$IPA" \
        || fail "zsign 重签失败"
    info "重签完成: $out"
    SIG_IPA="$out"
}

manual_sign() {
    step "② 用 Sideloadly 重新签名（只点一次 Start）"
    [ -f "$IPA" ] || fail "找不到 ipa: $IPA（可用 IPA=/路径 ./reinstall_wda.sh 指定）"

    # 帮你把路径放剪贴板和 Finder，省得手找
    printf '%s' "$IPA" | pbcopy 2>/dev/null || true
    open -R "$IPA" 2>/dev/null || true
    open -a Sideloadly 2>/dev/null || open -a "/Applications/Sideloadly.app" 2>/dev/null \
        || fail "找不到 Sideloadly，请先安装"

    cat <<EOF

  已经帮你: 打开 Sideloadly、在 Finder 选中 ipa、路径也复制到剪贴板了。

  在 Sideloadly 里做三件事:
    1. 把 ${IPA} 拖进左上角 IPA 框（剪贴板里就是它的路径）
    2. Apple account 填能通过认证的那个号
    3. 点 Start，等它跑完（看到 ✅ Done 字样）

  装完后手机上如果提示"不受信任的开发者"，进
    设置 → 通用 → VPN与设备管理 → 信任即可。

EOF

    printf '  装好后按回车，我自动接着拉起 WDA … '
    read -r _ || true
    SIG_IPA="$IPA"
}

case "${1:-}" in
    --check) check_state; exit $? ;;   # 0=有效 1=过期 2=无法判断
    --force) FORCE=1 ;;
    "")      FORCE=0 ;;
    *)       fail "未知参数: $1（可用: --check / --force）" ;;
esac

printf '\033[1mWDA 重装流程\033[0m\n'
if [ "$FORCE" -eq 0 ]; then
    check_state && exit 0
else
    printf '\n① 已指定 --force，跳过状态检查\n'
fi

if auto_sign; then
    info "走全自动路径"
else
    manual_sign
fi

step "③ 安装到设备"
DEV_UDID="${UDID:-$(ios list 2>/dev/null | grep -o '"[0-9a-f]\{40\}' | head -1 | tr -d '"')}"
[ -n "$DEV_UDID" ] || fail "没有检测到设备"
if [ "$SIG_IPA" != "$IPA" ]; then
    ios install --path "$SIG_IPA" --udid="$DEV_UDID" 2>&1 | grep -o '"msg":"[^"]*"' | tail -2
else
    info "Sideloadly 已装好，跳过 install"
fi

step "④ 拉起 WDA 并验证"
[ -f "$START_SCRIPT" ] || fail "找不到 ${START_SCRIPT}（请和 start_wda.sh 放在同一目录）"
UDID="$DEV_UDID" LOG_DIR="${LOG_DIR:-${WORK_DIR}}" "${START_SCRIPT}" | tail -12

step "⑤ 结果"
if wda_ready; then
    printf '✓ 重装完成，WDA 已就绪\n'
    printf '  新的有效期: 约 7 天（下次 %s 前后到期）\n' "$(date -v+7d '+%Y-%m-%d')"
else
    printf '✗ WDA 仍未就绪，看日志: %s\n' "${LOG_DIR:-${WORK_DIR}}"
    exit 1
fi
