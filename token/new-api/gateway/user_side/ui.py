"""gateway/user_side/ui.py - 用户端页面注入（注册入口 + 页面简化）

new-api 前端是编译产物，改不了源码，因此“简化页面”在网关层用注入完成：
  · 登录页补「立即注册」入口（前端构建未渲染该链接）
  · 侧边栏只保留客户真正需要的入口（首页/游乐场/令牌/钱包/日志/个人设置/定价/模型）
    其余菜单（渠道/用户/兑换码/订阅/系统设置/模型管理/性能/审计/分组/插件…）全部隐藏
  · 游乐场搜索按钮仍是 stub，改为提示「链接自动抓取」

注入内容仅作用于用户端入口；管理端有自己的 ui.py（两端互不引用）。
"""

_SNIPPET = (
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
    # ── 页面简化：只保留客户需要的菜单 ─────────────────────────────
    '<script>(function(){if(window.__gwUserSimplify)return;window.__gwUserSimplify=1;'
    'var KEEP=["/console","/console/playground","/console/token","/console/topup",'
    '"/console/log","/console/personal","/console/setting","/pricing","/models",'
    '"/about","/console/about"];'
    'function norm(h){h=(h||"").split("?")[0].split("#")[0];'
    'if(h.length>1)h=h.replace(/\\/+$/,"");return h}'
    'function keep(h){for(var i=0;i<KEEP.length;i++){if(h===KEEP[i])return true}'
    'return false}'
    'function hide(el){if(!el)return;el.style.display="none"}'
    'function run(){'
    'var scopes=document.querySelectorAll("aside a[href],nav a[href],'
    '[class*=semi-navigation] a[href],[class*=sider] a[href]");'
    'for(var i=0;i<scopes.length;i++){var a=scopes[i],h=norm(a.getAttribute("href"));'
    'if(h.indexOf("/console")===0&&!keep(h)){hide(a.closest("li")||a.parentElement)}}'
    'var boxes=document.querySelectorAll("aside [class*=semi-navigation-item],'
    'nav [class*=semi-navigation-item]");'
    'for(var j=0;j<boxes.length;j++){var t=(boxes[j].textContent||"").replace(/\\s/g,"");'
    'if(!t)continue;'
    'if(/渠道|用户管理|兑换码|订阅|系统设置|模型管理|性能|审计|分组|插件|任务|Channel|Redemption|Subscription|SystemSettings|Performance|Audit|Plugin/i.test(t)'
    '&&!/令牌|钱包|日志|个人设置|首页|Token|Wallet|Log|Setting|Home/i.test(t)){hide(boxes[j])}}'
    '}'
    'var mo=new MutationObserver(run);'
    'mo.observe(document.documentElement,{childList:true,subtree:true});'
    'document.addEventListener("DOMContentLoaded",run);setTimeout(run,800);run();})();</script>'
).encode('utf-8')


def inject_page(body):
    """在 SPA 页面 HTML 的 </body> 前注入注册入口、搜索提示与菜单简化脚本。"""
    idx = body.rfind(b'</body>')
    if idx == -1:
        return body
    return body[:idx] + _SNIPPET + body[idx:]
