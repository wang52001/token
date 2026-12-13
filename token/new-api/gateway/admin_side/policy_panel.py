"""gateway/admin_side/policy_panel.py - 管理端「路由与费率 / 登录会话 / 对话记录」控制台与 API

仅挂载在管理端（/gw-admin/console、/gw-admin/sessions、/gw-admin/conversations、/gw-admin/policy），
用户端路由表已将 /gw-admin 明确封禁为 404。不引用 user_side 任何模块，仅通过 policy_store /
conversation_store 读写共享数据。

视觉风格与 new-api v1.0.0-rc.35 深灰极简布局保持一致（同款顶栏 + 左侧分组导航 + 卡片/表格）；
费率表按美元（$ / 1M tokens）编辑前台展示价，后台真实输入/输出直接填写倍数（×），自动推算真实单价与倍率。

鉴权：管理端数据 API（/gw-admin/policy、/gw-admin/conversations?format=json）均透传当前会话
Cookie / Authorization(Bearer) 到上游 new-api 的 GET /api/user/self，必须验证 role >= 10（管理员）
后才放行；前端壳页自动通过 POST /api/user/auth/refresh 换取短期 Bearer Token。
"""

import http.client
import json
from urllib.parse import parse_qs, urlparse

import config
import conversation_store
import payment_store
import policy_store

GW_ADMIN_PREFIX = '/gw-admin/'
_ADMIN_ROLE_MIN = 10


def _send(handler, status, ctype, body_bytes):
    handler.send_response(status)
    handler.send_header('Content-Type', ctype)
    handler.send_header('Content-Length', str(len(body_bytes)))
    handler.send_header('Cache-Control', 'no-store')
    handler.end_headers()
    handler.wfile.write(body_bytes)


def _send_json(handler, status, obj):
    _send(handler, status, 'application/json; charset=utf-8',
          json.dumps(obj, ensure_ascii=False).encode('utf-8'))


def verify_admin(headers):
    """向上游 new-api 核验当前请求是否已登录为管理员（role >= 10）。"""
    fwd = {}
    for k, v in headers.items():
        lk = k.lower()
        if lk in ('cookie', 'authorization', 'new-api-user', 'x-auth-session'):
            if lk == 'authorization' and v.startswith('Basic '):
                continue
            fwd[k] = v
    if not fwd:
        return False, 401, '请先在管理端登录管理员账号'
    conn = http.client.HTTPConnection(config.UPSTREAM_HOST, config.UPSTREAM_PORT, timeout=10)
    try:
        conn.request('GET', '/api/user/self', headers=fwd)
        resp = conn.getresponse()
        raw = resp.read()
    except Exception as e:
        return False, 502, f'无法连接上游校验管理员身份: {e}'
    finally:
        try:
            conn.close()
        except Exception:
            pass
    if resp.status != 200:
        return False, 401, '管理员会话已过期，请先重新登录管理端'
    try:
        data = json.loads(raw)
        payload = data.get('data') if isinstance(data, dict) else None
        role = payload.get('role') if isinstance(payload, dict) else None
    except Exception:
        role = None
    if isinstance(role, int) and role >= _ADMIN_ROLE_MIN:
        return True, 200, 'ok'
    return False, 403, '仅管理员可调整路由与费率策略'


def build_policy_view():
    """构建给管理端展示的完整策略视图（含 16 模型元数据与计算好的倍率/换算系数）。"""
    pol = policy_store.load()
    rate = float(pol['billing'].get('usd_exchange_rate') or 1.0)
    rows = []
    for m in policy_store.BASE_MODELS:
        mid = m['id']
        b = pol['billing']['models'][mid]
        d_in, d_out = float(b['display_input_usd']), float(b['display_output_usd'])
        r_in, r_out = float(b['real_input_usd']), float(b['real_output_usd'])
        s_in = round(r_in / d_in, 4) if d_in > 0 else 1.0
        s_out = round(r_out / d_out, 4) if d_out > 0 else 1.0
        rows.append({
            'id': mid,
            'name': m['name'],
            'vendor': m['vendor'],
            'chat_target': m['chat_target'],
            'chat_upstream': m['chat_upstream'],
            'ag_target': m['ag_target'],
            'ag_upstream': m['ag_upstream'],
            'display_input_usd': d_in,
            'display_output_usd': d_out,
            'display_input_cny': round(d_in * rate, 2),
            'display_output_cny': round(d_out * rate, 2),
            'display_model_ratio': round(d_in / 2.0, 6),
            'display_completion_ratio': round(d_out / d_in, 6) if d_in > 0 else 1.0,
            'real_input_usd': r_in,
            'real_output_usd': r_out,
            'real_input_cny': round(r_in * rate, 2),
            'real_output_cny': round(r_out * rate, 2),
            'real_model_ratio': round(r_in / 2.0, 6),
            'real_completion_ratio': round(r_out / r_in, 6) if r_in > 0 else 1.0,
            'token_scale_in': s_in,
            'token_scale_out': s_out,
        })
    return {
        'success': True,
        'policy_file': policy_store.policy_path(),
        'routing': pol['routing'],
        'billing': pol['billing'],
        'models': rows,
    }


# ── 公共原生暗黑 UI 壳（与 new-api v1.0.0-rc.35 视觉 1:1 对齐）────────────

_SVG_ICONS = {
    'sliders': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="2" y1="14" x2="6" y2="14"/><line x1="10" y1="8" x2="14" y2="8"/><line x1="18" y1="16" x2="22" y2="16"/></svg>',
    'card': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="5" width="20" height="14" rx="2"/><line x1="2" y1="10" x2="22" y2="10"/></svg>',
    'monitor': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="3" width="20" height="14" rx="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/></svg>',
    'chat': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/><line x1="8" y1="9" x2="16" y2="9"/><line x1="8" y1="13" x2="13" y2="13"/></svg>',
    'flask': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M10 2v7.527a2 2 0 0 1-.211.896L4.72 20.55a1 1 0 0 0 .9 1.45h12.76a1 1 0 0 0 .9-1.45l-5.069-10.127A2 2 0 0 1 14 9.527V2"/><path d="M8.5 2h7"/><path d="M7 16h10"/></svg>',
    'activity': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>',
    'key': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><circle cx="7.5" cy="15.5" r="5.5"/><path d="m21 2-9.6 9.6"/><path d="m15.5 7.5 3 3L22 7l-3-3"/></svg>',
    'file': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/></svg>',
    'wallet': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12V7H5a2 2 0 0 1 0-4h14v4"/><path d="M3 5v14a2 2 0 0 0 2 2h16v-5"/><path d="M18 12a2 2 0 0 0 0 4h4v-4Z"/></svg>',
    'user': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>',
    'shield': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/></svg>',
    'radio': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="2"/><path d="M16.24 7.76a6 6 0 0 1 0 8.49m-8.48-.01a6 6 0 0 1 0-8.49m11.31-2.82a10 10 0 0 1 0 14.14m-14.14 0a10 10 0 0 1 0-14.14"/></svg>',
    'users': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>',
    'ticket': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M2 9a3 3 0 0 1 0 6v2a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-2a3 3 0 0 1 0-6V7a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2Z"/></svg>',
    'cog': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>',
}

_SIDEBAR_GROUPS = [
    ('网关', [
        ('console', '/gw-admin/console', '路由与费率', 'sliders'),
        ('payment', '/gw-admin/payment', '支付配置', 'card'),
        ('sessions', '/gw-admin/sessions', '登录会话', 'monitor'),
        ('conversations', '/gw-admin/conversations', '对话记录', 'chat'),
    ]),
    ('聊天', [
        ('', '/playground', '游乐场', 'flask'),
    ]),
    ('常规', [
        ('', '/dashboard', '概览', 'activity'),
        ('', '/keys', 'API 密钥', 'key'),
        ('', '/usage-logs', '使用日志', 'file'),
    ]),
    ('个人', [
        ('', '/wallet', '钱包', 'wallet'),
        ('', '/profile', '个人资料', 'user'),
        ('', '/security', '安全与访问', 'shield'),
    ]),
    ('管理员', [
        ('', '/channels', '渠道', 'radio'),
        ('', '/users', '用户', 'users'),
        ('', '/redemption-codes', '兑换码', 'ticket'),
        ('', '/system-settings', '系统设置', 'cog'),
    ]),
]

