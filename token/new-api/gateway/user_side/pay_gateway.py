"""gateway/user_side/pay_gateway.py - 用户端 EPay 收银台与异步回调入口

挂载在用户端 /pay/*：
  - GET/POST /pay/submit.php              : 标准易支付下单入口（验签后创建订单并渲染暗黑原生收银台）
  - GET      /pay/order/<out_trade_no>    : 收银台轮询订单状态（按需触发链上 / 支付宝主动核验）
  - POST     /pay/order/<out_trade_no>/network : USDT 收银台切换已启用的链（TRC20/BSC/Polygon/Arbitrum）
  - POST     /pay/alipay/notify           : 支付宝官方异步回调（RSA2 验签 → 回调 new-api 自动入账）

与 admin_side 零耦合，仅通过共享纯数据层 payment_store 交互。
"""

import html as _html
import json
import urllib.parse

import payment_store
from . import wallet_widget

PAY_PREFIX = '/pay'


def is_pay_path(bare_path):
    return bare_path == PAY_PREFIX or bare_path.startswith(PAY_PREFIX + '/')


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


def _parse_params(path, body):
    """合并 URL query 与 application/x-www-form-urlencoded POST 表单参数。"""
    params = {}
    q = urllib.parse.parse_qs(urllib.parse.urlparse(path).query, keep_blank_values=True)
    for k, vs in q.items():
        if vs:
            params[k] = vs[0]
    if body:
        try:
            text = body.decode('utf-8', 'replace')
            f = urllib.parse.parse_qs(text, keep_blank_values=True)
            for k, vs in f.items():
                if vs:
                    params[k] = vs[0]
        except Exception:
            pass
    return params


def _render_error_page(title, message, return_url='/wallet'):
    safe_title = _html.escape(title)
    safe_msg = _html.escape(message)
    safe_ret = _html.escape(return_url or '/wallet')
    page = f"""<!doctype html>
<html lang="zh-CN" class="dark"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{safe_title}</title>
<style>
  body{{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:24px;
    background:#121212;color:#f3f3f3;font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC",sans-serif}}
  .box{{max-width:440px;width:100%;background:#181818;border:1px solid #262626;border-radius:12px;padding:26px 24px;text-align:center}}
  h1{{margin:0 0 10px;font-size:18px}}
  p{{margin:0 0 20px;color:#a3a3a3;font-size:13.5px}}
  a{{display:inline-block;padding:8px 18px;border-radius:6px;background:#1d74d8;color:#fff;text-decoration:none;font-weight:500}}
</style></head><body>
<div class="box">
  <h1>{safe_title}</h1>
  <p>{safe_msg}</p>
  <a href="{safe_ret}">返回钱包</a>
</div></body></html>"""
    return page.encode('utf-8')


