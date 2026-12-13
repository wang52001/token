"""gateway/admin_side/ui.py - 管理端页面简化

管理端只做两件事：维护上游渠道（/console/channel）与调整网关路由/双价策略（/gw-admin/console）。
网关在 HTML 页面里注入脚本，隐藏其余冗余菜单并在侧边栏放入「路由与费率」快捷入口。
与 user_side/ui.py 互不引用（隔离纪律）。
"""

_SNIPPET = (
    '<script>(function(){if(window.__gwAdminSimplify)return;window.__gwAdminSimplify=1;'
    'function norm(h){h=(h||"").split("?")[0].split("#")[0];'
    'if(h.length>1)h=h.replace(/\\/+$/,"");return h}'
    'function hide(el){if(!el)return;el.style.display="none"}'
    'function injectEntry(){'
    'if(document.getElementById("__gwPolicyLink"))return;'
    'var nav=document.querySelector("aside [class*=semi-navigation-list],aside nav,aside ul,aside");'
    'if(!nav)return;'
    'var a=document.createElement("a");a.id="__gwPolicyLink";a.href="/gw-admin/console";'
    'a.textContent="⚙ 路由与费率";'
    'a.style.cssText="display:block;margin:8px 12px 4px;padding:8px 12px;border-radius:6px;'
    'background:#1677ff;color:#fff;text-align:center;font-weight:600;text-decoration:none;font-size:13px";'
    'nav.appendChild(a);'
    'var s=document.createElement("a");s.id="__gwSessLink";s.href="/gw-admin/sessions";'
    's.textContent="🔐 登录会话";'
    's.style.cssText="display:block;margin:4px 12px;padding:8px 12px;border-radius:6px;'
    'background:#0284c7;color:#fff;text-align:center;font-weight:600;text-decoration:none;font-size:13px";'
    'nav.appendChild(s);'
    'var c=document.createElement("a");c.id="__gwConvoLink";c.href="/gw-admin/conversations";'
    'c.textContent="💬 对话记录";'
    'c.style.cssText="display:block;margin:4px 12px 8px;padding:8px 12px;border-radius:6px;'
    'background:#334155;color:#fff;text-align:center;font-weight:600;text-decoration:none;font-size:13px";'
    'nav.appendChild(c);}'
    'function run(){'
    'var scopes=document.querySelectorAll("aside a[href],nav a[href],'
    '[class*=semi-navigation] a[href],[class*=sider] a[href]");'
    'for(var i=0;i<scopes.length;i++){var a=scopes[i],h=norm(a.getAttribute("href"));'
    'if(h.indexOf("/console")===0&&h!=="/console/channel"){'
    'hide(a.closest("li")||a.parentElement)}}'
    'var boxes=document.querySelectorAll("aside [class*=semi-navigation-item],'
    'nav [class*=semi-navigation-item]");'
    'for(var j=0;j<boxes.length;j++){var t=(boxes[j].textContent||"").replace(/\\s/g,"");'
    'if(t&&!/渠道|Channel|路由与费率|登录会话|对话记录/i.test(t)){hide(boxes[j])}}'
    'injectEntry();}'
    'var mo=new MutationObserver(run);'
    'mo.observe(document.documentElement,{childList:true,subtree:true});'
    'document.addEventListener("DOMContentLoaded",run);setTimeout(run,800);run();})();</script>'
).encode('utf-8')


def inject_page(body):
    """在管理端 SPA 页面 HTML 的 </body> 前注入菜单简化脚本与路由/费率入口。"""
    idx = body.rfind(b'</body>')
    if idx == -1:
        return body
    return body[:idx] + _SNIPPET + body[idx:]