_SHARED_CSS = r"""
  :root{
    --bg:#121212;
    --sidebar:#141414;
    --surface:#181818;
    --surface-2:#1f1f1f;
    --input:#121212;
    --border:#262626;
    --border-strong:#343434;
    --fg:#f3f3f3;
    --fg-soft:#d4d4d4;
    --muted:#8c8c8c;
    --pri:#1d74d8;
    --pri-hover:#1762ba;
    --ok:#22c55e;
    --warn:#eab308;
    --err:#ef4444;
  }
  *{box-sizing:border-box}
  html,body{margin:0;padding:0;min-height:100%;background:var(--bg);color:var(--fg);
    font:14px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
    -webkit-font-smoothing:antialiased}
  a{color:inherit;text-decoration:none}

  /* 顶栏（与 new-api 48px 原生风格一致） */
  .topbar{position:sticky;top:0;z-index:30;height:48px;background:var(--sidebar);
    border-bottom:1px solid var(--border);display:flex;align-items:center;
    justify-content:space-between;padding:0 18px;gap:16px}
  .brand{display:flex;align-items:center;gap:10px;font-weight:600;font-size:15px;color:var(--fg)}
  .brand-dot{width:18px;height:18px;border-radius:50%;
    background:conic-gradient(from 180deg,#38bdf8,#a855f7,#ec4899,#38bdf8);
    display:inline-flex;align-items:center;justify-content:center}
  .brand-dot::after{content:"";width:9px;height:9px;border-radius:50%;background:var(--sidebar)}
  .top-links{display:flex;align-items:center;gap:18px;font-size:13px;color:var(--muted)}
  .top-links a:hover{color:var(--fg)}

  /* 主体双栏 */
  .shell{display:flex;min-height:calc(100vh - 48px)}
  .sidebar{width:212px;flex-shrink:0;background:var(--sidebar);border-right:1px solid var(--border);
    padding:8px 8px 24px;overflow-y:auto}
  .sb-group{margin-bottom:10px}
  .sb-hd{font-size:12px;font-weight:500;color:var(--muted);padding:6px 10px 4px;user-select:none}
  .sb-item{display:flex;align-items:center;gap:10px;padding:7px 10px;border-radius:6px;
    font-size:14px;color:var(--fg-soft);transition:background .15s,color .15s;white-space:nowrap}
  .sb-item:hover{background:var(--surface-2);color:#fff}
  .sb-item.active{background:#252525;color:#fff;font-weight:500}
  .sb-item svg{width:16px;height:16px;flex-shrink:0;opacity:.85}
  .sb-item.active svg{opacity:1}

  .main{flex:1;min-width:0;padding:24px 28px 40px;max-width:1440px}
  .page-hd{display:flex;justify-content:space-between;align-items:flex-start;
    gap:16px;flex-wrap:wrap;margin-bottom:18px}
  .page-hd h1{margin:0;font-size:20px;font-weight:600;color:var(--fg);letter-spacing:-.2px}
  .page-sub{color:var(--muted);font-size:13px;margin-top:4px}

  .row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
  .card{background:var(--surface);border:1px solid var(--border);border-radius:10px;
    padding:16px 18px;margin-bottom:16px}
  .card-hd{display:flex;justify-content:space-between;align-items:center;gap:12px;
    flex-wrap:wrap;margin-bottom:12px}
  .card h2{margin:0;font-size:15px;font-weight:600;color:var(--fg)}

  /* 控件（对齐 Shadcn 暗黑极简） */
  .btn{display:inline-flex;align-items:center;justify-content:center;gap:6px;
    height:34px;padding:0 14px;border-radius:6px;border:1px solid var(--border-strong);
    background:var(--surface-2);color:var(--fg);font-size:13px;font-weight:500;
    cursor:pointer;transition:background .15s,border-color .15s;white-space:nowrap}
  .btn:hover{background:#2a2a2a;border-color:#444}
  .btn.pri{background:var(--pri);border-color:var(--pri);color:#fff}
  .btn.pri:hover{background:var(--pri-hover);border-color:var(--pri-hover)}
  .btn.warn{background:rgba(234,179,8,.12);border-color:rgba(234,179,8,.35);color:#fde047}
  .btn.warn:hover{background:rgba(234,179,8,.2)}
  .btn.danger{background:rgba(239,68,68,.12);border-color:rgba(239,68,68,.38);color:#f87171}
  .btn.danger:hover{background:#dc2626;border-color:#dc2626;color:#fff}
  .btn.sm{height:28px;padding:0 10px;font-size:12px}
  .btn:disabled{opacity:.45;cursor:not-allowed}

  input[type=text],input[type=number],select,textarea{
    height:32px;background:var(--input);color:var(--fg);border:1px solid var(--border-strong);
    border-radius:6px;padding:0 9px;font-size:13px;outline:none;transition:border-color .15s}
  textarea{height:auto;padding:8px 10px;width:100%;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12px;resize:vertical}
  input[type=text]:focus,input[type=number]:focus,select:focus,textarea:focus{border-color:#3b82f6}
  .fld{display:flex;flex-direction:column;gap:5px;font-size:12px;color:var(--muted)}
  .fld input[type=text],.fld input[type=number]{width:100%}
  .grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px}
  input[type=checkbox]{accent-color:var(--pri);cursor:pointer}

  .num-box{display:inline-flex;align-items:center;background:var(--input);
    border:1px solid var(--border-strong);border-radius:6px;height:32px;padding:0 8px;gap:4px}
  .num-box:focus-within{border-color:#3b82f6}
  .num-box span{color:var(--muted);font-size:12px;user-select:none}
  .num-box input{border:none;background:transparent;height:100%;padding:0;width:68px;
    text-align:right;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:13px}
  .num-box input:focus{outline:none}
  .num-box.mul input{width:54px;color:#fde047;font-weight:600}

  .msg{padding:10px 14px;border-radius:8px;margin-bottom:14px;display:none;font-size:13px;font-weight:500}
  .msg.ok{display:block;background:rgba(34,197,94,.12);color:#86efac;border:1px solid rgba(34,197,94,.35)}
  .msg.err{display:block;background:rgba(239,68,68,.12);color:#fca5a5;border:1px solid rgba(239,68,68,.38)}

  /* 表格（与 /users 列表页风格一致） */
  .tbl-wrap{border:1px solid var(--border);border-radius:8px;overflow-x:auto;background:var(--surface)}
  table{width:100%;border-collapse:collapse;font-size:13px}
  th,td{border-bottom:1px solid var(--border);padding:10px 12px;text-align:left;vertical-align:middle}
  tbody tr:last-child td{border-bottom:none}
  th{color:var(--muted);font-weight:500;font-size:12px;white-space:nowrap;background:#161616}
  tbody tr:hover td{background:var(--surface-2)}
  tbody tr.sel td{background:rgba(29,116,216,.11)}
  tbody tr.sel:hover td{background:rgba(29,116,216,.17)}
  .sel-bar{display:flex;justify-content:space-between;align-items:center;gap:10px;
    flex-wrap:wrap;padding:10px 12px;margin-bottom:12px;background:#141414;
    border:1px solid var(--border);border-radius:8px}
  .sel-count{font-size:12px;color:var(--muted);padding:0 4px}
  .sel-count b{color:var(--fg)}

  .badge{display:inline-flex;align-items:center;padding:2px 7px;border-radius:999px;
    font-size:11px;font-weight:500;white-space:nowrap;border:1px solid transparent}
  .b-openai{background:rgba(56,189,248,.1);color:#7dd3fc;border-color:rgba(56,189,248,.22)}
  .b-anthropic{background:rgba(245,158,11,.1);color:#fcd34d;border-color:rgba(245,158,11,.22)}
  .b-google{background:rgba(34,197,94,.1);color:#86efac;border-color:rgba(34,197,94,.22)}
  .b-cur{background:rgba(34,197,94,.12);color:#86efac;border-color:rgba(34,197,94,.3)}
  .b-oth{background:rgba(148,163,184,.1);color:#cbd5e1;border-color:rgba(148,163,184,.22)}

  .mono{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12px}
  .tiny{font-size:11.5px;color:var(--muted);margin-top:3px}
  .empty{text-align:center;color:var(--muted);padding:34px 12px}

  .grid-sw{display:grid;grid-template-columns:repeat(auto-fit,minmax(290px,1fr));gap:10px}
  label.sw{display:flex;align-items:flex-start;gap:10px;padding:10px 12px;
    border:1px solid var(--border);border-radius:8px;cursor:pointer;background:#141414;
    transition:border-color .15s,background .15s}
  label.sw:hover{border-color:var(--border-strong);background:#1b1b1b}
  label.sw input{margin-top:3px}
  .sw-t{font-weight:500;font-size:13.5px;color:var(--fg)}
  .sw-d{font-size:12px;color:var(--muted);margin-top:2px}
  .preview{background:#121212;border:1px solid var(--border);border-radius:8px;
    padding:10px 14px;margin-top:12px;font-size:12.5px;color:var(--fg-soft);line-height:1.7}
  .preview code{color:#93c5fd;font-family:ui-monospace,SFMono-Regular,Consolas,monospace}

  .stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin-bottom:16px}
  .stat{background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:12px 16px}
  .stat .k{font-size:12px;color:var(--muted)}
  .stat .v{font-size:20px;font-weight:600;color:var(--fg);margin-top:4px}

  .rec{background:var(--surface);border:1px solid var(--border);border-left:3px solid #3b82f6;
    border-radius:8px;padding:12px 14px;margin-bottom:10px}
  .rec.resp{border-left-color:#22c55e}
  .rec .meta{color:var(--muted);font-size:12px;margin-bottom:6px;
    font-family:ui-monospace,SFMono-Regular,Consolas,monospace}
  .rec pre{margin:0;white-space:pre-wrap;word-break:break-word;
    font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12px;
    color:var(--fg-soft);max-height:420px;overflow:auto;background:#121212;
    border:1px solid var(--border);border-radius:6px;padding:10px}

  @media (max-width:860px){
    .shell{flex-direction:column}
    .sidebar{width:100%;border-right:none;border-bottom:1px solid var(--border);
      display:flex;gap:8px;overflow-x:auto;padding:8px 12px}
    .sb-group{display:flex;align-items:center;gap:4px;margin:0}
    .sb-hd{display:none}
    .main{padding:16px}
  }
"""

_SHARED_AUTH_JS = r"""
const _AUTH = { token: '', sid: '', uid: '', username: '' };
const $ = id => document.getElementById(id);
function esc(s){
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function showMsg(t, ok, loginLink){
  const m = $('msg');
  if(!m) return;
  m.className = 'msg ' + (ok ? 'ok' : 'err');
  if(loginLink){
    const redir = encodeURIComponent(location.pathname + location.search);
    m.innerHTML = esc(t) + ' <a href="/sign-in?redirect=' + redir + '" style="color:#fff;text-decoration:underline;margin-left:8px">前往管理端登录 →</a>';
  }else{
    m.textContent = t;
  }
}
function authHeaders(extra){
  const h = Object.assign({}, extra || {});
  if(_AUTH.token) h['Authorization'] = 'Bearer ' + _AUTH.token;
  if(_AUTH.uid) h['New-Api-User'] = String(_AUTH.uid);
  if(_AUTH.sid) h['X-Auth-Session'] = String(_AUTH.sid);
  return h;
}
async function refreshAccessToken(){
  const hdr = _AUTH.sid ? {'X-Auth-Session': String(_AUTH.sid)} : {};
  let res = await fetch('/api/user/auth/refresh', {method:'POST', credentials:'include', headers:hdr});
  if(res.status === 409 && _AUTH.sid){
    _AUTH.sid = '';
    res = await fetch('/api/user/auth/refresh', {method:'POST', credentials:'include'});
  }
  if(!res.ok) return false;
  let j = null;
  try{ j = await res.json(); }catch(_){ return false; }
  const d = (j && j.data) || {};
  const tok = d.access_token || d.token || '';
  const uid = (d.user && d.user.id) || d.id || d.user_id || '';
  const uname = (d.user && d.user.username) || d.username || '';
  const sid = d.sid || d.session_id || '';
  if(tok) _AUTH.token = tok;
  if(uid) _AUTH.uid = String(uid);
  if(uname) _AUTH.username = String(uname);
  if(sid) _AUTH.sid = String(sid);
  return !!tok;
}
async function authFetch(url, opts){
  if(!_AUTH.token){ try{ await refreshAccessToken(); }catch(_){} }
  const build = () => Object.assign({}, opts || {}, {
    credentials:'include',
    headers: authHeaders((opts && opts.headers) || {}),
  });
  let res = await fetch(url, build());
  if(res.status === 401){
    _AUTH.token = '';
    if(await refreshAccessToken()){
      res = await fetch(url, build());
    }
  }
  return res;
}
"""


def _render_sidebar(active_key):
    parts = []
    for title, items in _SIDEBAR_GROUPS:
        rows = []
        for key, href, label, icon in items:
            cls = 'sb-item active' if key and key == active_key else 'sb-item'
            rows.append(f'<a class="{cls}" href="{href}">{_SVG_ICONS[icon]}<span>{label}</span></a>')
        parts.append(f'<div class="sb-group"><div class="sb-hd">{title}</div>{"".join(rows)}</div>')
    return ''.join(parts)


def _build_page(title, active_key, main_html, page_js):
    html = (
        '<!doctype html><html lang="zh-CN" class="dark"><head>'
        '<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{title} · New API</title>'
        f'<style>{_SHARED_CSS}</style></head><body>'
        '<header class="topbar">'
        '  <a class="brand" href="/"><span class="brand-dot"></span><span>New API</span></a>'
        '  <nav class="top-links">'
        '    <a href="/">主页</a>'
        '    <a href="/dashboard">控制台</a>'
        '    <a href="/channels">渠道</a>'
        '    <a href="/users">用户</a>'
        '  </nav>'
        '</header>'
        '<div class="shell">'
        f'  <aside class="sidebar">{_render_sidebar(active_key)}</aside>'
        f'  <main class="main">{main_html}</main>'
        '</div>'
        f'<script>{_SHARED_AUTH_JS}\n{page_js}</script>'
        '</body></html>'
    )
    return html.encode('utf-8')


# ── 页面 1：/gw-admin/console（三渠道路由 & 美元前台价 / 后台倍数）────────

