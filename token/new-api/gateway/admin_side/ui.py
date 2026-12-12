"""gateway/admin_side/ui.py - 管理端页面简化

管理端只做一件事：维护上游渠道。网关在 HTML 页面里注入脚本，把侧边栏
除「渠道」以外的入口全部隐藏（渠道管理/上游仍可通过 /console/channel 访问）。
与 user_side/ui.py 互不引用（隔离纪律）。
"""

_SNIPPET = (
    '<script>(function(){if(window.__gwAdminSimplify)return;window.__gwAdminSimplify=1;'
    'function norm(h){h=(h||"").split("?")[0].split("#")[0];'
    'if(h.length>1)h=h.replace(/\\/+$/,"");return h}'
    'function hide(el){if(!el)return;el.style.display="none"}'
    'function run(){'
    'var scopes=document.querySelectorAll("aside a[href],nav a[href],'
    '[class*=semi-navigation] a[href],[class*=sider] a[href]");'
    'for(var i=0;i<scopes.length;i++){var a=scopes[i],h=norm(a.getAttribute("href"));'
    'if(h.indexOf("/console")===0&&h!=="/console/channel"){'
    'hide(a.closest("li")||a.parentElement)}}'
    'var boxes=document.querySelectorAll("aside [class*=semi-navigation-item],'
    'nav [class*=semi-navigation-item]");'
    'for(var j=0;j<boxes.length;j++){var t=(boxes[j].textContent||"").replace(/\\s/g,"");'
    'if(t&&!/渠道|Channel/i.test(t)){hide(boxes[j])}}'
    '}'
    'var mo=new MutationObserver(run);'
    'mo.observe(document.documentElement,{childList:true,subtree:true});'
    'document.addEventListener("DOMContentLoaded",run);setTimeout(run,800);run();})();</script>'
).encode('utf-8')


def inject_page(body):
    """在管理端 SPA 页面 HTML 的 </body> 前注入菜单简化脚本。"""
    idx = body.rfind(b'</body>')
    if idx == -1:
        return body
    return body[:idx] + _SNIPPET + body[idx:]
