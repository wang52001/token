"""gateway/user_side/ui.py - 用户端页面注入（适配 new-api v1.0.0-rc.35 极简体验）

new-api 前端是编译产物，改不了源码，因此“精简用户体验”在网关层用注入完成：
  1. 登录页补「立即注册」入口（防止部分版本未渲染该链接）
  2. 游乐场搜索按钮提示改为「消息中的链接会自动抓取，直接发送即可」
  3. 极简核心导航（适配 v1.0.0-rc.35 真实路由 + 兼容旧 /console/*）：
     仅保留：首页/概览（/、/dashboard）、游乐场（/playground）、API 密钥（/keys）、
     钱包兑换（/wallet）、使用日志（/usage-logs）、定价（/pricing）、
     个人资料（/profile）、安全与访问/登录会话（/security）。
     - 隐藏顶栏/侧边栏冗余项：模型广场(/models)、排行榜(/rankings)、文档(/docs)、关于(/about)、
       聊天外链(/chat2link)、审计日志(/usage-logs/audit)、任务日志(/usage-logs/task)、
       绘图日志(/usage-logs/drawing)、订阅(/subscriptions)及全部管理入口。
     - 直接访问 /models 平滑跳转 /pricing；访问 /about、/docs、/rankings、/chat2link 等跳转 /dashboard。
  4. 页面内部噪音净化：
     - 钱包页（/wallet、/console/topup）：隐藏未开通的在线充值/订阅套餐模块，聚焦兑换码充值
     - 个人页（/profile、/security、/console/personal）：保留基本信息/密码/登录会话，隐藏邀请返利/签到/Passkey/第三方绑定

注入内容仅作用于用户端入口；管理端有自己的 ui.py（两端互不引用）。
"""

