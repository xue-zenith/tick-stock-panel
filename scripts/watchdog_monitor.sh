#!/bin/bash
# Tick Stock Panel 崩溃自愈监控
# 由 launchd 每 30s 调用一次: 检查 3018 端口, 没监听就通过 launchd 拉起后端。
#
# TCC 说明 (2026-12-07): launchd 环境下本脚本无 ~/Desktop 访问权, 旧版直接
# >> 桌面文件报 Operation not permitted, nohup 拉起后端的重定向同样被拦,
# 端口僵死场景实际拉不起服务。现在诊断只走 stdout/stderr (launchd plist 的
# StandardOut/ErrorPath 持有已打开 fd, 可写), 重启走 launchctl kickstart,
# 由 launchd 用有授权的 tsp_start.sh 完成实际启动。
#
# 测试: TSP_WATCHDOG_PORT / TSP_WATCHDOG_PANEL_LABEL 可覆盖默认值,
# 例如指向死端口 + 不存在的标签验证重启路径, 无需动真实服务。

PORT="${TSP_WATCHDOG_PORT:-3018}"
PANEL_LABEL="${TSP_WATCHDOG_PANEL_LABEL:-com.tickstock.panel}"

# 端口在监听 = 服务正常, 无需动作
if lsof -nP -iTCP:"${PORT}" -sTCP:LISTEN > /dev/null 2>&1; then
    exit 0
fi

echo "[$(date '+%Y-%m-%d %H:%M:%S')] port ${PORT} not listening, kickstart ${PANEL_LABEL} ..."

launchctl kickstart -k "gui/$(id -u)/${PANEL_LABEL}"
rc=$?

# launchd ThrottleInterval=10s, 稍候再探一次端口记录恢复结果 (仍失败则下轮 30s 重试)
sleep 12
if lsof -nP -iTCP:"${PORT}" -sTCP:LISTEN > /dev/null 2>&1; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] port ${PORT} recovered (kickstart rc=${rc})"
else
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] port ${PORT} still down (kickstart rc=${rc})"
fi
exit 0
