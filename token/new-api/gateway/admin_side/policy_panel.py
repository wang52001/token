"""gateway/admin_side/policy_panel.py - 管理端「路由与费率 / 登录会话 / 对话记录」控制台与 API

仅挂载在管理端（/gw-admin/console、/gw-admin/sessions、/gw-admin/conversations、/gw-admin/policy），
用户端路由表已将 /gw-admin 明确封禁为 404。不引用 user_side 任何模块，仅通过 policy_store /
conversation_store 读写共享数据。

鉴权：管理端数据 API（/gw-admin/policy、/gw-admin/conversations?format=json）均透传当前会话
Cookie / Authorization(Bearer) 到上游 new-api 的 GET /api/user/self，必须验证 role >= 10（管理员）
后才放行；前端 HTML 壳页自动通过 POST /api/user/auth/refresh 换取短期 Bearer Token，完整兼容
new-api v1.0.0-rc.35 的 HttpOnly Refresh Cookie + 内存 JWT 机制。
"""

import http.client
import json
from urllib.parse import parse_qs, urlparse

import config
import conversation_store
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
    rate = float(pol['billing'].get('usd_exchange_rate') or 7.3)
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


_CONSOLE_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>中转站 · 路由与双价策略控制台</title>
<style>
  :root{--bg:#0f172a;--card:#1e293b;--line:#334155;--text:#e2e8f0;--muted:#94a3b8;--pri:#38bdf8;--ok:#22c55e;--warn:#f59e0b;--err:#ef4444;}
  *{box-sizing:border-box}
  body{margin:0;padding:24px;background:var(--bg);color:var(--text);font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}
  .wrap{max-width:1360px;margin:0 auto}
  .top{display:flex;justify-content:space-between;align-items:center;margin-bottom:18px;flex-wrap:wrap;gap:12px}
  h1{margin:0;font-size:20px}
  .sub{color:var(--muted);font-size:13px;margin-top:4px}
  .card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px 20px;margin-bottom:18px}
  .card h2{margin:0 0 12px;font-size:16px;color:#fff}
  .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(290px,1fr));gap:12px}
  label.sw{display:flex;align-items:flex-start;gap:10px;padding:10px 12px;border:1px solid var(--line);border-radius:8px;cursor:pointer;background:rgba(15,23,42,.45)}
  label.sw input{margin-top:3px;transform:scale(1.15)}
  .sw-t{font-weight:600;color:#fff}
  .sw-d{font-size:12px;color:var(--muted)}
  .row{display:flex;gap:12px;flex-wrap:wrap;align-items:center;margin-top:12px}
  select,input[type=text],input[type=number]{background:#0b1220;color:var(--text);border:1px solid var(--line);border-radius:6px;padding:6px 8px;font-size:13px}
  input[type=number]{width:84px;text-align:right}
  .btn{background:var(--pri);color:#062033;border:none;border-radius:8px;padding:8px 16px;font-weight:700;cursor:pointer;font-size:13px}
  .btn.sec{background:#334155;color:#e2e8f0}
  .btn.ok{background:var(--ok);color:#052e16}
  .btn:disabled{opacity:.5;cursor:not-allowed}
  table{width:100%;border-collapse:collapse;font-size:13px}
  th,td{border-bottom:1px solid var(--line);padding:8px 6px;text-align:left;vertical-align:middle}
  th{color:var(--muted);font-weight:600;white-space:nowrap}
  .badge{display:inline-block;padding:2px 7px;border-radius:999px;font-size:11px;font-weight:700}
  .b-openai{background:#0ea5e933;color:#7dd3fc}
  .b-anthropic{background:#f59e0b33;color:#fcd34d}
  .b-google{background:#22c55e33;color:#86efac}
  .preview{background:#0b1220;border:1px solid var(--line);border-radius:8px;padding:12px;margin-top:12px;font-size:13px}
  .preview code{color:#7dd3fc}
  .msg{padding:10px 14px;border-radius:8px;margin-bottom:14px;display:none;font-weight:600}
  .msg.ok{display:block;background:#14532d;color:#bbf7d0;border:1px solid #22c55e}
  .msg.err{display:block;background:#450a0a;color:#fecaca;border:1px solid #ef4444}
  .mono{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12px}
  .tiny{font-size:11px;color:var(--muted)}
  .scale-tag{color:#fcd34d;font-weight:700}
</style>
</head>
<body>
<div class="wrap">
  <div class="top">
    <div>
      <h1>中转站 · 三渠道路由 &amp; 前后台双价控制台</h1>
      <div class="sub">仅管理端可见（用户端 404）· 修改后热生效，不重启网关 · 用户端展示 Token 自动与前台单价及实际扣费对齐</div>
    </div>
    <div class="row" style="margin:0">
      <a class="btn sec" href="/console/channel" style="text-decoration:none">← 返回渠道管理</a>
      <a class="btn sec" href="/gw-admin/sessions" style="text-decoration:none">🔐 登录会话</a>
      <a class="btn sec" href="/gw-admin/conversations" style="text-decoration:none">💬 对话记录</a>
      <button class="btn" id="btnReload">刷新</button>
      <button class="btn ok" id="btnSave">保存并立即生效</button>
      <button class="btn" id="btnSyncRatios" style="background:var(--warn);color:#291500">同步真实倍率到 new-api</button>
    </div>
  </div>
  <div id="msg" class="msg"></div>

  <div class="card">
    <h2>1. 三渠道路由与额度兜底策略（不分游乐场与自配客户端）</h2>
    <div class="grid">
      <label class="sw"><input type="checkbox" id="r_chat_only"><div><div class="sw-t">纯聊天走对话模型渠道 (#12)</div><div class="sw-d">不带 tools 的请求统一走对话渠道（-chat 别名），不分游乐场还是自配客户端</div></div></label>
      <label class="sw"><input type="checkbox" id="r_ag_on"><div><div class="sw-t">启用反重力 Gemini 渠道 (-ag)</div><div class="sw-d">接入反重力渠道后打开；启用后 Gemini 走反重力，并激活 Claude/GPT 兜底链路</div></div></label>
      <label class="sw"><input type="checkbox" id="r_pref_gem"><div><div class="sw-t">优先使用 Gemini 额度</div><div class="sw-d">反重力开启后，Gemini/Claude 工具调用及兜底均优先消耗反重力 Gemini 额度</div></div></label>
      <label class="sw"><input type="checkbox" id="r_failover"><div><div class="sw-t">额度耗尽自动切换兜底</div><div class="sw-d">ChatGPT Plus (#13) 额度用完 / 429 / 502 / 503 时自动切反重力 Gemini，且绝不泄露模型名</div></div></label>
      <label class="sw"><input type="checkbox" id="r_gpt_gem"><div><div class="sw-t">GPT 工具调用也直接优先 Gemini</div><div class="sw-d">关闭（默认）：GPT 9 模型优先走你的 ChatGPT Plus (#13)，用完再切反重力；开启：直接先走反重力</div></div></label>
      <label class="sw"><input type="checkbox" id="r_chat_gem"><div><div class="sw-t">纯聊天也直接优先反重力 Gemini</div><div class="sw-d">关闭（默认）：纯聊天先走对话渠道 (#12)，故障才切反重力；开启：连纯聊天也直接先走反重力</div></div></label>
    </div>
    <div class="row">
      <span>Claude 工具调用首选（未开优先 Gemini 时）：</span>
      <select id="r_claude_backend">
        <option value="codex">渠道 #13 ChatGPT Plus (gpt-5.6-luna)</option>
        <option value="antigravity">反重力 Gemini 渠道 (-ag)</option>
      </select>
      <span>GPT 兜底反重力目标：</span><input type="text" id="r_ag_gpt" style="width:155px">
      <span>Claude 兜底反重力目标：</span><input type="text" id="r_ag_claude" style="width:155px">
      <label style="display:flex;align-items:center;gap:6px"><input type="checkbox" id="r_gem_chat_ag"> Gemini 纯聊天直连反重力</label>
    </div>
    <div class="preview" id="routePreview">加载中…</div>
  </div>

  <div class="card">
    <h2>2. 前台展示价（低倍率） vs 后台真实扣费价（管理员可调）</h2>
    <div class="row" style="margin-top:0;margin-bottom:12px">
      <span>汇率（1 USD = 元）：</span><input type="number" step="0.01" id="b_rate" value="7.3">
      <span>一键批量按真实倍数设置：</span><input type="number" step="0.1" id="batchMul" value="5.0">
      <button class="btn sec" id="btnApplyFromDisplay">按当前前台价 × 倍数 → 更新后台真实价</button>
      <button class="btn sec" id="btnApplyFromReal">按当前后台真实价 ÷ 倍数 → 更新前台展示价</button>
    </div>
    <div class="tiny" style="margin-bottom:10px">
      说明：所有金额直接按 <b>人民币 元/1M tokens</b> 编辑（自动换算 USD 存盘）。例如前台填 <b>10 元/1M</b>、后台填 <b>50 元/1M</b>，换算系数自动为 <b>×5.00</b>；用户真实用 10K Token 时，后台真实扣 <b>¥0.50</b>，用户端实时响应/日志/看板自动展示 <b>50K Token × ¥10/1M = ¥0.50</b>，账单严丝合缝。<br>
      提示：修改「后台真实价」后，点击右上角 <b>「同步真实倍率到 new-api」</b> 即可写入数据库扣费（也可运行 <code>provision_models.py ... run</code> 同步三渠道与限模令牌）；Render 容器重启会重置临时磁盘，长期配置请同步更新仓库 <code>gateway/runtime_policy.json</code>。
    </div>
    <div style="overflow-x:auto">
      <table>
        <thead>
          <tr>
            <th>模型</th>
            <th>前台展示输入<br><span class="tiny">元/1M (倍率)</span></th>
            <th>前台展示输出<br><span class="tiny">元/1M</span></th>
            <th>后台真实输入<br><span class="tiny">元/1M (倍率)</span></th>
            <th>后台真实输出<br><span class="tiny">元/1M</span></th>
            <th>Token 换算系数<br><span class="tiny">输入 / 输出</span></th>
            <th>10K 真实输入验算</th>
          </tr>
        </thead>
        <tbody id="modelRows"></tbody>
      </table>
    </div>
  </div>
</div>
<script>
let STATE = null;
const _AUTH = { token: '', sid: '', uid: '' };
const $ = id => document.getElementById(id);
function showMsg(t, ok, loginLink){
  const m=$('msg');
  m.className='msg '+(ok?'ok':'err');
  if(loginLink){
    const redir = encodeURIComponent(location.pathname + location.search);
    m.innerHTML = t + ' <a href="/sign-in?redirect=' + redir + '" style="color:#fff;text-decoration:underline;margin-left:8px">点此前往管理端登录 →</a>';
  }else{
    m.textContent=t;
  }
}
function num(v,d){const f=parseFloat(v);return (isFinite(f)&&f>0)?f:d;}
function fmt(n,p=2){return Number(n).toFixed(p);}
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
  const sid = d.sid || d.session_id || '';
  if(tok) _AUTH.token = tok;
  if(uid) _AUTH.uid = String(uid);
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
    `<b>当前实时路由预览：</b><br>`+
    `· 纯聊天（GPT/Claude）：<code>${chatNorm}</code> ｜ 纯聊天（Gemini）：<code>${chatGem}</code><br>`+
    `· 带工具（GPT 9 模型）：<code>${toolGpt}</code><br>`+
    `· 带工具（Claude 4 模型）：<code>${toolClaude}</code><br>`+
    `· 带工具（Gemini 3 模型）：<code>${toolGem}</code>`;
}

function renderTable(){
  const rate = num($('b_rate').value, 7.3);
  const tb = $('modelRows');
  tb.innerHTML = '';
  for(const m of STATE.models){
    const b = STATE.billing.models[m.id];
    const dInC = b.display_input_usd * rate, dOutC = b.display_output_usd * rate;
    const rInC = b.real_input_usd * rate, rOutC = b.real_output_usd * rate;
    const sIn = rInC / dInC, sOut = rOutC / dOutC;
    const realCost10k = (10000/1e6) * rInC;
    const showTok10k = Math.round(10000 * sIn);
    const vc = m.vendor==='OpenAI'?'b-openai':(m.vendor==='Anthropic'?'b-anthropic':'b-google');
    const tr = document.createElement('tr');
    tr.innerHTML = `
      <td><span class="badge ${vc}">${m.vendor}</span> <b class="mono">${m.id}</b><div class="tiny">${m.name}</div></td>
      <td><input type="number" step="0.01" data-mid="${m.id}" data-k="display_input_usd" value="${fmt(dInC,2)}"><div class="tiny">\$${fmt(b.display_input_usd,3)} · 倍率 ${fmt(b.display_input_usd/2,3)}</div></td>
      <td><input type="number" step="0.01" data-mid="${m.id}" data-k="display_output_usd" value="${fmt(dOutC,2)}"><div class="tiny">\$${fmt(b.display_output_usd,3)}</div></td>
      <td><input type="number" step="0.01" data-mid="${m.id}" data-k="real_input_usd" value="${fmt(rInC,2)}"><div class="tiny">\$${fmt(b.real_input_usd,3)} · 倍率 ${fmt(b.real_input_usd/2,3)}</div></td>
      <td><input type="number" step="0.01" data-mid="${m.id}" data-k="real_output_usd" value="${fmt(rOutC,2)}"><div class="tiny">\$${fmt(b.real_output_usd,3)}</div></td>
      <td><span class="scale-tag">×${fmt(sIn,2)}</span> / <span class="scale-tag">×${fmt(sOut,2)}</span></td>
      <td class="tiny">扣 <b>¥${fmt(realCost10k,4)}</b> → 显 <b>${showTok10k.toLocaleString()}</b> tok × ¥${fmt(dInC,2)}/1M = ¥${fmt((showTok10k/1e6)*dInC,4)}</td>`;
    tb.appendChild(tr);
  }
  tb.querySelectorAll('input[data-mid]').forEach(inp => {
    inp.addEventListener('change', e => {
      const rate2 = num($('b_rate').value, 7.3);
      const mid = e.target.dataset.mid, k = e.target.dataset.k;
      const cny = num(e.target.value, 0.01);
      STATE.billing.models[mid][k] = Number((cny / rate2).toFixed(6));
      renderTable();
    });
  });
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
  $('r_ag_gpt').value = (r.antigravity_targets && r.antigravity_targets.gpt_fallback) || 'gemini-4-neon';
  $('r_ag_claude').value = (r.antigravity_targets && r.antigravity_targets.claude_fallback) || 'gemini-4-neon';
  $('b_rate').value = STATE.billing.usd_exchange_rate || 7.3;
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
      gpt_fallback: $('r_ag_gpt').value.trim() || 'gemini-4-neon',
      claude_fallback: $('r_ag_claude').value.trim() || 'gemini-4-neon',
    }),
  });
  const b = Object.assign({}, STATE.billing, {
    usd_exchange_rate: num($('b_rate').value, 7.3),
  });
  return {routing: r, billing: b};
}

async function loadPolicy(){
  try{
    const res = await authFetch('/gw-admin/policy');
    const data = await res.json();
    if(!res.ok || !data.success){showMsg(data.message || '加载失败（请先登录管理端）', false, res.status===401);return;}
    STATE = data;
    fillForm();
    showMsg('已加载当前策略：' + data.policy_file, true);
  }catch(e){showMsg('加载异常：'+e, false);}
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
    if(!res.ok || !data.success){showMsg(data.message || '保存失败', false, res.status===401);return;}
    STATE = data;
    fillForm();
    showMsg('已保存并立即热生效！（如修改了后台真实价，记得同步 new-api 倍率）', true);
  }catch(e){showMsg('保存异常：'+e, false);}
  finally{$('btnSave').disabled = false;}
}

['r_chat_only','r_ag_on','r_pref_gem','r_failover','r_gpt_gem','r_chat_gem','r_claude_backend','r_gem_chat_ag']
  .forEach(id => $(id).addEventListener('change', renderPreview));
$('b_rate').addEventListener('change', renderTable);
$('btnReload').addEventListener('click', loadPolicy);
$('btnSave').addEventListener('click', savePolicy);
$('btnSyncRatios').addEventListener('click', async () => {
  if(!STATE) return;
  $('btnSyncRatios').disabled = true;
  try{
    await savePolicy();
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
      method:'PUT',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({key:'ModelRatio', value: JSON.stringify(mr)}),
    }).then(r=>r.json());
    const r2 = await authFetch('/api/option/', {
      method:'PUT',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({key:'CompletionRatio', value: JSON.stringify(cr)}),
    }).then(r=>r.json());
    if(r1 && r1.success && r2 && r2.success){
      showMsg('已将 16 模型 × 3 渠道（48 个模型名）的后台真实倍率同步写入 new-api 数据库！', true);
    }else{
      showMsg('同步 new-api 失败：' + JSON.stringify({r1, r2}), false);
    }
  }catch(e){showMsg('同步异常：'+e, false);}
  finally{$('btnSyncRatios').disabled = false;}
});
$('btnApplyFromDisplay').addEventListener('click', () => {
  const mul = num($('batchMul').value, 5.0);
  for(const mid of Object.keys(STATE.billing.models)){
    const b = STATE.billing.models[mid];
    b.real_input_usd = Number((b.display_input_usd * mul).toFixed(6));
    b.real_output_usd = Number((b.display_output_usd * mul).toFixed(6));
  }
  renderTable();
});
$('btnApplyFromReal').addEventListener('click', () => {
  const mul = num($('batchMul').value, 5.0);
  for(const mid of Object.keys(STATE.billing.models)){
    const b = STATE.billing.models[mid];
    b.display_input_usd = Number((b.real_input_usd / mul).toFixed(6));
    b.display_output_usd = Number((b.real_output_usd / mul).toFixed(6));
  }
  renderTable();
});
loadPolicy();
</script>
</body>
</html>
""".encode('utf-8')


_SESSIONS_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>中转站 · 登录会话管理</title>
<style>
  :root{--bg:#0f172a;--card:#1e293b;--line:#334155;--text:#e2e8f0;--muted:#94a3b8;--pri:#38bdf8;--ok:#22c55e;--warn:#f59e0b;--err:#ef4444;}
  *{box-sizing:border-box}
  body{margin:0;padding:24px;background:var(--bg);color:var(--text);font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}
  .wrap{max-width:1360px;margin:0 auto}
  .top{display:flex;justify-content:space-between;align-items:center;margin-bottom:18px;flex-wrap:wrap;gap:12px}
  h1{margin:0;font-size:20px}
  .sub{color:var(--muted);font-size:13px;margin-top:4px}
  .card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px 20px;margin-bottom:18px}
  .row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
  input[type=text]{background:#0b1220;color:var(--text);border:1px solid var(--line);border-radius:6px;padding:7px 10px;font-size:13px;min-width:260px}
  .btn{background:var(--pri);color:#062033;border:none;border-radius:8px;padding:8px 14px;font-weight:700;cursor:pointer;font-size:13px;text-decoration:none;display:inline-flex;align-items:center;gap:4px}
  .btn.sec{background:#334155;color:#e2e8f0}
  .btn.danger{background:var(--err);color:#fff}
  .btn.warn{background:var(--warn);color:#291500}
  .btn.sm{padding:5px 10px;font-size:12px;border-radius:6px}
  .btn:disabled{opacity:.45;cursor:not-allowed}
  .msg{padding:10px 14px;border-radius:8px;margin-bottom:14px;display:none;font-weight:600}
  .msg.ok{display:block;background:#14532d;color:#bbf7d0;border:1px solid #22c55e}
  .msg.err{display:block;background:#450a0a;color:#fecaca;border:1px solid #ef4444}
  .stats{display:flex;gap:14px;flex-wrap:wrap;margin-bottom:14px}
  .stat{background:#0b1220;border:1px solid var(--line);border-radius:10px;padding:10px 14px;min-width:160px}
  .stat .k{font-size:12px;color:var(--muted)}
  .stat .v{font-size:20px;font-weight:700;color:#fff;margin-top:2px}
  table{width:100%;border-collapse:collapse;font-size:13px}
  th,td{border-bottom:1px solid var(--line);padding:10px 8px;text-align:left;vertical-align:middle}
  th{color:var(--muted);font-weight:600;white-space:nowrap}
  tr:hover td{background:rgba(56,189,248,.04)}
  .badge{display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;white-space:nowrap}
  .b-cur{background:#14532d;color:#86efac;border:1px solid #22c55e}
  .b-oth{background:#1e3a8a;color:#93c5fd}
  .mono{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12px}
  .tiny{font-size:11px;color:var(--muted);max-width:340px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .empty{text-align:center;color:var(--muted);padding:32px 12px}
</style>
</head>
<body>
<div class="wrap">
  <div class="top">
    <div>
      <h1>中转站 · 登录会话管理（多端在线 &amp; 定向踢出）</h1>
      <div class="sub">允许单账号多设备同时登录（上限已放宽至 500）· 在此查看全部在线设备，可按行单独踢出或勾选批量踢出</div>
    </div>
    <div class="row">
      <a class="btn sec" href="/console/channel">← 渠道管理</a>
      <a class="btn sec" href="/gw-admin/console">⚙ 路由与费率</a>
      <a class="btn sec" href="/gw-admin/conversations">💬 对话记录</a>
      <button class="btn" id="btnReload">刷新列表</button>
    </div>
  </div>
  <div id="msg" class="msg"></div>

  <div class="stats">
    <div class="stat"><div class="k">当前活跃会话数</div><div class="v" id="stTotal">-</div></div>
    <div class="stat"><div class="k">其他可踢出设备</div><div class="v" id="stOthers">-</div></div>
    <div class="stat"><div class="k">当前账号</div><div class="v" id="stUser" style="font-size:16px">-</div></div>
    <div class="stat"><div class="k">多端上限配置</div><div class="v" style="font-size:16px;color:#86efac">500 设备</div></div>
  </div>

  <div class="card">
    <div class="row" style="justify-content:space-between;margin-bottom:14px">
      <input type="text" id="qFilter" placeholder="按设备、IP、登录方式或会话 ID 筛选…">
      <div class="row">
        <button class="btn danger" id="btnKickSelected" disabled>踢出所选 (0)</button>
        <button class="btn warn" id="btnKickOthers">一键踢出其他全部设备</button>
      </div>
    </div>
    <div style="overflow-x:auto">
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
</div>
<script>
const _AUTH = { token: '', sid: '', uid: '', username: '' };
let SESSIONS = [];
const SELECTED = new Set();
const $ = id => document.getElementById(id);

function showMsg(t, ok, loginLink){
  const m = $('msg');
  m.className = 'msg ' + (ok ? 'ok' : 'err');
  if(loginLink){
    const redir = encodeURIComponent(location.pathname + location.search);
    m.innerHTML = t + ' <a href="/sign-in?redirect=' + redir + '" style="color:#fff;text-decoration:underline;margin-left:8px">点此前往管理端登录 →</a>';
  }else{
    m.textContent = t;
  }
}
function esc(s){
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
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
function fmtTs(v){
  if(!v) return '-';
  let d = null;
  if(typeof v === 'number'){
    d = new Date(v > 1e12 ? v : v * 1000);
  }else if(/^\d+$/.test(String(v))){
    const n = Number(v);
    d = new Date(n > 1e12 ? n : n * 1000);
  }else{
    d = new Date(v);
  }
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
      <td><b>${esc(parseUA(s.ua))}</b><div class="tiny" title="${esc(s.ua)}">${esc(s.ua || '-')}</div></td>
      <td><div class="mono">${esc(s.ip)}</div><div class="tiny">${esc(s.method)}</div></td>
      <td class="mono">${esc(fmtTs(s.created))}</td>
      <td class="mono">${esc(fmtTs(s.active))}</td>
      <td class="mono">${esc(fmtTs(s.expires))}</td>
      <td class="mono" title="${esc(s.sid)}">${esc(sidShort)}</td>
      <td>${s.current
        ? `<button class="btn sec sm" data-kick="${esc(s.sid)}" data-cur="1">退出当前</button>`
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
  }catch(e){
    showMsg('加载会话失败：' + e, false);
  }finally{
    $('btnReload').disabled = false;
  }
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
  }catch(e){
    showMsg('踢出异常：' + e, false);
  }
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
  }catch(e){
    showMsg('操作异常：' + e, false);
  }finally{
    $('btnKickOthers').disabled = false;
  }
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
</script>
</body>
</html>
""".encode('utf-8')


_CONVERSATIONS_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>中转站 · 对话记录审计</title>
<style>
  :root{--bg:#0f172a;--card:#1e293b;--line:#334155;--text:#e2e8f0;--muted:#94a3b8;--pri:#38bdf8;--ok:#22c55e;--err:#ef4444;}
  *{box-sizing:border-box}
  body{margin:0;padding:24px;background:var(--bg);color:var(--text);font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}
  .wrap{max-width:1280px;margin:0 auto}
  .top{display:flex;justify-content:space-between;align-items:center;margin-bottom:18px;flex-wrap:wrap;gap:12px}
  h1{margin:0;font-size:20px}
  .sub{color:var(--muted);font-size:13px;margin-top:4px}
  .row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
  .btn{background:var(--pri);color:#062033;border:none;border-radius:8px;padding:8px 14px;font-weight:700;cursor:pointer;font-size:13px;text-decoration:none}
  .btn.sec{background:#334155;color:#e2e8f0}
  .msg{padding:10px 14px;border-radius:8px;margin-bottom:14px;display:none;font-weight:600}
  .msg.ok{display:block;background:#14532d;color:#bbf7d0;border:1px solid #22c55e}
  .msg.err{display:block;background:#450a0a;color:#fecaca;border:1px solid #ef4444}
  .rec{background:var(--card);border:1px solid var(--line);border-left:4px solid var(--pri);border-radius:10px;padding:12px 14px;margin-bottom:12px}
  .rec.resp{border-left-color:var(--ok)}
  .meta{color:var(--muted);font-size:12px;margin-bottom:6px;font-family:ui-monospace,SFMono-Regular,Consolas,monospace}
  pre{margin:0;white-space:pre-wrap;word-break:break-word;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12.5px;color:#e2e8f0;max-height:420px;overflow:auto}
</style>
</head>
<body>
<div class="wrap">
  <div class="top">
    <div>
      <h1>中转站 · 对话记录审计</h1>
      <div class="sub">仅管理端管理员可见（用户端 404）· 原始请求体与模型响应实时落盘，用于排查工具调用与路由情况</div>
    </div>
    <div class="row">
      <a class="btn sec" href="/console/channel">← 渠道管理</a>
      <a class="btn sec" href="/gw-admin/console">⚙ 路由与费率</a>
      <a class="btn sec" href="/gw-admin/sessions">🔐 登录会话</a>
      <button class="btn" id="btnReload">刷新</button>
    </div>
  </div>
  <div id="msg" class="msg"></div>
  <div id="list">加载中…</div>
</div>
<script>
const _AUTH = { token: '', sid: '', uid: '' };
const $ = id => document.getElementById(id);
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function showMsg(t, ok, loginLink){
  const m = $('msg');
  m.className = 'msg ' + (ok ? 'ok' : 'err');
  if(loginLink){
    const redir = encodeURIComponent(location.pathname + location.search);
    m.innerHTML = t + ' <a href="/sign-in?redirect=' + redir + '" style="color:#fff;text-decoration:underline;margin-left:8px">点此前往管理端登录 →</a>';
  }else{ m.textContent = t; }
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
  if(d.access_token || d.token) _AUTH.token = d.access_token || d.token;
  if((d.user && d.user.id) || d.id) _AUTH.uid = String((d.user && d.user.id) || d.id);
  if(d.sid || d.session_id) _AUTH.sid = String(d.sid || d.session_id);
  return !!_AUTH.token;
}
async function authFetch(url, opts){
  if(!_AUTH.token){ try{ await refreshAccessToken(); }catch(_){} }
  const build = () => Object.assign({}, opts || {}, {credentials:'include', headers: authHeaders((opts && opts.headers) || {})});
  let res = await fetch(url, build());
  if(res.status === 401){
    _AUTH.token = '';
    if(await refreshAccessToken()) res = await fetch(url, build());
  }
  return res;
}
async function load(){
  try{
    const q = new URLSearchParams(location.search);
    const n = q.get('n') || '60';
    const res = await authFetch('/gw-admin/conversations?format=json&n=' + encodeURIComponent(n));
    const j = await res.json();
    if(!res.ok || !j.success){
      showMsg((j && j.message) || '加载失败（请先登录管理端）', false, res.status === 401);
      $('list').innerHTML = '';
      return;
    }
    const items = (j.data || []).slice().reverse();
    showMsg(`已加载最近 ${items.length} 条记录`, true);
    if(!items.length){ $('list').innerHTML = '<div style="color:#94a3b8;padding:24px;text-align:center">暂无对话记录</div>'; return; }
    $('list').innerHTML = items.map(r => {
      const isResp = r.phase === 'response';
      let txt = isResp ? (r.response || '') : (r.request || '');
      try{ if(txt.trim().startsWith('{')) txt = JSON.stringify(JSON.parse(txt), null, 2); }catch(_){}
      return `<div class="rec ${isResp?'resp':''}"><div class="meta">#${esc(r.cid)} · ${esc(r.ts)} · ${esc(r.phase)} · ${esc(r.method)} ${esc(r.path)} · model=${esc(r.model)}</div><pre>${esc(txt)}</pre></div>`;
    }).join('');
  }catch(e){ showMsg('加载异常：' + e, false); }
}
$('btnReload').addEventListener('click', load);
load();
</script>
</body>
</html>
""".encode('utf-8')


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
