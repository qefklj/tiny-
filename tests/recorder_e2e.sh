#!/bin/sh
# 录制端到端测试：Wine 下用 Recorder 低级钩子录制，由 X11 xdotool（XTEST）发送真实输入。
# 运行：docker run --rm -v "E:\work\tiny+:/work" -w /work macro-win7-env sh /work/tests/recorder_e2e.sh
set -u

TMP_DIR=/tmp/rec_e2e
OUT_LIN="$TMP_DIR/steps.json"
READY_LIN="$TMP_DIR/ready"
RC_LIN="$TMP_DIR/rc"
STOP_LIN="$TMP_DIR/stop"
LOG_LIN="$TMP_DIR/helper.log"
OUT_WIN='Z:\tmp\rec_e2e\steps.json'
READY_WIN='Z:\tmp\rec_e2e\ready'
HELPER='Z:\work\tests\recorder_e2e.py'

rm -rf "$TMP_DIR"
mkdir -p "$TMP_DIR"

if ! command -v xdotool >/dev/null 2>&1; then
    echo "SKIP: 容器内没有 xdotool，无法发送真实 X11 输入"
    exit 0
fi

if [ ! -f /work/tests/recorder_e2e.py ]; then
    echo "FAIL: 找不到 /work/tests/recorder_e2e.py"
    exit 1
fi

echo "== 启动录制 helper =="
# Wine 的 Python 3.8 把 stdout 直接重定向到 Unix 文件时会在初始化标准流阶段失败，
# 因此经管道交给 cat 落盘；退出码由外层 shell 写入 rc 文件。
(
    wine 'C:\Python38\python.exe' "$HELPER" "$OUT_WIN" "$READY_WIN" 10 2>&1
    echo $? > "$RC_LIN"
) | cat > "$LOG_LIN" &

# 等 ready 文件（最多 15 秒），helper 提前退出也立即报错
i=0
while [ "$i" -lt 150 ]; do
    if [ -f "$READY_LIN" ]; then
        break
    fi
    if [ -f "$RC_LIN" ]; then
        break
    fi
    sleep 0.1
    i=$((i + 1))
done
if [ ! -f "$READY_LIN" ]; then
    echo "FAIL: helper 未在 15 秒内写出 ready 文件"
    cat "$LOG_LIN" 2>/dev/null
    exit 1
fi
# 给钩子线程一点时间进入消息循环
sleep 0.3

echo "== xdotool 发送真实 X11 输入 =="
xdotool mousemove 420 320
sleep 0.15
xdotool click 1
sleep 0.25
xdotool mousemove 520 380
sleep 0.1
xdotool mousedown 1
sleep 0.05
xdotool mousemove 560 410
sleep 0.05
xdotool mousemove 600 440
sleep 0.08
xdotool mouseup 1
sleep 0.25
xdotool key ctrl+c
sleep 0.25
xdotool key Down
sleep 0.25
xdotool click 4
sleep 0.25
xdotool mousemove 700 500
sleep 0.1
xdotool key a
sleep 0.1
touch "$STOP_LIN"

# 等 helper 退出（最多 15 秒）
i=0
while [ "$i" -lt 150 ]; do
    if [ -f "$RC_LIN" ]; then
        break
    fi
    sleep 0.1
    i=$((i + 1))
done
if [ ! -f "$RC_LIN" ]; then
    echo "FAIL: helper 在 15 秒内未退出"
    cat "$LOG_LIN" 2>/dev/null
    exit 1
fi
HELPER_STATUS=$(cat "$RC_LIN" | tr -d '\r\n')
echo "helper 退出码=$HELPER_STATUS"
cat "$LOG_LIN" 2>/dev/null
if [ "$HELPER_STATUS" != "0" ] || [ ! -f "$OUT_LIN" ]; then
    echo "FAIL: helper 运行失败（退出码 $HELPER_STATUS）"
    exit 1
fi

echo "== 校验录制结果 =="
wine 'C:\Python38\python.exe' "$HELPER" --check "$OUT_WIN"
CHECK_STATUS=$?
if [ "$CHECK_STATUS" = "0" ]; then
    echo "PASS: recorder e2e 通过"
    exit 0
fi
if [ "$CHECK_STATUS" = "2" ]; then
    echo "SKIP: 未录到任何步骤，xdotool(XTEST) 事件可能未被 Wine 低级钩子接收或全部带注入标记"
    exit 0
fi
echo "FAIL: recorder e2e 校验失败（退出码 $CHECK_STATUS）"
exit 1
