#!/bin/sh
# Render 单容器编排：new-api(127.0.0.1:3000 内部) + 双端隔离网关(0.0.0.0:$PORT 对外)
#
# 关键：new-api 会读环境变量 PORT（Render 注入的对外端口），必须显式把它的
# 内部端口改回 3000，否则它和网关抢同一个端口，流量会绕过网关直达管理面。
#
# 2026-09-20 稳定性改造（此前部署连续 update_failed、管理端全站 502）：
#   1) 网关当 PID 1 —— 容器生命跟随网关；new-api 改后台守护循环，崩溃自动拉起；
#   2) new-api 的输出用 >> 追加到文件，**不能管道给别的进程**：读端一挂，
#      new-api 写断管道会被 SIGPIPE 直接杀掉（Go 不忽略 fd 1/2 的 EPIPE）；
#   3) 健康检查路径 /api/status 改由网关本地缓存应答（见 edge.py），
#      不再转发上游 —— 否则上游跨区连 Neon 慢/冷启动迁移时健康检查拿不到 200，
#      Render 会判实例不健康反复杀容器，new-api 永远跑不完迁移。
cd /opt/gateway

while true; do
    echo "[start.sh] launching new-api" >> /tmp/new-api.log
    PORT=3000 \
      USER_SESSION_ACTIVE_LIMIT="${USER_SESSION_ACTIVE_LIMIT:-500}" \
      USER_SESSION_ISSUANCE_LIMIT="${USER_SESSION_ISSUANCE_LIMIT:-1000}" \
      USER_SESSION_ISSUANCE_WINDOW_SECONDS="${USER_SESSION_ISSUANCE_WINDOW_SECONDS:-86400}" \
      /new-api --port 3000 >> /tmp/new-api.log 2>&1
    echo "[start.sh] new-api exited rc=$? (137=OOMKILL 141=SIGPIPE)" >> /tmp/new-api.log
    sleep 3
done &

exec python3 edge.py >> /tmp/edge.out 2>&1