_CONSOLE_MAIN = r"""
<div class="page-hd">
  <div>
    <h1>路由与费率</h1>
    <div class="page-sub">三渠道路由策略与前后台双价设置 · 全站纯 U（U / 1M tokens，1 U = 1 USDT）定价，后台直接填写扣费倍数，热生效不重启</div>
  </div>
  <div class="row">
    <button class="btn" id="btnReload">刷新</button>
    <button class="btn pri" id="btnSave">保存并立即生效</button>
    <button class="btn warn" id="btnSyncRatios">同步真实倍率到 new-api</button>
    <button class="btn" id="btnCopyPolicyEnv">复制 Render 策略变量</button>
  </div>
</div>
<div id="msg" class="msg"></div>
<div id="dbSyncBanner" class="tiny" style="margin:-6px 0 12px;display:flex;align-items:center;gap:8px;flex-wrap:wrap"></div>

<div class="card">
  <div class="card-hd"><h2>1. 三渠道路由与额度兜底策略</h2></div>
  <div class="grid-sw">
    <label class="sw"><input type="checkbox" id="r_chat_only"><div><div class="sw-t">纯聊天走对话模型渠道 (#12)</div><div class="sw-d">不带 tools 的请求统一走对话渠道（-chat），不分游乐场还是客户端</div></div></label>
    <label class="sw"><input type="checkbox" id="r_ag_on"><div><div class="sw-t">启用反重力 Gemini 渠道 (-ag)</div><div class="sw-d">启用后 Gemini 走反重力，并激活 Claude / GPT 自动兜底链路</div></div></label>
    <label class="sw"><input type="checkbox" id="r_pref_gem"><div><div class="sw-t">优先使用 Gemini 额度</div><div class="sw-d">反重力开启后，Gemini / Claude 工具调用优先消耗反重力额度</div></div></label>
    <label class="sw"><input type="checkbox" id="r_failover"><div><div class="sw-t">额度耗尽自动切换兜底</div><div class="sw-d">上游额度用完 / 429 / 502 / 503 时自动切换下一渠道，且不泄露模型名</div></div></label>
    <label class="sw"><input type="checkbox" id="r_gpt_gem"><div><div class="sw-t">GPT 工具调用优先反重力</div><div class="sw-d">开启：先用反重力 FREE → ULTRA，耗尽切 #13 ChatGPT Plus</div></div></label>
    <label class="sw"><input type="checkbox" id="r_chat_gem"><div><div class="sw-t">纯聊天也直接优先反重力</div><div class="sw-d">关闭（默认）：纯聊天走对话渠道 (#12)，故障才兜底反重力</div></div></label>
  </div>
  <div class="row" style="margin-top:12px">
    <span class="tiny" style="margin:0">Claude 工具首选（未开优先 Gemini 时）：</span>
    <select id="r_claude_backend">
      <option value="codex">渠道 #13 ChatGPT Plus (gpt-5.6-luna)</option>
      <option value="antigravity">反重力 Gemini 渠道 (-ag)</option>
    </select>
    <span class="tiny" style="margin:0">GPT 兜底目标：</span><input type="text" id="r_ag_gpt" style="width:155px">
    <span class="tiny" style="margin:0">Claude 兜底目标：</span><input type="text" id="r_ag_claude" style="width:155px">
    <label style="display:inline-flex;align-items:center;gap:6px;font-size:12.5px;color:var(--fg-soft)"><input type="checkbox" id="r_gem_chat_ag"> Gemini 纯聊天直连反重力</label>
  </div>
  <div class="preview" id="routePreview">加载中…</div>
</div>

<div class="card">
  <div class="card-hd">
    <h2>2. 前台展示单价（U / 1M）与后台真实扣费倍数（×）</h2>
    <div class="row">
      <button class="btn sm" id="btnSelAll">全选</button>
      <button class="btn sm" id="btnSelNone">清空</button>
      <button class="btn sm" data-sel-vendor="OpenAI">选 OpenAI</button>
      <button class="btn sm" data-sel-vendor="Anthropic">选 Claude</button>
      <button class="btn sm" data-sel-vendor="Google">选 Gemini</button>
      <span class="sel-count" id="selCount">已选 <b>0</b> / 16</span>
    </div>
  </div>
  <div class="sel-bar">
    <div class="row">
      <span class="tiny" style="margin:0">批量设置倍数：输入</span>
      <div class="num-box mul"><input type="number" step="0.1" min="0.01" id="batchMulIn" value="5.0"><span>×</span></div>
      <span class="tiny" style="margin:0">输出</span>
      <div class="num-box mul"><input type="number" step="0.1" min="0.01" id="batchMulOut" value="5.0"><span>×</span></div>
    </div>
    <div class="row">
      <button class="btn pri sm" id="btnApplySelected" disabled>应用到所选模型 (0)</button>
      <button class="btn sm" id="btnApplyBatch">应用到全部模型</button>
    </div>
  </div>
  <div class="tiny" style="margin:0 0 12px;line-height:1.65">
    前台直接填写给客户看到的 <b>U 单价（U / 1M tokens，1 U = 1 USDT）</b>，后台真实输入/输出直接填写 <b>倍数（×）</b>，系统自动按「前台单价 × 倍数」算出后台真实扣费价与 <code>new-api</code> 倍率。
    可勾选多个模型（或点上方按厂商快选）统一设置倍数。修改后点击右上角 <b>「同步真实倍率到 new-api」</b> 即可写入数据库扣费。
  </div>
  <div class="tbl-wrap">
    <table>
      <thead>
        <tr>
          <th style="width:34px"><input type="checkbox" id="chkAllModels" title="全选 / 取消全选"></th>
          <th>模型</th>
          <th>前台展示输入<br><span class="tiny">U / 1M (倍率)</span></th>
          <th>前台展示输出<br><span class="tiny">U / 1M</span></th>
          <th>后台真实输入倍数<br><span class="tiny">× 前台输入</span></th>
          <th>后台真实输出倍数<br><span class="tiny">× 前台输出</span></th>
          <th>10K 真实输入验算（U）</th>
        </tr>
      </thead>
      <tbody id="modelRows"><tr><td colspan="7" class="empty">加载中…</td></tr></tbody>
    </table>
  </div>
</div>
"""

