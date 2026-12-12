"""gateway/user_side/conversation_log.py - 网关层对话内容记录

背景：new-api rc.35 的使用日志 content 字段恒空（line 验证 50 条全空），
用户在「使用日志」里看不到任何对话正文。网关本就经手 Codex↔上游的全量流量，
在这里落盘才是最真实的对话记录（且是改写前的原始 Codex 请求，含 tool 调用）。

职责：
  - request  ：记录客户端原始请求体（Codex 的 /v1/responses 原文 + tool 调用）
  - response ：记录模型回复正文（流式在 stream 处理器里逐片累积后合并）
  - 不记录 Authorization 等敏感请求头；不记录自助 API / SPA 流量
  - 环形内存缓冲（recent）供受 token 保护的查看端点回看

所有取值支持环境变量覆盖（与 config.py 一致）。
"""

import json
import os
import threading
import collections
import datetime

import config

# ── 可覆盖配置 ───────────────────────────────────────────────────────
LOG_FILE = os.environ.get(
    'CONVO_LOG_FILE',
    os.path.join(os.path.dirname(config.USER_LOG_FILE), 'conversation_log.jsonl'))
# 查看端点 token（强烈建议在 Render 环境变量里设一个强随机值覆盖此默认）
VIEWER_TOKEN = os.environ.get('CONVO_VIEW_TOKEN', 'c0nv0-9b2e-7d4f-aa11')
# 查看端点路径（用户端 :3001 上，仅本前缀 + 正确 token 可见）
VIEWER_PATH = os.environ.get('CONVO_VIEWER_PATH', '/__conversations')
# 单条记录请求/响应正文最大字符数（防止超大上下文撑爆文件）
MAX_CHARS = int(os.environ.get('CONVO_MAX_CHARS', '200000'))
# 内存环形缓冲条数（查看端点 recent 上限）
MAX_RECORDS = int(os.environ.get('CONVO_MAX_RECORDS', '300'))
# 落盘文件超过该体积后保留末尾 5MB（Render 实例文件系统 ephemeral，仅运行时累积）
_MAX_FILE_BYTES = 20 * 1024 * 1024

os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)

_lock = threading.Lock()
_buf = collections.deque(maxlen=MAX_RECORDS)
_cid = 0


def _now():
    return datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def _cap(s):
    if not isinstance(s, str):
        return ''
    if len(s) > MAX_CHARS:
        return s[:MAX_CHARS] + '\n…[truncated at %d chars]' % MAX_CHARS
    return s


def next_cid():
    global _cid
    with _lock:
        _cid += 1
        return _cid


def log_request(cid, method, path, model, request_text):
    _write({
        'cid': cid, 'phase': 'request', 'ts': _now(),
        'method': method, 'path': path, 'model': model or '',
        'request': _cap(request_text or ''),
    })


def log_response(cid, method, path, model, response_text):
    _write({
        'cid': cid, 'phase': 'response', 'ts': _now(),
        'method': method, 'path': path, 'model': model or '',
        'response': _cap(response_text or ''),
    })


