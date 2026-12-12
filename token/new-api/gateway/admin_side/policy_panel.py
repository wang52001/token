"""gateway/admin_side/policy_panel.py - 管理端「路由与费率」控制面板与 API

仅挂载在管理端（/gw-admin/console、/gw-admin/policy），用户端路由表已将 /gw-admin
明确封禁为 404。不引用 user_side 任何模块，仅通过 policy_store 读写共享策略文件。

鉴权：/gw-admin/policy 的 GET/PUT 均透传当前会话 Cookie/Authorization 到上游
new-api 的 GET /api/user/self，必须验证 role >= 10（管理员）后才放行。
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
        if lk in ('cookie', 'authorization', 'new-api-user'):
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
      <a class="btn sec" href="/gw-admin/conversations" style="text-decoration:none">对话记录</a>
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
const $ = id => document.getElementById(id);
function showMsg(t, ok){const m=$('msg');m.textContent=t;m.className='msg '+(ok?'ok':'err');}
function num(v,d){const f=parseFloat(v);return (isFinite(f)&&f>0)?f:d;}
function fmt(n,p=2){return Number(n).toFixed(p);}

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
    const res = await fetch('/gw-admin/policy', {credentials:'include'});
    const data = await res.json();
    if(!res.ok || !data.success){showMsg(data.message || '加载失败（请先登录管理端）', false);return;}
    STATE = data;
    fillForm();
    showMsg('已加载当前策略：' + data.policy_file, true);
  }catch(e){showMsg('加载异常：'+e, false);}
}

async function savePolicy(){
  $('btnSave').disabled = true;
  try{
    const res = await fetch('/gw-admin/policy', {
      method:'PUT', credentials:'include',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify(collectPayload()),
    });
    const data = await res.json();
    if(!res.ok || !data.success){showMsg(data.message || '保存失败', false);return;}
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
    const optRes = await fetch('/api/option/', {credentials:'include'});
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
    const r1 = await fetch('/api/option/', {
      method:'PUT', credentials:'include',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({key:'ModelRatio', value: JSON.stringify(mr)}),
    }).then(r=>r.json());
    const r2 = await fetch('/api/option/', {
      method:'PUT', credentials:'include',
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


def handle(handler, method, path, body, headers):
    """处理 /gw-admin/* 管理端专属请求。"""
    bare = path.split('?', 1)[0].rstrip('/')
    if bare == '/gw-admin/console' and method in ('GET', 'HEAD'):
        _send(handler, 200, 'text/html; charset=utf-8',
              b'' if method == 'HEAD' else _CONSOLE_HTML)
        return

    if bare == '/gw-admin/conversations':
        if method not in ('GET', 'HEAD'):
            _send_json(handler, 405, {'success': False, 'message': 'Method Not Allowed'})
            return
        ok, st, msg = verify_admin(headers)
        if not ok:
            _send_json(handler, st, {'success': False, 'message': msg})
            return
        q = parse_qs(urlparse(path).query)
        try:
            n = int((q.get('n') or ['60'])[0])
        except Exception:
            n = 60
        recs = conversation_store.recent(n)
        if (q.get('format') or ['html'])[0] == 'json':
            _send_json(handler, 200, {'success': True, 'data': recs})
            return
        html = conversation_store.render_html(recs).encode('utf-8')
        _send(handler, 200, 'text/html; charset=utf-8', b'' if method == 'HEAD' else html)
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