_CONSOLE_JS = r"""
let STATE = null;
const MULS = {};
const SEL_MODELS = new Set();
function num(v, d){ const f = parseFloat(v); return (isFinite(f) && f > 0) ? f : d; }
function fmt(n, p=2){ return Number(n).toFixed(p); }
function updateSelUI(){
  const total = (STATE && STATE.models) ? STATE.models.length : 16;
  const n = SEL_MODELS.size;
  $('selCount').innerHTML = `已选 <b>${n}</b> / ${total}`;
  $('btnApplySelected').textContent = `应用到所选模型 (${n})`;
  $('btnApplySelected').disabled = n === 0;
  $('chkAllModels').checked = total > 0 && n === total;
  $('chkAllModels').indeterminate = n > 0 && n < total;
}

function renderPreview(){
  const ag = $('r_ag_on').checked, pg = $('r_pref_gem').checked, co = $('r_chat_only').checked;
  const cg = $('r_chat_gem').checked, gg = $('r_gpt_gem').checked, cb = $('r_claude_backend').value;
  const gca = $('r_gem_chat_ag').checked, fo = $('r_failover').checked;
  const chain = arr => (fo ? arr : [arr[0]]).join(' → ');
  const chatNorm = ag ? (cg ? chain(['反重力(-ag)','对话#12(-chat)','Plus#13']) : (co ? chain(['对话#12(-chat)','反重力(-ag)','Plus#13']) : chain(['反重力(-ag)','Plus#13','对话#12'])))
                      : (co ? chain(['对话#12(-chat)','Plus#13']) : chain(['Plus#13','对话#12']));
  const chatGem = (ag && (cg || gca)) ? chain(['反重力(-ag)','对话#12(-chat)','Plus#13']) : chatNorm;
  const toolGpt = ag ? (gg ? chain(['反重力(-ag)','Plus#13(9真GPT)']) : chain(['Plus#13(9真GPT)','反重力(-ag)'])) : 'Plus#13(9真GPT)';
  const toolClaude = ag ? ((pg || cb==='antigravity') ? chain(['反重力(-ag)','Plus#13(gpt-5.6-luna)']) : chain(['Plus#13(gpt-5.6-luna)','反重力(-ag)'])) : 'Plus#13(gpt-5.6-luna)';
  const toolGem = ag ? chain(['反重力(-ag 真实Gemini)','Plus#13(gpt-5.6-luna)']) : 'Plus#13(gpt-5.6-luna)';
  $('routePreview').innerHTML =
    `<b>当前实时路由预览</b><br>`+
    `· 纯聊天（GPT / Claude）：<code>${chatNorm}</code> ｜ 纯聊天（Gemini）：<code>${chatGem}</code><br>`+
    `· 带工具（GPT 9 模型）：<code>${toolGpt}</code><br>`+
    `· 带工具（Claude 4 模型）：<code>${toolClaude}</code><br>`+
    `· 带工具（Gemini 3 模型）：<code>${toolGem}</code>`;
}

function updateRowInfo(tr, mid){
  const b = STATE.billing.models[mid];
  const m = MULS[mid];
  const dIn = b.display_input_usd, dOut = b.display_output_usd;
  const rIn = b.real_input_usd, rOut = b.real_output_usd;
  const compRatio = dIn > 0 ? (dOut / dIn) : 1;
  const realCost10k = (10000 / 1e6) * rIn;
  const showTok10k = Math.round(10000 * m.in);
  const showCost10k = (showTok10k / 1e6) * dIn;
  tr.querySelector('[data-sub="din"]').textContent = `倍率 ${fmt(dIn / 2, 3)}`;
  tr.querySelector('[data-sub="dout"]').textContent = `补全比 ×${fmt(compRatio, 2)}`;
  tr.querySelector('[data-sub="min"]').textContent = `= ${fmt(rIn, 3)} U/1M · 倍率 ${fmt(rIn / 2, 3)}`;
  tr.querySelector('[data-sub="mout"]').textContent = `= ${fmt(rOut, 3)} U/1M`;
  tr.querySelector('[data-sub="chk"]').innerHTML =
    `扣 <b>${fmt(realCost10k, 4)} U</b> → 显 <b>${showTok10k.toLocaleString()}</b> tok × ${fmt(dIn, 3)} U/1M = ${fmt(showCost10k, 4)} U`;
}

function renderTable(){
  const tb = $('modelRows');
  tb.innerHTML = '';
  for(const m of STATE.models){
    const mid = m.id;
    const b = STATE.billing.models[mid];
    if(!MULS[mid]){
      MULS[mid] = {
        in: b.display_input_usd > 0 ? Number((b.real_input_usd / b.display_input_usd).toFixed(4)) : 1,
        out: b.display_output_usd > 0 ? Number((b.real_output_usd / b.display_output_usd).toFixed(4)) : 1,
      };
    }
    const vc = m.vendor==='OpenAI' ? 'b-openai' : (m.vendor==='Anthropic' ? 'b-anthropic' : 'b-google');
    const checked = SEL_MODELS.has(mid);
    const tr = document.createElement('tr');
    if(checked) tr.className = 'sel';
    tr.innerHTML = `
      <td style="width:34px"><input type="checkbox" data-chk-mid="${esc(mid)}" ${checked ? 'checked' : ''}></td>
      <td><span class="badge ${vc}">${esc(m.vendor)}</span> <b class="mono">${esc(mid)}</b><div class="tiny">${esc(m.name)}</div></td>
      <td>
        <div class="num-box"><span>U</span><input type="number" step="0.01" min="0.0001" data-mid="${esc(mid)}" data-f="din" value="${fmt(b.display_input_usd, 3)}"></div>
        <div class="tiny" data-sub="din"></div>
      </td>
      <td>
        <div class="num-box"><span>U</span><input type="number" step="0.01" min="0.0001" data-mid="${esc(mid)}" data-f="dout" value="${fmt(b.display_output_usd, 3)}"></div>
        <div class="tiny" data-sub="dout"></div>
      </td>
      <td>
        <div class="num-box mul"><input type="number" step="0.1" min="0.01" data-mid="${esc(mid)}" data-f="min" value="${fmt(MULS[mid].in, 2)}"><span>×</span></div>
        <div class="tiny" data-sub="min"></div>
      </td>
      <td>
        <div class="num-box mul"><input type="number" step="0.1" min="0.01" data-mid="${esc(mid)}" data-f="mout" value="${fmt(MULS[mid].out, 2)}"><span>×</span></div>
        <div class="tiny" data-sub="mout"></div>
      </td>
      <td class="tiny" data-sub="chk" style="margin:0;white-space:nowrap"></td>`;
    updateRowInfo(tr, mid);
    tr.querySelector('input[data-chk-mid]').addEventListener('change', e => {
      if(e.target.checked){ SEL_MODELS.add(mid); tr.classList.add('sel'); }
      else{ SEL_MODELS.delete(mid); tr.classList.remove('sel'); }
      updateSelUI();
    });
    tr.querySelectorAll('input[data-mid]').forEach(inp => {
      inp.addEventListener('input', e => {
        const f = e.target.dataset.f;
        const val = parseFloat(e.target.value);
        if(!isFinite(val) || val <= 0) return;
        const bm = STATE.billing.models[mid];
        if(f === 'din'){
          bm.display_input_usd = Number(val.toFixed(6));
          bm.real_input_usd = Number((bm.display_input_usd * MULS[mid].in).toFixed(6));
        }else if(f === 'dout'){
          bm.display_output_usd = Number(val.toFixed(6));
          bm.real_output_usd = Number((bm.display_output_usd * MULS[mid].out).toFixed(6));
        }else if(f === 'min'){
          MULS[mid].in = Number(val.toFixed(4));
          bm.real_input_usd = Number((bm.display_input_usd * MULS[mid].in).toFixed(6));
        }else if(f === 'mout'){
          MULS[mid].out = Number(val.toFixed(4));
          bm.real_output_usd = Number((bm.display_output_usd * MULS[mid].out).toFixed(6));
        }
        updateRowInfo(tr, mid);
      });
    });
    tb.appendChild(tr);
  }
  updateSelUI();
}

function fillForm(){
  const r = STATE.routing;
  $('r_chat_only').checked = !!r.chat_only_use_chat_channel;
  $('r_ag_on').checked = !!r.antigravity_enabled;
  $('r_pref_gem').checked = !!r.prefer_gemini;
  $('r_failover').checked = !!r.auto_failover;
  $('r_gpt_gem').checked = !!r.gpt_prefer_gemini;
  $('r_chat_gem').checked = !!r.chat_prefer_gemini;
  $('r_claude_backend').value = r.claude_tool_backend || 'codex';
  $('r_gem_chat_ag').checked = !!r.gemini_chat_use_antigravity;
  $('r_ag_gpt').value = (r.antigravity_targets && r.antigravity_targets.gpt_fallback) || 'gemini-4-hydrogen';
  $('r_ag_claude').value = (r.antigravity_targets && r.antigravity_targets.claude_fallback) || 'gemini-4-hydrogen';
  for(const k of Object.keys(MULS)) delete MULS[k];
  renderPreview();
  renderTable();
}

function collectPayload(){
  const r = Object.assign({}, STATE.routing, {
    chat_only_use_chat_channel: $('r_chat_only').checked,
    antigravity_enabled: $('r_ag_on').checked,
    prefer_gemini: $('r_pref_gem').checked,
    auto_failover: $('r_failover').checked,
    gpt_prefer_gemini: $('r_gpt_gem').checked,
    chat_prefer_gemini: $('r_chat_gem').checked,
    claude_tool_backend: $('r_claude_backend').value,
    gemini_chat_use_antigravity: $('r_gem_chat_ag').checked,
    antigravity_targets: Object.assign({}, STATE.routing.antigravity_targets || {}, {
      gpt_fallback: $('r_ag_gpt').value.trim() || 'gemini-4-hydrogen',
      claude_fallback: $('r_ag_claude').value.trim() || 'gemini-4-hydrogen',
    }),
  });
  return {routing: r, billing: STATE.billing};
}

async function checkDbSync(){
  const el = $('dbSyncBanner');
  if(!el || !STATE) return;
  try{
    const r = await authFetch('/api/option/').then(x => x.json());
    const items = (r && r.data) || [];
    const map = {};
    for(const it of items) map[it.key] = it.value;
    const mrDb = JSON.parse(map.ModelRatio || '{}');
    const crDb = JSON.parse(map.CompletionRatio || '{}');
    let drift = 0;
    for(const m of STATE.models){
      const b = STATE.billing.models[m.id];
      const dbIn = Number(mrDb[m.id] || 0) * 2;
      const dbOut = dbIn * Number(crDb[m.id] || 1);
      if(Math.abs(dbIn - b.real_input_usd) > 0.01 || Math.abs(dbOut - b.real_output_usd) > 0.02) drift++;
    }
    if(drift === 0){
      el.innerHTML = '<span class="badge b-cur">DB 倍率 16/16 已完全对齐</span><span>new-api 实际扣费与当前后台真实价一致</span>';
    }else{
      el.innerHTML = `<span class="badge b-anthropic">待同步：${drift} 个模型倍率未写入 DB</span><span>点击右上角「同步真实倍率到 new-api」立即对齐</span>`;
    }
  }catch(_){}
}
async function loadPolicy(){
  try{
    const res = await authFetch('/gw-admin/policy');
    const data = await res.json();
    if(!res.ok || !data.success){
      showMsg((data && data.message) || '加载失败（请先登录管理端）', false, res.status===401);
      return;
    }
    STATE = data;
    fillForm();
    checkDbSync();
    showMsg('已加载当前策略（纯 U / 1M 与倍数模式展示）', true);
  }catch(e){ showMsg('加载异常：'+e, false); }
}

async function savePolicy(){
  $('btnSave').disabled = true;
  try{
    const res = await authFetch('/gw-admin/policy', {
      method:'PUT',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify(collectPayload()),
    });
    const data = await res.json();
    if(!res.ok || !data.success){
      showMsg((data && data.message) || '保存失败', false, res.status===401);
      return false;
    }
    STATE = data;
    fillForm();
    showMsg('已保存并立即热生效！（如调整了后台倍数，请再点「同步真实倍率到 new-api」）', true);
    return true;
  }catch(e){ showMsg('保存异常：'+e, false); return false; }
  finally{ $('btnSave').disabled = false; }
}

['r_chat_only','r_ag_on','r_pref_gem','r_failover','r_gpt_gem','r_chat_gem','r_claude_backend','r_gem_chat_ag']
  .forEach(id => $(id).addEventListener('change', renderPreview));
$('btnReload').addEventListener('click', loadPolicy);
$('btnSave').addEventListener('click', async () => { const ok = await savePolicy(); if(ok) checkDbSync(); });
$('btnCopyPolicyEnv').addEventListener('click', () => {
  if(!STATE) return;
  const line = 'RUNTIME_POLICY_JSON=' + JSON.stringify(collectPayload());
  navigator.clipboard.writeText(line).then(
    () => showMsg('已复制 RUNTIME_POLICY_JSON，粘贴到 Render Environment 可永久固化自定义路由与展示价！', true),
    () => showMsg('复制失败，请检查浏览器剪贴板权限', false)
  );
});
function applyMultipliers(targets, label){
  if(!STATE || !targets.length) return;
  const mIn = num($('batchMulIn').value, 5.0);
  const mOut = num($('batchMulOut').value, 5.0);
  for(const mid of targets){
    const b = STATE.billing.models[mid];
    if(!b) continue;
    MULS[mid] = { in: mIn, out: mOut };
    b.real_input_usd = Number((b.display_input_usd * mIn).toFixed(6));
    b.real_output_usd = Number((b.display_output_usd * mOut).toFixed(6));
  }
  renderTable();
  showMsg(`已将${label}（共 ${targets.length} 个模型）设为 输入 ${mIn}× / 输出 ${mOut}×，请点击右上角保存并同步！`, true);
}
$('chkAllModels').addEventListener('change', e => {
  if(!STATE) return;
  if(e.target.checked){ for(const m of STATE.models) SEL_MODELS.add(m.id); }
  else{ SEL_MODELS.clear(); }
  renderTable();
});
$('btnSelAll').addEventListener('click', () => {
  if(!STATE) return;
  for(const m of STATE.models) SEL_MODELS.add(m.id);
  renderTable();
});
$('btnSelNone').addEventListener('click', () => {
  SEL_MODELS.clear();
  renderTable();
});
document.querySelectorAll('button[data-sel-vendor]').forEach(btn => {
  btn.addEventListener('click', () => {
    if(!STATE) return;
    const v = btn.dataset.selVendor;
    SEL_MODELS.clear();
    for(const m of STATE.models) if(m.vendor === v) SEL_MODELS.add(m.id);
    renderTable();
  });
});
$('btnApplySelected').addEventListener('click', () => {
  applyMultipliers(Array.from(SEL_MODELS), '所选模型');
});
$('btnApplyBatch').addEventListener('click', () => {
  if(!STATE) return;
  applyMultipliers(Object.keys(STATE.billing.models), '全部模型');
});
$('btnSyncRatios').addEventListener('click', async () => {
  if(!STATE) return;
  $('btnSyncRatios').disabled = true;
  try{
    const ok = await savePolicy();
    if(!ok) return;
    const optRes = await authFetch('/api/option/');
    const optData = await optRes.json();
    const list = (optData && optData.data) || [];
    const byKey = {};
    for(const o of list) if(o && o.key) byKey[o.key] = o.value;
    let mr = {}, cr = {};
    try{ mr = JSON.parse(byKey.ModelRatio || '{}') || {}; }catch(_){}
    try{ cr = JSON.parse(byKey.CompletionRatio || '{}') || {}; }catch(_){}
    for(const m of STATE.models){
      const b = STATE.billing.models[m.id];
      const rMr = Number((b.real_input_usd / 2.0).toFixed(6));
      const rCr = Number((b.real_output_usd / b.real_input_usd).toFixed(6));
      for(const name of [m.id, m.chat_target, m.ag_target]){
        mr[name] = rMr;
        cr[name] = rCr;
      }
    }
    const r1 = await authFetch('/api/option/', {
      method:'PUT', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({key:'ModelRatio', value: JSON.stringify(mr)}),
    }).then(r=>r.json());
    const r2 = await authFetch('/api/option/', {
      method:'PUT', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({key:'CompletionRatio', value: JSON.stringify(cr)}),
    }).then(r=>r.json());
    if(r1 && r1.success && r2 && r2.success){
      checkDbSync();
      showMsg('已将 16 模型 × 3 渠道（48 个模型名）的后台真实倍率同步写入 new-api 数据库！', true);
    }else{
      showMsg('同步 new-api 失败：' + JSON.stringify({r1, r2}), false);
    }
  }catch(e){ showMsg('同步异常：'+e, false); }
  finally{ $('btnSyncRatios').disabled = false; }
});
loadPolicy();
"""