def _render_cashier_page(order, cfg, embed=False):
    is_usdt = (order.get('type') in ('usdt', 'gate'))
    qr_svg = payment_store.render_qr_svg(order.get('qr_code') or '')
    usdt_nets = [
        {'key': k, 'label': meta['label'], 'short': meta['short']}
        for k, _, meta in payment_store.active_usdt_networks(cfg)
    ] if is_usdt else []
    gate_qr_img = (cfg['usdt'].get('gate_qr_image') or '').strip() if is_usdt else ''
    gate_has_qr_text = bool((cfg['usdt'].get('gate_qr_text') or '').strip()) if is_usdt else False
    gate_auto_watch = bool(
        (cfg['usdt'].get('gate_api_key') or '').strip()
        and (cfg['usdt'].get('gate_api_secret') or '').strip()
    ) if is_usdt else False

    init_data = {
        'out_trade_no': order['out_trade_no'],
        'type': order['type'],
        'name': order.get('name') or '账户充值',
        'money': order['money'],
        'status': order['status'],
        'expires_at': order['expires_at'],
        'return_url': order.get('return_url') or '/wallet',
        'qr_code': order.get('qr_code') or '',
        'qr_svg': qr_svg,
        'usdt_network': order.get('usdt_network') or '',
        'usdt_address': order.get('usdt_address') or '',
        'usdt_amount': order.get('usdt_amount') or '',
        'usdt_networks': usdt_nets,
        'gate_qr_image': gate_qr_img,
        'gate_has_qr_text': gate_has_qr_text,
        'gate_auto_watch': gate_auto_watch,
        'payer_note': order.get('payer_note') or '',
        'embed': bool(embed),
    }
    init_json = json.dumps(init_data, ensure_ascii=False)
    title = 'Gate / USDT 收银台' if is_usdt else '支付宝收银台'
    body_cls = ' class="embed"' if embed else ''

    page = f"""<!doctype html>
<html lang="zh-CN" class="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · New API</title>
<style>
  :root{{--bg:#121212;--card:#181818;--line:#262626;--line2:#343434;--fg:#f3f3f3;--muted:#8c8c8c;--pri:#1d74d8;--ok:#22c55e;--warn:#eab308;--err:#ef4444;}}
  *{{box-sizing:border-box}}
  body{{margin:0;min-height:100vh;background:var(--bg);color:var(--fg);display:flex;
    align-items:center;justify-content:center;padding:24px;
    font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}}
  .wrap{{max-width:480px;width:100%;background:var(--card);border:1px solid var(--line);border-radius:14px;padding:24px 22px}}
  .hd{{display:flex;justify-content:space-between;align-items:center;padding-bottom:14px;border-bottom:1px solid var(--line);margin-bottom:16px}}
  .hd h1{{margin:0;font-size:17px;font-weight:600}}
  .timer{{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:13px;
    padding:3px 9px;border-radius:999px;background:#222;border:1px solid var(--line2);color:#fde047}}
  .amt-box{{text-align:center;margin:10px 0 16px}}
  .amt-label{{font-size:12px;color:var(--muted)}}
  .amt-val{{font-size:32px;font-weight:700;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;
    color:#fff;letter-spacing:-.5px;margin:4px 0}}
  .amt-sub{{font-size:12px;color:#fde047;margin-top:2px}}
  .nets{{display:flex;gap:6px;flex-wrap:wrap;justify-content:center;margin:0 0 14px}}
  .net-btn{{border:1px solid var(--line2);background:#141414;color:#d4d4d4;padding:6px 12px;
    border-radius:7px;font-size:12.5px;font-weight:500;cursor:pointer}}
  .net-btn.zero-fee{{border-color:rgba(34,197,94,.45);color:#86efac}}
  .net-btn.active{{background:var(--pri);border-color:var(--pri);color:#fff}}
  .net-btn.zero-fee.active{{background:#15803d;border-color:#22c55e;color:#fff}}
  .qr-wrap{{display:flex;justify-content:center;margin:12px 0 16px}}
  .qr-box{{background:#fff;padding:12px;border-radius:10px;width:216px;height:216px;
    display:flex;align-items:center;justify-content:center;overflow:hidden}}
  .qr-box svg,.qr-box img{{width:192px;height:192px;display:block;object-fit:contain}}
  .claim-box{{background:#141414;border:1px solid var(--line2);border-radius:8px;padding:10px 12px;margin-top:10px}}
  .claim-row{{display:flex;gap:8px;margin-top:8px}}
  .claim-in{{flex:1;height:34px;border-radius:6px;border:1px solid var(--line2);background:#121212;color:#f3f3f3;padding:0 10px;font-size:12.5px;outline:none}}
  .claim-in:focus{{border-color:var(--pri)}}
  .field{{background:#121212;border:1px solid var(--line);border-radius:8px;padding:10px 12px;margin-bottom:10px}}
  .field .k{{font-size:11.5px;color:var(--muted);margin-bottom:4px}}
  .field .v-row{{display:flex;justify-content:space-between;align-items:center;gap:8px}}
  .mono{{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12.5px;word-break:break-all;color:#e5e5e5}}
  .btn{{height:30px;padding:0 11px;border-radius:6px;border:1px solid var(--line2);background:#222;
    color:#f3f3f3;font-size:12px;font-weight:500;cursor:pointer;white-space:nowrap;text-decoration:none;
    display:inline-flex;align-items:center;justify-content:center}}
  .btn:hover{{background:#2c2c2c}}
  .btn.pri{{background:var(--pri);border-color:var(--pri);color:#fff;height:36px;width:100%;font-size:13.5px;margin-top:6px}}
  .warn-box{{background:rgba(234,179,8,.1);border:1px solid rgba(234,179,8,.3);border-radius:8px;
    padding:9px 12px;font-size:12px;color:#fde68a;margin:12px 0;line-height:1.6}}
  .status{{text-align:center;font-size:13px;padding:10px 12px;border-radius:8px;margin-top:12px;
    background:#141414;border:1px solid var(--line);color:#a3a3a3}}
  .status.ok{{background:rgba(34,197,94,.12);border-color:rgba(34,197,94,.4);color:#86efac;font-weight:600}}
  .status.err{{background:rgba(239,68,68,.12);border-color:rgba(239,68,68,.4);color:#fca5a5}}
  .foot{{display:flex;justify-content:space-between;align-items:center;margin-top:14px;font-size:12px;color:var(--muted)}}
  .foot a{{color:#93c5fd;text-decoration:none}}
  .toast{{position:fixed;bottom:20px;left:50%;transform:translateX(-50%);background:#222;
    border:1px solid rgba(34,197,94,.45);color:#86efac;padding:8px 14px;border-radius:8px;font-size:12.5px;display:none}}
  body.embed{{display:block;min-height:auto;background:#181818;padding:0}}
  body.embed .wrap{{max-width:none;border:none;border-radius:0;padding:18px 20px 16px}}
  body.embed .hd{{padding-bottom:10px;margin-bottom:10px;padding-right:32px}}
  body.embed .amt-box{{margin:4px 0 10px}}
  body.embed .amt-val{{font-size:28px;margin:2px 0}}
  body.embed .nets{{margin:0 0 10px}}
  body.embed .qr-wrap{{margin:8px 0 12px}}
  body.embed .qr-box{{width:192px;height:192px;padding:10px}}
  body.embed .qr-box svg,body.embed .qr-box img{{width:172px;height:172px}}
  body.embed .field{{padding:8px 10px;margin-bottom:8px}}
  body.embed .warn-box{{padding:8px 10px;margin:8px 0}}
  body.embed .status{{margin-top:8px;padding:8px 10px}}
  body.embed .foot{{margin-top:10px}}
  body.embed #retLink{{display:none}}
</style>
</head>
<body{body_cls}>
<div class="wrap">
  <div class="hd">
    <h1>{title}</h1>
    <span class="timer" id="timer">--:--</span>
  </div>

  <div class="amt-box">
    <div class="amt-label" id="amtLabel">应付金额</div>
    <div class="amt-val" id="amtVal">-</div>
    <div class="amt-sub" id="amtSub"></div>
  </div>

  <div class="nets" id="netTabs" style="display:none"></div>

  <div class="qr-wrap"><div class="qr-box" id="qrBox">加载二维码…</div></div>

  <div id="usdtFields" style="display:none">
    <div class="field">
      <div class="k">精确转账金额（务必含小数尾数，否则无法自动识别）</div>
      <div class="v-row"><span class="mono" id="fAmt" style="color:#fde047;font-weight:700;font-size:14px">-</span><button class="btn" id="btnCopyAmt">复制金额</button></div>
    </div>
    <div class="field" id="fAddrField">
      <div class="k" id="fAddrLabel">USDT 收款地址</div>
      <div class="v-row"><span class="mono" id="fAddr">-</span><button class="btn" id="btnCopyAddr">复制地址</button></div>
    </div>
    <div class="warn-box" id="usdtWarn">
      1. 请选择与上方一致的网络转账 <b>USDT</b>，切勿跨链转错；<br>
      2. 必须按 <b>精确金额</b>（含最后两位小数）到账，链上确认后系统自动秒充余额（通常 10–60 秒）。
    </div>
    <div class="claim-box" id="gateClaimBox" style="display:none">
      <div style="font-size:12px;color:#d4d4d4">Gate 站内转账完成后点下方按钮，方便后台立即核验入账：</div>
      <div class="claim-row">
        <input class="claim-in" id="claimNote" maxlength="80" placeholder="选填：你的 Gate UID 或转账备注">
        <button class="btn" id="btnClaim" style="height:34px;background:#15803d;border-color:#22c55e;color:#fff">我已完成转账</button>
      </div>
    </div>
  </div>

  <div id="alipayFields" style="display:none">
    <div class="warn-box">请打开手机 <b>支付宝</b> 扫一扫上方二维码完成支付，付款成功后本页会自动跳转并到账。</div>
    <a class="btn pri" id="btnAlipayApp" href="#">手机端点此拉起支付宝 App</a>
  </div>

  <div class="status" id="stBox">等待支付中…（系统每 3 秒自动核验到账）</div>

  <div class="foot">
    <span class="mono" id="ordId"></span>
    <a id="retLink" href="/wallet">返回钱包 →</a>
  </div>
</div>
<div class="toast" id="toast">已复制</div>
<script>
let O = {init_json};
const $ = id => document.getElementById(id);
function toast(t){{
  const e = $('toast'); e.textContent = t; e.style.display = 'block';
  clearTimeout(window.__tt); window.__tt = setTimeout(() => e.style.display = 'none', 1600);
}}
async function copyStr(s, tip){{
  try{{ await navigator.clipboard.writeText(s); toast(tip || '已复制'); }}
  catch(_){{
    const ta = document.createElement('textarea'); ta.value = s; document.body.appendChild(ta);
    ta.select(); document.execCommand('copy'); ta.remove(); toast(tip || '已复制');
  }}
}}
function escHtml(s){{
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c]));
}}
function render(){{
  $('ordId').textContent = '订单: ' + O.out_trade_no;
  $('retLink').href = O.return_url || '/wallet';
  const isUsdtFamily = (O.type === 'usdt' || O.type === 'gate');
  const isGate = (isUsdtFamily && O.usdt_network === 'gate_internal');
  if(isGate && O.gate_qr_image){{
    $('qrBox').innerHTML = '';
    const img = document.createElement('img');
    img.src = O.gate_qr_image;
    img.alt = 'Gate 个人收款码';
    $('qrBox').appendChild(img);
  }}else if(O.qr_svg){{
    $('qrBox').innerHTML = O.qr_svg;
  }}else{{
    $('qrBox').innerHTML = '<div style="color:#111;font-size:11px;word-break:break-all;padding:6px">' + escHtml(O.qr_code || '无二维码') + '</div>';
  }}
  if(isUsdtFamily){{
    $('usdtFields').style.display = 'block';
    $('alipayFields').style.display = 'none';
    $('amtLabel').textContent = isGate ? 'Gate 站内应付（0 手续费）' : '应付 USDT 精确金额';
    $('amtVal').textContent = O.usdt_amount + ' USDT';
    $('amtSub').textContent = '到账额度 ' + O.money + ' U · 请务必核对两位小数';
    $('fAmt').textContent = O.usdt_amount;
    $('fAddr').textContent = O.usdt_address || '-';
    $('fAddrField').style.display = (O.usdt_address ? 'block' : 'none');
    const curNet = (O.usdt_networks || []).find(n => n.key === O.usdt_network);
    if(isGate){{
      $('fAddrLabel').textContent = 'Gate 收款 UID（同站划转 · 0 手续费秒到）';
      $('btnCopyAddr').textContent = '复制 UID';
      const hasCustomQr = !!(O.gate_qr_image || O.gate_has_qr_text);
      const step1 = hasCustomQr
        ? '1. 打开 <b>Gate App 扫一扫</b> 扫描上方收款码' + (O.usdt_address ? ('，或进入「资产 → 提现 → 免费转账」填入 UID <b>' + escHtml(O.usdt_address) + '</b>') : '') + '；'
        : '1. 打开 <b>Gate App / 网页版</b> → 资产 → 提现 → <b>站内免费转账（UID）</b>，填入收款 UID <b>' + escHtml(O.usdt_address) + '</b>（或直接扫码）；';
      const step3 = O.gate_auto_watch
        ? '3. 已开启 Gate 站内自动查账，转账后约 10 秒内自动入账。'
        : '3. 建议转账备注填写订单号，完成后点击下方「我已完成转账」通知核验。';
      $('usdtWarn').innerHTML = step1 + '<br>2. 务必转入上方 <b>精确 USDT 金额</b>（含两位小数），Gate 同站划转 <b>0 手续费</b>秒到；<br>' + step3;
      const showClaim = (!O.gate_auto_watch && O.status === 'pending');
      $('gateClaimBox').style.display = showClaim ? 'block' : 'none';
      if(O.payer_note){{
        $('claimNote').value = O.payer_note;
        $('btnClaim').textContent = '已通知核验';
      }}
    }}else{{
      $('fAddrLabel').textContent = '收款地址 · ' + (curNet ? curNet.label : O.usdt_network.toUpperCase());
      $('btnCopyAddr').textContent = '复制地址';
      $('usdtWarn').innerHTML = '1. 请选择与上方一致的网络转账 <b>USDT</b>，切勿跨链转错；<br>2. 必须按 <b>精确金额</b>（含最后两位小数）到账，链上确认后系统自动秒充余额（通常 10–60 秒）。';
      $('gateClaimBox').style.display = 'none';
    }}
    if((O.usdt_networks || []).length > 1){{
      $('netTabs').style.display = 'flex';
      $('netTabs').innerHTML = '';
      for(const n of O.usdt_networks){{
        const b = document.createElement('button');
        b.className = 'net-btn' + (n.key === 'gate_internal' ? ' zero-fee' : '') + (n.key === O.usdt_network ? ' active' : '');
        b.textContent = n.short;
        b.onclick = () => switchNet(n.key);
        $('netTabs').appendChild(b);
      }}
    }}
  }}else{{
    $('usdtFields').style.display = 'none';
    $('alipayFields').style.display = 'block';
    $('amtLabel').textContent = '支付宝扫码应付';
    $('amtVal').textContent = O.money + ' U';
    $('amtSub').textContent = O.name || '账户充值';
    $('btnAlipayApp').href = 'alipays://platformapi/startapp?saId=10000007&qrcode=' + encodeURIComponent(O.qr_code || '');
  }}
  updateStatusUI();
}}
function notifyParentHeight(){{
  if(!O.embed || window.parent === window) return;
  try{{
    const h = document.documentElement.scrollHeight || document.body.scrollHeight || 620;
    window.parent.postMessage({{type:'gw-pay-height', height:h}}, window.location.origin);
  }}catch(_){{}}
}}
function updateStatusUI(){{
  const box = $('stBox');
  const isGateManual = ((O.type === 'usdt' || O.type === 'gate') && O.usdt_network === 'gate_internal' && !O.gate_auto_watch);
  if(O.status === 'paid'){{
    box.className = 'status ok';
    box.textContent = '支付成功！余额已自动入账，正在刷新钱包…';
    $('gateClaimBox').style.display = 'none';
    setTimeout(() => {{
      if(O.embed && window.parent !== window){{
        try{{ window.parent.postMessage({{type:'gw-pay-paid'}}, window.location.origin); return; }}catch(_){{}}
      }}
      location.href = O.return_url || '/wallet';
    }}, 1600);
  }}else if(O.status === 'expired'){{
    box.className = 'status err';
    box.textContent = '订单已超时关闭，请关闭弹窗重新发起充值（切勿再向本单转账）。';
    $('gateClaimBox').style.display = 'none';
  }}else if(isGateManual){{
    box.className = 'status';
    box.textContent = O.payer_note
      ? '已登记转账通知，管理员确认后本页自动入账…'
      : '等待 Gate 站内 0 手续费转账中…（转完请点上方「我已完成转账」）';
  }}else{{
    box.className = 'status';
    box.textContent = '等待支付中…（系统每 3 秒自动核验到账）';
  }}
  notifyParentHeight();
}}
async function submitClaim(){{
  if(O.status !== 'pending') return;
  $('btnClaim').disabled = true;
  try{{
    const r = await fetch('/pay/order/' + encodeURIComponent(O.out_trade_no) + '/claim', {{
      method:'POST', headers:{{'Content-Type':'application/json'}},
      body: JSON.stringify({{note: $('claimNote').value.trim()}})
    }});
    const j = await r.json();
    if(r.ok && j.success){{
      O.payer_note = (j.data && j.data.payer_note) || '已通知核验';
      $('btnClaim').textContent = '已通知核验';
      updateStatusUI();
      toast('已通知后台核验，到账后本页将自动更新');
    }}
  }}catch(_){{}}
  finally{{ $('btnClaim').disabled = false; }}
}}
async function switchNet(net){{
  if(O.status !== 'pending' || net === O.usdt_network) return;
  try{{
    const r = await fetch('/pay/order/' + encodeURIComponent(O.out_trade_no) + '/network', {{
      method:'POST', headers:{{'Content-Type':'application/json'}},
      body: JSON.stringify({{network: net}})
    }});
    const j = await r.json();
    if(r.ok && j.success){{
      Object.assign(O, j.data);
      render();
      const netObj = (O.usdt_networks || []).find(n => n.key === net);
      toast('已切换：' + (netObj ? netObj.short : net.toUpperCase()));
    }}
  }}catch(_){{}}
}}
function tickTimer(){{
  if(O.status === 'paid'){{ $('timer').textContent = '已支付'; return; }}
  const left = Math.max(0, Math.floor(O.expires_at - Date.now() / 1000));
  if(left <= 0){{
    O.status = 'expired';
    $('timer').textContent = '已过期';
    updateStatusUI();
    return;
  }}
  const m = String(Math.floor(left / 60)).padStart(2, '0');
  const s = String(left % 60).padStart(2, '0');
  $('timer').textContent = m + ':' + s;
}}
async function poll(){{
  if(O.status !== 'pending') return;
  try{{
    const r = await fetch('/pay/order/' + encodeURIComponent(O.out_trade_no));
    const j = await r.json();
    if(r.ok && j.success && j.data){{
      O.status = j.data.status;
      if(j.data.status === 'paid' || j.data.status === 'expired'){{
        updateStatusUI();
        return;
      }}
    }}
  }}catch(_){{}}
  setTimeout(poll, 3000);
}}
$('btnCopyAmt').addEventListener('click', () => copyStr(O.usdt_amount, '已复制精确金额：' + O.usdt_amount));
$('btnCopyAddr').addEventListener('click', () => copyStr(O.usdt_address, O.usdt_network === 'gate_internal' ? ('已复制 Gate UID：' + O.usdt_address) : '已复制收款地址'));
$('btnClaim').addEventListener('click', submitClaim);
render();
tickTimer();
setInterval(tickTimer, 1000);
if(O.status === 'pending') setTimeout(poll, 3000);
</script>
</body>
</html>
"""
    return page.encode('utf-8')


