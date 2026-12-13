"""gateway/user_side/ui.py - 用户端页面注入（极简 7 入口 + 体验净化）

new-api 前端是编译产物，改不了源码，因此“精简用户体验”在网关层用注入完成：
  1. 登录页补「立即注册」入口（前端构建未渲染该链接）
  2. 游乐场搜索按钮提示改为「消息中的链接会自动抓取，直接发送即可」
  3. 极简 7 入口导航：仅保留 看板 / 游乐场 / 令牌 / 兑换充值 / 日志 / 定价 / 个人设置
     - 隐藏空白的模型广场（/models）、开源关于页（/about）、绘图/任务/订阅/管理等全部冗余项
     - 直接访问 /models 或 /about 时平滑跳到 /pricing 或 /console，零死链体验
  4. 页面内部噪音净化：
     - 钱包页（/console/topup）：隐藏未开通的在线充值（易支付/Stripe/订阅套餐）模块，聚焦兑换码充值
     - 个人设置页（/console/personal）：隐藏未启用的邀请返利/每日签到/Passkey/第三方绑定噪音卡片

注入内容仅作用于用户端入口；管理端有自己的 ui.py（两端互不引用）。
"""

_SNIPPET = (
    # ── 1. 登录页补「立即注册」入口 ─────────────────────────────────
    '<script>(function(){function a(){'
    'if(location.pathname!=="/sign-in")return;'
    'if(document.getElementById("__reg"))return;'
    'for(var b=document.querySelectorAll("button"),i=0;i<b.length;i++){'
    'var t=b[i].textContent.replace(/\\s/g,"");'
    'if(t.indexOf("登录")!==-1||/sign\\s*in|log\\s*in/i.test(t)){'
    'var d=document.createElement("div");d.id="__reg";'
    'd.style.cssText="text-align:center;margin-top:16px;font-size:14px;color:rgba(0,0,0,.65)";'
    'd.innerHTML=\'没有账号？<a href="/sign-up" style="color:#1677ff;text-decoration:none">立即注册</a>\';'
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
    # ── 3. 极简 7 入口导航 + 页面噪音净化 ───────────────────────────
    '<script>(function(){if(window.__gwUserSimplify)return;window.__gwUserSimplify=1;'
    'var KEEP=["/","/console","/console/playground","/console/token","/console/topup",'
    '"/console/log","/console/personal","/pricing"];'
    'function norm(h){h=(h||"").split("?")[0].split("#")[0];'
    'if(h.length>1)h=h.replace(/\\/+$/,"");return h}'
    'function keep(h){for(var i=0;i<KEEP.length;i++){if(h===KEEP[i])return true}'
    'return false}'
    'function hide(el){if(!el)return;el.style.display="none"}'
    'function redirectDead(){'
    'var p=norm(location.pathname);'
    'if(p==="/models"||p==="/console/models"){location.replace("/pricing");return true}'
    'if(p==="/about"||p==="/console/about"||p==="/console/midjourney"||p==="/console/task"){location.replace("/console");return true}'
    'return false}'
    'function cleanTopupPage(){'
    'if(norm(location.pathname)!=="/console/topup")return;'
    'var tabs=document.querySelectorAll("[role=tab],[class*=semi-tabs-tab]");'
    'for(var i=0;i<tabs.length;i++){var t=(tabs[i].textContent||"").replace(/\\s/g,"");'
    'if(/在线充值|订阅|套餐|Stripe|易支付|Creem|Waffo|OnlineTop|Subscription/i.test(t)&&!/兑换/i.test(t)){hide(tabs[i])}}'
    'var cards=document.querySelectorAll("[class*=semi-card],[class*=semi-collapsible]");'
    'for(var j=0;j<cards.length;j++){var ct=(cards[j].textContent||"").replace(/\\s/g,"");'
    'if(/在线充值|购买订阅|套餐订阅|Stripe|易支付|Creem|Waffo/i.test(ct)&&!/兑换码|Redemption|当前余额/i.test(ct)){hide(cards[j])}}'
    '}'
    'function cleanPersonalPage(){'
    'if(norm(location.pathname)!=="/console/personal")return;'
    'var cards=document.querySelectorAll("[class*=semi-card]");'
    'for(var i=0;i<cards.length;i++){var ct=(cards[i].textContent||"").replace(/\\s/g,"");'
    'if(/邀请|返利|推广|签到|Passkey|通行密钥|第三方登录|OAuth|GitHub|LinuxDO|Telegram|WeChat/i.test(ct)'
    '&&!/密码|Password|邮箱|Email|基本信息|账号|登录会话|会话|Session/i.test(ct)){hide(cards[i])}}'
    '}'
    'function run(){'
    'if(redirectDead())return;'
    'var scopes=document.querySelectorAll("header a[href],aside a[href],nav a[href],'
    '[class*=semi-navigation] a[href],[class*=sider] a[href]");'
    'for(var i=0;i<scopes.length;i++){var a=scopes[i],h=norm(a.getAttribute("href"));'
    'if(!h||h.indexOf("http")===0)continue;'
    'if(!keep(h)&&(h.indexOf("/console")===0||h==="/models"||h==="/about"||h==="/detail")){'
    'hide(a.closest("li")||a.closest("[class*=semi-navigation-item]")||a)}}'
    'var boxes=document.querySelectorAll("header [class*=semi-navigation-item],aside [class*=semi-navigation-item],'
    'nav [class*=semi-navigation-item]");'
    'for(var j=0;j<boxes.length;j++){var t=(boxes[j].textContent||"").replace(/\\s/g,"");'
    'if(!t)continue;'
    'if(/渠道|用户管理|兑换码|订阅|系统设置|模型广场|模型管理|关于|绘图|Midjourney|性能|审计|分组|插件|任务|邀请|返利|签到|Channel|Redemption|Subscription|SystemSettings|Performance|Audit|Plugin|Models|About|Drawing|Task|Midjourney/i.test(t)'
    '&&!/令牌|钱包|兑换充值|日志|个人设置|首页|看板|游乐场|定价|Token|Wallet|TopUp|Log|Personal|Home|Dashboard|Playground|Pricing/i.test(t)){hide(boxes[j])}}'
    'cleanTopupPage();cleanPersonalPage();}'
    'var mo=new MutationObserver(run);'
    'mo.observe(document.documentElement,{childList:true,subtree:true});'
    'document.addEventListener("DOMContentLoaded",run);setTimeout(run,800);run();})();</script>'
).encode('utf-8')


def inject_page(body):
    """在 SPA 页面 HTML 的 </body> 前注入注册入口、搜索提示与极简 7 入口体验净化脚本。"""
    idx = body.rfind(b'</body>')
    if idx == -1:
        return body
    return body[:idx] + _SNIPPET + body[idx:]