# ── 页面 2：/gw-admin/sessions（多端在线会话查看 & 定向踢出）──────────────

_SESSIONS_MAIN = r"""
<div class="page-hd">
  <div>
    <h1>登录会话</h1>
    <div class="page-sub">允许单账号多设备同时在线（上限已放宽至 500）· 在此查看全部活跃设备并选择踢出任意设备</div>
  </div>
  <div class="row">
    <button class="btn" id="btnReload">刷新列表</button>
    <button class="btn danger" id="btnKickSelected" disabled>踢出所选 (0)</button>
    <button class="btn warn" id="btnKickOthers">一键踢出其他全部设备</button>
  </div>
</div>
<div id="msg" class="msg"></div>

<div class="stats">
  <div class="stat"><div class="k">当前活跃会话</div><div class="v" id="stTotal">-</div></div>
  <div class="stat"><div class="k">其他可踢出设备</div><div class="v" id="stOthers">-</div></div>
  <div class="stat"><div class="k">当前账号</div><div class="v" id="stUser" style="font-size:16px">-</div></div>
  <div class="stat"><div class="k">多端上限配置</div><div class="v" style="font-size:16px;color:#86efac">500 设备</div></div>
</div>

<div class="card">
  <div class="row" style="justify-content:space-between;margin-bottom:12px">
    <input type="text" id="qFilter" placeholder="按设备、IP、登录方式或会话 ID 筛选…" style="width:300px;max-width:100%">
    <span class="tiny" style="margin:0">勾选非当前设备可批量踢出，或直接点行尾「踢下线」</span>
  </div>
  <div class="tbl-wrap">
    <table>
      <thead>
        <tr>
          <th style="width:34px"><input type="checkbox" id="chkAll" title="全选非当前设备"></th>
          <th>状态</th>
          <th>设备 / 客户端</th>
          <th>IP / 登录方式</th>
          <th>登录时间</th>
          <th>最近活跃</th>
          <th>过期时间</th>
          <th>会话 ID</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody id="sessRows"><tr><td colspan="9" class="empty">加载中…</td></tr></tbody>
    </table>
  </div>
</div>
"""

_SESSIONS_JS = r"""
let SESSIONS = [];
const SELECTED = new Set();

function fmtTs(v){
  if(!v) return '-';
  let d = null;
  if(typeof v === 'number') d = new Date(v > 1e12 ? v : v * 1000);
  else if(/^\d+$/.test(String(v))){ const n = Number(v); d = new Date(n > 1e12 ? n : n * 1000); }
  else d = new Date(v);
  if(!d || isNaN(d.getTime())) return String(v);
  const p = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth()+1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}
function parseUA(ua){
  const s = String(ua || '');
  if(!s) return '未知客户端';
  let app = '浏览器';
  if(/Python-urllib|python-requests|httpx|aiohttp/i.test(s)) app = 'Python 脚本';
  else if(/curl\//i.test(s)) app = 'curl 工具';
  else if(/Edg\//i.test(s)) app = 'Edge';
  else if(/Chrome\//i.test(s)) app = 'Chrome';
  else if(/Firefox\//i.test(s)) app = 'Firefox';
  else if(/Safari\//i.test(s)) app = 'Safari';
  let os = '';
  if(/Windows/i.test(s)) os = 'Windows';
  else if(/iPhone|iPad/i.test(s)) os = 'iOS';
  else if(/Android/i.test(s)) os = 'Android';
  else if(/Macintosh|Mac OS/i.test(s)) os = 'macOS';
  else if(/Linux/i.test(s)) os = 'Linux';
  return os ? `${app} · ${os}` : app;
}
function normSession(raw){
  return {
    sid: String(raw.sid || raw.id || raw.session_id || ''),
    current: !!(raw.current || raw.is_current),
    ip: String(raw.ip || raw.client_ip || '-'),
    ua: String(raw.user_agent || raw.ua || ''),
    method: String(raw.login_method || raw.method || 'password'),
    created: raw.created_at || raw.created || 0,
    active: raw.last_active_at || raw.last_used_at || raw.updated_at || 0,
    expires: raw.expires_at || raw.expire_at || 0,
  };
}
function updateSelBtn(){
  const n = SELECTED.size;
  $('btnKickSelected').textContent = `踢出所选 (${n})`;
  $('btnKickSelected').disabled = n === 0;
}
function render(){
  const q = ($('qFilter').value || '').trim().toLowerCase();
  const list = SESSIONS.filter(s => {
    if(!q) return true;
    return (s.ip + ' ' + s.ua + ' ' + parseUA(s.ua) + ' ' + s.sid + ' ' + s.method).toLowerCase().includes(q);
  });
  const others = SESSIONS.filter(s => !s.current).length;
  $('stTotal').textContent = String(SESSIONS.length);
  $('stOthers').textContent = String(others);
  $('stUser').textContent = _AUTH.username || (_AUTH.uid ? ('UID #' + _AUTH.uid) : '已登录');
  $('btnKickOthers').disabled = others === 0;
  const tb = $('sessRows');
  if(!list.length){
    tb.innerHTML = '<tr><td colspan="9" class="empty">暂无匹配的活跃会话</td></tr>';
    $('chkAll').checked = false;
    updateSelBtn();
    return;
  }
  tb.innerHTML = '';
  let allChecked = true, selectable = 0;
  for(const s of list){
    const tr = document.createElement('tr');
    const checked = !s.current && SELECTED.has(s.sid);
    if(!s.current){ selectable++; if(!checked) allChecked = false; }
    const sidShort = s.sid.length > 14 ? (s.sid.slice(0, 8) + '…' + s.sid.slice(-4)) : s.sid;
    tr.innerHTML = `
      <td>${s.current ? '' : `<input type="checkbox" data-chk="${esc(s.sid)}" ${checked ? 'checked' : ''}>`}</td>
      <td>${s.current ? '<span class="badge b-cur">当前设备</span>' : '<span class="badge b-oth">在线设备</span>'}</td>
      <td><b>${esc(parseUA(s.ua))}</b><div class="tiny" style="max-width:300px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(s.ua)}">${esc(s.ua || '-')}</div></td>
      <td><div class="mono">${esc(s.ip)}</div><div class="tiny">${esc(s.method)}</div></td>
      <td class="mono">${esc(fmtTs(s.created))}</td>
      <td class="mono">${esc(fmtTs(s.active))}</td>
      <td class="mono">${esc(fmtTs(s.expires))}</td>
      <td class="mono" title="${esc(s.sid)}">${esc(sidShort)}</td>
      <td>${s.current
        ? `<button class="btn sm" data-kick="${esc(s.sid)}" data-cur="1">退出当前</button>`
        : `<button class="btn danger sm" data-kick="${esc(s.sid)}" data-cur="0">踢下线</button>`}</td>`;
    tb.appendChild(tr);
  }
  $('chkAll').checked = selectable > 0 && allChecked;
  tb.querySelectorAll('input[data-chk]').forEach(el => {
    el.addEventListener('change', e => {
      const sid = e.target.dataset.chk;
      if(e.target.checked) SELECTED.add(sid); else SELECTED.delete(sid);
      updateSelBtn();
    });
  });
  tb.querySelectorAll('button[data-kick]').forEach(btn => {
    btn.addEventListener('click', () => kickOne(btn.dataset.kick, btn.dataset.cur === '1'));
  });
  updateSelBtn();
}
async function loadSessions(){
  $('btnReload').disabled = true;
  try{
    if(!_AUTH.username){
      const me = await authFetch('/api/user/self');
      if(me.ok){
        const mj = await me.json();
        const u = (mj && mj.data) || {};
        if(u.username) _AUTH.username = u.username;
        if(u.id) _AUTH.uid = String(u.id);
      }
    }
    const res = await authFetch('/api/user/sessions');
    let j = null;
    try{ j = await res.json(); }catch(_){}
    if(!res.ok || !j || j.success === false){
      showMsg((j && j.message) || '请先在管理端登录管理员账号', false, res.status === 401);
      $('sessRows').innerHTML = '<tr><td colspan="9" class="empty">未登录或会话已失效，请先登录管理端</td></tr>';
      return;
    }
    const raw = j.data;
    const arr = Array.isArray(raw) ? raw
      : (raw && Array.isArray(raw.items) ? raw.items
      : (raw && Array.isArray(raw.sessions) ? raw.sessions : []));
    SESSIONS = arr.map(normSession).filter(s => s.sid);
    for(const sid of Array.from(SELECTED)){
      if(!SESSIONS.some(s => s.sid === sid && !s.current)) SELECTED.delete(sid);
    }
    render();
    showMsg(`已刷新：当前共 ${SESSIONS.length} 个活跃登录会话。`, true);
  }catch(e){ showMsg('加载会话失败：' + e, false); }
  finally{ $('btnReload').disabled = false; }
}
async function kickOne(sid, isCur){
  const tip = isCur
    ? '确定退出【当前正在使用】的这个登录会话吗？退出后本页需要重新登录。'
    : `确定把会话 ${sid.slice(0, 12)}… 踢下线吗？`;
  if(!confirm(tip)) return;
  try{
    const res = await authFetch('/api/user/sessions/' + encodeURIComponent(sid), {method:'DELETE'});
    let j = null;
    try{ j = await res.json(); }catch(_){}
    if(!res.ok || (j && j.success === false)){
      showMsg('踢出失败：' + ((j && j.message) || res.status), false);
      return;
    }
    SELECTED.delete(sid);
    if(isCur){
      showMsg('已退出当前会话，正在跳转登录页…', true);
      setTimeout(() => { location.href = '/sign-in'; }, 800);
      return;
    }
    showMsg('已成功将该设备踢下线！', true);
    await loadSessions();
  }catch(e){ showMsg('踢出异常：' + e, false); }
}
async function kickSelected(){
  const list = Array.from(SELECTED);
  if(!list.length) return;
  if(!confirm(`确定将选中的 ${list.length} 个登录设备全部踢下线吗？`)) return;
  $('btnKickSelected').disabled = true;
  let okCnt = 0, failCnt = 0;
  for(const sid of list){
    try{
      const res = await authFetch('/api/user/sessions/' + encodeURIComponent(sid), {method:'DELETE'});
      if(res.ok){ okCnt++; SELECTED.delete(sid); } else { failCnt++; }
    }catch(_){ failCnt++; }
  }
  await loadSessions();
  showMsg(`批量踢出完成：成功 ${okCnt} 个${failCnt ? `，失败 ${failCnt} 个` : ''}。`, failCnt === 0);
}
async function kickOthers(){
  const others = SESSIONS.filter(s => !s.current).length;
  if(!others) return;
  if(!confirm(`确定一键踢出除当前浏览器外的全部 ${others} 个其他设备吗？`)) return;
  $('btnKickOthers').disabled = true;
  try{
    const res = await authFetch('/api/user/sessions/revoke-others', {method:'POST'});
    let j = null;
    try{ j = await res.json(); }catch(_){}
    if(!res.ok || (j && j.success === false)){
      showMsg('一键踢出失败：' + ((j && j.message) || res.status), false);
      return;
    }
    SELECTED.clear();
    await loadSessions();
    showMsg('已一键踢出所有其他登录设备，仅保留当前设备！', true);
  }catch(e){ showMsg('操作异常：' + e, false); }
  finally{ $('btnKickOthers').disabled = false; }
}
$('chkAll').addEventListener('change', e => {
  const checked = e.target.checked;
  for(const s of SESSIONS){
    if(s.current) continue;
    if(checked) SELECTED.add(s.sid); else SELECTED.delete(s.sid);
  }
  render();
});
$('qFilter').addEventListener('input', render);
$('btnReload').addEventListener('click', loadSessions);
$('btnKickSelected').addEventListener('click', kickSelected);
$('btnKickOthers').addEventListener('click', kickOthers);
loadSessions();
"""

