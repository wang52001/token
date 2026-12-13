"""gateway/admin_side/ui.py - 管理端侧边栏原生风格入口注入（适配 new-api v1.0.0-rc.35）

在管理端页面（new-api-admin.jdhsf.top）的左侧边栏顶部，以与原版完全一致的极简分组风格
（「网关」小标题 + 细线 SVG 图标 + 透明底/柔和悬停态）插入三个网关专属入口：
  - 路由与费率（/gw-admin/console）
  - 登录会话（/gw-admin/sessions）
  - 对话记录（/gw-admin/conversations）

完全复用原版暗/亮主题变量（--foreground / --muted-foreground），零突兀色块、不重复塞顶栏。
与 user_side/ui.py 互不引用（隔离纪律）。
"""

_SNIPPET = (
    '<style id="__gwAdminSideStyle">'
    '#__gwAdminGroup{padding:6px 8px 4px;margin-bottom:2px;}'
    '#__gwAdminGroup .gw-hd{font-size:12px;font-weight:500;line-height:1.4;'
    'color:var(--muted-foreground,#8c8c8c);padding:4px 10px 6px;user-select:none;}'
    '#__gwAdminGroup .gw-item{display:flex;align-items:center;gap:10px;padding:7px 10px;'
    'border-radius:6px;font-size:14px;line-height:1.4;font-weight:400;'
    'color:var(--sidebar-foreground,var(--foreground,#e5e5e5));text-decoration:none;'
    'white-space:nowrap;overflow:hidden;text-overflow:ellipsis;transition:background .15s,color .15s;}'
    '#__gwAdminGroup .gw-item:hover{background:var(--sidebar-accent,rgba(255,255,255,.07));'
    'color:var(--foreground,#fff);}'
    '#__gwAdminGroup .gw-item svg{width:16px;height:16px;flex-shrink:0;opacity:.85;}'
    '</style>'
    '<script>(function(){if(window.__gwAdminPanelInit)return;window.__gwAdminPanelInit=1;'
    'var ITEMS=['
    '{href:"/gw-admin/console",label:"路由与费率",'
    'svg:\'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="2" y1="14" x2="6" y2="14"/><line x1="10" y1="8" x2="14" y2="8"/><line x1="18" y1="16" x2="22" y2="16"/></svg>\'},'
    '{href:"/gw-admin/payment",label:"支付配置",'
    'svg:\'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="5" width="20" height="14" rx="2"/><line x1="2" y1="10" x2="22" y2="10"/></svg>\'},'
    '{href:"/gw-admin/sessions",label:"登录会话",'
    'svg:\'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="3" width="20" height="14" rx="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/></svg>\'},'
    '{href:"/gw-admin/conversations",label:"对话记录",'
    'svg:\'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/><line x1="8" y1="9" x2="16" y2="9"/><line x1="8" y1="13" x2="13" y2="13"/></svg>\'}'
    '];'
    'function inject(){'
    'var p=location.pathname||"";'
    'if(p.indexOf("/sign-in")===0||p.indexOf("/sign-up")===0||p.indexOf("/forgot")===0)return;'
    'var aside=document.querySelector("aside,[data-sidebar=sidebar],[data-slot=sidebar]");'
    'if(!aside||document.getElementById("__gwAdminGroup"))return;'
    'var g=document.createElement("div");g.id="__gwAdminGroup";'
    'var hd=document.createElement("div");hd.className="gw-hd";hd.textContent="网关";'
    'g.appendChild(hd);'
    'for(var i=0;i<ITEMS.length;i++){'
    'var it=ITEMS[i],a=document.createElement("a");'
    'a.className="gw-item";a.href=it.href;'
    'a.innerHTML=it.svg+"<span>"+it.label+"</span>";'
    'g.appendChild(a);}'
    'var target=aside.querySelector("[data-sidebar=content],[data-slot=sidebar-content],nav")||aside;'
    'target.insertBefore(g,target.firstChild);}'
    'new MutationObserver(inject).observe(document.documentElement,{childList:true,subtree:true});'
    'document.addEventListener("DOMContentLoaded",inject);'
    'setTimeout(inject,400);setTimeout(inject,1200);inject();})();</script>'
).encode('utf-8')


def inject_page(body):
    """在管理端 SPA 页面 HTML 的 </body> 前注入原生风格的侧边栏「网关」分组入口。"""
    idx = body.rfind(b'</body>')
    if idx == -1:
        return body
    return body[:idx] + _SNIPPET + body[idx:]