def handle(handler, method, path, body):
    """分发用户端 /pay/* 请求。"""
    parsed = urllib.parse.urlparse(path)
    bare = parsed.path.rstrip('/')

    # -1. 钱包页内嵌分步直充组件脚本（GET /pay/wallet-widget.js）
    if bare == '/pay/wallet-widget.js' and method in ('GET', 'HEAD'):
        js_bytes = wallet_widget.WALLET_WIDGET_JS.encode('utf-8')
        _send(handler, 200, 'application/javascript; charset=utf-8', b'' if method == 'HEAD' else js_bytes)
        return

    # 0. 钱包页内嵌直充面板公开元数据（只读，不含任何密钥）
    if bare == '/pay/api/info' and method == 'GET':
        cfg = payment_store.load_config()
        nets = payment_store.active_usdt_networks(cfg)
        gate_auto = bool(
            (cfg['usdt'].get('gate_api_key') or '').strip()
            and (cfg['usdt'].get('gate_api_secret') or '').strip()
        )
        _send_json(handler, 200, {
            'success': True,
            'data': {
                'usdt_enabled': bool(cfg['usdt']['enabled'] and len(nets) > 0),
                'usdt_cny_rate': float(cfg['usdt'].get('usdt_cny_rate') or 1.0),
                'order_expire_minutes': int(cfg.get('order_expire_minutes') or 20),
                'gate_enabled': any(k == 'gate_internal' for k, _, _ in nets),
                'gate_uid': ((cfg['usdt'].get('addresses') or {}).get('gate_internal') or '').strip(),
                'gate_auto_watch': gate_auto,
                'has_gate_qr': bool(
                    (cfg['usdt'].get('gate_qr_image') or '').strip()
                    or (cfg['usdt'].get('gate_qr_text') or '').strip()
                ),
                'alipay_enabled': bool(cfg['alipay'].get('enabled')),
                'onchain_networks': [
                    {
                        'key': k,
                        'label': meta['label'],
                        'short': meta['short'],
                        'address': addr,
                        'recommended': (k == 'trc20'),
                    }
                    for k, addr, meta in nets if k != 'gate_internal'
                ],
            },
        })
        return

    # 0b. 钱包页内嵌直充 JSON 下单接口（验签 new-api /api/user/pay 返回的 EPay 参数，直接返回二维码 JSON）
    if bare == '/pay/api/create' and method == 'POST':
        try:
            req_obj = json.loads(body or b'{}')
        except Exception as e:
            _send_json(handler, 400, {'success': False, 'message': f'JSON 格式错误: {e}'})
            return
        epay_params = req_obj.get('epay') if isinstance(req_obj.get('epay'), dict) else req_obj
        req_network = str(req_obj.get('network') or '').strip().lower()
        clean_params = {
            str(k): str(v) for k, v in (epay_params or {}).items()
            if k not in ('network', 'epay', 'embed') and v is not None
        }
        cfg = payment_store.load_config()
        if not payment_store.epay_verify(clean_params, cfg['epay_key']):
            _send_json(handler, 400, {'success': False, 'message': '支付签名校验失败，请刷新页面重试'})
            return
        order, err = payment_store.create_or_get_order(clean_params, cfg=cfg)
        if err or not order:
            _send_json(handler, 400, {'success': False, 'message': err or '无法创建支付订单'})
            return
        if (
            req_network
            and order.get('type') in ('usdt', 'gate')
            and order.get('status') == 'pending'
            and order.get('usdt_network') != req_network
        ):
            sw_ord, sw_err = payment_store.switch_usdt_network(order['out_trade_no'], req_network, cfg=cfg)
            if sw_ord and not sw_err:
                order = sw_ord
        gate_auto = bool(
            (cfg['usdt'].get('gate_api_key') or '').strip()
            and (cfg['usdt'].get('gate_api_secret') or '').strip()
        )
        _send_json(handler, 200, {
            'success': True,
            'data': {
                'out_trade_no': order['out_trade_no'],
                'type': order['type'],
                'money': order['money'],
                'status': order['status'],
                'expires_at': order['expires_at'],
                'usdt_network': order.get('usdt_network') or '',
                'usdt_address': order.get('usdt_address') or '',
                'usdt_amount': order.get('usdt_amount') or '',
                'qr_code': order.get('qr_code') or '',
                'qr_svg': payment_store.render_qr_svg(order.get('qr_code') or ''),
                'gate_qr_image': (cfg['usdt'].get('gate_qr_image') or '').strip() if order.get('usdt_network') == 'gate_internal' else '',
                'gate_has_qr_text': bool((cfg['usdt'].get('gate_qr_text') or '').strip()),
                'gate_auto_watch': gate_auto,
                'payer_note': order.get('payer_note') or '',
            },
        })
        return

    # 1. 标准 EPay 收银台下单入口（支持 GET/POST submit.php 或 mapi.php）
    if bare in ('/pay/submit.php', '/pay/mapi.php', '/pay/submit'):
        if method not in ('GET', 'POST', 'HEAD'):
            _send_json(handler, 405, {'message': 'Method Not Allowed'})
            return
        params = _parse_params(path, body)
        embed = (params.pop('embed', '') == '1')
        cfg = payment_store.load_config()
        if not payment_store.epay_verify(params, cfg['epay_key']):
            _send(handler, 400, 'text/html; charset=utf-8',
                  _render_error_page('签名校验失败', '支付请求签名无效，请检查后台 EPay 密钥同步状态。'))
            return
        order, err = payment_store.create_or_get_order(params, cfg=cfg)
        if err or not order:
            _send(handler, 400, 'text/html; charset=utf-8',
                  _render_error_page('无法创建支付订单', err or '未知错误', params.get('return_url')))
            return
        html = _render_cashier_page(order, cfg, embed=embed)
        _send(handler, 200, 'text/html; charset=utf-8', b'' if method == 'HEAD' else html)
        return

    # 2. 支付宝官方异步通知回调（POST /pay/alipay/notify）
    if bare == '/pay/alipay/notify':
        if method != 'POST':
            _send(handler, 405, 'text/plain; charset=utf-8', b'fail')
            return
        params = _parse_params(path, body)
        cfg = payment_store.load_config()
        if not payment_store.alipay_verify_notify(params, cfg=cfg):
            _send(handler, 400, 'text/plain; charset=utf-8', b'fail')
            return
        if params.get('app_id') and cfg['alipay'].get('app_id') and params['app_id'] != cfg['alipay']['app_id']:
            _send(handler, 400, 'text/plain; charset=utf-8', b'fail')
            return
        status = params.get('trade_status') or ''
        out_trade_no = params.get('out_trade_no') or ''
        trade_no = params.get('trade_no') or ''
        total_amount = params.get('total_amount') or ''
        if status in ('TRADE_SUCCESS', 'TRADE_FINISHED') and out_trade_no:
            order = payment_store.get_order(out_trade_no)
            if not order:
                _send(handler, 404, 'text/plain; charset=utf-8', b'fail')
                return
            try:
                if total_amount and abs(float(total_amount) - float(order['money'])) > 0.01:
                    _send(handler, 400, 'text/plain; charset=utf-8', b'fail')
                    return
            except ValueError:
                _send(handler, 400, 'text/plain; charset=utf-8', b'fail')
                return
            ok, _, _ = payment_store.mark_order_paid(out_trade_no, tx_hash=trade_no, trade_no=trade_no)
            _send(handler, 200 if ok else 500, 'text/plain; charset=utf-8', b'success' if ok else b'fail')
            return
        _send(handler, 200, 'text/plain; charset=utf-8', b'success')
        return

    # 3. 订单状态轮询 & USDT 切换网络
    if bare.startswith('/pay/order/'):
        rest = bare[len('/pay/order/'):]
        if rest.endswith('/claim') and method == 'POST':
            out_trade_no = urllib.parse.unquote(rest[:-len('/claim')])
            try:
                req_obj = json.loads(body or b'{}')
            except Exception:
                req_obj = {}
            order, err = payment_store.claim_order_paid(out_trade_no, req_obj.get('note') or '')
            if err or not order:
                _send_json(handler, 400, {'success': False, 'message': err or '登记失败'})
                return
            _send_json(handler, 200, {
                'success': True,
                'data': {
                    'out_trade_no': order['out_trade_no'],
                    'payer_note': order.get('payer_note') or '',
                    'claimed_at': order.get('claimed_at') or 0,
                },
            })
            return
        if rest.endswith('/network') and method == 'POST':
            out_trade_no = urllib.parse.unquote(rest[:-len('/network')])
            try:
                req_obj = json.loads(body or b'{}')
            except Exception:
                req_obj = {}
            cfg = payment_store.load_config()
            order, err = payment_store.switch_usdt_network(out_trade_no, req_obj.get('network'), cfg=cfg)
            if err or not order:
                _send_json(handler, 400, {'success': False, 'message': err or '切换失败'})
                return
            _send_json(handler, 200, {
                'success': True,
                'data': {
                    'usdt_network': order['usdt_network'],
                    'usdt_address': order['usdt_address'],
                    'usdt_amount': order['usdt_amount'],
                    'qr_code': order['qr_code'],
                    'qr_svg': payment_store.render_qr_svg(order['qr_code']),
                    'gate_qr_image': (cfg['usdt'].get('gate_qr_image') or '').strip(),
                    'gate_has_qr_text': bool((cfg['usdt'].get('gate_qr_text') or '').strip()),
                    'gate_auto_watch': bool((cfg['usdt'].get('gate_api_key') or '').strip() and (cfg['usdt'].get('gate_api_secret') or '').strip()),
                },
            })
            return
        if '/' not in rest and method == 'GET':
            out_trade_no = urllib.parse.unquote(rest)
            order = payment_store.poll_order_on_demand(out_trade_no)
            if not order:
                _send_json(handler, 404, {'success': False, 'message': '订单不存在'})
                return
            _send_json(handler, 200, {
                'success': True,
                'data': {
                    'out_trade_no': order['out_trade_no'],
                    'status': order['status'],
                    'paid_at': order.get('paid_at') or 0,
                    'tx_hash': order.get('tx_hash') or '',
                    'usdt_amount': order.get('usdt_amount') or '',
                    'usdt_network': order.get('usdt_network') or '',
                    'payer_note': order.get('payer_note') or '',
                    'return_url': order.get('return_url') or '/wallet',
                },
            })
            return

    _send_json(handler, 404, {'message': 'Not Found'})