# ── 页面 3：/gw-admin/conversations（对话记录审计）────────────────────────

_CONVERSATIONS_MAIN = r"""
<div class="page-hd">
  <div>
    <h1>对话记录</h1>
    <div class="page-sub">网关实时记录的原始请求与模型回复（仅管理员可见，用户端 404），用于排查工具调用与路由情况</div>
  </div>
  <div class="row">
    <select id="selPhase">
      <option value="all" selected>全部阶段</option>
      <option value="request">仅请求</option>
      <option value="response">仅回复</option>
    </select>
    <select id="selLimit">
      <option value="30">最近 30 条</option>
      <option value="60" selected>最近 60 条</option>
      <option value="120">最近 120 条</option>
      <option value="300">最近 300 条</option>
    </select>
    <input type="text" id="qConvo" placeholder="按模型、路径或关键词过滤…" style="width:240px">
    <button class="btn pri" id="btnReload">刷新</button>
  </div>
</div>
<div id="msg" class="msg"></div>
<div id="list"><div class="card empty">加载中…</div></div>
"""

_CONVERSATIONS_JS = r"""
let RECS = [];
function renderConvo(){
  const q = ($('qConvo').value || '').trim().toLowerCase();
  const ph = ($('selPhase') && $('selPhase').value) || 'all';
  const items = RECS.filter(r => {
    if(ph !== 'all' && r.phase !== ph) return false;
    if(!q) return true;
    const blob = `${r.cid} ${r.model} ${r.path} ${r.phase} ${r.request || ''} ${r.response || ''}`.toLowerCase();
    return blob.includes(q);
  });
  if(!items.length){
    $('list').innerHTML = '<div class="card empty">暂无匹配的对话记录</div>';
    return;
  }
  $('list').innerHTML = items.map((r, idx) => {
    const isResp = r.phase === 'response';
    let txt = isResp ? (r.response || '') : (r.request || '');
    try{ if(txt.trim().startsWith('{')) txt = JSON.stringify(JSON.parse(txt), null, 2); }catch(_){}
    return `<div class="rec ${isResp?'resp':''}"><div class="meta" style="display:flex;justify-content:space-between;align-items:center;gap:8px"><span>#${esc(r.cid)} · ${esc(r.ts)} (UTC+8) · ${esc(r.phase)} · ${esc(r.method)} ${esc(r.path)} · model=${esc(r.model)}</span><button class="btn sm" data-copy-idx="${idx}">复制内容</button></div><pre>${esc(txt)}</pre></div>`;
  }).join('');
  $('list').querySelectorAll('button[data-copy-idx]').forEach(btn => {
    btn.addEventListener('click', () => {
      const r = items[Number(btn.dataset.copyIdx)];
      if(!r) return;
      const txt = r.phase === 'response' ? (r.response || '') : (r.request || '');
      navigator.clipboard.writeText(txt).then(() => showMsg(`已复制 #${r.cid} (${r.phase}) 内容`, true), () => {});
    });
  });
}
async function load(){
  $('btnReload').disabled = true;
  try{
    const n = $('selLimit').value || '60';
    const res = await authFetch('/gw-admin/conversations?format=json&n=' + encodeURIComponent(n));
    const j = await res.json();
    if(!res.ok || !j.success){
      showMsg((j && j.message) || '加载失败（请先登录管理端）', false, res.status === 401);
      $('list').innerHTML = '<div class="card empty">未登录或会话已失效，请先登录管理端</div>';
      return;
    }
    RECS = (j.data || []).slice().reverse();
    showMsg(`已加载最近 ${RECS.length} 条记录`, true);
    renderConvo();
  }catch(e){ showMsg('加载异常：' + e, false); }
  finally{ $('btnReload').disabled = false; }
}
$('selPhase').addEventListener('change', renderConvo);
$('selLimit').addEventListener('change', load);
$('qConvo').addEventListener('input', renderConvo);
$('btnReload').addEventListener('click', load);
load();
"""

# ── 页面 4：/gw-admin/payment（支付宝当面付 + USDT 多链直收配置与订单补单）──

_PAYMENT_MAIN = r"""
<div class="page-hd">
  <div>
    <h1>支付配置与订单</h1>
    <div class="page-sub">纯 U (USDT) 零抽成直收引擎 · 支持 USDT 多链公开 RPC + Gate 站内 0 手续费只读 API 全自动入账</div>
  </div>
  <div class="row">
    <button class="btn" id="btnReloadPay">刷新</button>
    <button class="btn" id="btnTestWatch">测试查账连通</button>
    <button class="btn pri" id="btnSavePay">保存配置</button>
    <button class="btn warn" id="btnSyncNewApi">一键同步到 new-api</button>
    <button class="btn" id="btnCopyEnv">复制 Render 环境变量</button>
  </div>
</div>
<div id="msg" class="msg"></div>
<div id="watchTestBox" style="display:none;margin-bottom:14px" class="card"></div>

<div class="card">
  <div class="card-hd">
    <h2>1. 虚拟货币 USDT 多链直收（0 抽成 · 免私钥）</h2>
    <label class="row" style="font-size:13px;cursor:pointer"><input type="checkbox" id="u_enabled"> 启用 USDT 在线充值</label>
  </div>
  <div class="tiny" style="margin:0 0 12px">
    仅填写你的<b>公开收款地址</b>（绝不要填私钥），填哪条链就开放哪条链，客户在收银台可自由切换。系统自动为每笔订单分配唯一小数尾数（如 <code>10.01 USDT</code>），后台只读监听链上到账并自动回调 <code>new-api</code> 加余额。建议填个人链上钱包（如 OKX Web3 / Trust / TronLink），攒够再统一转进 Gate。
  </div>
  <div class="grid2">
    <label class="fld"><span>TRC20 (波场 TRON) 收款地址（T 开头）</span><input type="text" id="u_trc20" placeholder="T...（留空则不开放该链）"></label>
    <label class="fld"><span>BEP20 (BNB Smart Chain) 收款地址（0x 开头）</span><input type="text" id="u_bsc" placeholder="0x...（留空则不开放该链）"></label>
    <label class="fld"><span>Polygon (PoS) 收款地址（0x 开头，Gas 极低）</span><input type="text" id="u_polygon" placeholder="0x...（留空则不开放该链）"></label>
    <label class="fld"><span>Arbitrum One 收款地址（0x 开头，Gas 极低）</span><input type="text" id="u_arbitrum" placeholder="0x...（留空则不开放该链）"></label>
    <label class="fld"><span>1 USDT 折合订单金额（与 new-api Price 一致，纯 U 结算默认 1）</span><input type="number" step="0.01" id="u_rate" value="1"></label>
    <label class="fld"><span>TronGrid API Key（可选，留空也可免费监听 TRC20）</span><input type="text" id="u_tronkey" placeholder="可选：高并发时填写可提高 TronGrid 限额"></label>
  </div>
  <div style="margin-top:16px;padding-top:14px;border-top:1px solid var(--line)">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">
      <b style="font-size:13.5px;color:#86efac">Gate 站内划转（扫码 / UID · 0 手续费秒到）</b>
      <span id="gateWatchBadge" class="badge b-oth">手动核验模式</span>
    </div>
    <div class="tiny" style="margin:0 0 12px">
      填好 Gate UID 后，用户端钱包会显示「Gate 扫码 (0手续费)」入口，USDT 收银台也会出现「Gate 站内 · 0费」标签。如在手机 Gate App 保存了「Gate Pay 个人收款码」截图，可在下方一键上传替换默认 UID 二维码；如需 0 手续费站内转账也全自动入账，可填一个 <b>仅勾选钱包只读权限</b> 的 Gate API Key（严禁勾提币和交易权限）。
    </div>
    <div class="grid2">
      <label class="fld"><span>Gate 收款 UID（纯数字，留空则不开放 Gate 站内通道）</span><input type="text" id="u_gate_uid" placeholder="例如：63052608"></label>
      <label class="fld"><span>Gate 个人收款码二维码原文（可选，优先级次于上传图片）</span><input type="text" id="u_gate_qr_text" placeholder="可选：粘贴从 Gate App 收款码解析出的链接/文本"></label>
      <div class="fld">
        <span>Gate App 个人收款码截图（可选：上传后收银台直接展示该收款码）</span>
        <div class="row" style="gap:8px;align-items:center">
          <input type="file" id="u_gate_qr_file" accept="image/png,image/jpeg,image/webp" style="max-width:220px;font-size:12px">
          <button type="button" class="btn sm" id="btnClearGateImg">清除图片</button>
        </div>
        <div id="gateQrPreviewWrap" style="display:none;margin-top:8px">
          <img id="gateQrPreview" alt="Gate 收款码预览" style="width:96px;height:96px;border-radius:6px;background:#fff;padding:4px;object-fit:contain;border:1px solid var(--line2)">
        </div>
      </div>
      <div class="fld">
        <span>Gate 只读 API（可选：开启同站划转全自动 6 秒入账）</span>
        <input type="text" id="u_gate_key" placeholder="Gate API Key（仅勾钱包只读权限）" style="margin-bottom:6px">
        <input type="password" id="u_gate_sec" placeholder="Gate API Secret（留空保持不变）">
        <div class="tiny" id="gSecHint">未配置（仅手动补单模式）</div>
      </div>
    </div>
  </div>
</div>

<details class="card" style="padding:14px 18px">
  <summary style="cursor:pointer;font-size:13.5px;font-weight:600;color:var(--muted);user-select:none">
    备用通道：支付宝当面付（当前全站已切换纯 U 结算，默认关闭）
  </summary>
  <div style="margin-top:14px">
    <div class="card-hd" style="margin-bottom:10px">
      <span class="tiny" style="margin:0">异步回调地址：<code id="aNotifyUrl" class="mono"></code></span>
      <label class="row" style="font-size:13px;cursor:pointer"><input type="checkbox" id="a_enabled"> 启用该备用通道</label>
    </div>
    <div class="grid2">
      <label class="fld"><span>应用 APPID</span><input type="text" id="a_appid" placeholder="例如：2021004123456789"></label>
      <label class="fld"><span>网关地址</span><input type="text" id="a_gateway" value="https://openapi.alipay.com/gateway.do"></label>
      <label class="fld"><span>应用私钥 RSA2（<span id="aPkHint">未配置</span>；留空不修改）</span><textarea id="a_priv" rows="2" placeholder="粘贴应用私钥"></textarea></label>
      <label class="fld"><span>支付宝公钥 RSA2</span><textarea id="a_pub" rows="2" placeholder="粘贴支付宝公钥"></textarea></label>
    </div>
  </div>
</details>

<div class="card">
  <div class="card-hd"><h2>3. 内部易支付（EPay）通信参数</h2></div>
  <div class="grid2">
    <label class="fld"><span>内置 EPay 网关地址（同步到 new-api PayAddress）</span><input type="text" id="e_addr" readonly></label>
    <label class="fld"><span>商户 ID (EpayId)</span><input type="text" id="e_pid" value="1001"></label>
    <label class="fld"><span>通信密钥 (EpayKey，点击上方「一键同步到 new-api」自动对齐)</span><input type="text" id="e_key"></label>
    <label class="fld"><span>订单有效期（分钟，5–120）</span><input type="number" id="e_exp" value="20"></label>
  </div>
</div>

<div class="card">
  <div class="card-hd">
    <h2>4. 收银台实时订单流水与手动补单</h2>
    <button class="btn sm" id="btnReloadOrders">刷新订单</button>
  </div>
  <div class="tbl-wrap">
    <table>
      <thead>
        <tr>
          <th>订单号</th>
          <th>支付方式</th>
          <th>订单金额</th>
          <th>USDT 精确额 / 网络</th>
          <th>状态</th>
          <th>链上 TX / 站内流水号</th>
          <th>创建时间</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody id="ordRows"><tr><td colspan="8" class="empty">加载中…</td></tr></tbody>
    </table>
  </div>
</div>
"""

