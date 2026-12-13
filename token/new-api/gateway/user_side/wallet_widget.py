"""gateway/user_side/wallet_widget.py - 钱包页内嵌分步直充面板（链上转账 + Gate 免网络费）

挂载在用户端 GET /pay/wallet-widget.js，并在 /wallet 页面自动替换原版简易 EPay 按钮区：
  - 顶部双模式大卡片：「链上转账」vs「Gate 账户付款（免网络费）」
  - 链上转账：金额输入 + 快捷档位 → 2×2 网络卡片（TRC20 推荐 / BEP20 / Arbitrum / Polygon）+ 交易所提币提示 → 页内直接生成二维码、首尾高亮地址、精确金额复制与实时倒计时自动查账
  - Gate 账户付款：金额输入 → 页内直接生成 Gate 收款码与 UID 精确金额 → 4 条清晰引导 → 到账状态区全自动刷新余额
  - 零页面跳转、零弹窗打断；与 admin_side 严格零耦合。
"""

WALLET_WIDGET_JS = r"""(function(){
  if(window.__gwWalletWidgetLoaded) return;
  window.__gwWalletWidgetLoaded = 1;

  const STYLE_ID = '__gwWalletPayCss';
  const ROOT_ID = '__gwWalletPay';
  const QUICK_AMTS = [5, 10, 20, 50, 100];

  const NET_META = {
    trc20: {
      title: 'TRC20',
      sub: 'TRON · USDT',
      badge: '推荐',
      exName: 'Tron (TRC20) / TRX',
      eta: '约 1–3 分钟',
      tip: '最常用的网络，几乎所有交易所都支持提币到 TRC20，新手建议选它。',
      addrTitle: '收款地址 · TRON (TRC20)',
    },
    bsc: {
      title: 'BEP20',
      sub: 'BNB Smart Chain · USDT',
      badge: '',
      exName: 'BSC (BEP20) / BNB Smart Chain',
      eta: '约 1 分钟',
      tip: '手续费低、确认快，币安 / Gate / OKX 等主流交易所均广泛支持。',
      addrTitle: '收款地址 · BNB Smart Chain (BEP20)',
    },
    arbitrum: {
      title: 'Arbitrum One',
      sub: 'Arbitrum · USDT',
      badge: '',
      exName: 'Arbitrum One / ARB',
      eta: '约 30 秒–1 分钟',
      tip: '以太坊二层网络，链上 Gas 极低、到账快。',
      addrTitle: '收款地址 · Arbitrum One',
    },
    polygon: {
      title: 'Polygon PoS',
      sub: 'Polygon · USDT',
      badge: '',
      exName: 'Polygon (PoS) / MATIC',
      eta: '约 1 分钟',
      tip: '极低 Gas 费用，提币手续费通常仅需几美分。',
      addrTitle: '收款地址 · Polygon PoS',
    },
  };

  const CSS = `
#${ROOT_ID}{
  --g-bg:var(--background,#121212);
  --g-card:var(--card,#181818);
  --g-sub:#141414;
  --g-line:var(--border,#262626);
  --g-line2:#333333;
  --g-fg:var(--foreground,#f3f3f3);
  --g-muted:var(--muted-foreground,#9ca3af);
  --g-pri:#2563eb;
  --g-pri-soft:rgba(37,99,235,.12);
  --g-ok:#22c55e;
  --g-ok-soft:rgba(34,197,94,.14);
  --g-warn:#f59e0b;
  color:var(--g-fg);
  background:var(--g-card);
  border:1px solid var(--g-line);
  border-radius:12px;
  padding:20px 22px 22px;
  margin:16px 0;
  font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
}
#${ROOT_ID} *{box-sizing:border-box}
#${ROOT_ID} .gw-top-hd{margin-bottom:14px}
#${ROOT_ID} .gw-top-title{font-size:17px;font-weight:600;margin:0 0 4px;color:var(--g-fg)}
#${ROOT_ID} .gw-top-sub{font-size:13px;color:var(--g-muted);margin:0}

#${ROOT_ID} .gw-modes{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin-bottom:18px}
#${ROOT_ID} .gw-modes.cols-3{grid-template-columns:repeat(3,minmax(0,1fr))}
@media(max-width:640px){#${ROOT_ID} .gw-modes,#${ROOT_ID} .gw-modes.cols-3{grid-template-columns:1fr}}
#${ROOT_ID} .gw-mode-card{
  text-align:left;cursor:pointer;padding:14px 16px;border-radius:10px;
  background:var(--g-sub);border:1.5px solid var(--g-line);transition:border-color .15s,background .15s;
}
#${ROOT_ID} .gw-mode-card:hover{border-color:var(--g-line2)}
#${ROOT_ID} .gw-mode-card.active{border-color:var(--g-pri);background:var(--g-pri-soft)}
#${ROOT_ID} .gw-mode-hd{display:flex;align-items:center;gap:8px;font-size:14.5px;font-weight:600;color:var(--g-fg)}
#${ROOT_ID} .gw-mode-desc{font-size:12.5px;color:var(--g-muted);margin-top:4px}
#${ROOT_ID} .gw-tag-free{
  display:inline-flex;align-items:center;padding:1px 7px;border-radius:999px;
  font-size:11px;font-weight:600;background:#15803d;color:#fff;
}
#${ROOT_ID} .gw-tag-rec{
  display:inline-flex;align-items:center;padding:1px 7px;border-radius:5px;
  font-size:11px;font-weight:600;background:var(--g-pri);color:#fff;
}

#${ROOT_ID} .gw-panel{
  background:var(--g-sub);border:1px solid var(--g-line);border-radius:12px;padding:18px 20px;
}
#${ROOT_ID} .gw-step{padding:14px 0;border-bottom:1px solid var(--g-line)}
#${ROOT_ID} .gw-step:first-child{padding-top:2px}
#${ROOT_ID} .gw-step:last-child{padding-bottom:2px;border-bottom:none}
#${ROOT_ID} .gw-step-hd{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:12px}
#${ROOT_ID} .gw-num{
  width:22px;height:22px;border-radius:999px;background:#f3f3f3;color:#111;
  font-size:12px;font-weight:700;display:inline-flex;align-items:center;justify-content:center;flex-shrink:0;
}
#${ROOT_ID} .gw-step-t{font-size:14.5px;font-weight:600;color:var(--g-fg)}
#${ROOT_ID} .gw-step-s{font-size:12.5px;color:var(--g-muted)}

#${ROOT_ID} .gw-amt-row{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
#${ROOT_ID} .gw-amt-input-wrap{
  display:inline-flex;align-items:center;background:var(--g-bg);border:1px solid var(--g-line2);
  border-radius:8px;padding:0 12px;height:40px;width:190px;transition:border-color .15s;
}
#${ROOT_ID} .gw-amt-input-wrap:focus-within{border-color:var(--g-pri)}
#${ROOT_ID} .gw-amt-input{
  border:0;outline:none;background:transparent;color:var(--g-fg);font-size:16px;font-weight:600;
  width:100%;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;
}
#${ROOT_ID} .gw-amt-unit{font-size:12.5px;color:var(--g-muted);font-weight:500;margin-left:6px}
#${ROOT_ID} .gw-pills{display:flex;gap:7px;flex-wrap:wrap}
#${ROOT_ID} .gw-pill{
  height:32px;padding:0 12px;border-radius:999px;border:1px solid var(--g-line2);
  background:var(--g-bg);color:var(--g-fg);font-size:12.5px;font-weight:500;cursor:pointer;
  transition:all .15s;
}
#${ROOT_ID} .gw-pill:hover{border-color:#525252}
#${ROOT_ID} .gw-pill.active{background:var(--g-pri);border-color:var(--g-pri);color:#fff}
#${ROOT_ID} .gw-calc{font-size:12.5px;color:var(--g-muted);margin-top:8px}
#${ROOT_ID} .gw-calc b{color:#60a5fa;font-weight:600}

#${ROOT_ID} .gw-nets{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-bottom:12px}
@media(max-width:560px){#${ROOT_ID} .gw-nets{grid-template-columns:1fr}}
#${ROOT_ID} .gw-net-card{
  text-align:left;cursor:pointer;padding:12px 14px;border-radius:10px;
  background:var(--g-bg);border:1.5px solid var(--g-line);transition:border-color .15s,background .15s;
}
#${ROOT_ID} .gw-net-card:hover{border-color:var(--g-line2)}
#${ROOT_ID} .gw-net-card.active{border-color:var(--g-pri);background:var(--g-pri-soft)}
#${ROOT_ID} .gw-net-top{display:flex;align-items:center;gap:7px;font-size:14px;font-weight:600;color:var(--g-fg)}
#${ROOT_ID} .gw-net-sub{font-size:12px;color:var(--g-muted);margin-top:3px}

#${ROOT_ID} .gw-net-guide{
  background:var(--g-bg);border:1px solid var(--g-line);border-radius:10px;
  padding:12px 14px;font-size:12.5px;color:#d4d4d4;line-height:1.75;
}
#${ROOT_ID} .gw-net-guide b{color:#fff}
#${ROOT_ID} .gw-net-guide .gw-amber{color:#fbbf24;margin-top:4px;display:block}

#${ROOT_ID} .gw-btn{
  display:inline-flex;align-items:center;justify-content:center;gap:7px;height:38px;
  padding:0 16px;border-radius:8px;border:1px solid var(--g-line2);background:#222;
  color:#f3f3f3;font-size:13.5px;font-weight:500;cursor:pointer;transition:background .15s,opacity .15s;
}
#${ROOT_ID} .gw-btn:hover{background:#2c2c2c}
#${ROOT_ID} .gw-btn:disabled{opacity:.55;cursor:not-allowed}
#${ROOT_ID} .gw-btn.pri{background:var(--g-pri);border-color:var(--g-pri);color:#fff}
#${ROOT_ID} .gw-btn.pri:hover{background:#1d4ed8}
#${ROOT_ID} .gw-btn.sm{height:32px;padding:0 12px;font-size:12.5px}
#${ROOT_ID} .gw-btn svg{width:15px;height:15px;flex-shrink:0}

#${ROOT_ID} .gw-placeholder{
  border:1px dashed var(--g-line2);border-radius:10px;padding:24px 16px;
  text-align:center;color:var(--g-muted);font-size:13px;background:rgba(255,255,255,.015);
}
#${ROOT_ID} .gw-qr-card{
  display:flex;gap:18px;align-items:flex-start;flex-wrap:wrap;
  background:var(--g-bg);border:1px solid var(--g-line);border-radius:10px;padding:16px;
}
#${ROOT_ID} .gw-qr-box{
  width:176px;height:176px;padding:10px;border-radius:10px;background:#fff;flex-shrink:0;
  display:flex;align-items:center;justify-content:center;overflow:hidden;
}
#${ROOT_ID} .gw-qr-box svg,#${ROOT_ID} .gw-qr-box img{width:156px;height:156px;display:block;object-fit:contain}
#${ROOT_ID} .gw-qr-info{flex:1;min-width:230px}
#${ROOT_ID} .gw-kv-lbl{font-size:12px;color:var(--g-muted);margin-bottom:4px}
#${ROOT_ID} .gw-exact-row{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:12px}
#${ROOT_ID} .gw-exact-val{
  font-size:24px;font-weight:700;color:#fde047;
  font-family:ui-monospace,SFMono-Regular,Consolas,monospace;letter-spacing:-.3px;
}
#${ROOT_ID} .gw-addr-box{
  font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:13.5px;
  word-break:break-all;color:#e5e5e5;line-height:1.65;margin-bottom:10px;
}
#${ROOT_ID} .gw-hl{
  display:inline-block;padding:0 4px;border-radius:4px;
  background:rgba(59,130,246,.22);color:#93c5fd;font-weight:700;
}
#${ROOT_ID} .gw-actions{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
#${ROOT_ID} .gw-meta-note{font-size:12px;color:var(--g-muted)}

#${ROOT_ID} .gw-bullets{list-style:none;margin:12px 0 0;padding:0;display:flex;flex-direction:column;gap:6px}
#${ROOT_ID} .gw-bullets li{display:flex;align-items:flex-start;gap:7px;font-size:12.5px;color:var(--g-muted);line-height:1.55}
#${ROOT_ID} .gw-bullets .gw-ico{
  display:inline-flex;align-items:center;justify-content:center;width:15px;height:15px;
  border-radius:999px;border:1px solid #525252;font-size:10px;color:#a3a3a3;flex-shrink:0;margin-top:3px;
}

#${ROOT_ID} .gw-status{
  display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;
  padding:11px 14px;border-radius:9px;background:var(--g-bg);border:1px solid var(--g-line);
  font-size:13px;color:#d4d4d4;
}
#${ROOT_ID} .gw-status.ok{background:var(--g-ok-soft);border-color:rgba(34,197,94,.45);color:#86efac;font-weight:600}
#${ROOT_ID} .gw-status.err{background:rgba(239,68,68,.12);border-color:rgba(239,68,68,.4);color:#fca5a5}
#${ROOT_ID} .gw-dot{
  width:8px;height:8px;border-radius:999px;background:#3b82f6;display:inline-block;margin-right:8px;
  box-shadow:0 0 0 3px rgba(59,130,246,.22);
}
#${ROOT_ID} .gw-timer{
  font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12.5px;
  padding:2px 8px;border-radius:999px;background:#222;border:1px solid var(--g-line2);color:#fde047;
}
#${ROOT_ID} .gw-err-msg{
  margin-top:10px;padding:9px 12px;border-radius:8px;font-size:12.5px;
  background:rgba(239,68,68,.12);border:1px solid rgba(239,68,68,.38);color:#fca5a5;
}
#${ROOT_ID} .gw-toast{
  position:fixed;bottom:22px;left:50%;transform:translateX(-50%);z-index:100000;
  background:#222;border:1px solid rgba(34,197,94,.45);color:#86efac;
  padding:8px 14px;border-radius:8px;font-size:12.5px;box-shadow:0 8px 24px rgba(0,0,0,.45);
}
`;

  function esc(s){
    return String(s == null ? '' : s).replace(/[&<>"']/g, function(c){
      return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];
    });
  }

  function highlightAddr(addr){
    const s = String(addr || '');
    if(s.length <= 12) return '<span class="gw-hl">' + esc(s) + '</span>';
    return '<span class="gw-hl">' + esc(s.slice(0, 4)) + '</span>'
      + esc(s.slice(4, -4))
      + '<span class="gw-hl">' + esc(s.slice(-4)) + '</span>';
  }

  function toast(text){
    const old = document.querySelector('#' + ROOT_ID + ' .gw-toast');
    if(old) old.remove();
    const root = document.getElementById(ROOT_ID);
    if(!root) return;
    const t = document.createElement('div');
    t.className = 'gw-toast';
    t.textContent = text;
    root.appendChild(t);
    setTimeout(function(){ t.remove(); }, 1800);
  }

  async function copyText(str, tip){
    try{
      await navigator.clipboard.writeText(str);
      toast(tip || '已复制');
    }catch(_){
      const ta = document.createElement('textarea');
      ta.value = str;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
      toast(tip || '已复制');
    }
  }

  const STATE = {
    info: null,
    mode: 'onchain',       // 'onchain' | 'gate' | 'alipay'
    amount: 10,
    selectedNet: 'trc20',
    loading: false,
    error: '',
    orders: { onchain: null, gate: null, alipay: null },
    auth: { token: '', uid: '' },
    pollTimer: null,
    tickTimer: null,
  };

  async function ensureAuth(){
    try{
      const r = await fetch('/api/user/auth/refresh', {
        method: 'POST', credentials: 'include',
        headers: {'Content-Type': 'application/json'}, body: '{}',
      });
      if(r.ok){
        const j = await r.json();
        if(j && j.data && j.data.access_token) STATE.auth.token = j.data.access_token;
      }
    }catch(_){}
    if(!STATE.auth.uid){
      try{
        const hdr = STATE.auth.token ? {'Authorization': 'Bearer ' + STATE.auth.token} : {};
        const me = await fetch('/api/user/self', {credentials: 'include', headers: hdr});
        if(me.ok){
          const mj = await me.json();
          if(mj && mj.data && mj.data.id) STATE.auth.uid = String(mj.data.id);
        }
      }catch(_){}
    }
    const headers = {'Content-Type': 'application/json'};
    if(STATE.auth.token) headers['Authorization'] = 'Bearer ' + STATE.auth.token;
    if(STATE.auth.uid) headers['New-Api-User'] = STATE.auth.uid;
    return headers;
  }

  function currentOrder(){
    return STATE.orders[STATE.mode] || null;
  }

  function formatLeft(expiresAt){
    const left = Math.max(0, Math.floor(Number(expiresAt || 0) - Date.now() / 1000));
    const m = String(Math.floor(left / 60)).padStart(2, '0');
    const s = String(left % 60).padStart(2, '0');
    return { left: left, text: m + ':' + s };
  }

  function startTimers(){
    if(STATE.tickTimer) clearInterval(STATE.tickTimer);
    STATE.tickTimer = setInterval(function(){
      const root = document.getElementById(ROOT_ID);
      if(!root) return;
      const ord = currentOrder();
      if(!ord || ord.status !== 'pending') return;
      const t = formatLeft(ord.expires_at);
      const el = root.querySelector('[data-gw-timer]');
      if(el) el.textContent = t.left > 0 ? t.text : '已过期';
      if(t.left <= 0){
        ord.status = 'expired';
        render();
      }
    }, 1000);

    if(STATE.pollTimer) clearTimeout(STATE.pollTimer);
    const poll = async function(){
      const root = document.getElementById(ROOT_ID);
      if(!root) return;
      const ord = currentOrder();
      if(!ord || ord.status !== 'pending'){
        STATE.pollTimer = null;
        return;
      }
      try{
        const r = await fetch('/pay/order/' + encodeURIComponent(ord.out_trade_no));
        const j = await r.json();
        if(r.ok && j && j.success && j.data){
          if(j.data.status !== ord.status){
            ord.status = j.data.status;
            render();
            if(ord.status === 'paid'){
              setTimeout(function(){ location.reload(); }, 1800);
              return;
            }
            if(ord.status === 'expired') return;
          }
        }
      }catch(_){}
      STATE.pollTimer = setTimeout(poll, 3000);
    };
    const ord = currentOrder();
    if(ord && ord.status === 'pending'){
      STATE.pollTimer = setTimeout(poll, 3000);
    }
  }

  async function createOrder(){
    const amt = parseFloat(STATE.amount);
    if(!isFinite(amt) || amt < 1){
      STATE.error = '充值金额最低为 1 U（USDT），请重新输入。';
      render();
      return;
    }
    STATE.loading = true;
    STATE.error = '';
    render();
    try{
      const headers = await ensureAuth();
      const payMethod = STATE.mode === 'gate' ? 'gate' : (STATE.mode === 'alipay' ? 'alipay' : 'usdt');
      const r1 = await fetch('/api/user/pay', {
        method: 'POST',
        credentials: 'include',
        headers: headers,
        body: JSON.stringify({ amount: Math.round(amt * 100) / 100, payment_method: payMethod }),
      });
      const j1 = await r1.json();
      if(!r1.ok || !j1 || !j1.data || j1.message !== 'success'){
        STATE.error = (j1 && j1.message) ? String(j1.message) : ('发起支付失败（HTTP ' + r1.status + '）');
        STATE.loading = false;
        render();
        return;
      }
      const targetNet = STATE.mode === 'gate' ? 'gate_internal' : (STATE.mode === 'onchain' ? STATE.selectedNet : '');
      const r2 = await fetch('/pay/api/create', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ epay: j1.data, network: targetNet }),
      });
      const j2 = await r2.json();
      if(!r2.ok || !j2 || !j2.success || !j2.data){
        STATE.error = (j2 && j2.message) || '生成付款码失败，请稍后重试';
        STATE.loading = false;
        render();
        return;
      }
      j2.data._req_amount = Math.round(amt * 100) / 100;
      STATE.orders[STATE.mode] = j2.data;
      STATE.loading = false;
      render();
      startTimers();
    }catch(e){
      STATE.error = '请求异常：' + e;
      STATE.loading = false;
      render();
    }
  }

  async function selectNetwork(netKey){
    STATE.selectedNet = netKey;
    const ord = STATE.orders.onchain;
    if(ord && ord.status === 'pending' && ord.usdt_network !== netKey){
      try{
        const r = await fetch('/pay/order/' + encodeURIComponent(ord.out_trade_no) + '/network', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({ network: netKey }),
        });
        const j = await r.json();
        if(r.ok && j && j.success && j.data){
          Object.assign(ord, j.data);
          toast('已切换网络：' + ((NET_META[netKey] && NET_META[netKey].title) || netKey.toUpperCase()));
        }
      }catch(_){}
    }
    render();
  }

  async function submitGateClaim(note){
    const ord = STATE.orders.gate;
    if(!ord || ord.status !== 'pending') return;
    try{
      const r = await fetch('/pay/order/' + encodeURIComponent(ord.out_trade_no) + '/claim', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ note: note || '' }),
      });
      const j = await r.json();
      if(r.ok && j && j.success){
        ord.payer_note = (j.data && j.data.payer_note) || '已通知核验';
        toast('已通知后台核验，到账后自动刷新余额');
        render();
      }
    }catch(_){}
  }

  function renderQrVisual(ord){
    if(ord.usdt_network === 'gate_internal' && ord.gate_qr_image){
      return '<img src="' + esc(ord.gate_qr_image) + '" alt="Gate 收款码">';
    }
    if(ord.qr_svg) return ord.qr_svg;
    return '<div style="color:#111;font-size:11px;word-break:break-all;padding:6px">' + esc(ord.qr_code || '') + '</div>';
  }

  function renderStatusBar(ord){
    if(!ord){
      return '<div style="font-size:13px;color:var(--g-muted)">生成付款码后，这里会实时显示付款与到账状态。</div>';
    }
    if(ord.status === 'paid'){
      return '<div class="gw-status ok"><span>✓ 支付成功！余额已自动入账，正在刷新钱包…</span></div>';
    }
    if(ord.status === 'expired'){
      return '<div class="gw-status err"><span>订单已超时关闭，请点击上方「生成付款码」重新发起（切勿再向本单转账）。</span></div>';
    }
    const t = formatLeft(ord.expires_at);
    const isGateManual = (ord.usdt_network === 'gate_internal' && !ord.gate_auto_watch);
    const msg = isGateManual
      ? (ord.payer_note ? '已登记转账通知，管理员确认后自动入账…' : '等待 Gate 站内转账中（转完可点击下方确认按钮通知核验）')
      : '等待到账中 · 系统每 3 秒自动核验，到账即秒充余额';
    let html = '<div class="gw-status">'
      + '<span><span class="gw-dot"></span>' + esc(msg) + '</span>'
      + '<span class="gw-timer" data-gw-timer>' + esc(t.text) + '</span>'
      + '</div>';
    if(isGateManual){
      html += '<div style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap">'
        + '<input id="__gwClaimIn" value="' + esc(ord.payer_note || '') + '" maxlength="80" placeholder="选填：你的 Gate UID 或备注" '
        + 'style="flex:1;min-width:180px;height:34px;border-radius:7px;border:1px solid var(--g-line2);background:var(--g-bg);color:var(--g-fg);padding:0 10px;font-size:12.5px;outline:none">'
        + '<button type="button" class="gw-btn sm pri" id="__gwClaimBtn" style="background:#15803d;border-color:#22c55e">'
        + (ord.payer_note ? '已通知核验' : '我已完成转账') + '</button></div>';
    }
    return html;
  }

  function renderAmountControls(unitLabel, subHtml){
    const pills = QUICK_AMTS.map(function(v){
      const act = Number(STATE.amount) === v ? ' active' : '';
      return '<button type="button" class="gw-pill' + act + '" data-gw-amt="' + v + '">' + v + ' U</button>';
    }).join('');
    return '<div class="gw-amt-row">'
      + '<div class="gw-amt-input-wrap">'
      + '<input class="gw-amt-input" id="__gwAmtInput" type="number" min="1" step="1" value="' + esc(STATE.amount) + '">'
      + '<span class="gw-amt-unit">' + esc(unitLabel) + '</span>'
      + '</div>'
      + '<div class="gw-pills">' + pills + '</div>'
      + '</div>'
      + '<div class="gw-calc">' + subHtml + '</div>';
  }

  function renderOnchainPanel(info){
    const nets = info.onchain_networks || [];
    if(!nets.some(function(n){ return n.key === STATE.selectedNet; }) && nets.length){
      STATE.selectedNet = nets[0].key;
    }
    const curMeta = NET_META[STATE.selectedNet] || {
      title: STATE.selectedNet.toUpperCase(), sub: 'USDT', badge: '',
      exName: STATE.selectedNet.toUpperCase(), eta: '约 1–3 分钟', tip: '', addrTitle: '收款地址',
    };
    const amtNum = Math.max(0, parseFloat(STATE.amount) || 0);
    const ord = STATE.orders.onchain;

    const netCards = nets.map(function(n){
      const m = NET_META[n.key] || { title: n.short, sub: n.label, badge: '' };
      const act = n.key === STATE.selectedNet ? ' active' : '';
      const badge = (n.recommended || m.badge) ? '<span class="gw-tag-rec">' + esc(m.badge || '推荐') + '</span>' : '';
      return '<button type="button" class="gw-net-card' + act + '" data-gw-net="' + esc(n.key) + '">'
        + '<div class="gw-net-top"><span>' + esc(m.title) + '</span>' + badge + '</div>'
        + '<div class="gw-net-sub">' + esc(m.sub) + '</div>'
        + '</button>';
    }).join('');

    const qrIcon = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/><path d="M14 14h3v3h-3zM18 18h3v3h-3zM18 14h3M14 20h2"/></svg>';
    const copyIcon = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>';

    let step3Body = '';
    const amtChanged = !!(ord && ord.status === 'pending' && ord._req_amount && Math.abs(ord._req_amount - amtNum) > 0.001);
    if(!ord){
      step3Body = '<div style="margin-bottom:12px"><button type="button" class="gw-btn pri" id="__gwGenBtn"' + (STATE.loading ? ' disabled' : '') + '>'
        + qrIcon + '<span>' + (STATE.loading ? '正在生成付款码…' : '生成付款码') + '</span></button></div>'
        + '<div class="gw-placeholder">点击「生成付款码」后，这里会直接显示 ' + esc(curMeta.title) + ' 收款二维码、收款地址和精确金额，无需跳转页面。</div>';
    }else{
      const netTitle = (NET_META[ord.usdt_network] && NET_META[ord.usdt_network].addrTitle) || ('收款地址 · ' + (ord.usdt_network || '').toUpperCase());
      const changeTip = amtChanged
        ? '<div class="gw-err-msg" style="margin:0 0 10px;background:rgba(245,158,11,.12);border-color:rgba(245,158,11,.42);color:#fde68a">你已将金额修改为 <b>' + amtNum.toFixed(2) + ' U</b>（当前付款码对应 ' + Number(ord._req_amount).toFixed(2) + ' U），请点击「重新生成」获取新码。</div>'
        : '';
      step3Body = changeTip
        + '<div class="gw-qr-card">'
        + '<div class="gw-qr-box">' + renderQrVisual(ord) + '</div>'
        + '<div class="gw-qr-info">'
        + '<div class="gw-kv-lbl">精确转账金额（务必含最后两位小数，否则无法自动核销）</div>'
        + '<div class="gw-exact-row">'
        + '<span class="gw-exact-val">' + esc(ord.usdt_amount) + ' USDT</span>'
        + '<button type="button" class="gw-btn sm" id="__gwCopyAmt">' + copyIcon + '<span>复制金额</span></button>'
        + '</div>'
        + '<div class="gw-kv-lbl">' + esc(netTitle) + '</div>'
        + '<div class="gw-addr-box">' + highlightAddr(ord.usdt_address) + '</div>'
        + '<div class="gw-actions">'
        + '<button type="button" class="gw-btn sm pri" id="__gwCopyAddr">' + copyIcon + '<span>复制地址</span></button>'
        + '<button type="button" class="gw-btn sm' + (amtChanged ? ' pri' : '') + '" id="__gwGenBtn"' + (STATE.loading ? ' disabled' : '') + '>重新生成</button>'
        + '<button type="button" class="gw-btn sm" id="__gwClearOrd">重置</button>'
        + '<span class="gw-meta-note">订单: ' + esc(ord.out_trade_no) + '</span>'
        + '</div>'
        + '</div></div>'
        + '<div style="margin-top:12px">' + renderStatusBar(ord) + '</div>';
    }

    return '<div class="gw-panel">'
      + '<div class="gw-step">'
      + '<div class="gw-step-hd"><span class="gw-num">1</span><span class="gw-step-t">输入充值金额</span><span class="gw-step-s">单位 USDT，最低 1 USDT</span></div>'
      + renderAmountControls('USDT', '0% 平台手续费 · 预计到账余额 <b>' + amtNum.toFixed(2) + ' U</b>')
      + '</div>'
      + '<div class="gw-step">'
      + '<div class="gw-step-hd"><span class="gw-num">2</span><span class="gw-step-t">选择网络</span><span class="gw-step-s">交易所的提币页里也叫「网络」或「链」，两边必须选同一个</span></div>'
      + '<div class="gw-nets">' + netCards + '</div>'
      + '<div class="gw-net-guide">'
      + '交易所里一般写作 <b>' + esc(curMeta.exName) + '</b> &nbsp;·&nbsp; 可转入 <b>USDT</b> &nbsp;·&nbsp; 到账 <b>' + esc(curMeta.eta) + '</b><br>'
      + esc(curMeta.tip)
      + '<span class="gw-amber">注意：请严格按生成后的精确 USDT 金额（含两位小数）转账，切勿跨链转错。</span>'
      + '</div>'
      + '</div>'
      + '<div class="gw-step">'
      + '<div class="gw-step-hd"><span class="gw-num">3</span><span class="gw-step-t">复制地址或扫码，去交易所提币</span><span class="gw-step-s">链上确认后自动识别入账，无需提交凭证</span></div>'
      + step3Body
      + (STATE.error ? '<div class="gw-err-msg">' + esc(STATE.error) + '</div>' : '')
      + '</div>'
      + '</div>';
  }

  function renderGatePanel(info){
    const amtNum = Math.max(0, parseFloat(STATE.amount) || 0);
    const ord = STATE.orders.gate;
    const uid = info.gate_uid || '';
    const qrIcon = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/><path d="M14 14h3v3h-3zM18 18h3v3h-3zM18 14h3M14 20h2"/></svg>';
    const copyIcon = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>';

    let step2Box = '';
    const gateAmtChanged = !!(ord && ord.status === 'pending' && ord._req_amount && Math.abs(ord._req_amount - amtNum) > 0.001);
    if(!ord){
      step2Box = '<div class="gw-placeholder">生成付款码后，这里会直接显示 Gate 收款码与精确金额。</div>';
    }else{
      const gTip = gateAmtChanged
        ? '<div class="gw-err-msg" style="margin:0 0 10px;background:rgba(245,158,11,.12);border-color:rgba(245,158,11,.42);color:#fde68a">你已将金额修改为 <b>' + amtNum.toFixed(2) + ' U</b>（当前付款码对应 ' + Number(ord._req_amount).toFixed(2) + ' U），请点击上方「重新生成付款码」。</div>'
        : '';
      step2Box = gTip
        + '<div class="gw-qr-card">'
        + '<div class="gw-qr-box">' + renderQrVisual(ord) + '</div>'
        + '<div class="gw-qr-info">'
        + '<div class="gw-kv-lbl">精确转账金额（务必含两位小数，系统按精确金额秒核销）</div>'
        + '<div class="gw-exact-row">'
        + '<span class="gw-exact-val">' + esc(ord.usdt_amount) + ' USDT</span>'
        + '<button type="button" class="gw-btn sm" id="__gwCopyAmt">' + copyIcon + '<span>复制金额</span></button>'
        + '</div>'
        + (ord.usdt_address ? (
            '<div class="gw-kv-lbl">Gate 收款 UID（同站划转 · 0 手续费）</div>'
            + '<div class="gw-addr-box"><span class="gw-hl" style="font-size:16px;padding:2px 8px">' + esc(ord.usdt_address) + '</span></div>'
          ) : '')
        + '<div class="gw-actions">'
        + (ord.usdt_address ? '<button type="button" class="gw-btn sm pri" id="__gwCopyAddr">' + copyIcon + '<span>复制 UID</span></button>' : '')
        + '<button type="button" class="gw-btn sm" id="__gwClearOrd">重置</button>'
        + '<span class="gw-meta-note">订单: ' + esc(ord.out_trade_no) + '</span>'
        + '</div>'
        + '</div></div>';
    }

    const line2 = info.has_gate_qr
      ? ('打开 Gate App「扫一扫」扫描上方收款码，或进入「资产 → 提现 → 免费转账」填入收款 UID ' + esc(uid) + '。')
      : ('打开 Gate App / 网页版 → 资产 → 提现 → 免费转账（站内 UID），填入收款 UID ' + esc(uid) + '（或直接扫码）。');
    const line4 = info.gate_auto_watch
      ? '付款时请保持本页打开，已开启 Gate 只读自动查账，到账后几秒内自动入账并刷新余额。'
      : '付款时请保持本页打开，转账完成后点击下方「我已完成转账」加速核验入账。';

    return '<div class="gw-panel">'
      + '<div class="gw-step">'
      + '<div class="gw-step-hd"><span class="gw-num">1</span><span class="gw-step-t">输入充值金额</span><span class="gw-step-s">单位 USDT，最低 1</span></div>'
      + renderAmountControls('USDT', '免网络费（0 Gas）· 0% 平台费 · 预计到账余额 <b>' + amtNum.toFixed(2) + ' U</b>')
      + '<div style="margin-top:12px"><button type="button" class="gw-btn pri" id="__gwGenBtn"' + (STATE.loading ? ' disabled' : '') + '>'
      + qrIcon + '<span>' + (STATE.loading ? '正在生成付款码…' : (ord ? '重新生成付款码' : '生成付款码')) + '</span></button></div>'
      + (STATE.error ? '<div class="gw-err-msg">' + esc(STATE.error) + '</div>' : '')
      + '</div>'
      + '<div class="gw-step">'
      + '<div class="gw-step-hd"><span class="gw-num">2</span><span class="gw-step-t">用 Gate App 扫码 / UID 付款</span><span class="gw-step-s">从你的 Gate 账户余额直接付，不经过区块链</span></div>'
      + step2Box
      + '<ul class="gw-bullets">'
      + '<li><span class="gw-ico">i</span><span>不经过区块链，没有网络费，Gate 同站划转几秒内到账。</span></li>'
      + '<li><span class="gw-ico">i</span><span>' + line2 + '</span></li>'
      + '<li><span class="gw-ico">i</span><span>务必按上方精确两位小数金额转账；只在有效期内付款，订单失效后不要再付。</span></li>'
      + '<li><span class="gw-ico">i</span><span>' + line4 + '</span></li>'
      + '</ul>'
      + '</div>'
      + '<div class="gw-step">'
      + '<div class="gw-step-hd"><span class="gw-num">3</span><span class="gw-step-t">到账</span><span class="gw-step-s">付款成功后自动入账，无需提交凭证</span></div>'
      + renderStatusBar(ord)
      + '</div>'
      + '</div>';
  }

  function renderAlipayPanel(info){
    const amtNum = Math.max(0, parseFloat(STATE.amount) || 0);
    const ord = STATE.orders.alipay;
    const qrIcon = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/><path d="M14 14h3v3h-3zM18 18h3v3h-3zM18 14h3M14 20h2"/></svg>';

    let box = '<div class="gw-placeholder">点击「生成付款码」后，这里会直接显示收款二维码。</div>';
    if(ord){
      box = '<div class="gw-qr-card">'
        + '<div class="gw-qr-box">' + renderQrVisual(ord) + '</div>'
        + '<div class="gw-qr-info">'
        + '<div class="gw-kv-lbl">订单结算金额</div>'
        + '<div class="gw-exact-row"><span class="gw-exact-val">' + esc(ord.money) + ' U</span></div>'
        + '<div class="gw-actions"><span class="gw-meta-note">订单: ' + esc(ord.out_trade_no) + '</span></div>'
        + '</div></div>';
    }

    return '<div class="gw-panel">'
      + '<div class="gw-step">'
      + '<div class="gw-step-hd"><span class="gw-num">1</span><span class="gw-step-t">输入充值额度</span><span class="gw-step-s">单位 U（USDT）</span></div>'
      + renderAmountControls('U', '预计到账余额 <b>' + amtNum.toFixed(2) + ' U</b>')
      + '<div style="margin-top:12px"><button type="button" class="gw-btn pri" id="__gwGenBtn"' + (STATE.loading ? ' disabled' : '') + '>'
      + qrIcon + '<span>' + (STATE.loading ? '正在生成付款码…' : '生成付款码') + '</span></button></div>'
      + (STATE.error ? '<div class="gw-err-msg">' + esc(STATE.error) + '</div>' : '')
      + '</div>'
      + '<div class="gw-step">'
      + '<div class="gw-step-hd"><span class="gw-num">2</span><span class="gw-step-t">打开手机支付宝扫一扫</span></div>'
      + box
      + '</div>'
      + '<div class="gw-step">'
      + '<div class="gw-step-hd"><span class="gw-num">3</span><span class="gw-step-t">到账</span><span class="gw-step-s">付款成功后自动入账</span></div>'
      + renderStatusBar(ord)
      + '</div>'
      + '</div>';
  }

  function render(){
    const root = document.getElementById(ROOT_ID);
    const info = STATE.info;
    if(!root || !info) return;

    const hasOnchain = (info.onchain_networks || []).length > 0;
    const hasGate = !!info.gate_enabled;
    const hasAlipay = !!info.alipay_enabled;
    if(STATE.mode === 'onchain' && !hasOnchain && hasGate) STATE.mode = 'gate';
    if(STATE.mode === 'gate' && !hasGate && hasOnchain) STATE.mode = 'onchain';
    if(STATE.mode === 'alipay' && !hasAlipay) STATE.mode = hasOnchain ? 'onchain' : 'gate';

    const modeCards = [];
    if(hasOnchain){
      modeCards.push(
        '<button type="button" class="gw-mode-card' + (STATE.mode === 'onchain' ? ' active' : '') + '" data-gw-mode="onchain">'
        + '<div class="gw-mode-hd"><span>链上转账</span></div>'
        + '<div class="gw-mode-desc">从任意交易所或钱包转入 USDT</div>'
        + '</button>'
      );
    }
    if(hasGate){
      modeCards.push(
        '<button type="button" class="gw-mode-card' + (STATE.mode === 'gate' ? ' active' : '') + '" data-gw-mode="gate">'
        + '<div class="gw-mode-hd"><span>Gate 账户付款</span><span class="gw-tag-free">免网络费</span></div>'
        + '<div class="gw-mode-desc">用 Gate App 扫码 / UID 免费转账，从 Gate 账户直接付</div>'
        + '</button>'
      );
    }
    if(hasAlipay){
      modeCards.push(
        '<button type="button" class="gw-mode-card' + (STATE.mode === 'alipay' ? ' active' : '') + '" data-gw-mode="alipay">'
        + '<div class="gw-mode-hd"><span>支付宝扫码</span></div>'
        + '<div class="gw-mode-desc">手机支付宝扫一扫实时付款</div>'
        + '</button>'
      );
    }

    const bodyHtml = STATE.mode === 'gate'
      ? renderGatePanel(info)
      : (STATE.mode === 'alipay' ? renderAlipayPanel(info) : renderOnchainPanel(info));

    root.innerHTML = '<div class="gw-top-hd">'
      + '<h2 class="gw-top-title">在线充值</h2>'
      + '<p class="gw-top-sub">支持 USDT 链上转账与 Gate 账户免网络费付款，到账后自动入账。</p>'
      + '</div>'
      + '<div class="gw-modes' + (modeCards.length >= 3 ? ' cols-3' : '') + '">' + modeCards.join('') + '</div>'
      + bodyHtml;

    // Bind events
    root.querySelectorAll('[data-gw-mode]').forEach(function(el){
      el.addEventListener('click', function(){
        STATE.mode = el.getAttribute('data-gw-mode');
        STATE.error = '';
        render();
        startTimers();
      });
    });
    root.querySelectorAll('[data-gw-amt]').forEach(function(el){
      el.addEventListener('click', function(){
        STATE.amount = Number(el.getAttribute('data-gw-amt'));
        STATE.error = '';
        render();
      });
    });
    const amtIn = root.querySelector('#__gwAmtInput');
    if(amtIn){
      amtIn.addEventListener('input', function(){
        const v = parseFloat(amtIn.value);
        STATE.amount = isFinite(v) ? v : '';
        const calcB = root.querySelector('.gw-calc b:last-child');
        if(calcB) calcB.textContent = (isFinite(v) && v > 0 ? v : 0).toFixed(2) + ' U';
      });
    }
    root.querySelectorAll('[data-gw-net]').forEach(function(el){
      el.addEventListener('click', function(){
        selectNetwork(el.getAttribute('data-gw-net'));
      });
    });
    const genBtn = root.querySelector('#__gwGenBtn');
    if(genBtn) genBtn.addEventListener('click', createOrder);
    const clrBtn = root.querySelector('#__gwClearOrd');
    if(clrBtn){
      clrBtn.addEventListener('click', function(){
        STATE.orders[STATE.mode] = null;
        STATE.error = '';
        render();
      });
    }

    const copyAmt = root.querySelector('#__gwCopyAmt');
    if(copyAmt){
      copyAmt.addEventListener('click', function(){
        const o = currentOrder();
        if(o) copyText(o.usdt_amount, '已复制精确金额：' + o.usdt_amount + ' USDT');
      });
    }
    const copyAddr = root.querySelector('#__gwCopyAddr');
    if(copyAddr){
      copyAddr.addEventListener('click', function(){
        const o = currentOrder();
        if(o) copyText(o.usdt_address, o.usdt_network === 'gate_internal' ? ('已复制 Gate UID：' + o.usdt_address) : '已复制收款地址');
      });
    }
    const claimBtn = root.querySelector('#__gwClaimBtn');
    if(claimBtn){
      claimBtn.addEventListener('click', function(){
        const inp = root.querySelector('#__gwClaimIn');
        submitGateClaim(inp ? inp.value.trim() : '');
      });
    }
  }

  function ensureStyle(){
    if(document.getElementById(STYLE_ID)) return;
    const s = document.createElement('style');
    s.id = STYLE_ID;
    s.textContent = CSS;
    document.head.appendChild(s);
  }

  function isWalletPath(){
    const p = (location.pathname || '').replace(/\/+$/, '') || '/';
    return p === '/wallet' || p === '/console/topup';
  }

  function findRawOnlineTopupCard(){
    const rootEl = document.getElementById(ROOT_ID);
    const cards = document.querySelectorAll('[data-slot="card"],[class*="semi-card"]');
    for(let i = 0; i < cards.length; i++){
      const c = cards[i];
      if(c.id === ROOT_ID || (rootEl && c.contains(rootEl))) continue;
      const txt = (c.textContent || '').replace(/\s+/g, '');
      if(/Gate扫码|USDT\(链上充值\)|USDT\(虚拟货币\)|在线充值|OnlineTop-?up/i.test(txt)
         && !/兑换码|Redemption|充值记录|Top-?upHistory|交易记录|当前余额/i.test(txt)){
        return c;
      }
    }
    const btns = document.querySelectorAll('button');
    for(let j = 0; j < btns.length; j++){
      const b = btns[j];
      if(rootEl && rootEl.contains(b)) continue;
      const bt = (b.textContent || '').replace(/\s+/g, '');
      if(/Gate扫码|USDT\(链上充值\)|USDT\(虚拟货币\)/i.test(bt)){
        const holder = b.closest('[data-slot="card"],section,form') || b.parentElement;
        if(holder && !/兑换码|Redemption|当前余额|充值记录/i.test((holder.textContent || '').replace(/\s+/g, ''))){
          return holder;
        }
      }
    }
    return null;
  }

  let infoFetching = false;
  async function loadInfoAndMount(){
    if(!isWalletPath()){
      const old = document.getElementById(ROOT_ID);
      if(old) old.remove();
      return;
    }
    if(!STATE.info && !infoFetching){
      infoFetching = true;
      try{
        const r = await fetch('/pay/api/info');
        const j = await r.json();
        if(r.ok && j && j.success && j.data) STATE.info = j.data;
      }catch(_){}
      infoFetching = false;
    }
    if(!STATE.info || (!STATE.info.usdt_enabled && !STATE.info.alipay_enabled)) return;

    ensureStyle();
    const rawCard = findRawOnlineTopupCard();
    if(rawCard){
      rawCard.style.display = 'none';
      if(!document.getElementById(ROOT_ID)){
        const root = document.createElement('div');
        root.id = ROOT_ID;
        rawCard.parentNode.insertBefore(root, rawCard);
        render();
      }
      return;
    }

    // 若原卡片尚未匹配到，找页面主内容区挂到最合适的位置
    if(!document.getElementById(ROOT_ID)){
      const main = document.querySelector('main') || document.querySelector('[data-slot="sidebar-inset"]');
      const firstCard = main && main.querySelector('[data-slot="card"]');
      if(firstCard && firstCard.parentNode){
        const root = document.createElement('div');
        root.id = ROOT_ID;
        firstCard.parentNode.insertBefore(root, firstCard.nextSibling);
        render();
      }
    }
  }

  new MutationObserver(function(){ loadInfoAndMount(); }).observe(
    document.documentElement, { childList: true, subtree: true }
  );
  window.addEventListener('popstate', loadInfoAndMount);
  document.addEventListener('DOMContentLoaded', loadInfoAndMount);
  setTimeout(loadInfoAndMount, 400);
  setTimeout(loadInfoAndMount, 1200);
  loadInfoAndMount();
})();
"""
