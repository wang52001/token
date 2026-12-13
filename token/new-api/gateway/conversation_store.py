"""gateway/conversation_store.py - 网关层对话内容存储（纯数据层）

背景：new-api rc.35 的使用日志 content 字段恒空，管理员无法排查客户实际对话。
本模块仅负责存储与查询（不暴露任何用户端端点、无硬编码默认 token）：
  - user_side/services.py 写入原始请求与模型回复（不记录 Authorization 等密钥头）
  - admin_side/policy_panel.py 通过 /gw-admin/conversations（需管理员登录 role>=10）查阅
"""

import collections
import datetime
import json
import os
import threading

import config

LOG_FILE = os.environ.get(
    'CONVO_LOG_FILE',
    os.path.join(os.path.dirname(config.USER_LOG_FILE), 'conversation_log.jsonl'))
MAX_CHARS = int(os.environ.get('CONVO_MAX_CHARS', '200000'))
MAX_RECORDS = int(os.environ.get('CONVO_MAX_RECORDS', '300'))
_MAX_FILE_BYTES = 20 * 1024 * 1024

os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)

_lock = threading.Lock()
_buf = collections.deque(maxlen=MAX_RECORDS)
_cid = 0


_TZ_CN = datetime.timezone(datetime.timedelta(hours=8))


def _now():
    return datetime.datetime.now(_TZ_CN).strftime('%Y-%m-%d %H:%M:%S')


def _preload_existing():
    global _cid
    if not os.path.exists(LOG_FILE):
        return
    try:
        with open(LOG_FILE, 'r', encoding='utf-8', errors='ignore') as f:
            lines = collections.deque(f, maxlen=MAX_RECORDS)
        for ln in lines:
            ln = ln.strip()
            if not ln:
                continue
            try:
                rec = json.loads(ln)
            except Exception:
                continue
            if isinstance(rec, dict):
                _buf.append(rec)
                c = rec.get('cid')
                if isinstance(c, int) and c > _cid:
                    _cid = c
    except Exception:
        pass


_preload_existing()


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
    """保留文件末尾 5MB，避免无限增长。"""
    try:
        size = os.path.getsize(LOG_FILE)
        with open(LOG_FILE, 'r', encoding='utf-8', errors='ignore') as f:
            f.seek(max(0, size - 5 * 1024 * 1024))
            tail = f.read()
        with open(LOG_FILE, 'w', encoding='utf-8') as f:
            f.write(tail)
    except Exception:
        pass


def recent(n=60):
    n = max(1, min(int(n or 60), MAX_RECORDS))
    with _lock:
        return list(_buf)[-n:]


def _pretty(obj):
    if not isinstance(obj, str) or not obj.strip():
        return obj or ''
    try:
        return json.dumps(json.loads(obj), ensure_ascii=False, indent=2)
    except Exception:
        return obj


def _esc(s):
    return (s or '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def render_html(recs):
    """把 recent 记录渲染为管理端可读 HTML（按 cid 配对 request/response）。"""
    groups = collections.OrderedDict()
    for r in recs:
        groups.setdefault(r.get('cid'), []).append(r)
    cards = []
    for cid, items in reversed(list(groups.items())):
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
                cid, _esc(ts), _esc(model), _esc((req or {}).get('path', '')),
                _esc(req_html), _esc(resp_html)))
    body = ''.join(cards) if cards else '<p class="empty">暂无对话记录。</p>'
    return _PAGE % {'body': body}


_PAGE = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>管理端 · 网关对话记录</title>
<style>
* { box-sizing: border-box; }
body { font-family: -apple-system, "Segoe UI", Roboto, "PingFang SC", "Microsoft YaHei", sans-serif;
  margin: 0; background: #0f172a; color: #e2e8f0; }
.wrap { max-width: 1020px; margin: 0 auto; padding: 24px 16px 80px; }
.top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; gap: 12px; flex-wrap: wrap; }
h1 { font-size: 19px; margin: 0; }
.sub { color: #94a3b8; font-size: 13px; margin-top: 4px; }
.btn { background: #334155; color: #e2e8f0; text-decoration: none; padding: 7px 14px; border-radius: 8px; font-size: 13px; font-weight: 600; }
.card { background: #1e293b; border: 1px solid #334155; border-radius: 10px;
  margin-bottom: 16px; overflow: hidden; }
.hd { display: flex; gap: 10px; align-items: baseline; padding: 10px 14px;
  background: #172033; border-bottom: 1px solid #334155; }
.cid { font-weight: 700; color: #38bdf8; }
.meta { color: #94a3b8; font-size: 12px; }
.sec { padding: 10px 14px; }
.sec + .sec { border-top: 1px solid #263349; }
.lbl { color: #94a3b8; font-size: 12px; margin-bottom: 6px; }
pre { white-space: pre-wrap; word-break: break-word; margin: 0; font-size: 13px;
  line-height: 1.55; font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  max-height: 480px; overflow: auto; }
.empty { color: #94a3b8; }
</style></head><body><div class="wrap">
<div class="top">
  <div>
    <h1>管理端 · 网关对话记录</h1>
    <div class="sub">仅管理员登录可见（用户端 404）· 倒序展示最近请求与模型回复，不含密钥头。</div>
  </div>
  <div style="display:flex;gap:8px">
    <a class="btn" href="/gw-admin/console">← 路由与费率</a>
    <a class="btn" href="/console/channel">渠道管理</a>
    <a class="btn" href="/gw-admin/conversations">刷新</a>
  </div>
</div>
%(body)s
</div></body></html>"""