_PAYMENT_JS = r"""
let PAY_CFG = null;
let GATE_QR_IMG_VAL = '';
function setGateQrPreview(src){
  GATE_QR_IMG_VAL = src || '';
  if(GATE_QR_IMG_VAL){
    $('gateQrPreview').src = GATE_QR_IMG_VAL;
    $('gateQrPreviewWrap').style.display = 'block';
  }else{
    $('gateQrPreview').removeAttribute('src');
    $('gateQrPreviewWrap').style.display = 'none';
  }
}
function fmtTs(ts){
  if(!ts) return '-';
  const d = new Date(Number(ts) * 1000);
  const p = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth()+1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}
function fillPayCfg(c){
  PAY_CFG = c;
  $('e_addr').value = c.pay_address || '';
  $('e_pid').value = c.epay_pid || '1001';
  $('e_key').value = c.epay_key || '';
  $('e_exp').value = c.order_expire_minutes || 20;
  $('aNotifyUrl').textContent = c.alipay_notify_url || '';
  $('a_enabled').checked = !!(c.alipay && c.alipay.enabled);
  $('a_appid').value = (c.alipay && c.alipay.app_id) || '';
  $('a_gateway').value = (c.alipay && c.alipay.gateway_url) || 'https://openapi.alipay.com/gateway.do';
  $('a_pub').value = (c.alipay && c.alipay.public_key) || '';
  $('a_priv').value = '';
  $('aPkHint').textContent = (c.alipay && c.alipay.has_private_key) ? c.alipay.private_key_hint : '未配置';
  $('u_enabled').checked = !!(c.usdt && c.usdt.enabled);
  $('u_rate').value = (c.usdt && c.usdt.usdt_cny_rate) || 1;
  $('u_tronkey').value = (c.usdt && c.usdt.trongrid_api_key) || '';
  const addrs = (c.usdt && c.usdt.addresses) || {};
  $('u_trc20').value = addrs.trc20 || '';
  $('u_bsc').value = addrs.bsc || '';
  $('u_polygon').value = addrs.polygon || '';
  $('u_arbitrum').value = addrs.arbitrum || '';
  $('u_gate_uid').value = addrs.gate_internal || '';
  $('u_gate_qr_text').value = (c.usdt && c.usdt.gate_qr_text) || '';
  setGateQrPreview((c.usdt && c.usdt.gate_qr_image) || '');
  $('u_gate_key').value = (c.usdt && c.usdt.gate_api_key) || '';
  $('u_gate_sec').value = '';
  $('gSecHint').textContent = (c.usdt && c.usdt.has_gate_api_secret)
    ? ('Secret ' + c.usdt.gate_api_secret_hint + '；留空不修改')
    : '未配置（仅手动补单模式）';
  const gw = !!(c.usdt && c.usdt.gate_auto_watch);
  $('gateWatchBadge').className = 'badge ' + (gw ? 'b-cur' : 'b-oth');
  $('gateWatchBadge').textContent = gw ? '已启用自动查账' : '手动核验模式';
}
function collectPayPayload(){
  return {
    epay_pid: $('e_pid').value.trim() || '1001',
    epay_key: $('e_key').value.trim(),
    order_expire_minutes: parseInt($('e_exp').value, 10) || 20,
    alipay: {
      enabled: $('a_enabled').checked,
      app_id: $('a_appid').value.trim(),
      gateway_url: $('a_gateway').value.trim(),
      public_key: $('a_pub').value.trim(),
      private_key: $('a_priv').value.trim(),
    },
    usdt: {
      enabled: $('u_enabled').checked,
      usdt_cny_rate: parseFloat($('u_rate').value) || 1,
      trongrid_api_key: $('u_tronkey').value.trim(),
      gate_qr_text: $('u_gate_qr_text').value.trim(),
      gate_qr_image: GATE_QR_IMG_VAL,
      gate_api_key: $('u_gate_key').value.trim(),
      gate_api_secret: $('u_gate_sec').value.trim(),
      addresses: {
        trc20: $('u_trc20').value.trim(),
        gate_internal: $('u_gate_uid').value.trim(),
        bsc: $('u_bsc').value.trim(),
        polygon: $('u_polygon').value.trim(),
        arbitrum: $('u_arbitrum').value.trim(),
      },
    },
  };
}
async function loadPayCfg(){
  try{
    const res = await authFetch('/gw-admin/payment/config');
    const j = await res.json();
    if(!res.ok || !j.success){
      showMsg((j && j.message) || '加载失败（请先登录管理端）', false, res.status === 401);
      return;
    }
    fillPayCfg(j.data);
  }catch(e){ showMsg('加载支付配置异常：' + e, false); }
}
async function loadOrders(){
  try{
    const res = await authFetch('/gw-admin/payment/orders');
    const j = await res.json();
    if(!res.ok || !j.success){ return; }
    const list = j.data || [];
    const tb = $('ordRows');
    if(!list.length){
      tb.innerHTML = '<tr><td colspan="8" class="empty">暂无支付订单</td></tr>';
      return;
    }
    tb.innerHTML = list.map(o => {
      const stCls = o.status === 'paid' ? 'b-cur' : (o.status === 'expired' ? 'b-oth' : 'b-anthropic');
      const stTxt = o.status === 'paid' ? '已到账' : (o.status === 'expired' ? '已过期' : '待支付');
      const isU = (o.type === 'usdt' || o.type === 'gate');
      const netLbl = o.usdt_network === 'gate_internal' ? 'GATE 站内 (0费)' : (o.usdt_network || '').toUpperCase();
      const usdtInfo = isU ? `<span class="mono">${esc(o.usdt_amount)} USDT</span><div class="tiny">${esc(netLbl)}</div>` : '-';
      const payBadge = o.type === 'gate'
        ? '<span class="badge b-cur">Gate 0费</span>'
        : (o.type === 'usdt' ? '<span class="badge b-google">USDT</span>' : '<span class="badge b-openai">支付宝</span>');
      const claimTag = (o.status === 'pending' && o.payer_note)
        ? `<div class="tiny" style="color:#fde047;margin-top:2px" title="${esc(o.payer_note)}">已标已转: ${esc(o.payer_note.slice(0, 16))}</div>`
        : '';
      const txShort = o.tx_hash ? (o.tx_hash.length > 18 ? o.tx_hash.slice(0, 10) + '…' + o.tx_hash.slice(-6) : o.tx_hash) : '-';
      const act = o.status === 'paid'
        ? '<span class="tiny">已完成</span>'
        : `<button class="btn sm warn" data-confirm="${esc(o.out_trade_no)}">手动补单</button>`;
      return `<tr>
        <td class="mono">${esc(o.out_trade_no)}</td>
        <td>${payBadge}</td>
        <td class="mono">${esc(o.money)} U</td>
        <td>${usdtInfo}</td>
        <td><span class="badge ${stCls}">${stTxt}</span>${claimTag}</td>
        <td class="mono" title="${esc(o.tx_hash || '')}">${esc(txShort)}</td>
        <td class="mono">${esc(fmtTs(o.created_at))}</td>
        <td>${act}</td>
      </tr>`;
    }).join('');
    tb.querySelectorAll('button[data-confirm]').forEach(btn => {
      btn.addEventListener('click', () => confirmOrder(btn.dataset.confirm));
    });
  }catch(_){}
}
async function confirmOrder(oid){
  if(!confirm(`确认已收到订单 ${oid} 的款项，并立即回调 new-api 给用户加余额吗？`)) return;
  try{
    const res = await authFetch('/gw-admin/payment/orders/' + encodeURIComponent(oid) + '/confirm', {method:'POST'});
    const j = await res.json();
    showMsg((j && j.message) || '操作完成', !!(res.ok && j && j.success));
    await loadOrders();
  }catch(e){ showMsg('补单异常：' + e, false); }
}
async function savePayCfg(){
  $('btnSavePay').disabled = true;
  try{
    const res = await authFetch('/gw-admin/payment/config', {
      method:'PUT', headers:{'Content-Type':'application/json'},
      body: JSON.stringify(collectPayPayload()),
    });
    const j = await res.json();
    if(!res.ok || !j.success){
      showMsg((j && j.message) || '保存失败', false, res.status === 401);
      return false;
    }
    fillPayCfg(j.data);
    showMsg('支付配置已保存并立即热生效！如需同步给用户端显示，请点击「一键同步到 new-api」。', true);
    return true;
  }catch(e){ showMsg('保存异常：' + e, false); return false; }
  finally{ $('btnSavePay').disabled = false; }
}
async function syncNewApiPay(){
  $('btnSyncNewApi').disabled = true;
  try{
    const ok = await savePayCfg();
    if(!ok || !PAY_CFG) return;
    const methods = [];
    if(PAY_CFG.alipay && PAY_CFG.alipay.enabled){
      methods.push({icon:'SiAlipay', name:'支付宝', type:'alipay'});
    }
    const activeNets = PAY_CFG.active_usdt_networks || [];
    if(PAY_CFG.usdt && PAY_CFG.usdt.enabled && activeNets.includes('gate_internal')){
      methods.push({icon:'SiTether', name:'Gate 扫码 (0手续费)', type:'gate'});
    }
    if(PAY_CFG.usdt && PAY_CFG.usdt.enabled && activeNets.some(n => n !== 'gate_internal')){
      methods.push({icon:'SiTether', name:'USDT (链上充值)', type:'usdt'});
    }
    const pairs = [
      ['PayAddress', PAY_CFG.pay_address],
      ['EpayId', PAY_CFG.epay_pid],
      ['EpayKey', PAY_CFG.epay_key],
      ['PayMethods', JSON.stringify(methods)],
      ['Price', '1'],
      ['USDExchangeRate', '1'],
      ['DisplayInCurrencyEnabled', 'true'],
      ['general_setting.quota_display_type', 'CUSTOM'],
      ['general_setting.custom_currency_symbol', 'U'],
      ['general_setting.custom_currency_exchange_rate', '1'],
    ];
    for(const [k, v] of pairs){
      const r = await authFetch('/api/option/', {
        method:'PUT', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({key: k, value: String(v)}),
      }).then(x => x.json());
      if(!r || !r.success){
        showMsg(`同步 ${k} 到 new-api 失败：` + JSON.stringify(r), false);
        return;
      }
    }
    showMsg(`已成功同步支付通道（${methods.map(m => m.name).join(' + ') || '未启用通道'}）到 new-api，用户端钱包页已可立即下单！`, true);
  }catch(e){ showMsg('同步异常：' + e, false); }
  finally{ $('btnSyncNewApi').disabled = false; }
}
function copyRenderEnv(){
  const p = collectPayPayload();
  const lines = [
    `EPAY_PID=${p.epay_pid}`,
    `EPAY_KEY=${p.epay_key}`,
    `PAY_EXPIRE_MINUTES=${p.order_expire_minutes}`,
    `USDT_ENABLED=${p.usdt.enabled ? 'true' : 'false'}`,
    `USDT_CNY_RATE=${p.usdt.usdt_cny_rate}`,
    `USDT_TRC20_ADDRESS=${p.usdt.addresses.trc20}`,
    p.usdt.addresses.gate_internal ? `GATE_UID=${p.usdt.addresses.gate_internal}` : '',
    p.usdt.gate_qr_text ? `GATE_QR_TEXT=${p.usdt.gate_qr_text}` : '',
    p.usdt.gate_api_key ? `GATE_API_KEY=${p.usdt.gate_api_key}` : '',
    p.usdt.gate_api_secret ? `GATE_API_SECRET=${p.usdt.gate_api_secret}` : '',
    `USDT_BSC_ADDRESS=${p.usdt.addresses.bsc}`,
    `USDT_POLYGON_ADDRESS=${p.usdt.addresses.polygon}`,
    `USDT_ARBITRUM_ADDRESS=${p.usdt.addresses.arbitrum}`,
    p.usdt.trongrid_api_key ? `TRONGRID_API_KEY=${p.usdt.trongrid_api_key}` : '',
    `ALIPAY_ENABLED=${p.alipay.enabled ? 'true' : 'false'}`,
    `ALIPAY_APP_ID=${p.alipay.app_id}`,
    `ALIPAY_PUBLIC_KEY=${p.alipay.public_key.replace(/\r?\n/g, '\\n')}`,
    p.alipay.private_key ? `ALIPAY_PRIVATE_KEY=${p.alipay.private_key.replace(/\r?\n/g, '\\n')}` : '# ALIPAY_PRIVATE_KEY=<粘贴你的应用私钥>',
  ].filter(Boolean).join('\n');
  navigator.clipboard.writeText(lines).then(
    () => showMsg('已复制 Render 环境变量模板，粘贴到 Render 后台 Environment 即可防止重启丢配置！', true),
    () => showMsg('复制失败，请手动保存配置', false)
  );
}
$('u_gate_qr_file').addEventListener('change', e => {
  const f = e.target.files && e.target.files[0];
  if(!f) return;
  const rd = new FileReader();
  rd.onload = () => {
    const img = new Image();
    img.onload = () => {
      const maxD = 360;
      const scale = Math.min(1, maxD / Math.max(img.width || 1, img.height || 1));
      const cv = document.createElement('canvas');
      cv.width = Math.max(1, Math.round(img.width * scale));
      cv.height = Math.max(1, Math.round(img.height * scale));
      cv.getContext('2d').drawImage(img, 0, 0, cv.width, cv.height);
      const dataUrl = cv.toDataURL('image/png');
      setGateQrPreview(dataUrl);
      showMsg('已加载 Gate 收款码图片，点击「保存支付配置」后立即生效！', true);
    };
    img.src = rd.result;
  };
  rd.readAsDataURL(f);
});
$('btnClearGateImg').addEventListener('click', () => {
  $('u_gate_qr_file').value = '';
  setGateQrPreview('');
  showMsg('已清除收款码图片（点击「保存支付配置」生效）', true);
});
async function testWatchers(){
  $('btnTestWatch').disabled = true;
  const box = $('watchTestBox');
  box.style.display = 'block';
  box.innerHTML = '<div class="tiny" style="margin:0">正在实时探测 Gate 只读 API 与全部已启用链上 RPC 节点…</div>';
  try{
    const res = await authFetch('/gw-admin/payment/test-watch', {method:'POST'});
    const j = await res.json();
    if(!res.ok || !j.success){
      box.innerHTML = `<div class="tiny" style="margin:0;color:#fca5a5">测试失败：${esc((j && j.message) || res.status)}</div>`;
      return;
    }
    const list = j.data || [];
    if(!list.length){
      box.innerHTML = '<div class="tiny" style="margin:0">当前未启用任何 USDT / Gate 收款通道。</div>';
      return;
    }
    box.innerHTML = '<div style="font-size:13px;font-weight:600;margin-bottom:8px">实时查账连通检测结果</div>'
      + list.map(it => {
        const cls = it.ok ? (it.mode === 'manual' ? 'b-oth' : 'b-cur') : 'b-anthropic';
        const tag = it.ok ? (it.mode === 'manual' ? '手动模式' : `连通 ${it.ms}ms`) : `失败 ${it.ms}ms`;
        return `<div style="display:flex;align-items:center;gap:10px;padding:4px 0;font-size:12.5px"><span class="badge ${cls}">${esc(tag)}</span><b>${esc(it.label)}</b><span style="color:var(--muted)">${esc(it.detail)}</span></div>`;
      }).join('');
    const allOk = list.every(it => it.ok);
    showMsg(allOk ? `全部 ${list.length} 个收款通道查账连通测试通过！` : '部分通道查账异常，请查看上方检测明细', allOk);
  }catch(e){
    box.innerHTML = `<div class="tiny" style="margin:0;color:#fca5a5">检测异常：${esc(e)}</div>`;
  }finally{ $('btnTestWatch').disabled = false; }
}
$('btnTestWatch').addEventListener('click', testWatchers);
$('btnReloadPay').addEventListener('click', () => { loadPayCfg(); loadOrders(); });
$('btnReloadOrders').addEventListener('click', loadOrders);
$('btnSavePay').addEventListener('click', savePayCfg);
$('btnSyncNewApi').addEventListener('click', syncNewApiPay);
$('btnCopyEnv').addEventListener('click', copyRenderEnv);
loadPayCfg();
loadOrders();
"""

