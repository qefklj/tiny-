#!/bin/sh
# exe 启动烟测（容器内运行）：
#   1. 检查 /work/dist/tiny+.exe 存在；
#   2. 后台启动 wine /work/dist/tiny+.exe，轮询主窗口标题 tiny+（最多 30 s）；
#   3. 确认窗口出现、进程再存活至少 3 s；
#   4. 可选：用 xdotool 触发一次 Ctrl+Alt+F9 开始录制 / 再按一次停止，确认进程仍存活；
#   5. F1 帮助窗口烟测：激活主窗口后发 F1，轮询标题含“使用说明”的帮助窗口出现，
#      证明打包进 exe 的 manual.md 能加载（Wine 下优先 windowactivate 后发键，失败改用 --window）；
#   6. 清理进程；PASS 退出 0，失败打印诊断并退出非 0。
# 运行：docker run --rm -e LANG=C.UTF-8 -v "E:\work\tiny+:/work" -w /work macro-win7-env sh /work/tests/exe_smoke.sh
set -u

# xdotool 的 --name 正则匹配中文标题需要 UTF-8 locale，否则只能走宽松匹配
LC_ALL=C.UTF-8
export LC_ALL

EXE="/work/dist/tiny+.exe"
TITLE="tiny+"
# xdotool 的 --name 是正则，+ 是元字符，用字符类匹配字面量 +
TITLE_REGEX='^tiny[+]$'
# pgrep -f 同样按正则匹配，用字符类避免 + 被当作量词
EXE_PATTERN='tiny[+]\.exe'
WAIT_SECONDS=30
ALIVE_SECONDS=3
HELP_SECONDS=10
TMP_DIR="/tmp/exe_smoke"
LOG_FILE="$TMP_DIR/app.log"
RC_FILE="$TMP_DIR/app.rc"

cleanup() {
    wineserver -k >/dev/null 2>&1 || true
    sleep 0.2
    for pid in $(pgrep -f "$EXE_PATTERN" 2>/dev/null); do
        kill "$pid" 2>/dev/null || true
    done
    if [ -n "${CAT_PID:-}" ]; then
        kill "$CAT_PID" 2>/dev/null || true
    fi
}
trap cleanup 0 1 2 15

now_ms() {
    value=$(date +%s%3N 2>/dev/null)
    case "$value" in
        *N*|"")
            echo "$(( $(date +%s) * 1000 ))"
            ;;
        *)
            echo "$value"
            ;;
    esac
}

dump_diagnostics() {
    echo "---- 诊断信息 ----"
    echo "[相关进程]"
    ps aux | grep -i -E 'tiny[+]\.exe|wine' | grep -v grep || echo '(无相关进程)'
    echo "[xdotool 可见窗口列表]"
    if command -v xdotool >/dev/null 2>&1; then
        visible=$(xdotool search --onlyvisible --name "." 2>/dev/null)
        if [ -z "$visible" ]; then
            echo '(无可见窗口)'
        else
            for win in $visible; do
                name=$(xdotool getwindowname "$win" 2>/dev/null)
                geom=$(xdotool getwindowgeometry "$win" 2>/dev/null | tr '\n' ' ')
                echo "window=$win name=[$name] $geom"
            done
        fi
    else
        echo 'xdotool 不可用'
    fi
    echo "[xwininfo -root -tree]"
    if command -v xwininfo >/dev/null 2>&1; then
        xwininfo -root -tree 2>&1 | head -n 60
    else
        echo 'xwininfo 不可用（镜像未安装 x11-utils）'
    fi
    echo "[应用输出]"
    cat "$LOG_FILE" 2>/dev/null || echo '(无)'
    echo "---- 诊断结束 ----"
}

if ! command -v xdotool >/dev/null 2>&1; then
    echo "FAIL: 容器内没有 xdotool，无法探测窗口"
    exit 1
fi

if [ ! -f "$EXE" ]; then
    echo "FAIL: 找不到 $EXE，请先运行 pwsh env\\env.ps1 build-exe"
    exit 1
fi

mkdir -p "$TMP_DIR"
rm -f "$LOG_FILE" "$RC_FILE"

