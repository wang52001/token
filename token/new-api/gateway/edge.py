#!/usr/bin/env python3
"""gateway/edge.py - 云上单端口入口（Koyeb/Render 免费档只有一个公开端口）

按 Host 头把请求分流到两端各自的独立处理栈：
  Host == ADMIN_DOMAIN → admin_side（管理面）
  其余一切 Host        → user_side（对外售卖面）

安全原则：默认分支永远是用户端——管理面只在精确匹配管理域名时出现，
宁可错放用户端也不向未知 Host 暴露管理面。

── /api/status 为什么由网关自己应答（2026-09-20 事故的根因）──
云平台的健康检查打的就是 healthCheckPath（Render 这里是 /api/status），
而本部署的上游 new-api 连的是跨区 Neon（新加坡→us-east-2，单条元数据查询
~200ms），冷启动还要跑 6~9 分钟全库 GORM 迁移。此前 /api/status 一律转发上游，
健康检查便经常性拿到 EOF/超时：

    server_failed {"unhealthy":"Get \"http://10.26.x.x:10000/api/status\": EOF"}

Render 随即判实例不健康、杀容器重启 —— 于是部署 update_failed、全站不可用，
new-api 永远跑不完那 6~9 分钟的迁移（跑完就被重启）。

对策：网关本地缓存上游 /api/status 的响应并直接应答，
    · 命中缓存(<120s) → 原样返回真实内容
    · 无缓存/过期     → 返回 200 占位（健康检查只需要 2xx），后台异步刷新
健康检查因此不再依赖上游，实例不会被误杀；内容 30 秒内自动追平上游。

本地开发仍用 run.py 双端口模式；本文件只在容器/云上使用。
"""

import json
import os
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import config  # noqa: F401  （两端 services 导入时读取同一配置）
import payment_store
import policy_store
from user_side.controllers import UserSideHandler
from admin_side.controllers import AdminSideHandler

USER_DOMAIN = os.environ.get('USER_DOMAIN', 'new-api.jdhsf.top').lower()
ADMIN_DOMAIN = os.environ.get('ADMIN_DOMAIN', 'new-api-admin.jdhsf.top').lower()
LISTEN_PORT = int(os.environ.get('PORT', '3001'))

# ── /api/status 本地缓存 ────────────────────────────────────────────
STATUS_TTL = 120          # 秒。缓存新鲜度上限，超时后仍可用但会触发后台刷新
STATUS_REFRESH_EVERY = 20  # 秒。后台刷新线程轮询间隔
_status_cache = {'ts': 0, 'body': b''}
_status_lock = threading.Lock()


def _fetch_upstream_status():
    """从上游抓一次 /api/status（明文 JSON，不带 Accept-Encoding）。"""
    url = f'http://{config.UPSTREAM_HOST}:{config.UPSTREAM_PORT}/api/status'
    req = urllib.request.Request(url, headers={'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=3) as r:
            return r.read()
    except Exception:
        return None


def _refresh_status_now():
    body = _fetch_upstream_status()
    if body:
        with _status_lock:
            _status_cache['body'] = body
            _status_cache['ts'] = time.time()
        return True
    return False


def _refresh_status_loop():
    policy_bootstrapped = False
    while True:
        try:
            with _status_lock:
                age = time.time() - _status_cache['ts']
            if age > 30:
                if _refresh_status_now() and not policy_bootstrapped:
                    policy_bootstrapped = policy_store.bootstrap_real_prices_from_upstream()
            elif not policy_bootstrapped:
                policy_bootstrapped = policy_store.bootstrap_real_prices_from_upstream()
        except Exception:
            pass
        time.sleep(STATUS_REFRESH_EVERY)


def _status_body(host):
    """取要应答的 /api/status 内容：有缓存优先用缓存，并按访问端钉 server_address。"""
    with _status_lock:
        body = _status_cache['body']
        fresh = (time.time() - _status_cache['ts']) <= STATUS_TTL
    if not body:
        return None
    origin = config.ADMIN_PUBLIC_ORIGIN if host == ADMIN_DOMAIN \
        else config.USER_PUBLIC_ORIGIN
    try:
        data = json.loads(body)
        if isinstance(data.get('data'), dict):
            data['data']['server_address'] = origin
            return json.dumps(data, ensure_ascii=False).encode('utf-8')
    except Exception:
        pass
    return body if fresh else None


class EdgeHandler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'nginx'      # 不向外界暴露网关实现
    sys_version = ''

    def _dispatch(self):
        bare = self.path.split('?', 1)[0]

        if bare == '/healthz':
            self._send_json(200, {'status': 'ok'})
            return

        if bare == '/api/status':
            # 健康检查/前端状态：本地应答，绝不因上游慢/挂而影响本实例健康判定
            host = (self.headers.get('Host') or '').split(':', 1)[0].lower()
            body = _status_body(host)
            if body is None:
                origin = config.ADMIN_PUBLIC_ORIGIN if host == ADMIN_DOMAIN \
                    else config.USER_PUBLIC_ORIGIN
                body = json.dumps({
                    'success': True,
                    'message': 'upstream warming up',
                    'data': {'server_address': origin},
                }, ensure_ascii=False).encode('utf-8')
            self._send_raw(200, body)
            return

        try:
            host = (self.headers.get('Host') or '').split(':', 1)[0].lower()
            if host == ADMIN_DOMAIN:
                AdminSideHandler._dispatch(self)
                if self.command in ('PUT', 'POST') and bare.startswith('/api/option'):
                    threading.Thread(target=_refresh_status_now, daemon=True).start()
            else:
                UserSideHandler._dispatch(self)
        except Exception:
            # 两端 services 里任何未捕获异常都会让连接直接断掉，
            # 外部只看到平台层的 502/EOF（排查时极度费时）。这里兜住并落盘。
            import traceback
            tb = traceback.format_exc()
            try:
                print('[edge] DISPATCH EXCEPTION\n' + tb, flush=True)
            except Exception:
                pass
            try:
                with open('/tmp/edge.err', 'a') as _f:
                    _f.write(tb + '\n' + '-' * 60 + '\n')
            except Exception:
                pass
            try:
                self._send_json(500, {'error': {'message': 'gateway internal error'}})
            except Exception:
                pass

    def _send_json(self, status, obj):
        self._send_raw(status, json.dumps(obj, ensure_ascii=False).encode('utf-8'))

    def _send_raw(self, status, body):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = _dispatch
    do_POST = _dispatch
    do_PUT = _dispatch
    do_DELETE = _dispatch
    do_PATCH = _dispatch
    do_OPTIONS = _dispatch

    def log_message(self, fmt, *args):
        pass  # 访问日志统一走两端各自的 services.log


def main():
    payment_store.start_watcher()
    threading.Thread(target=_refresh_status_loop, daemon=True,
                     name='status-cache').start()

    srv = ThreadingHTTPServer(('0.0.0.0', LISTEN_PORT), EdgeHandler)
    srv.daemon_threads = True
    print(f'[edge] listening on 0.0.0.0:{LISTEN_PORT} '
          f'(user=* admin={ADMIN_DOMAIN})', flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.shutdown()


if __name__ == '__main__':
    sys.exit(main())
