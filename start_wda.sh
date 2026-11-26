#!/usr/bin/env bash
# start_wda.sh — 一键启动 iOS 设备上的 WebDriverAgent（go-ios 方案）
#
# 用法:
#   ./start_wda.sh            # 挂载 DDI + 转发 8100 + 拉起 WDA，并等待就绪
#   ./start_wda.sh --stop     # 停止本脚本拉起的 WDA 和端口转发
#   ./start_wda.sh --status   # 只检查当前 WDA 是否可用
#
# 环境变量（一般不用改）:
#   UDID        指定设备，默认用当前连的第一台
#   WDA_BUNDLE  WDA 的 bundle id，Sideloadly 签名后会带 <TEAMID> 后缀
#   PORT        转发端口，默认 8100
#
# 注意: 免费 Apple ID 签名的 WDA 每 7 天过期，过期后需重新用 Sideloadly 签一次再装。

set -uo pipefail

UDID="${UDID:-934821120619771c070ec47cb5532484d66653dd}"
WDA_BUNDLE="${WDA_BUNDLE:-com.facebook.WebDriverAgentRunner.xctrunner.2SQBV5ZA8G}"
PORT="${PORT:-8100}"
LOG_DIR="${LOG_DIR:-${HOME}/Library/Logs/wda}"
DDI_DIR="${HOME}/.local/share/go-ios/devimages"
FORWARD_PID="${LOG_DIR}/forward.pid"
WDA_PID="${LOG_DIR}/wda.pid"

mkdir -p "$LOG_DIR"

info() { printf '  %s\n' "$*"; }
fail() { printf '✗ %s\n' "$*" >&2; exit 1; }

port_listening() {
    lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1
}

wda_ready() {
    curl -sS -m 3 "http://127.0.0.1:${PORT}/status" 2>/dev/null | grep -q '"ready" *: *true'
}

do_status() {
    if wda_ready; then
        printf '✓ WDA 就绪 (http://127.0.0.1:%s/status)\n' "$PORT"
        curl -sS -m 5 "http://127.0.0.1:${PORT}/status" | sed -n '1,20p'
    else
        printf '✗ WDA 未就绪（端口 %s %s 监听）\n' "$PORT" \
            "$(port_listening && echo 正在 || echo 没有)"
    fi
}

do_stop() {
    for pf in "$WDA_PID" "$FORWARD_PID"; do
        if [ -f "$pf" ] && kill -0 "$(cat "$pf")" 2>/dev/null; then
            kill "$(cat "$pf")" 2>/dev/null
            info "已停止 $(basename "$pf" .pid) (pid $(cat "$pf"))"
        fi
        rm -f "$pf"
    done
    printf '✓ 已停止\n'
}

case "${1:-}" in
    --stop)   do_stop; exit 0 ;;
    --status) do_status; exit 0 ;;
    "")       ;;
    *)        fail "未知参数: $1（可用: --stop / --status）" ;;
esac

command -v ios >/dev/null 2>&1 || fail "找不到 ios 命令（go-ios 未安装或不在 PATH）"

printf '① 检查设备\n'
DEV_COUNT=$(ios list 2>/dev/null | grep -o '"deviceList":\[[^]]*\]' | grep -o '"[0-9a-f]\{40\}' | wc -l | tr -d ' ')
[ "$DEV_COUNT" -ge 1 ] || fail "没有检测到 iOS 设备，请插好数据线并解锁屏幕"
info "已连接 ${DEV_COUNT} 台设备，目标 ${UDID}"

printf '② 挂载 Developer Disk Image（重启后需要重新挂载）\n'
if ios image list --udid="$UDID" 2>&1 | grep -q '"image signature"'; then
    info "DDI 已挂载，跳过"
else
    ios image auto --udid="$UDID" --basedir="$DDI_DIR" 2>&1 | grep -o '"msg":"[^"]*"' | tail -2
    ios image list --udid="$UDID" 2>&1 | grep -q '"image signature"' \
        || fail "DDI 挂载失败，确认手机已解锁并信任本机"
    info "DDI 挂载成功"
fi

printf '③ 转发端口 %s\n' "$PORT"
if port_listening; then
    info "端口已被占用，复用现有转发"
else
    nohup ios forward --udid="$UDID" "$PORT" "$PORT" >"${LOG_DIR}/forward.log" 2>&1 &
    echo $! > "$FORWARD_PID"
    for _ in $(seq 1 20); do port_listening && break; sleep 0.5; done
    port_listening || fail "端口转发失败，见 ${LOG_DIR}/forward.log"
    info "转发就绪 (pid $(cat "$FORWARD_PID"))"
fi

printf '④ 拉起 WebDriverAgent\n'
if wda_ready; then
    info "WDA 已在运行，跳过"
else
    nohup ios runwda --udid="$UDID" \
        --bundleid="$WDA_BUNDLE" \
        --testrunnerbundleid="$WDA_BUNDLE" \
        --xctestconfig=WebDriverAgentRunner.xctest \
        --log-output="${LOG_DIR}/wda_device.log" \
        >"${LOG_DIR}/wda.log" 2>&1 &
    echo $! > "$WDA_PID"
    info "已拉起 (pid $(cat "$WDA_PID"))，等待就绪…"
    printf '  等待 WDA 启动'
    for _ in $(seq 1 30); do
        if wda_ready; then break; fi
        printf '.'
        sleep 2
    done
    printf '\n'
    wda_ready || fail "WDA 启动超时，看日志: ${LOG_DIR}/wda.log"
fi

printf '⑤ 验证\n'
do_status
printf '\n✓ 完成。Uiautodev 里把 WDA bundle id 填 %s\n' "$WDA_BUNDLE"