EXE_SIZE=$(wc -c < "$EXE" | tr -d ' ')
echo "exe: $EXE（$EXE_SIZE 字节）"
echo "DISPLAY=${DISPLAY:-未设置} wine=$(wine --version 2>/dev/null || echo 未知)"

# Wine 的 Python 3.8 把标准输出直接重定向到 Unix 文件时会在初始化标准流阶段失败，
# 因此经管道交给 cat 落盘（与 tests/recorder_e2e.sh 相同做法）。
start_ms=$(now_ms)
(
    wine "$EXE" 2>&1
    echo $? > "$RC_FILE"
) | cat > "$LOG_FILE" &
CAT_PID=$!

echo "== 等待窗口出现（最多 ${WAIT_SECONDS} 秒）=="
window_id=""
match_kind=""
while :; do
    elapsed=$(( $(now_ms) - start_ms ))
    if [ "$elapsed" -ge $((WAIT_SECONDS * 1000)) ]; then
        break
    fi
    if [ -f "$RC_FILE" ]; then
        echo "FAIL: tiny+.exe 在窗口出现前已退出，退出码=$(cat "$RC_FILE" | tr -d '\r\n')"
        dump_diagnostics
        exit 1
    fi
    window_id=$(xdotool search --name "$TITLE_REGEX" 2>/dev/null | head -n 1)
    if [ -n "$window_id" ]; then
        match_kind="标题正则匹配"
        break
    fi
    # 严格匹配失败时先按窗口名精确比较，再放宽为所有可见窗口，过滤 Wine/openbox 的辅助窗口
    for candidate in $(xdotool search --onlyvisible --name "." 2>/dev/null); do
        name=$(xdotool getwindowname "$candidate" 2>/dev/null)
        if [ "$name" = "$TITLE" ]; then
            window_id="$candidate"
            match_kind="标题精确匹配"
            break
        fi
    done
    if [ -n "$window_id" ]; then
        break
    fi
    for candidate in $(xdotool search --onlyvisible --name "." 2>/dev/null); do
        name=$(xdotool getwindowname "$candidate" 2>/dev/null)
        case "$name" in
            ""|"Default IME"|"MSCTFIME UI"|"wine"|"Program Manager"|"openbox")
                continue
                ;;
        esac
        window_id="$candidate"
        match_kind="宽松匹配"
        break
    done
    if [ -n "$window_id" ]; then
        break
    fi
    sleep 0.2
done

if [ -z "$window_id" ]; then
    echo "FAIL: ${WAIT_SECONDS} 秒内未找到窗口"
    dump_diagnostics
    exit 1
fi

window_ms=$(( $(now_ms) - start_ms ))
window_name=$(xdotool getwindowname "$window_id" 2>/dev/null)
window_geom=$(xdotool getwindowgeometry "$window_id" 2>/dev/null | tr '\n' ' ')
echo "PASS: 窗口已出现 id=$window_id 标题=[$window_name] 匹配方式=${match_kind} 耗时=${window_ms} ms"
echo "窗口几何：$window_geom"

echo "== 存活检查（窗口出现后至少 ${ALIVE_SECONDS} 秒）=="
alive_start=$(now_ms)
while :; do
    elapsed=$(( $(now_ms) - alive_start ))
    if [ "$elapsed" -ge $((ALIVE_SECONDS * 1000)) ]; then
        break
    fi
    if [ -f "$RC_FILE" ]; then
        echo "FAIL: tiny+.exe 在存活检查期间退出，退出码=$(cat "$RC_FILE" | tr -d '\r\n')"
        dump_diagnostics
        exit 1
    fi
    if ! pgrep -f "$EXE_PATTERN" >/dev/null 2>&1; then
        echo "FAIL: 存活检查期间找不到 tiny+.exe 进程"
        dump_diagnostics
        exit 1
    fi
    sleep 0.2
done
if [ -f "$RC_FILE" ] || ! pgrep -f "$EXE_PATTERN" >/dev/null 2>&1; then
    echo "FAIL: 进程未存活满 ${ALIVE_SECONDS} 秒"
    dump_diagnostics
    exit 1