def _write(rec):
    with _lock:
        _buf.append(rec)
    line = json.dumps(rec, ensure_ascii=False)
    try:
        with open(LOG_FILE, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
        if os.path.getsize(LOG_FILE) > _MAX_FILE_BYTES:
            _rotate()
    except Exception:
        pass


def _rotate():
    """保留文件末尾 5MB，避免无限增长。best-effort。"""
    try:
        size = os.path.getsize(LOG_FILE)
        with open(LOG_FILE, 'r', encoding='utf-8', errors='ignore') as f:
            f.seek(max(0, size - 5 * 1024 * 1024))
            tail = f.read()
        with open(LOG_FILE, 'w', encoding='utf-8') as f:
            f.write(tail)
    except Exception:
        pass


def recent(n=MAX_RECORDS):
    with _lock:
        return list(_buf)[-n:]


def serve_viewer(handler):
    """应答查看端点。模块级函数（接收 handler），兼容 edge.py 把 EdgeHandler
    实例当 self 调用 UserSideHandler._dispatch 的线上单端口模式——此时 self 上
    没有本方法，必须以函数形式传入 handler。"""
    from urllib.parse import urlparse, parse_qs
    q = parse_qs(urlparse(handler.path).query)
    token = (q.get('token') or [''])[0]
    if token != VIEWER_TOKEN:
        _respond(handler, 401, json.dumps({'error': 'unauthorized'}).encode('utf-8'),
                 'application/json; charset=utf-8')
        return
    try:
        n = int((q.get('n') or ['60'])[0])
    except Exception:
        n = 60
    recs = recent(n)
    if (q.get('format') or ['html'])[0] == 'json':
        _respond(handler, 200,
                 json.dumps({'data': recs}, ensure_ascii=False).encode('utf-8'),
                 'application/json; charset=utf-8')
        return
    _respond(handler, 200, render_html(recs).encode('utf-8'),
             'text/html; charset=utf-8')


def _respond(handler, status, body, ctype):
    handler.send_response(status)
    handler.send_header('Content-Type', ctype)
    handler.send_header('Content-Length', str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _pretty(obj):
    """尽量把 JSON 字符串美化；失败原样返回。"""
    if not isinstance(obj, str) or not obj.strip():
        return obj
    try:
        return json.dumps(json.loads(obj), ensure_ascii=False, indent=2)
    except Exception:
        return obj


def render_html(recs):
    """把 recent 记录渲染成可读 HTML（按 cid 配对 request/response）。"""
    groups = collections.OrderedDict()
    for r in recs:
        groups.setdefault(r.get('cid'), []).append(r)
    cards = []
    for cid, items in groups.items():
        req = next((i for i in items if i.get('phase') == 'request'), None)
        resp = next((i for i in items if i.get('phase') == 'response'), None)
        model = (req or resp or {}).get('model') or '-'
        ts = (req or resp or {}).get('ts') or ''
        req_html = _pretty(req.get('request')) if req else '(no request captured)'
        resp_html = _pretty(resp.get('response')) if resp else '(no response captured)'
        cards.append(
            '<div class="card">'
            '<div class="hd"><span class="cid">#%s</span>'
            '<span class="meta">%s · %s · %s</span></div>'
            '<div class="sec"><div class="lbl">▶ REQUEST（客户端原始）</div>'
            '<pre>%s</pre></div>'
            '<div class="sec"><div class="lbl">◀ RESPONSE（模型回复）</div>'
            '<pre>%s</pre></div>'
            '</div>' % (
                cid, ts, model, (req or {}).get('path', ''),
                _esc(req_html), _esc(resp_html)))
    body = ''.join(cards) if cards else '<p class="empty">暂无对话记录。</p>'
    return _PAGE % {'body': body, 'token': VIEWER_TOKEN, 'path': VIEWER_PATH}


def _esc(s):
    return (s or '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


_PAGE = """<!doctype html><html lang="zh"><head><meta charset="utf-8">
<title>网关对话记录</title>
<style>
* { box-sizing: border-box; }
body { font-family: -apple-system, "Segoe UI", Roboto, "PingFang SC", "Microsoft YaHei", sans-serif;
  margin: 0; background: #0f1115; color: #e6e6e6; }
.wrap { max-width: 980px; margin: 0 auto; padding: 24px 16px 80px; }
h1 { font-size: 18px; margin: 0 0 4px; }
.sub { color: #8a93a3; font-size: 13px; margin-bottom: 20px; }
.card { background: #171a21; border: 1px solid #262b36; border-radius: 10px;
  margin-bottom: 18px; overflow: hidden; }
.hd { display: flex; gap: 10px; align-items: baseline; padding: 10px 14px;
  background: #1d212b; border-bottom: 1px solid #262b36; }
.cid { font-weight: 700; color: #6ea8fe; }
.meta { color: #8a93a3; font-size: 12px; }
.sec { padding: 10px 14px; }
.sec + .sec { border-top: 1px solid #20242e; }
.lbl { color: #9aa4b2; font-size: 12px; margin-bottom: 6px; letter-spacing: .03em; }
pre { white-space: pre-wrap; word-break: break-word; margin: 0; font-size: 13px;
  line-height: 1.55; font-family: "SF Mono", Menlo, Consolas, monospace;
  max-height: 520px; overflow: auto; }
.empty { color: #8a93a3; }
.tip { color: #6b7280; font-size: 12px; margin-top: 6px; }
</style></head><body><div class="wrap">
<h1>网关对话记录（Conversation Log）</h1>
<div class="sub">路径 <code>%(path)s</code> · token <code>%(token)s</code> ·
仅记录经网关的 LLM 流量，不记录密钥头。刷新页面获取最新。</div>
%(body)s
</div></body></html>"""