_SNIPPET = (
    # ── 1. 登录页补「立即注册」入口 ─────────────────────────────────
    '<script>(function(){function a(){'
    'if(location.pathname!=="/sign-in")return;'
    'if(document.getElementById("__reg"))return;'
    'if(document.querySelector("a[href=\'/sign-up\'],a[href=\'/register\']"))return;'
    'for(var b=document.querySelectorAll("button"),i=0;i<b.length;i++){'
    'var t=(b[i].textContent||"").replace(/\\s/g,"");'
    'if(t.indexOf("登录")!==-1||/sign\\s*in|log\\s*in/i.test(t)){'
    'var d=document.createElement("div");d.id="__reg";'
    'd.style.cssText="text-align:center;margin-top:16px;font-size:14px;color:#94a3b8";'
    'd.innerHTML=\'没有账号？<a href="/sign-up" style="color:#38bdf8;text-decoration:none">立即注册</a>\';'
    '(b[i].closest("form")||b[i].parentElement).appendChild(d);return}}}'
    'new MutationObserver(a).observe(document.documentElement,{childList:!0,subtree:!0});'
    'document.addEventListener("DOMContentLoaded",a);a();})();</script>'
    # ── 2. 游乐场搜索占位提示改写 ───────────────────────────────────
    '<script>(function(){function fix(n){if(!n||n.nodeType!==1)return;'
    'var t=n.textContent;if(!t)return;'
    'if(t.indexOf("搜索功能开发中")!==-1&&n.children.length===0){'
    'n.textContent="消息中的链接会自动抓取，直接发送即可（无需点搜索按钮）";}'
    'if(t.indexOf("Search feature in development")!==-1&&n.children.length===0){'
    'n.textContent="Links in your message are fetched automatically. Just send."}}'
    'new MutationObserver(function(ms){ms.forEach(function(m){'
    'm.addedNodes.forEach(function(n){fix(n);if(n.querySelectorAll)'
    'n.querySelectorAll("*").forEach(fix)})})}).observe(document.documentElement,'
    '{childList:!0,subtree:!0});})();</script>'
    # ── 3. 新版 rc.35 极简导航 + 页面噪音净化 ─────────────────────────
    '<style id="__gwUserCodexStyle">'
    '#__gwUserConnectGroup{padding:6px 8px 4px;margin-bottom:2px;}'
    '#__gwUserConnectGroup .gw-hd{font-size:12px;font-weight:500;line-height:1.4;'
    'color:var(--muted-foreground,#8c8c8c);padding:4px 10px 6px;user-select:none;}'
    '#__gwCodexLink{display:flex;align-items:center;gap:10px;padding:7px 10px;border-radius:6px;'
    'font-size:14px;line-height:1.4;color:var(--sidebar-foreground,var(--foreground,#e5e5e5));'
    'text-decoration:none;white-space:nowrap;transition:background .15s,color .15s;}'
    '#__gwCodexLink:hover{background:var(--sidebar-accent,rgba(255,255,255,.07));color:var(--foreground,#fff);}'
    '#__gwCodexLink svg{width:16px;height:16px;flex-shrink:0;opacity:.85;}'
    '#__gwUserTopConnect{display:inline-flex;align-items:center;padding:4px 10px;border-radius:6px;'
    'font-size:13.5px;font-weight:500;color:var(--foreground,#e5e5e5);text-decoration:none;'
    'white-space:nowrap;transition:background .15s,color .15s;margin-left:4px;}'
    '#__gwUserTopConnect:hover{background:var(--sidebar-accent,rgba(255,255,255,.08));color:#fff;}'
    '</style>'
    '<script>(function(){if(window.__gwUserSimplify)return;window.__gwUserSimplify=1;'
    'var KEEP=["/","/dashboard","/playground","/keys","/connect","/codex","/wallet","/usage-logs","/pricing","/profile","/security",'
    '"/console","/console/playground","/console/token","/console/topup","/console/log","/console/personal"];'
    'function norm(h){h=(h||"").split("?")[0].split("#")[0];'
    'if(h.length>1)h=h.replace(/\\/+$/,"");return h}'
    'function keep(h){'
    'for(var i=0;i<KEEP.length;i++){if(h===KEEP[i])return true}'
    'if(h.indexOf("/pricing/")===0||h.indexOf("/dashboard/")===0)return true;'
    'return false}'
    'function hide(el){if(!el)return;el.style.display="none"}'
    'function redirectDead(){'
    'var p=norm(location.pathname);'
    'if(p==="/models"||p==="/console/models"){location.replace("/pricing");return true}'
    'if(p==="/about"||p==="/docs"||p==="/rankings"||p==="/chat2link"||p==="/subscriptions"'
    '||p==="/usage-logs/drawing"||p==="/usage-logs/task"||p==="/usage-logs/audit"'
    '||p==="/console/about"||p==="/console/midjourney"||p==="/console/task"){location.replace("/dashboard");return true}'
    'return false}'
    'function cleanTopupPage(){'
    'var p=norm(location.pathname);'
    'if(p!=="/wallet"&&p!=="/console/topup")return;'
    'var tabs=document.querySelectorAll("[role=tab],button");'
    'for(var i=0;i<tabs.length;i++){var t=(tabs[i].textContent||"").replace(/\\s/g,"");'
    'if(/^(在线充值|订阅|套餐|购买订阅|Stripe|易支付|Creem|Waffo|OnlineTop|Subscription)$/i.test(t)){hide(tabs[i])}}'
    'var cards=document.querySelectorAll("[data-slot=card],[class*=semi-card]");'
    'for(var j=0;j<cards.length;j++){var ct=(cards[j].textContent||"").replace(/\\s/g,"");'
    'if(/在线充值|购买订阅|套餐订阅|Stripe|易支付|Creem|Waffo/i.test(ct)&&!/兑换码|Redemption|当前余额|余额/i.test(ct)){hide(cards[j])}}'
    '}'
    'function cleanPersonalPage(){'
    'var p=norm(location.pathname);'
    'if(p!=="/profile"&&p!=="/security"&&p!=="/console/personal")return;'
    'var cards=document.querySelectorAll("[data-slot=card],[class*=semi-card]");'
    'for(var i=0;i<cards.length;i++){var ct=(cards[i].textContent||"").replace(/\\s/g,"");'
    'if(/邀请|返利|推广|签到|Passkey|通行密钥|第三方登录|OAuth|GitHub|LinuxDO|Telegram|WeChat/i.test(ct)'
    '&&!/密码|Password|邮箱|Email|基本信息|账号|登录会话|会话|Session|设备/i.test(ct)){hide(cards[i])}}'
    '}'
    'function injectCodexEntry(){'
    'var p=norm(location.pathname);'
    'if(p.indexOf("/sign-in")===0||p.indexOf("/sign-up")===0||p.indexOf("/forgot")===0)return;'
    # 1) 侧边栏最顶部原生分组（不依赖子菜单选择器，确保进入控制台必显）
    'var aside=document.querySelector("aside,[data-sidebar=sidebar],[data-slot=sidebar]");'
    'if(aside&&!document.getElementById("__gwUserConnectGroup")){'
    'var g=document.createElement("div");g.id="__gwUserConnectGroup";'
    'var hd=document.createElement("div");hd.className="gw-hd";hd.textContent="接入";'
    'g.appendChild(hd);'
    'var a=document.createElement("a");a.id="__gwCodexLink";a.href="/connect";'
    'a.innerHTML=\'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg><span>快速接入</span>\';'
    'g.appendChild(a);'
    'var target=aside.querySelector("[data-sidebar=content],[data-slot=sidebar-content],nav")||aside;'
    'target.insertBefore(g,target.firstChild);}'
    # 2) 顶栏导航链接（首页与所有页面抬头一眼可见）
    'var hdr=document.querySelector("header");'
    'if(hdr&&!document.getElementById("__gwUserTopConnect")){'
    'var topA=document.createElement("a");topA.id="__gwUserTopConnect";topA.href="/connect";'
    'topA.textContent="快速接入";'
    'var ref=hdr.querySelector("a[href=\'/pricing\'],a[href=\'/dashboard\'],nav");'
    'if(ref&&ref.tagName==="NAV"){ref.appendChild(topA);}'
    'else if(ref&&ref.parentElement){ref.parentElement.insertBefore(topA,ref.nextSibling);}'
    '}}'
    'function run(){'
    'if(redirectDead())return;'
    'injectCodexEntry();'
    'var links=document.querySelectorAll("header a[href],aside a[href],nav a[href]");'
    'for(var i=0;i<links.length;i++){var a=links[i],h=norm(a.getAttribute("href"));'
    'if(!h||h.indexOf("http")===0||h==="/sign-in"||h==="/sign-up"||h==="/register")continue;'
    'if(!keep(h)){hide(a.closest("li")||a)}}'
    'var btns=document.querySelectorAll("aside button,nav button");'
    'for(var b=0;b<btns.length;b++){var bt=(btns[b].textContent||"").replace(/\\s/g,"");'
    'if(/^(聊天|Chat|审计日志|任务日志|绘图日志|订阅|管理员)$/i.test(bt)){hide(btns[b].closest("li")||btns[b])}}'
    'cleanTopupPage();cleanPersonalPage();}'
    'new MutationObserver(run).observe(document.documentElement,{childList:true,subtree:true});'
    'document.addEventListener("DOMContentLoaded",run);setTimeout(run,600);run();})();</script>'
).encode('utf-8')


def inject_page(body):
    """在 SPA 页面 HTML 的 </body> 前注入注册入口、搜索提示与极简体验净化脚本。"""
    idx = body.rfind(b'</body>')
    if idx == -1:
        return body
    return body[:idx] + _SNIPPET + body[idx:]