fi
if [ -z "$(xdotool getwindowname "$window_id" 2>/dev/null)" ]; then
    echo "FAIL: 窗口在存活检查期间消失"
    dump_diagnostics
    exit 1
fi
echo "PASS: 进程存活 ${ALIVE_SECONDS} 秒以上，窗口保持存在"

echo "== 录制热键存活烟测（Ctrl+Alt+F9 开始 / 停止）=="
xdotool key ctrl+alt+F9
sleep 0.6
# 在空白桌面区域点击一次：若录制热键生效，会走一遍钩子录制流程；不生效也无副作用
xdotool mousemove 900 700
sleep 0.1
xdotool click 1
sleep 0.4
xdotool key ctrl+alt+F9
sleep 1.0
if [ -f "$RC_FILE" ] || ! pgrep -f "$EXE_PATTERN" >/dev/null 2>&1; then
    echo "FAIL: 触发录制热键后 tiny+.exe 退出或崩溃（退出码=$(cat "$RC_FILE" 2>/dev/null | tr -d '\r\n')）"
    dump_diagnostics
    exit 1
fi
if [ -z "$(xdotool getwindowname "$window_id" 2>/dev/null)" ]; then
    echo "FAIL: 触发录制热键后主窗口消失"
    dump_diagnostics
    exit 1
fi
echo "PASS: 触发录制热键后进程仍存活，主窗口仍在"

echo "== F1 帮助窗口烟测（最多 ${HELP_SECONDS} 秒）=="
help_start=$(now_ms)
help_window_id=""
poll_help_window() {
    # $1：从 help_start 起算的截止毫秒数
    while :; do
        help_window_id=$(xdotool search --name "使用说明" 2>/dev/null | head -n 1)
        if [ -n "$help_window_id" ]; then
            return 0
        fi
        if [ "$(( $(now_ms) - help_start ))" -ge "$1" ]; then
            return 1
        fi
        sleep 0.2
    done
}

# 第一次尝试：激活主窗口后发送 F1
activate_output=$(xdotool windowactivate --sync "$window_id" 2>&1)
activate_status=$?
echo "尝试 1：windowactivate=${activate_status}${activate_output:+ 输出=[$activate_output]}，发送 F1"
if [ "$activate_status" -eq 0 ]; then
    xdotool key F1 2>&1 || true
else
    # 激活失败时直接向窗口发送 F1
    xdotool key --window "$window_id" F1 2>&1 || true
fi
if ! poll_help_window $((HELP_SECONDS * 1000 / 2)); then
    # 第二次尝试：直接向主窗口投递 F1
    echo "尝试 2：直接向窗口 $window_id 发送 F1（xdotool key --window）"
    xdotool key --window "$window_id" F1 2>&1 || true
    poll_help_window $((HELP_SECONDS * 1000)) || true
fi

if [ -z "$help_window_id" ]; then
    echo "FAIL: ${HELP_SECONDS} 秒内未出现标题含“使用说明”的帮助窗口（F1 未生效，可能存在焦点/激活问题）"
    dump_diagnostics
    exit 1
fi

help_ms=$(( $(now_ms) - help_start ))
help_name=$(xdotool getwindowname "$help_window_id" 2>/dev/null)
help_geom=$(xdotool getwindowgeometry "$help_window_id" 2>/dev/null | tr '\n' ' ')
echo "PASS: F1 帮助窗口已出现 id=$help_window_id 标题=[$help_name] 耗时=${help_ms} ms"
echo "帮助窗口几何：$help_geom"
if [ -f "$RC_FILE" ] || ! pgrep -f "$EXE_PATTERN" >/dev/null 2>&1; then
    echo "FAIL: 打开帮助窗口后 tiny+.exe 退出或崩溃（退出码=$(cat "$RC_FILE" 2>/dev/null | tr -d '\r\n')）"
    dump_diagnostics
    exit 1
fi

echo "== 清理进程 =="
cleanup
trap - 0 1 2 15
echo "PASS: exe 启动烟测通过"
exit 0
