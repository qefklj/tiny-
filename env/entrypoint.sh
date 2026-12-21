#!/bin/sh
# 容器入口：启动 1920x1080 的 Xvfb 虚拟显示器与 openbox 窗口管理器，执行传入命令，退出前清理
Xvfb :99 -screen 0 1920x1080x24 -nolisten tcp >/tmp/xvfb.log 2>&1 &
XVFB_PID=$!
export DISPLAY=:99
sleep 0.5
openbox >/tmp/openbox.log 2>&1 &
sleep 0.3

"$@"
STATUS=$?

wineserver -k 2>/dev/null || true
kill "$XVFB_PID" 2>/dev/null || true
exit "$STATUS"