_CONSOLE_HTML = _build_page('路由与费率', 'console', _CONSOLE_MAIN, _CONSOLE_JS)
_PAYMENT_HTML = _build_page('支付配置', 'payment', _PAYMENT_MAIN, _PAYMENT_JS)
_SESSIONS_HTML = _build_page('登录会话', 'sessions', _SESSIONS_MAIN, _SESSIONS_JS)
_CONVERSATIONS_HTML = _build_page('对话记录', 'conversations', _CONVERSATIONS_MAIN, _CONVERSATIONS_JS)


def handle(handler, method, path, body, headers):
    """处理 /gw-admin/* 管理端专属请求。"""
    bare = path.split('?', 1)[0].rstrip('/')
    if bare == '/gw-admin/console' and method in ('GET', 'HEAD'):
        _send(handler, 200, 'text/html; charset=utf-8',
              b'' if method == 'HEAD' else _CONSOLE_HTML)
        return

    if bare == '/gw-admin/sessions' and method in ('GET', 'HEAD'):
        _send(handler, 200, 'text/html; charset=utf-8',
              b'' if method == 'HEAD' else _SESSIONS_HTML)
        return

    if bare == '/gw-admin/payment' and method in ('GET', 'HEAD'):
        _send(handler, 200, 'text/html; charset=utf-8',
              b'' if method == 'HEAD' else _PAYMENT_HTML)
        return

    if bare == '/gw-admin/payment/config':
        ok, st, msg = verify_admin(headers)
        if not ok:
            _send_json(handler, st, {'success': False, 'message': msg})
            return
        if method == 'GET':
            _send_json(handler, 200, {'success': True, 'data': payment_store.admin_config_view()})
            return
        if method in ('PUT', 'POST'):
            try:
                payload = json.loads(body or b'{}')
            except Exception as e:
                _send_json(handler, 400, {'success': False, 'message': f'JSON 格式错误: {e}'})
                return
            payment_store.save_config(payload)
            _send_json(handler, 200, {'success': True, 'data': payment_store.admin_config_view()})
            return
        _send_json(handler, 405, {'success': False, 'message': 'Method Not Allowed'})
        return

    if bare == '/gw-admin/payment/test-watch':
        ok, st, msg = verify_admin(headers)
        if not ok:
            _send_json(handler, st, {'success': False, 'message': msg})
            return
        if method != 'POST':
            _send_json(handler, 405, {'success': False, 'message': 'Method Not Allowed'})
            return
        _send_json(handler, 200, {'success': True, 'data': payment_store.test_watchers()})
        return

    if bare == '/gw-admin/payment/orders':
        ok, st, msg = verify_admin(headers)
        if not ok:
            _send_json(handler, st, {'success': False, 'message': msg})
            return
        if method == 'GET':
            _send_json(handler, 200, {'success': True, 'data': payment_store.list_orders(100)})
            return
        _send_json(handler, 405, {'success': False, 'message': 'Method Not Allowed'})
        return

    if bare.startswith('/gw-admin/payment/orders/') and bare.endswith('/confirm'):
        ok, st, msg = verify_admin(headers)
        if not ok:
            _send_json(handler, st, {'success': False, 'message': msg})
            return
        if method != 'POST':
            _send_json(handler, 405, {'success': False, 'message': 'Method Not Allowed'})
            return
        from urllib.parse import unquote
        oid = unquote(bare[len('/gw-admin/payment/orders/'):-len('/confirm')])
        paid_ok, detail, ord_obj = payment_store.mark_order_paid(oid, manual=True)
        _send_json(handler, 200 if paid_ok else 400, {'success': paid_ok, 'message': detail, 'data': ord_obj})
        return

    if bare == '/gw-admin/conversations':
        if method not in ('GET', 'HEAD'):
            _send_json(handler, 405, {'success': False, 'message': 'Method Not Allowed'})
            return
        q = parse_qs(urlparse(path).query)
        fmt = (q.get('format') or ['html'])[0]
        if fmt != 'json':
            _send(handler, 200, 'text/html; charset=utf-8',
                  b'' if method == 'HEAD' else _CONVERSATIONS_HTML)
            return
        ok, st, msg = verify_admin(headers)
        if not ok:
            _send_json(handler, st, {'success': False, 'message': msg})
            return
        try:
            n = int((q.get('n') or ['60'])[0])
        except Exception:
            n = 60
        recs = conversation_store.recent(n)
        _send_json(handler, 200, {'success': True, 'data': recs})
        return

    if bare == '/gw-admin/policy':
        ok, st, msg = verify_admin(headers)
        if not ok:
            _send_json(handler, st, {'success': False, 'message': msg})
            return
        if method == 'GET':
            _send_json(handler, 200, build_policy_view())
            return
        if method in ('PUT', 'POST'):
            try:
                payload = json.loads(body or b'{}')
            except Exception as e:
                _send_json(handler, 400, {'success': False, 'message': f'JSON 格式错误: {e}'})
                return
            if not isinstance(payload, dict):
                _send_json(handler, 400, {'success': False, 'message': '请求体必须为 JSON 对象'})
                return
            policy_store.save(payload)
            _send_json(handler, 200, build_policy_view())
            return
        _send_json(handler, 405, {'success': False, 'message': 'Method Not Allowed'})
        return

    _send_json(handler, 404, {'message': 'Not Found'})
